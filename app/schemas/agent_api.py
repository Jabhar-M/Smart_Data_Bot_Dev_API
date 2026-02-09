from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

class PRIAgentQuery(BaseModel):
    """Schema for intract with AI Agent"""
    prompt: str
    user_name: Optional[str] = "No Name"
    email: str

class PRIAgentResponse(BaseModel):
    """Schema for AI-generated responses."""
    response: str
    image_filename: Optional[str] = None
    processing_time: float 

class DataInsert(BaseModel):
    """Schema for inserting the data."""
    name: str
    email: str
    user_role: str

class PRIAgentQuery2(BaseModel):
    """Schema for intract with AI Agent"""
    prompt: str
    user_name: Optional[str] = "No Name"
    email: str

class PromptDataInsert(BaseModel):
    """Insert prompt and its SQL query to Postgres"""
    prompt: str
    sql_query: str
    tool: str

class EmailValidationRequest(BaseModel):
    email: str

class EmailValidationResponseDetail(BaseModel):
    hs_owner_id: Optional[int] = None
    rp_manager_id: Optional[str] = None  # Changed the type to Optional[str]
    email: Optional[str] = None
    firstName: Optional[str] = None
    lastName: Optional[str] = None

class EmailValidationResponse(BaseModel):
    is_authorized: bool
    contact_information: Optional[EmailValidationResponseDetail] = None
    message: Optional[str] = None


class UserInsert(BaseModel):
    name: str
    email: str


class TitleGenerationRequest(BaseModel):
    email: str
    session_id: Optional[str] = None
    messages: List[dict]


class SessionDetails(BaseModel):
    email: str
    session_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationMessagesResponse(BaseModel):
    email: str
    session_id: str
    messages: List[dict]


class ChatAgentRequest(BaseModel):
    email: str
    user_name: Optional[str] = "No Name"
    session_id: Optional[str] = None
    messages: List[dict]
    tool: str = "InternalData"
    attachments: Optional[dict] = {"file_name": None, "file_link": None, "file_content_base64": None} 

class ConversationMessageBatchRequest(BaseModel):
    email: str
    session_id: str
    message: list[dict]


class FeedbackSubmission(BaseModel):
    email: str
    prompt: str
    session_id: str
    message_id: str
    feedback_text: Optional[str] = None
    thumb_up: Optional[bool] = False
    thumb_down: Optional[bool] = False
    generated_sql: Optional[List] = []
