import os
from dotenv import load_dotenv
from enum import Enum
from pathlib import Path

# Define environment types
class Environment(str, Enum):
    """Application environment types."""
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TEST = "test"

# Function to determine environment
def get_environment() -> Environment:
    """Get the current environment."""
    env = os.getenv("APP_ENV", "development").lower()
    if env in ["production", "prod"]:
        return Environment.PRODUCTION
    if env in ["staging", "stage"]:
        return Environment.STAGING
    if env == "test":
        return Environment.TEST
    return Environment.DEVELOPMENT

# Load environment-specific .env file
def load_env_file():
    """Load the correct environment-specific .env file."""
    env = get_environment()
    print(f"Loading environment: {env}")
    base_dir = Path(__file__).resolve().parent.parent.parent  # Assuming the config is in the correct directory
    env_files = [
        base_dir / f".env.{env.value}.local",
        base_dir / f".env.{env.value}",
        base_dir / ".env.local",
        base_dir / ".env"
    ]

    for env_file in env_files:
        if env_file.is_file():
            load_dotenv(dotenv_path=env_file)
            print(f"Loaded environment from {env_file}")
            return env_file
    return None

ENV_FILE = load_env_file()

# Parsing utility functions
def parse_list_from_env(env_key, default=None):
    """Parse a comma-separated list from an environment variable."""
    value = os.getenv(env_key)
    if not value:
        return default or []
    value = value.strip("\"'")
    if "," in value:
        return [item.strip() for item in value.split(",") if item.strip()]
    return [value]

def parse_dict_of_lists_from_env(prefix, default_dict=None):
    """Parse dictionary of lists from environment variables with a common prefix."""
    result = default_dict or {}
    for key, value in os.environ.items():
        if key.startswith(prefix):
            endpoint = key[len(prefix):].lower()
            if value:
                value = value.strip("\"'")
                result[endpoint] = [item.strip() for item in value.split(",") if item.strip()]
    return result

class Settings:
    """Application settings class."""

    def __init__(self):
        """Initialize settings from environment variables."""
        self.ENVIRONMENT = get_environment()

        # Application Settings
        self.PROJECT_NAME = os.getenv("PROJECT_NAME", "PRI Global Smart Data Bot")
        self.PROJECT_VERSION = os.getenv("VERSION", "1.0.0")
        self.PROJECT_DESCRIPTION = os.getenv(
            "DESCRIPTION",
            "The PRI Global Smart Data Bot is designed to streamline access to business metrics 📈 and enhance data-driven decision-making 🧠. It uses a modular agent-based architecture ⚙️ and LangGraph to enable users to query data in natural language 🗣️ and receive visualizations 📊 and natural language responses."
        )
        self.PROJECT_SUMMARY = os.getenv(
            "PROJECT_SUMMARY",
            "A multi-agent, Text-to-SQL AI assistant that integrates PRI Global's data sources 🗄️ (JobDiva, Rippling, Business Central, HubSpot, SharePoint, Email 📧) to provide real-time query capabilities and actionable insights ✨."
        )

        #Application Hyperparameters
        self.GET_HISTORY_THRESOLD = int(os.getenv("GET_HISTORY_THRESOLD", 10))  
        self.TOPK_SQL_RESULT = int(os.getenv("TOPK_SQL_RESULT", 5))
        self.DATACUTOFF_THRESOLD_FOR_MODEL = int(os.getenv("DATACUTOFF_THRESOLD_FOR_MODEL", 20))
        self.MAXIMUM_QUERY_DATA_LIMIT = int(os.getenv("MAXIMUM_QUERY_DATA_LIMIT", 10000))
        self.MAXIMUM_QUERY_DATA_LIMIT_VECTORSEARCH = int(os.getenv("MAXIMUM_QUERY_DATA_LIMIT_VECTORSEARCH", 100))

        # Google Generative AI Configuration
        self.GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
        
        # Azure OpenAI Configuration
        self.azure_openai_4o_endpoint = os.getenv("azure_openai_4o_endpoint")
        self.azure_openai_4o_api_key = os.getenv("azure_openai_4o_api_key")
        self.azure_openai_4o_api_version = os.getenv("azure_openai_4o_api_version")

        self.azure_openai_41_endpoint = os.getenv("azure_openai_41_endpoint")
        self.azure_openai_41_api_key = os.getenv("azure_openai_41_api_key")
        self.azure_openai_41_api_version = os.getenv("azure_openai_41_api_version") 

        self.azure_openai_41_mini_endpoint = os.getenv("azure_openai_41_mini_endpoint")
        self.azure_openai_41_mini_api_key = os.getenv("azure_openai_41_mini_api_key")
        self.azure_openai_41_mini_api_version = os.getenv("azure_openai_41_mini_api_version")

        self.azure_openai_4o_transcribe_endpoint = os.getenv("azure_openai_4o_transcribe_endpoint")
        self.azure_openai_4o_transcribe_api_key = os.getenv("azure_openai_4o_transcribe_api_key")
        self.azure_openai_4o_transcribe_api_version = os.getenv("azure_openai_4o_transcribe_api_version")

        self.azure_openai_5chat_endpoint = os.getenv("azure_openai_5chat_endpoint")
        self.azure_openai_5chat_api_key = os.getenv("azure_openai_5chat_api_key")
        self.azure_openai_5chat_api_version = os.getenv("azure_openai_5chat_api_version")
 
        self.azure_openai_5_endpoint = os.getenv("azure_openai_5_endpoint")
        self.azure_openai_5_api_key = os.getenv("azure_openai_5_api_key")
        self.azure_openai_5_api_version = os.getenv("azure_openai_5_api_version")

        self.azure_openai_5_mini_endpoint = os.getenv("azure_openai_5_mini_endpoint")
        self.azure_openai_5_mini_api_key = os.getenv("azure_openai_5_mini_api_key")
        self.azure_openai_5_mini_api_version = os.getenv("azure_openai_5_mini_api_version")

        # Azure Search Configuration
        self.AZURE_SEARCH_ENDPOINT = os.getenv("AZURE_SEARCH_ENDPOINT")
        self.AZURE_SEARCH_KEY = os.getenv("AZURE_SEARCH_KEY")
        self.AZURE_SEARCH_INDEX = os.getenv("AZURE_SEARCH_INDEX")

        # PostgreSQL Database Configuration
        self.DBHOST = os.getenv("HOST")
        self.DBPORT = os.getenv("PORT", "5432")
        self.DATABASENAME = os.getenv("DATABASE")
        self.DBUSERNAME = os.getenv("USER")
        self.DBPASSWORD = os.getenv("PASSWORD")
        self.DEFAULT_SCHEMA = os.getenv("DEFAULT_SCHEMA", "public")
        self.DATABASE_METADATA_INDEXING_DATA = os.getenv("DATABASE_METADATA_INDEXING_DATA", [])
        self.DELETE_ALL_OLD_INDEX = os.getenv("DELETE_ALL_OLD_INDEX", "false").lower() == "true"
        self.DELETE_OLD_DATA_LIST = os.getenv("DELETE_OLD_DATA_LIST", [])
        
        # Authentication Token
        self.auth_token = os.getenv("AUTH_TOKEN")

        # Langsmith Configuration
        self.LANGSMITH_TRACING = os.getenv("LANGSMITH_TRACING", "false").lower() == "true"
        self.LANGSMITH_ENDPOINT = os.getenv("LANGSMITH_ENDPOINT")
        self.LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY")
        self.LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT")
        self.LANGRECURSION_LIMIT = int(os.getenv("LANGRECURSION_LIMIT", 5))
        self.LANGSMITH_RUNNAME = os.getenv("LANGSMITH_RUNNAME", "PRI Global Smart Data Bot")

        # SharePoint Configuration
        self.share_point_url = os.getenv("share_point_url")
        self.sharepoint_prefix_url = os.getenv("sharepoint_prefix_url")
        self.SP_CLIENT_SECRET = os.getenv("share_point_CLIENT_SECRET")
        self.SP_CLIENT_ID = os.getenv("share_point_CLIENT_ID")
        self.SP_TENANT_ID = os.getenv("share_point_TENANT_ID")
        self.SP_SITE_ID_SALES = os.getenv("SITE_ID_SALES")
        self.SP_SITE_ID_FINANCE = os.getenv("SITE_ID_FINANCE")
        self.SP_SITE_ID_HumanResources= os.getenv("SITE_ID_HumanResources")
        self.SP_SITE_IDS = {
            "Sales": self.SP_SITE_ID_SALES,
            "Finance": self.SP_SITE_ID_FINANCE,
            "HumanResources": self.SP_SITE_ID_HumanResources
        }
        
        #Logging Configuration
        self.LOG_DIR = Path(os.getenv("LOG_DIR", "logs"))
        self.LOG_LEVEL = os.getenv("LOG_LEVEL", "DEBUG").upper()
        self.LOG_FORMAT = os.getenv("LOG_FORMAT", "console")

        #azure blob storage
        self.blob_connection_string= os.getenv("BLOB_CONNECTION_STRING")
        self.container_name= os.getenv("CONTAINER_NAME")

        self.CLIENT_ID = os.getenv("POWERBI_CLIENT_ID")
        self.CLIENT_SECRET = os.getenv("POWERBI_CLIENT_SECRET")  # You need to set this
        self.TENANT_ID = os.getenv("POWERBI_TENANT_ID")
        self.WORKSPACE_ID = os.getenv("POWERBI_WORKSPACE_ID")
        self.REPORT_ID = os.getenv("POWERBI_REPORT_ID")
                
        # CORS Configuration
        self.CORS_ORIGINS = parse_list_from_env("CORS_ORIGINS", ["*"])
        self.CORS_ALLOW_CREDENTIALS = os.getenv("CORS_ALLOW_CREDENTIALS", "true").lower() == "true"
        self.CORS_ALLOW_METHODS = parse_list_from_env("CORS_ALLOW_METHODS", ["*"])
        self.CORS_ALLOW_HEADERS = parse_list_from_env("CORS_ALLOW_HEADERS", ["*"])



# Create settings instance
settings = Settings()
