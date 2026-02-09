# Third-party imports
from pydantic import BaseModel, Field


# GuardrailCheckInput Tool Input
class GuardrailCheckInput(BaseModel):
    is_flagged: bool = Field(description="Indicates whether the conversation contains banned topics.")
