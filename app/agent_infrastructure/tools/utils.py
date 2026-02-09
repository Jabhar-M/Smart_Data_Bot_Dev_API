import os
import base64
from uuid import uuid4  

from app.core.config import settings
from app.utils.file_to_base64 import convert_file_to_base64
from app.db.blob_client import blob_service_client, container_name
from app.utils.file_to_base64 import save_data_to_base64
from app.utils.excel_write_sharepoint import write_excel_on_sharepoint


# Constants
DATA_CUTOFF_THRESHOLD_MODEL = settings.DATACUTOFF_THRESOLD_FOR_MODEL
MAXIMUM_QUERY_DATA_LIMIT = settings.MAXIMUM_QUERY_DATA_LIMIT
MAXIMUM_QUERY_DATA_LIMIT_VECTOR = settings.MAXIMUM_QUERY_DATA_LIMIT_VECTORSEARCH



# Utility Functions
async def upload_to_sharepoint(name, query_results, DATACUTOFF_THRESOLD_FOR_MODEL):
    temp_filename = f"{name}_{uuid4()}_temp.xlsx"
    base_64 = await save_data_to_base64(query_results, DATACUTOFF_THRESOLD_FOR_MODEL)
    if base_64:
        sharepoint_url = await write_excel_on_sharepoint(temp_filename, base_64)
        if isinstance(sharepoint_url, dict):
            url = sharepoint_url.get("path", None)
            sharepoint_prefix_url = os.getenv("sharepoint_prefix_url")
            file_url = sharepoint_prefix_url + url.replace(" ", "%20")
            return file_url
    return None

def _get_display_note(truncated, DATA_CUTOFF_THRESHOLD_MODEL, DATA_CUTOFF_THRESHOLD_ATTACHMENT, length_of_result):
    if truncated:
        base_message = (
            f"The results have been shortened to the first {DATA_CUTOFF_THRESHOLD_MODEL} rows for easier viewing. "
            f"(Original result sizes: {length_of_result}), Mention in response"
        )
        
        if length_of_result == DATA_CUTOFF_THRESHOLD_ATTACHMENT:
            additional_message = (
                f"The result exceeded {DATA_CUTOFF_THRESHOLD_ATTACHMENT} records. "
                f"We can only fetch {DATA_CUTOFF_THRESHOLD_ATTACHMENT} records. "
                f"If you need more results, please modify your query to get the exact result."
            )
            return base_message + additional_message
        else:
            return base_message
    else:
        return f"All results are shown since they're within the cutoff threshold of {DATA_CUTOFF_THRESHOLD_MODEL}."


def truncate_and_format_results(query_results):
    if query_results is None:
        query_results = []
    
    if isinstance(query_results, (list, tuple)):
        length_of_result = len(query_results)
        truncated_result = query_results[:DATA_CUTOFF_THRESHOLD_MODEL] if length_of_result > DATA_CUTOFF_THRESHOLD_MODEL else query_results
    elif isinstance(query_results, str):
        length_of_result = 1  
        truncated_result = query_results
    else:
        query_results = []
        length_of_result = 0
        truncated_result = []
    
    truncated = length_of_result > DATA_CUTOFF_THRESHOLD_MODEL
    summary_note = _get_display_note(
        truncated, DATA_CUTOFF_THRESHOLD_MODEL, MAXIMUM_QUERY_DATA_LIMIT, length_of_result)
    
    return truncated_result, summary_note


async def get_image_base64(image_path):
    """
    Convert image file to base64 string if it exists.
    Returns a dict with name, base64 string, and file format.
    """
    if os.path.exists(image_path):
        with open(image_path, "rb") as image_file:
            base64_string = await convert_file_to_base64(image_file.read())
        return {
            "name": "Report",
            "base64": "data:image/png;base64," + base64_string,
            "file_format": "png"
        }
    return None

def cleanup_image(image_path):
    """
    Remove the image file if it exists.
    """
    if os.path.exists(image_path):
        os.remove(image_path)

def image_to_base64(image_path: str) -> str:
    """
    Convert image file to base64 string.
    """
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')

async def upload_image_to_blob(image_data: bytes, image_name: str):
    """
    Uploads an image to Azure Blob Storage and returns the image URL.
    """
    try:
        container_client = blob_service_client.get_container_client(container_name)
        blob_client = container_client.get_blob_client(image_name)
        blob_client.upload_blob(image_data, overwrite=True)
        image_url = f"https://{blob_service_client.account_name}.blob.core.windows.net/{container_name}/{image_name}"
        return image_url

    except Exception as e:
        print(f"Error uploading image: {e}")
        return None