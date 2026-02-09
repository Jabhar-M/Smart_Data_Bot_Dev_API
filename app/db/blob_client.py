# Thirt party imports
from azure.storage.blob import BlobServiceClient

# Local application imports
from app.core.config import settings

# Constants
blob_connection_string = settings.blob_connection_string
container_name = settings.container_name

blob_service_client = BlobServiceClient.from_connection_string(blob_connection_string)
