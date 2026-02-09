
# Third-party imports
from fastapi import APIRouter, HTTPException, status, Depends

# Local application imports
from app.schemas.agent_api import UserInsert
from app.db.client import Database as pg_client
from app.core.security import verify_token
from app.core.logging import logger

router = APIRouter()

@router.put("/user", dependencies=[Depends(verify_token)], status_code=status.HTTP_201_CREATED)
async def put_user(user: UserInsert):
    """
    Create a new user in the system.
    
    Args:
        user: UserInsert model containing user name and email
        
    Returns:
        Dict with a success message upon successful user creation
        
    Raises:
        HTTPException: 
            - 409 if user already exists
            - 500 for other server errors
    """
    try:
        query = "SELECT 1 FROM users WHERE LOWER(email) = LOWER($1) LIMIT 1;"
        result = await pg_client.fetchrow(query, user.email)
        if result:
            logger.warning(f"Enpoint-'/user', Attempt to create duplicate user with email: {user.email}")
            raise HTTPException(status_code=409, detail="User already exists.")
        insert_query = """
        INSERT INTO users (name, email)
        VALUES ($1, $2);
        """
        await pg_client.execute(insert_query, user.name, user.email)
        logger.info(f"Enpoint-'/user', User {user.email} created successfully.")
        return {"message": "User created successfully."}
    except HTTPException as http_exc:
        logger.error(f"Enpoint-'/user', HTTP error in put_user: {http_exc.detail}")
        raise http_exc
    except Exception as exc:
        logger.error(f"Enpoint-'/user', Error in put_user: {exc}")
        raise HTTPException(status_code=500, detail="Internal server error") from exc
