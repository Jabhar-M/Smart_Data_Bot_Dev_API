# Third-party imports
import json
from fastapi import APIRouter, Query, HTTPException, Depends

# Local application imports
from app.schemas.agent_api import TitleGenerationRequest, ConversationMessageBatchRequest, FeedbackSubmission
from app.db.client import Database as pg_client
from app.agent_infrastructure.infrastructure.llm_clients import gpt_5_mini, gpt_41_mini, gpt_41, gpt_text_embedding_3
from app.db.blob_client import blob_service_client
from app.core.security import verify_token
from app.core.logging import logger

# Standard library imports
from datetime import datetime
import base64
import asyncio

router = APIRouter()


async def reconstruct_prompt_if_needed(original_prompt: str, session_id: str, message_id: str) -> str:
    """
    Simple function to reconstruct a prompt if it's poorly constructed.
    Uses conversation context to improve the prompt quality.
    
    Args:
        original_prompt: The original user prompt
        session_id: Session ID to fetch conversation history
        message_id: Current message ID to exclude from context
        
    Returns:
        Reconstructed prompt or original if reconstruction fails
    """
    try:           
        context_messages = await pg_client.fetch(
            """
            SELECT role, content 
            FROM messages 
            WHERE session_id = $1 AND message_id != $2 AND content IS NOT NULL
            ORDER BY timestamp DESC
            LIMIT 5
            """,
            session_id,
            message_id
        )
        
        if context_messages:
            context = "\n".join([f"{msg['role']}: {msg['content']}" for msg in reversed(context_messages)])
            
            reconstruction_prompt = f"""
            Based on this conversation context, improve the user's vague prompt to be clear and specific:

            Context:
            {context}

            User's prompt: "{original_prompt}"

            Instructions:
            1. If the user's prompt is clear, specific, and contains enough context, return it unchanged.
            2. If the user's prompt is vague, lacks context, or is too short to be actionable, rewrite the prompt to be clear, specific, and include relevant context from the conversation.
            3. Respond with only the improved prompt if reconstruction is required; otherwise, return the original prompt as is.

            Note: If the original prompt is already clear, return it unchanged.
            """

            config = {"run_name": "Prompt Reconstruction"}

            messages = [
                {"role": "system", "content": "You are a helpful assistant that improves vague prompts using conversation context."},
                {"role": "user", "content": reconstruction_prompt}
            ]

            
            response = await gpt_41_mini.ainvoke(messages, config)
            reconstructed = response.content.strip().strip('"')
            
            logger.info(f"Prompt reconstructed for session {session_id}: '{original_prompt}' -> '{reconstructed}'")
            return reconstructed
        else:
            logger.info(f"No context available to reconstruct prompt for session {session_id}, returning original prompt.")
            return original_prompt
        
    except Exception as e:
        logger.error(f"Error reconstructing prompt for session {session_id}: {str(e)}")
        return original_prompt


async def is_similar_user_query_exists(user_query: str, reframed_prompt: str, generated_sql) -> bool:

    try:
        user_query_embedding = await gpt_text_embedding_3.aembed_query(reframed_prompt)
        user_query_embedding_str = str(user_query_embedding)
        
        similar_queries = await pg_client.fetch_top_k_sql(
            prompt_embedding_str=user_query_embedding_str,
            k=10
        )  

        prompt = f"Original User Prompt: {user_query} and reframed based on context: {reframed_prompt} and Generated SQL: {generated_sql}\n"

        system_prompt = f"""
        You are a feedback de-duplication agent.

        ### Role and Task Overview:
        Your task is to:
        - Compare incoming user queries with previously stored feedback prompts.
        - Determine whether the query is a "duplicate" or "new" based on specific criteria.

        ### Criteria for Classifying Feedback:
        Classify as "duplicate" if:
        - The incoming query expresses the same intent or is highly similar to an existing query.
        - The generated SQL closely resembles existing SQL, even if the prompts differ slightly due to variables (e.g., place names, dates, or people names).

        Classify as "new" if:
        - The incoming query significantly differs from any existing query.
        - The SQL generated for the query is completely different from the existing ones.

        ### Prioritization Guidelines:
        - The SQL generated should be given more weight in classification, as it is a more precise representation of the user's intent.
        - The underlying query structure and intent are more important than specific variables (e.g., names, dates, places).

        ### Special Considerations for Prompts:
        - The original prompt will be the user-entered prompt.
        - The reframed prompt will be adjusted for follow-up queries or vague prompts.
        - Be cautious when classifying reframed prompts, as they may appear different but convey the same underlying intent.

        ### Input and Output Format:
        Inputs:
        1. {prompt}  # User's new query.
        2. Existing Feedback in Database: {similar_queries}  # Previously stored queries.

        Output (in JSON format):
        {{
            "is_duplicate": true/false,  # Indicates whether the query is a duplicate.
            "prompt": "user prompt or reframed prompt"  # The preferred prompt: user prompt preferred unless it’s vague, in which case use the reframed prompt.
        }}

        ### Response Guidelines:
        - Respond with the JSON object only.
        - Do not include any additional text.
        """

        config = {"run_name": "User Query Similarity Check"}

        response = await gpt_41.ainvoke(
            input=[
                {"role": "system", "content": system_prompt},
            ],
            config=config
        )

        # Check if response content is valid before parsing JSON
        response_content = response.content.strip()
        if not response_content:
            logger.error("Empty response from GPT model for similarity check")
            return False, reframed_prompt
            
        try:
            json_response = json.loads(response_content)
        except json.JSONDecodeError as json_err:
            logger.error(f"Invalid JSON response from GPT model: {response_content}. Error: {str(json_err)}")
            return False, reframed_prompt
            
        if json_response.get("is_duplicate"):
            logger.info("Found similar SQL, classified as duplicate")
            return True, json_response.get("prompt", user_query)
        else:
            logger.info("No similar SQL found, classified as new")
            return False, reframed_prompt

    except Exception as e:
        logger.error(f"Error checking for similar SQL using vector search: {str(e)}")
        return False, reframed_prompt


async def upload_file_to_blob(file_data, file_name: str):
    try:
        logger.info(f"Uploading file to blob storage: {file_name}")
        file_data = base64.b64decode(file_data)
        
        container_name = "pri-chat-documents"
        container_client = blob_service_client.get_container_client(container_name)
        blob_client = container_client.get_blob_client(file_name)
        blob_client.upload_blob(file_data, overwrite=True)
        file_url = f"https://{blob_service_client.account_name}.blob.core.windows.net/{container_name}/{file_name}"
        logger.info(f"File uploaded successfully to blob storage: {file_name}")
        return file_url

    except Exception as e:
        logger.error(f"Error uploading file {file_name} to blob storage: {e}")
        print(f"Error uploading file: {e}")
        return None

# FASTEST: Create session immediately with default title
@router.post("/create_session", dependencies=[Depends(verify_token)])
async def create_session(email: str, session_id: str):
    """
    Create a new session immediately with default title "New Chat".
    Optimized for speed with minimal checks.
    
    Args:
        email: User email address for session association
        session_id: Unique identifier for the new session
        
    Returns:
        Dict containing session status, ID, and title
        
    Raises:
        HTTPException: 500 if session creation fails
    """
    try:
        logger.info(f"Endpoint-'/create_session', Creating session {session_id} for user: {email}")
        # Single query with UPSERT - fastest approach
        result = await pg_client.fetchrow(
            """
            INSERT INTO sessions (session_id, user_id, title, start_time, created_at, updated_at)
            VALUES ($1, (SELECT user_id FROM users WHERE email = $2), 'New Chat', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            ON CONFLICT (session_id) DO NOTHING
            RETURNING session_id
            """,
            session_id,
            email
        )
        
        if result:
            logger.info(f"Endpoint-'/create_session', Session {session_id} created successfully for user: {email}")
            return {
                "status": "success",
                "session_id": session_id,
                "title": "New Chat"
            }
        else:
            logger.warning(f"Endpoint-'/create_session', Session {session_id} already exists for user: {email}")
            return {
                "status": "exists", 
                "session_id": session_id
            }
            
    except Exception as e:
        logger.error(f"Endpoint-'/create_session', Error creating session {session_id} for user {email}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to create session {str(e)}")
    

# 1. Create a new session (conversation)
# FASTEST: Generate title and update existing session
@router.post("/generate-title", dependencies=[Depends(verify_token)])
async def generate_session_title(titlegen: TitleGenerationRequest):
    """
    Generate title and update session - optimized for speed.
    
    Args:
        titlegen: TitleGenerationRequest containing session ID, email, and messages
        
    Returns:
        Dict containing session ID, generated title, and status
        
    Raises:
        HTTPException: 500 if title generation fails
    """
    try:
        logger.info(f"Endpoint-'/generate-title', Generating title for session {titlegen.session_id} for user: {titlegen.email}")
        # Generate title using GPT (this is the main time consumer)
        conversation_text = "\n".join([f"{d['role']}: {d['content']}" for d in titlegen.messages])
        system_message = f"""You are a helpful AI assistant. Based on the conversation provided, generate a concise and descriptive title that captures the main topic or purpose of the discussion.
        The title should be between 3-5 words and accurately represent what the conversation is about.
        
        ##Conversation:
        {conversation_text}

        !!! Only provide the title as the response, without any additional text or formatting.!!!
        """
        config = {"run_name": "Title_Generation"}
        messages = [
            {"role": "system", "content": system_message}
        ]
        
        response = await gpt_5_mini.ainvoke(messages, config)
        title = response.content.strip()
        logger.info(f"Endpoint-'/generate-title', Generated title '{title}' for session {titlegen.session_id}")
        
        # Single update query - no existence check needed
        await pg_client.execute(
            """
            UPDATE sessions 
            SET title = $1, updated_at = CURRENT_TIMESTAMP
            WHERE session_id = $2 AND user_id = (SELECT user_id FROM users WHERE email = $3)
            """,
            title,
            titlegen.session_id,
            titlegen.email
        )
        
        logger.info(f"Endpoint-'/generate-title', Title updated successfully for session {titlegen.session_id}")
        return {
            "session_id": titlegen.session_id,
            "response": title,
            "status": "success"
        }
        
    except Exception as e:
        logger.error(f"Endpoint-'/generate-title', Error generating title for session {titlegen.session_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Title generation failed {str(e)}")

# 2. Get all sessions (conversations) for a user
@router.get("/sessions", dependencies=[Depends(verify_token)])
async def get_sessions(
    email: str,
    offset: int = Query(0, ge=0, description="Number of sessions to skip"),
    limit: int = Query(10, gt=0, description="Number of sessions to retrieve")
):
    """
    Retrieve all active sessions for a user with pagination.
    
    Args:
        email: User email address to retrieve sessions for
        offset: Number of sessions to skip (pagination)
        limit: Maximum number of sessions to retrieve (pagination)
        
    Returns:
        List of dictionaries containing session details
        
    Raises:
        HTTPException: 500 if session retrieval fails
    """
    try:
        logger.info(f"Endpoint-'/sessions', Retrieving sessions for user: {email}, offset: {offset}, limit: {limit}")
        query = """
            SELECT session_id, title, created_at, updated_at 
            FROM sessions 
            WHERE user_id = (SELECT user_id FROM users WHERE email = $1) AND is_active = TRUE
            ORDER BY updated_at DESC
            LIMIT $2 OFFSET $3
        """
        params = [email, limit, offset]

        sessions = await pg_client.fetch(query, *params)
        logger.info(f"Endpoint-'/sessions', Retrieved {len(sessions)} sessions for user: {email}")

        return [
            {
                "email": email,
                "session_id": session["session_id"],
                "title": session["title"],
                "created_at": session["created_at"],
                "updated_at": session["updated_at"]
            }
            for session in sessions
        ]
    except Exception as e:
        logger.error(f"Endpoint-'/sessions', Error retrieving sessions for user {email}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve sessions: {str(e)}")


# 3. Get conversation for a particular session
@router.get("/conversation", dependencies=[Depends(verify_token)])
async def get_conversation(
    email: str,
    session_id: str,
    offset: int = Query(0, ge=0, description="Number of messages to skip"),
    limit: int = Query(20, gt=0, description="Number of messages to retrieve")
):
    """
    Retrieve conversation messages for a specific session with pagination.
    
    Args:
        email: User email address for authentication
        session_id: ID of the session to retrieve messages from
        offset: Number of messages to skip (pagination)
        limit: Maximum number of messages to retrieve (pagination)
        
    Returns:
        Dict containing email, session ID, and list of messages
        
    Raises:
        HTTPException: 
            - 404 if session not found or access denied
            - 500 if message retrieval fails
    """
    try:
        logger.info(f"Endpoint-'/conversation', Retrieving conversation for session {session_id} for user: {email}")
        session = await pg_client.fetchrow(
            """
            SELECT session_id FROM sessions 
            WHERE session_id = $1 AND user_id = (SELECT user_id FROM users WHERE email = $2)
            """,
            session_id,
            email
        )

        if not session:
            logger.warning(f"Endpoint-'/conversation', Session {session_id} not found or access denied for user: {email}")
            raise HTTPException(status_code=404, detail="Session not found or access denied")

        # Get messages for this session with pagination
        # Fetch the last N messages in ASC order using a subquery
        messages = await pg_client.fetch(
            """
            SELECT message_id, role, content, timestamp, file_name, file_type, file_content_base64 FROM (
                SELECT message_id, role, content, timestamp, file_name, file_type, file_content_base64
                FROM messages
                WHERE session_id = $1
                ORDER BY timestamp DESC
                LIMIT $2 OFFSET $3
            ) AS subquery
            ORDER BY timestamp ASC, message_id ASC
            """,
            session_id,
            limit,
            offset
        )

        logger.info(f"Endpoint-'/conversation', Retrieved {len(messages)} messages for session {session_id}")
        return {
            "email": email,
            "session_id": session_id,
            "messages": [
                {
                    "message_id": msg["message_id"],
                    "role": msg["role"],
                    "content": msg["content"],
                    "timestamp": msg["timestamp"],
                    "file_name": msg["file_name"],
                    "file_type": msg["file_type"],
                    "file_content_base64": msg["file_content_base64"]
                }
                for msg in messages
            ]
        }
    except HTTPException as e:
        logger.error(f"Endpoint-'/conversation', HTTP error retrieving conversation for session {session_id} for user: {email} : {str(e)}")
        raise
    except Exception as e:
        logger.error(f"Endpoint-'/conversation', Error retrieving conversation for session {session_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve conversation: {str(e)}")


# 4. Insert conversation (message) for a session
@router.put("/conversation", dependencies=[Depends(verify_token)])
async def insert_conversation_message(
    putmessage: ConversationMessageBatchRequest
):
    """
    Insert one or more conversation messages for a session.
    
    Args:
        putmessage: ConversationMessageBatchRequest containing session ID, email, and messages
        
    Returns:
        Dict containing status, message, session ID, and message count
        
    Raises:
        HTTPException: 
            - 404 if session not found or access denied
            - 500 if message insertion fails
    """
    messages = putmessage.message
    kgs_types = "feedback_loop"
    try:
        logger.info(f"Endpoint-'/conversation', Inserting {len(messages)} messages for session {putmessage.session_id} for user: {putmessage.email}")
        session_check = await pg_client.fetchrow(
                """
                SELECT 1 FROM sessions 
                WHERE session_id = $1 AND user_id = (SELECT user_id FROM users WHERE email = $2)
                """,
                putmessage.session_id, putmessage.email
            )
            
        if not session_check:
            logger.warning(f"Endpoint-'/conversation', Session {putmessage.session_id} not found or access denied for user: {putmessage.email}")
            raise HTTPException(status_code=404, detail="Session not found or access denied")
            
        await pg_client.execute(
                """
                UPDATE sessions 
                    SET updated_at = CURRENT_TIMESTAMP
                    WHERE session_id = $1
                    """,
                    putmessage.session_id
                )
                
        # Batch insert messages
        if messages:
            insert_query = """
                INSERT INTO messages (
                    message_id,
                    session_id, 
                    role, 
                    content,
                    file_name,
                    file_type,
                    file_content_base64,
                    generated_sql,
                    kgs_type,
                    timestamp
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            """
            # Build data list, ensuring timestamp is a datetime object
            data = []
            for msg in messages:
                ts = msg.get('timestamp')
                if isinstance(ts, str):
                    if ts.endswith('Z'):
                        ts = ts.replace('Z', '+00:00')
                    try:
                        ts = datetime.fromisoformat(ts).replace(tzinfo=None)
                    except ValueError:
                        ts = datetime.now()
                elif ts is None:
                    ts = datetime.now()

                data.append(
                    (
                        msg.get('message_id'),
                        putmessage.session_id,
                        msg.get('role'),
                        msg.get('content'),
                        msg.get('file_name'),
                        msg.get('file_type'),
                        msg.get('file_content_base64'),
                        msg.get('generated_sql', []),
                        kgs_types,
                        ts
                    )
                )

            await pg_client._pool.executemany(insert_query, data)

        logger.info(f"Endpoint-'/conversation', Successfully inserted {len(messages)} messages for session {putmessage.session_id}")
        return {
            "status": "success",
            "message": f"Successfully inserted {len(messages)} messages",
            "session_id": putmessage.session_id,
            "messages_inserted": len(messages)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Endpoint-'/conversation', Error inserting messages for session {putmessage.session_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to insert messages: {str(e)}")


# 5. Update Session Title
@router.patch("/{session_id}", dependencies=[Depends(verify_token)])
async def update_session_title(session_id: str, email: str, title: str):
    """
    Update the title of an existing session.
    
    Args:
        session_id: ID of the session to update
        email: User email address for authentication
        title: New title for the session
        
    Returns:
        Dict containing status, message, session ID, email, and new title
        
    Raises:
        HTTPException: 
            - 400 if title is empty or too long
            - 404 if session not found or access denied
            - 500 if update fails
    """
    try:
        logger.info(f"Endpoint-'/{session_id}', Updating session title for session {session_id} for user: {email}")
        if not title or not title.strip():
            logger.warning(f"Endpoint-'/{session_id}', Empty title provided for session {session_id}")
            raise HTTPException(status_code=400, detail="Title cannot be empty")
        
        if len(title.strip()) > 255:
            logger.warning(f"Endpoint-'/{session_id}', Title too long for session {session_id}")
            raise HTTPException(status_code=400, detail="Title cannot exceed 255 characters")
        
        session = await pg_client.fetchrow(
            """
            SELECT session_id FROM sessions 
            WHERE session_id = $1 AND user_id = (SELECT user_id FROM users WHERE email = $2) AND is_active = TRUE
            """,
            session_id,
            email
        )
        
        if not session:
            logger.warning(f"Endpoint-'/{session_id}', Session {session_id} not found or access denied for user: {email}")
            raise HTTPException(status_code=404, detail="Session not found or access denied")
        
        await pg_client.execute(
            """
            UPDATE sessions 
            SET title = $1, updated_at = CURRENT_TIMESTAMP
            WHERE session_id = $2
            """,
            title.strip(),
            session_id
        )
        
        logger.info(f"Endpoint-'/{session_id}', Session title updated successfully for session {session_id}")
        return {
            "status": "success",
            "message": "Session title updated successfully",
            "session_id": session_id,
            "email": email,
            "new_title": title.strip()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Endpoint-'/{session_id}', Error updating session title for session {session_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to update session title: {str(e)}")


# 6. Delete Session (Soft Delete - Mark as Inactive)
@router.delete("/{session_id}", dependencies=[Depends(verify_token)])
async def delete_session(session_id: str, email: str):
    """
    Delete a session 
    
    Args:
        session_id: ID of the session to delete
        email: User email address for authentication
        
    Returns:
        Dict containing status, message, session ID, and email
        
    Raises:
        HTTPException: 
            - 404 if session not found or access denied
            - 500 if deletion fails
    """
    try:
        logger.info(f"Endpoint-'/delete/{session_id}', Deleting session {session_id} for user: {email}")
        session = await pg_client.fetchrow(
            """
            SELECT session_id FROM sessions 
            WHERE session_id = $1 AND user_id = (SELECT user_id FROM users WHERE email = $2) AND is_active = TRUE
            """,
            session_id,
            email
        )
        
        if not session:
            logger.warning(f"Endpoint-'/delete/{session_id}', Session {session_id} not found or access denied for user: {email}")
            raise HTTPException(status_code=404, detail="Session not found or access denied")
        
        # Soft delete by marking as inactive
        await pg_client.execute(
            """
            UPDATE sessions 
            SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP
            WHERE session_id = $1
            """,
            session_id
        )
        
        logger.info(f"Endpoint-'/delete/{session_id}', Session {session_id} deleted successfully for user: {email}")
        return {
            "status": "success",
            "message": "Session deleted successfully",
            "session_id": session_id,
            "email": email
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Endpoint-'/delete/{session_id}', Error deleting session {session_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to delete session: {str(e)}")

# 7. Delete All Sessions (Soft Delete - Mark All as Inactive)
@router.delete("/sessions/delete-all", dependencies=[Depends(verify_token)])
async def delete_all_sessions(email: str):
    """
    Delete all sessions for a user (soft delete by marking all as inactive).
    
    Args:
        email: User email address to delete all sessions for
        
    Returns:
        Dict containing status, message, and email
        
    Raises:
        HTTPException: 
            - 404 if user not found
            - 500 if batch deletion fails
    """
    try:
        logger.info(f"Endpoint-'/sessions/delete-all', Deleting all sessions for user: {email}")
        user = await pg_client.fetchrow(
            """
            SELECT user_id FROM users WHERE email = $1
            """,
            email
        )
        if not user:
            logger.warning(f"Endpoint-'/sessions/delete-all', User {email} not found")
            raise HTTPException(status_code=404, detail="User not found")
        
        # Soft delete all active sessions for that user
        await pg_client.execute(
            """
            UPDATE sessions
            SET is_active = FALSE, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = $1 AND is_active = TRUE
            """,
            user["user_id"]
        )
        
        logger.info(f"Endpoint-'/sessions/delete-all', All active sessions deleted successfully for user: {email}")
        return {
            "status": "success",
            "message": "All active sessions deleted successfully",
            "email": email
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Endpoint-'/sessions/delete-all', Error deleting all sessions for user {email}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to delete all sessions: {str(e)}")

# 8. Submit Feedback
@router.put("/feedback", dependencies=[Depends(verify_token)])
async def submit_feedback(feedback: FeedbackSubmission):
    """
    Submit user feedback for a specific message in a session with simple prompt reconstruction.
    
    Args:
        feedback: FeedbackSubmission containing session, message, and feedback details
        
    Returns:
        Dict containing status, message, session ID, and email
        
    Raises:
        HTTPException: 
            - 404 if session not found or access denied
            - 500 if feedback submission fails
    """
    try:
        logger.info(f"Endpoint-'/feedback', Submitting feedback for session {feedback.session_id} for user: {feedback.email}")
        
        session = await pg_client.fetchrow(
                "SELECT session_id FROM sessions WHERE session_id = $1 AND user_id = (SELECT user_id FROM users WHERE email = $2)",
                feedback.session_id,
                feedback.email
            )
        if not session:
            logger.warning(f"Endpoint-'/feedback', Session {feedback.session_id} not found or access denied for user: {feedback.email}")
            raise HTTPException(status_code=404, detail="Session not found or access denied")

        # Insert feedback into database
        await pg_client.execute(
                """
                INSERT INTO feedback (user_id, session_id, message_id, feedback_text, thumb_up, thumb_down)
                VALUES ((SELECT user_id FROM users WHERE email = $1), $2, $3, $4, $5, $6)
                """,
                feedback.email,
                feedback.session_id,
                feedback.message_id,
                feedback.feedback_text,
                feedback.thumb_up,
                feedback.thumb_down
            )
        
        if feedback.thumb_up and feedback.generated_sql:
            final_prompt = await reconstruct_prompt_if_needed(
                feedback.prompt, 
                feedback.session_id, 
                feedback.message_id
            )
        
            similar_exists, refined_prompt = await is_similar_user_query_exists(
                feedback.prompt,
                final_prompt,
                feedback.generated_sql
            )
            
            if not similar_exists:
                single_string = ", ".join(feedback.generated_sql)

                asyncio.create_task(
                    pg_client.insert_prompt_data(refined_prompt, single_string, "feedback_loop")
                )
                logger.info(f"Endpoint-'/feedback', New SQL inserted for session {feedback.session_id}")
            else:
                logger.info(f"Endpoint-'/feedback', Similar SQL exists (vector similarity), skipping insert for session {feedback.session_id}")
            
            if final_prompt != feedback.prompt:
                logger.info(f"Endpoint-'/feedback', Prompt was reconstructed for session {feedback.session_id}")

        logger.info(f"Endpoint-'/feedback', Feedback submitted successfully for session {feedback.session_id}")
        return {
            "status": "success", 
            "message": "Feedback received", 
            "session_id": feedback.session_id, 
            "email": feedback.email
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Endpoint-'/feedback', Error submitting feedback for session {feedback.session_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to submit feedback: {str(e)}")

@router.get("/search-sessions", dependencies=[Depends(verify_token)])
async def search_sessions(
    query: str = Query(..., min_length=1, max_length=500, description="Search query string"),
    email: str = Query(..., description="User email address"),
    limit: int = Query(60, ge=1, le=100, description="Maximum number of results to return")
):
    """
    Search for sessions by partial match in title or message content with enhanced functionality.
    
    Args:
        query: Search query string (1-500 characters)
        email: User email address for authentication
        limit: Maximum number of results to return (1-100)
        
    Returns:
        List of dictionaries containing matching session details with full matching content
        
    Raises:
        HTTPException: 
            - 400 if query contains invalid characters
            - 404 if user not found
            - 500 if search fails
    """
    try:
        logger.info(f"Endpoint-'/search-sessions', Searching sessions for user: {email} with query: '{query}', limit: {limit}")
        
        # Sanitize and validate query
        query_cleaned = query.strip()
        if not query_cleaned:
            logger.warning(f"Endpoint-'/search-sessions', Empty query provided by user: {email}")
            raise HTTPException(status_code=400, detail="Search query cannot be empty")
        
        # Escape special characters for ILIKE to prevent SQL injection
        query_escaped = query_cleaned.replace('%', '\\%').replace('_', '\\_').replace("'", "''")
        like_query = f"%{query_escaped}%"
        
        # Verify user exists
        user_check = await pg_client.fetchrow(
            "SELECT user_id FROM users WHERE email = $1",
            email
        )
        if not user_check:
            logger.warning(f"Endpoint-'/search-sessions', User not found: {email}")
            raise HTTPException(status_code=404, detail="User not found")
        
        results = await pg_client.fetch(
            """
            WITH session_matches AS (
                SELECT DISTINCT 
                    s.session_id, 
                    s.title, 
                    s.created_at, 
                    s.updated_at,
                    s.title as matching_title
                FROM sessions s
                WHERE s.user_id = $1
                  AND s.is_active = TRUE
                  AND COALESCE(s.title, '') ILIKE $2 ESCAPE '\\'
            ),
            message_matches AS (
                SELECT DISTINCT ON (s.session_id, m.message_id)
                    s.session_id, 
                    s.title, 
                    s.created_at, 
                    s.updated_at,
                    m.content as matching_content,
                    m.timestamp as message_timestamp,
                    m.role as message_role,
                    m.message_id
                FROM sessions s
                INNER JOIN messages m ON s.session_id = m.session_id
                WHERE s.user_id = $1
                  AND s.is_active = TRUE
                  AND COALESCE(m.content, '') ILIKE $2 ESCAPE '\\'
                ORDER BY s.session_id, m.message_id, m.timestamp DESC
            ),
            combined_results AS (
                SELECT 
                    session_id, 
                    title, 
                    created_at, 
                    updated_at,
                    matching_title,
                    NULL as matching_content,
                    NULL as message_timestamp,
                    NULL as message_role,
                    NULL as message_id,
                    'title' as match_type,
                    1 as priority
                FROM session_matches
                UNION ALL
                SELECT 
                    session_id, 
                    title, 
                    created_at, 
                    updated_at,
                    NULL as matching_title,
                    matching_content,
                    message_timestamp,
                    message_role,
                    message_id,
                    'content' as match_type,
                    2 as priority
                FROM message_matches
            )
            SELECT 
                session_id, 
                title, 
                created_at, 
                updated_at,
                matching_title,
                matching_content,
                message_timestamp,
                message_role,
                message_id,
                match_type
            FROM combined_results
            ORDER BY priority ASC, updated_at DESC, message_timestamp DESC NULLS LAST
            LIMIT $3;
            """,
            user_check["user_id"],
            like_query,
            limit
        )
        
        logger.info(f"Endpoint-'/search-sessions', Found {len(results)} search results for user: {email}")
        
        if not results:
            logger.info(f"Endpoint-'/search-sessions', No results found for query: '{query}' by user: {email}")
            return []
        
        return [
            {
                "email": email,
                "session_id": row["session_id"],
                "title": row["title"] or "Untitled Session",
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "matching_title": row["matching_title"],
                "matching_content": row["matching_content"],
                "message_timestamp": row["message_timestamp"],
                "message_role": row["message_role"],
                "message_id": row["message_id"],
                "match_type": row["match_type"]
            }
            for row in results
        ]
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Endpoint-'/search-sessions', Unexpected error searching sessions for user {email}: {str(e)}")
        raise HTTPException(status_code=500, detail="Search service temporarily unavailable")