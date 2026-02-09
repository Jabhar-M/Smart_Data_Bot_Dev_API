# Third-party imports
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from msal import ConfidentialClientApplication

# Local application imports
from app.core.security import verify_token
from app.core.logging import logger
from app.core.config import settings

router = APIRouter()

# Environment variables (same as your .env file)
CLIENT_ID = settings.CLIENT_ID
CLIENT_SECRET = settings.CLIENT_SECRET
TENANT_ID =  settings.TENANT_ID
WORKSPACE_ID = settings.WORKSPACE_ID
REPORT_ID = settings.REPORT_ID
 
# Debug logging
logger.info(f"CLIENT_SECRET loaded: {'*' * (len(CLIENT_SECRET) if CLIENT_SECRET else 0) if CLIENT_SECRET else 'NOT SET'}")
if not CLIENT_SECRET or CLIENT_SECRET == "your-actual-client-secret-here" or CLIENT_SECRET == "PUT_YOUR_REAL_CLIENT_SECRET_HERE":
    logger.error("❌ CLIENT_SECRET is not properly set! Check your .env file and restart the server.")
 
# Initialize MSAL
msal_app = ConfidentialClientApplication(
    client_id=CLIENT_ID,
    client_credential=CLIENT_SECRET,
    authority=f"https://login.microsoftonline.com/{TENANT_ID}"
)

class PowerBIRequest(BaseModel):
    teams_token : str


@router.post("/embed-config")
async def get_powerbi_embed_config( payload:PowerBIRequest, credentials = Depends(verify_token)):
    """
    Exchange Teams SSO token for PowerBI embed configuration.
    
    Args:
        payload: PowerBIRequest containing the Teams token
        credentials: Authentication token verified by verify_token dependency
        
    Returns:
        Dict containing PowerBI embedding configuration with access token
        
    Raises:
        HTTPException: 
            - 400 if token exchange fails
            - 500 for other server errors
    """
    try:
        teams_token = payload.teams_token
        logger.info(f"Received Teams token (length: {len(teams_token)})")
       
        # Use On-Behalf-Of flow to get PowerBI token
        result = msal_app.acquire_token_on_behalf_of(
            user_assertion=teams_token,
            scopes=["https://analysis.windows.net/powerbi/api/.default"]
        )
       
        if "access_token" not in result:
            error_msg = result.get("error_description", "Failed to get PowerBI token")
            logger.error(f"OBO failed: {error_msg}")
            raise HTTPException(status_code=400, detail=error_msg)
       
        powerbi_token = result["access_token"]
        logger.info("✅ Successfully got PowerBI token via OBO")
       
        # Return the exact format your React component expects
        return {
            "type": "report",
            "id": REPORT_ID,
            "embedUrl": f"https://app.powerbi.com/reportEmbed?reportId={REPORT_ID}&groupId={WORKSPACE_ID}",
            "accessToken": powerbi_token,
            "tokenType": 0,  # models.TokenType.Aad
            "settings": {
                "panes": {
                    "filters": {"visible": True, "expanded": False},
                    "pageNavigation": {"visible": True}
                },
                "background": 0,
                "layoutType": 0
            }
        }
       
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
 