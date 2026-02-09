
# Third-party imports
from langchain_openai import AzureChatOpenAI, AzureOpenAIEmbeddings
from langchain_google_genai import ChatGoogleGenerativeAI
from openai import AzureOpenAI
from langchain_core.rate_limiters import InMemoryRateLimiter

# Local application imports
from app.core.config import settings

rate_limiter = InMemoryRateLimiter(
    requests_per_second=10,      
    max_bucket_size=30,            
    check_every_n_seconds=0.1    
)

# Update OpenAI service configurations using settings
gpt_4o = AzureChatOpenAI(
    azure_deployment="gpt-4o",
    api_version=settings.azure_openai_4o_api_version,
    azure_endpoint=settings.azure_openai_4o_endpoint,
    api_key=settings.azure_openai_4o_api_key,
    temperature=0
)

gpt_text_embedding_3 = AzureOpenAIEmbeddings(
    azure_endpoint=settings.azure_openai_4o_endpoint,
    azure_deployment="text-embedding-3-large",
    openai_api_version=settings.azure_openai_4o_api_version,
    api_key=settings.azure_openai_4o_api_key,
    max_retries=2,
    retry_max_seconds=7,
)

gpt_41 = AzureChatOpenAI(
    azure_deployment="gpt-4.1",
    api_version=settings.azure_openai_41_api_version,
    azure_endpoint=settings.azure_openai_41_endpoint,
    api_key=settings.azure_openai_41_api_key,
    rate_limiter=rate_limiter
)

gpt_41_mini = AzureChatOpenAI(
    azure_deployment="gpt-4.1-mini",
    api_version=settings.azure_openai_41_mini_api_version,
    azure_endpoint=settings.azure_openai_41_mini_endpoint,
    api_key=settings.azure_openai_41_mini_api_key,
    rate_limiter=rate_limiter
)

gpt_4o_transcribe = AzureOpenAI(
    azure_deployment="gpt-4o-transcribe",
    api_version=settings.azure_openai_4o_transcribe_api_version,
    azure_endpoint=settings.azure_openai_4o_transcribe_endpoint,
    api_key=settings.azure_openai_4o_transcribe_api_key,
)

gpt_5_chat = AzureChatOpenAI(
    azure_deployment="gpt-5-chat",
    api_version=settings.azure_openai_5chat_api_version,
    azure_endpoint=settings.azure_openai_5chat_endpoint,
    api_key=settings.azure_openai_5chat_api_key,
)
 
gpt_5 = AzureChatOpenAI(
    azure_deployment="gpt-5",
    api_version=settings.azure_openai_5_api_version,
    azure_endpoint=settings.azure_openai_5_endpoint,
    api_key=settings.azure_openai_5_api_key,
)

gpt_5_mini = AzureChatOpenAI(
    azure_deployment="gpt-5-mini",
    api_version=settings.azure_openai_5_mini_api_version,
    azure_endpoint=settings.azure_openai_5_mini_endpoint,
    api_key=settings.azure_openai_5_mini_api_key,
)
 
gemini_2o_flash = ChatGoogleGenerativeAI(
    model="gemini-2.0-flash",
    google_api_key=settings.GEMINI_API_KEY,
)

