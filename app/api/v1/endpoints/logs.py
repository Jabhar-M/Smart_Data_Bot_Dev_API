# Third-party imports
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

# Standard library imports
import os

# Local application imports
from app.core.security import verify_token
from app.core.logging import logger

router = APIRouter()

#logging endpoint
@router.get("/logs")
def log_action(token: str = Depends(verify_token)):
    """
    Retrieve application logs as a streaming response.
    
    Args:
        token: Authentication token verified by verify_token dependency
        
    Returns:
        StreamingResponse containing the log file content
        
    Raises:
        HTTPException: 404 if log file not found
    """
    logger.info("Accessed /agent/logs endpoint.")
    log_file_path = "/home/user/code/logs/app.log"
    print(f"Checking for log file at: {os.path.abspath(log_file_path)}")
    if not os.path.exists(log_file_path):
        logger.error(f"Log file not found at: {log_file_path}")
        raise HTTPException(status_code=404, detail="Log file not found")
    def iterfile():
        with open(log_file_path, mode="rb") as file:
            yield from file
    return StreamingResponse(iterfile(), media_type="text/plain")
