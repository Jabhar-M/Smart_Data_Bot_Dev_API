from fastapi import HTTPException, Security
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import os

security = HTTPBearer()

# Authentication function
def verify_token(credentials: HTTPAuthorizationCredentials = Security(security)):
    if credentials.credentials != os.getenv("AUTH_TOKEN"):
        raise HTTPException(status_code=401, detail="Invalid or missing authentication token")
    return credentials.credentials
