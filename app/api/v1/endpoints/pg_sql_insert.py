
# Third-party imports
from fastapi import APIRouter, HTTPException, Depends, status, UploadFile, File

# Local application imports
from app.core.security import verify_token
from app.core.logging import logger
from app.db.client import Database as pg_client
from app.schemas.agent_api import PromptDataInsert

router = APIRouter()


@router.post("/insert_prompt")
async def Insert_Prompt_Data(config: PromptDataInsert, token: str = Depends(verify_token)):
    """
    Insert prompt data with embeddings into the database.
    
    Args:
        config: PromptDataInsert model containing prompt, SQL query, and tool data
        token: Authentication token verified by verify_token dependency
        
    Returns:
        Dict containing response from the database insert operation
        
    Raises:
        HTTPException: 400 if database insertion fails
    """
    logger.info(f"Received request for /insert_prompt with data: {config.model_dump()}")
    logger.info(f"Attempting to insert data with embedding - Prompt: {config.prompt}, SQL Query: {config.sql_query}, Tool: {config.tool}")
    try:
        response = await pg_client.insert_prompt_data(config.prompt, config.sql_query, config.tool)
        logger.info(f"Data insertion with embedding successful. Response: {response}")
        return response
    except Exception as e:
        logger.error(f"An unexpected error occurred during data insertion with embedding: {e}")
        raise HTTPException(status_code=400, detail=f"{e}")
    finally:
        logger.info("Disconnected from database")

@router.post("/insert_prompts_from_excel", dependencies=[Depends(verify_token)])
async def Insert_Prompts_From_Excel_Endpoint(excel_file: UploadFile = File(...), token: str = Depends(verify_token)):
    """
    Upload an Excel file and insert prompts and SQL queries.
    
    Args:
        excel_file: Uploaded Excel file containing prompts and SQL queries
        token: Authentication token verified by verify_token dependency
        
    Returns:
        Dict containing the results of the batch insert operation
        
    Raises:
        HTTPException: 
            - 400 if file format is invalid or Excel processing fails
            - 500 if an unexpected error occurs during processing
    """
    if not excel_file.filename.endswith(('.xlsx', '.xls')):
        logger.warning(f"Invalid file format attempted: {excel_file.filename}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only .xlsx or .xls files are allowed."
        )

    try:
        contents = await excel_file.read()
        logger.info(f"Received Excel file for prompt insertion: {excel_file.filename}")
        result = await pg_client.insert_prompts_from_excel(contents)
        logger.info(f"Excel prompts inserted successfully. Result: {result}")
        return result
    except ValueError as ve:
        logger.error(f"ValueError while processing Excel file: {ve}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
    except Exception as e:
        logger.error(f"An error occurred while processing the Excel file: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An error occurred while processing the Excel file: {e}"
        )