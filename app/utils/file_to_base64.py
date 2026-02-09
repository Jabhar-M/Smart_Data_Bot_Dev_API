import base64
import pandas as pd
from datetime import datetime
from io import BytesIO
from app.core.logging import logger

# Version 2: Using BytesIO

async def convert_file_to_base64(data):
    """Convert bytes data to Base64 encoded string."""
    return base64.b64encode(data).decode('utf-8')

async def save_data_to_base64(query_results, limit):
    try:
        if not query_results or not any(isinstance(res, list) and len(res) > limit for res in query_results):
            logger.info("query_results is empty, None, or contains no valid result sets")
            return None
        output = BytesIO()
        with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
            for i, result_set in enumerate(query_results):
                if isinstance(result_set, list) and len(result_set) > limit:
                    df = pd.DataFrame([
                        {key: (value.replace(tzinfo=None) if isinstance(value, datetime) else value)
                         for key, value in row.items()}
                        for row in result_set
                    ])
                    df.to_excel(writer, sheet_name=f"Query {i+1}", index=False)
        excel_data = output.getvalue()
        output.close()
        if not excel_data:
            logger.error("No data in BytesIO object")
            return None
        return await convert_file_to_base64(excel_data)

    except Exception as e:
        logger.exception(f"Exception in save_data_to_base64: {e}")
        return None
