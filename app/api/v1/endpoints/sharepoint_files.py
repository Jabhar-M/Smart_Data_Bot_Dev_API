
# Third-party imports
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

# Standard library imports
from typing import List

# Local application imports
from app.utils.sharepoint_index import process_files_from_api
from app.core.security import verify_token 

router = APIRouter()

class SharePointFile(BaseModel):
    file_name: str
    file_link: str
    sharepoint_site: str

@router.post("/submit-and-process-files")
async def submit_and_process_files(
    submitted_files: List[SharePointFile],
    background_tasks: BackgroundTasks,
    token: str = Depends(verify_token)
):
    """
    Submit SharePoint files for background processing and indexing.
    
    Args:
        submitted_files: List of SharePointFile objects containing file information
        background_tasks: FastAPI BackgroundTasks for handling async processing
        token: Authentication token verified by verify_token dependency
        
    Returns:
        Dict containing status and metadata of submitted files
        
    Raises:
        HTTPException: 500 if there's an error scheduling the background task
    """
    try:
        submitted_files_list = [file.model_dump() for file in submitted_files]
        if submitted_files:
            background_tasks.add_task(process_files_from_api, submitted_files_list)

        return {
            "status": f"📥 {len(submitted_files)} file(s) submitted for background processing.",
            "metadata": submitted_files_list
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
