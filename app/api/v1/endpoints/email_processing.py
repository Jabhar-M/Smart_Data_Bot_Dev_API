# Third-party imports
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel

# Local application imports
from app.core.security import verify_token
from app.utils.email_embedding import update_postgres_with_embeddings_for_ids

router = APIRouter()

class MessageIDRequest(BaseModel):
    message_id: str

@router.post("/process_email_embedding")
async def process_email_embedding(
    payload: MessageIDRequest,
    background_tasks: BackgroundTasks,
    token: str = Depends(verify_token)
):
    """
    Process an email message to generate and store embeddings in the database.
    
    Args:
        payload: MessageIDRequest containing the ID of the email to process
        background_tasks: FastAPI BackgroundTasks for handling async processing
        token: Authentication token verified by verify_token dependency
        
    Returns:
        Dict containing the status of the background processing request
        
    Raises:
        HTTPException: 500 if there's an error scheduling the background task
    """
    try:
        background_tasks.add_task(update_postgres_with_embeddings_for_ids, [payload.message_id])
        return {"status": "📥 submitted for background processing.", "submitted_id": payload.message_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
