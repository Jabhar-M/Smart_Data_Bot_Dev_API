
# Standard library imports
import uuid
from datetime import datetime
from enum import Enum

# Third-party imports
from fastapi import HTTPException, Depends, APIRouter
from typing import Dict, Any

# Local application imports
from app.core.security import verify_token
from app.agent_infrastructure.agents.pri_agent import pri_agent
from app.agent_infrastructure.agents.guardrails_ai import gaurdrail_ai
from app.agent_infrastructure.infrastructure.llm_clients import gemini_2o_flash, gpt_41, gpt_text_embedding_3
from app.schemas.agent_api import ChatAgentRequest
from app.db.client import Database as pg_client
from app.core.logging import logger
from app.utils.file_extraction import convert_data_to_file_and_extract_text
from app.utils.preprocessing import preprocess_text_for_embedding

router = APIRouter()

# Constants
class ToolType(str, Enum):
    INTERNAL_DATA = "InternalData"
    WEB_SEARCH = "WebSearch"
    DOCUMENT_SEARCH = "DocumentSearch"

# Configuration constants
RECURSION_LIMIT = 10
RUN_NAME = "PRI_Agent_Deployment"


def validate_chat_request(chatagent: ChatAgentRequest) -> None:
    """Validate chat agent request parameters."""
    if not chatagent.session_id and not chatagent.email:
        raise HTTPException(
            status_code=400, 
            detail="Either 'session_id' or 'email' must be provided."
        )
    
    if not chatagent.messages:
        raise HTTPException(
            status_code=400,
            detail="Messages cannot be empty."
        )


def preprocess_messages(messages: list) -> list:
    """Preprocess and validate message format."""
    try:
        return [{"role": d["role"], "content": d["content"]} for d in messages]
    except KeyError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid message format. Missing key: {str(e)}"
        )


def create_agent_state(chatagent: ChatAgentRequest, preprocessed_messages: list) -> Dict[str, Any]:
    """Create state dictionary for agent invocation."""

    user_info = {
        "email": chatagent.email,
        "firstName": chatagent.user_name
    }
    return {
        "messages": preprocessed_messages,
        "email": chatagent.email,
        "firstName": chatagent.user_name,
        "session_id": chatagent.session_id,
        "user_info": user_info,
        "date": datetime.now().strftime("%Y-%B-%d"),
        "agent_type": "PRIAGENT",
    }


def create_agent_config() -> Dict[str, Any]:
    """Create configuration for agent invocation."""
    return {
        "run_name": RUN_NAME,
        "recursion_limit": RECURSION_LIMIT
    }


#Internal data tool for chat with hubspot, rippling, business central, jobdiva, sharepoint, mail, etc.
async def handle_internal_data_tool(chatagent: ChatAgentRequest, messages: list) -> Dict[str, Any]:
    """Handle InternalData tool processing."""
    preprocessed_messages = preprocess_messages(messages)
    state = create_agent_state(chatagent, preprocessed_messages)
    config_values = create_agent_config()

    try:
        response = await pri_agent.ainvoke(input=state, config=config_values)
    except Exception as agent_error:
        logger.error(f"Agent invocation failed: {str(agent_error)}")
        raise HTTPException(
            status_code=502, 
            detail="Failed to get response from agent service"
        ) from agent_error
    
    # Validate response structure
    if not response or "messages" not in response:
        logger.error("Agent returned invalid response structure")
        raise HTTPException(
            status_code=502, 
            detail="Agent service returned invalid response format"
        )
    
    if not response["messages"] or len(response["messages"]) == 0:
        logger.error("Agent returned empty messages")
        raise HTTPException(
            status_code=502, 
            detail="Agent service returned empty response"
        )
    
    return {
        "response": response["messages"][-1].content,
        "sql": response.get("generated_sql", []),
        "session_id": chatagent.session_id,
        "email": chatagent.email
    }


# Web search tool for chat(using gemini 2.0 flash model)
async def handle_web_search_tool(chatagent: ChatAgentRequest, messages: list) -> Dict[str, Any]:
    """Handle WebSearch tool processing."""
    try:   
        #guardrail check
        is_flagged = await gaurdrail_ai([messages[-1]])
        if is_flagged:
            return {
            "response": "I can only search the web for technology-related topics. Please refine your query.",
            "session_id": chatagent.session_id,
            "email": chatagent.email
        }

        preprocessed_messages = preprocess_messages(messages)
        response = await gemini_2o_flash.ainvoke(
            preprocessed_messages,
            tools=[{"google_search": {}}],
        )
        return {
            "response": response.content,
            "full_response": response,
            "session_id": chatagent.session_id,
            "email": chatagent.email
        }
    except Exception as search_error:
        logger.error(f"Web search invocation failed: {str(search_error)}")      

        return {
            "response": "Web search service is currently unavailable. Please try again later.",
            "session_id": chatagent.session_id,
            "email": chatagent.email
        }

# Document search tool for chat(using gpt-4-1 model and postgres vector db)
async def handle_document_search_tool(chatagent: ChatAgentRequest, messages: list) -> Dict[str, Any]:
    """Handle DocumentSearch tool processing."""
    attachment = chatagent.messages[-1].get("file_name", None)
    if attachment:
        try:
            message_id = chatagent.messages[-1].get("message_id")
            file_name = chatagent.messages[-1].get("file_name")
            file_type = chatagent.messages[-1].get("file_type")
            
            if not all([message_id, file_name, file_type]):
                logger.warning(f"Missing required fields - message_id: {message_id}, file_name: {file_name}, file_type: {file_type}")
                message_id = message_id or f"msg_{uuid.uuid4()}"
                file_name = file_name or "unknown_file"
                file_type = file_type or "unknown"
            
            check_query = """
                SELECT COUNT(*) FROM documents 
                WHERE session_id = $1 AND message_id = $2 AND file_name = $3
            """
            existing_count = await pg_client._pool.fetchval(
                check_query, 
                chatagent.session_id, 
                message_id, 
                file_name
            )
            
            if existing_count > 0:
                logger.info(f"File {file_name} already indexed for session {chatagent.session_id}, message {message_id}")
            else:
                extracted_data = convert_data_to_file_and_extract_text(chatagent.messages[-1])
                if not extracted_data:
                    logger.warning("No data extracted from file")
                else:
                    insert_query = """
                        INSERT INTO documents (
                            session_id,
                            message_id,
                            file_id,
                            file_name,
                            file_type,
                            content,
                            embedding
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7)
                    """

                    for i, chunked_data in enumerate(extracted_data):
                        try:
                            if not chunked_data or not chunked_data.strip():
                                logger.warning(f"Empty chunk {i} found, skipping")
                                continue

                            file_id = str(uuid.uuid4())
                            preprocessed_chunked_data = preprocess_text_for_embedding(chunked_data)

                            if not preprocessed_chunked_data or not preprocessed_chunked_data.strip():
                                logger.warning(f"Empty preprocessed chunk {i} found, skipping")
                                continue

                            embedding = gpt_text_embedding_3.embed_query(preprocessed_chunked_data)
                            embedding_string = '[' + ','.join(map(str, embedding)) + ']'

                            cleaned_chunked_data = (
                                chunked_data.replace('\x00', '') if isinstance(chunked_data, str) else chunked_data
                            )

                            await pg_client._pool.execute(
                                insert_query,
                                chatagent.session_id,
                                message_id,
                                file_id,
                                file_name,
                                file_type,
                                cleaned_chunked_data,
                                embedding_string
                            )

                            logger.info(f"Inserted chunk {i+1}/{len(extracted_data)} for file {file_name}")

                        except Exception as chunk_error:
                            logger.error(f"Error processing chunk {i}: {str(chunk_error)}")
                            continue
                                        
                        
        except Exception as indexing_error:
            logger.error(f"Error during document indexing: {str(indexing_error)}")

    try:
        query = chatagent.messages[-1].get("content", None)
        preprocessed_query = preprocess_text_for_embedding(query)
        embedding = gpt_text_embedding_3.embed_query(preprocessed_query)
        prompt_embedding_str = '[' + ','.join(map(str, embedding)) + ']'
        sql = """
                SELECT content
                FROM documents
                WHERE embedding IS NOT NULL AND session_id = $2
                ORDER BY embedding <=> $1
                LIMIT $3;
            """
        params = (prompt_embedding_str, chatagent.session_id, 10)
        search_result = await pg_client._pool.fetch(sql, *params)
    except Exception as e:
        logger.error(f"Error during document search: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail="Error occurred while searching documents"
        )
    system_message = [{"role": "system",
                        "content": f"You are a document search agent, capable of searching and retrieving information from documents.\n here is the top relevant document to the question :\n{search_result}"
                        }]
    for message in messages:
        if message.get("file_name") and message.get("file_type") and message.get("file_content_base64"):
            message["content"] += f"\n\n[Attached file: {message['file_name']}.{message['file_type']}]"
    
    preprocessed_messages = preprocess_messages(messages)
    messages = system_message + preprocessed_messages
    try:   
        response = await gpt_41.ainvoke(
            messages
        )
        return {
            "response": response.content,
            "full_response": response,
            "session_id": chatagent.session_id,
            "email": chatagent.email
        }
    except Exception as search_error:
        logger.error(f"Document search invocation failed: {str(search_error)}")      

        return {
            "response": "Document search service is currently unavailable. Please try again later.",
            "session_id": chatagent.session_id,
            "email": chatagent.email
        }

# 5. Chat API to interact
@router.post("/chat/agent", dependencies=[Depends(verify_token)])
async def chat_with_agent(chatagent: ChatAgentRequest):
    """
    Chat with the PRI AI agent, routing requests based on the specified tool.
    
    Args:
        chatagent: Chat request containing messages, tool type, and user info
        
    Returns:
        Dict containing the agent response and metadata
        
    Raises:
        HTTPException: For various validation and processing errors
    """
    try:
        # Validate input
        validate_chat_request(chatagent)
        
        # Route to appropriate tool handler
        if chatagent.tool == ToolType.INTERNAL_DATA:
            return await handle_internal_data_tool(chatagent, chatagent.messages)
        elif chatagent.tool == ToolType.WEB_SEARCH:
            return await handle_web_search_tool(chatagent, chatagent.messages)
        elif chatagent.tool == ToolType.DOCUMENT_SEARCH:
            return await handle_document_search_tool(chatagent, chatagent.messages)
        else:
            supported_tools = [tool.value for tool in ToolType]
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported tool: {chatagent.tool}. Supported tools are: {', '.join(supported_tools)}."
            )
            
    except HTTPException:
        raise
    except ValueError as e:
        logger.error(f"Value error in chat endpoint: {str(e)}")
        raise HTTPException(status_code=400, detail=f"Invalid input data: {str(e)}")
    except KeyError as e:
        logger.error(f"Key error in agent response: {str(e)}")
        raise HTTPException(status_code=502, detail=f"Invalid response structure from agent service: {str(e)}")
    except IndexError as e:
        logger.error(f"Index error in agent response: {str(e)}")
        raise HTTPException(status_code=502, detail="Agent service returned empty or malformed response")
    except ConnectionError as e:
        logger.error(f"Connection error to agent service: {str(e)}")
        raise HTTPException(status_code=503, detail="Agent service is currently unavailable")
    except TimeoutError as e:
        logger.error(f"Timeout error from agent service: {str(e)}")
        raise HTTPException(status_code=504, detail="Agent service request timed out")
    except Exception as e:
        logger.error(f"Unexpected error in chat endpoint: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail="An unexpected error occurred while processing your request")