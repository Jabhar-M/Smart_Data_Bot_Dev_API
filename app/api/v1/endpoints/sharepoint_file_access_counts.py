
# Third-party imports
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel

# Standard library imports
from typing import List

# Local application imports
from app.core.security import verify_token
from app.utils.sharepoint_fileaccess import trigger_site_audit_log_update

router = APIRouter()

class FileAccessUpdate(BaseModel):
    sharepoint_site: str
    data_source: str = "audit"

@router.post("/update-file-access-counts")
async def update_file_access_counts(
    files: List[FileAccessUpdate],
    background_tasks: BackgroundTasks,
    token: str = Depends(verify_token)
):
    """
    Update SharePoint file access counts by processing audit logs.
    
    Args:
        files: List of FileAccessUpdate objects containing SharePoint site information
        background_tasks: FastAPI BackgroundTasks for handling async processing
        token: Authentication token verified by verify_token dependency
        
    Returns:
        Dict containing status and list of submitted sites
        
    Raises:
        HTTPException: 500 if there's an error scheduling the background task
    """
    try:
        for file in files:
            background_tasks.add_task(trigger_site_audit_log_update, file.sharepoint_site)
        return {
            "status": f"📝 {len(files)} site(s) submitted for background processing.",
            "submitted_sites": [file.sharepoint_site for file in files]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))