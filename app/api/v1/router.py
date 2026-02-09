# Third-party imports
from fastapi import APIRouter

# Local application imports
from app.api.v1.endpoints import logs
from app.api.v1.endpoints import sharepoint_files
from app.api.v1.endpoints import pg_sql_insert
from app.api.v1.endpoints import email_processing
from app.api.v1.endpoints import chat
from app.api.v1.endpoints import transcription
from app.api.v1.endpoints import user
from app.api.v1.endpoints import sessions
from app.api.v1.endpoints import powerbi
from app.api.v1.endpoints import sharepoint_file_access_counts

api_router = APIRouter(prefix="/v1")

#Core functionality of the application
api_router.include_router(chat.router,prefix="/chat", tags=["chat"])
api_router.include_router(transcription.router,prefix="/transcription", tags=["transcription"])

#User and frontend management
api_router.include_router(user.router, prefix="/user", tags=["user"])
api_router.include_router(sessions.router,prefix="/session", tags=["session"])
api_router.include_router(powerbi.router, prefix="/powerbi", tags=["powerbi"])

#Backend management of data sources and prompts
api_router.include_router(sharepoint_files.router, prefix="/sharepoint", tags=["sharepoint data indexing"])
api_router.include_router(sharepoint_file_access_counts.router, prefix="/sharepoint", tags=["sharepoint data indexing"])      
api_router.include_router(email_processing.router, prefix="/email", tags=["email data indexing"])
api_router.include_router(pg_sql_insert.router, prefix="/prompts", tags=["feedback loop"])

#Monitoring and logs
api_router.include_router(logs.router, tags=["logs"])
