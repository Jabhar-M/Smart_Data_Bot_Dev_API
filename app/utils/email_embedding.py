import re
from collections import defaultdict
from app.agent_infrastructure.infrastructure.llm_clients import gpt_text_embedding_3
from app.core.config import settings
import asyncpg
import asyncio
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Global pattern tracking (from sharepoint_index.py)
global_pattern_freq = defaultdict(int)
pattern_file_count = defaultdict(set)

# Regexes to detect noisy patterns (from sharepoint_index.py)
pattern_regexes = [
    re.compile(r'\([^\s()]{1,25}\)'),              # e.g., (cid:42), (abc123)
    re.compile(r'[_~][a-zA-Z0-9]{3,20}[_~]')        # e.g., _artifact_, ~noise~
]

# Function to preprocess text (from sharepoint_index.py)
def preprocess_text(text, patterns_to_remove=None):
    # Dynamic noise pattern removal
    if patterns_to_remove:
        for pattern in patterns_to_remove:
            text = text.replace(pattern, '')

    # Cleanup logic
    text = re.sub(r'[\ufeff\u200b]', '', text)  # Remove BOM, zero-width space
    text = text.replace('\n', ' ').replace('\x0c', ' ')  # Normalize newlines/form feeds
    text = text.lower()
    text = re.sub(r'[\U00010000-\U0010ffff]', '', text)  # Remove emojis, extended chars
    text = re.sub(r'(\s?[\u2022.\-]{2,}\s?)+', ' ', text)  # Remove bullets, dot leaders
    text = re.sub(r'\s*\.\s*(?:\.\s*)+\s*', ' ', text)  # Remove dot leaders between words
    text = re.sub(r'[^a-z0-9.,:/()%\- ]+', ' ', text)  # Remove unwanted special chars
    text = re.sub(r'\s+', ' ', text)  # Normalize whitespace
    return text.strip()

# Function to get embeddings from Azure OpenAI text-embedding-ada-003
def get_embedding(text):
    try:
        embedding = gpt_text_embedding_3.embed_query(text[:16000])
        
        print("Embedding succeeded.") 
        return embedding
    except Exception as e:
        logging.error(f"Error generating embedding: {e}")
        raise

class Database:
    _pool: asyncpg.Pool | None = None
    _init_lock: asyncio.Lock = asyncio.Lock()

    @classmethod
    async def init(cls):
        """Initialize the database connection pool."""
        async with cls._init_lock:
            if cls._pool is None:
                cls._pool = await asyncpg.create_pool(
                    host=settings.DBHOST,
                    port=settings.DBPORT,
                    database=settings.DATABASENAME,
                    user=settings.DBUSERNAME,
                    password=settings.DBPASSWORD,
                    min_size=1, # Safer for connection ramp-up
                    max_size=5, # Lower until you confirm server limits/network
                    command_timeout=60 # Increase timeout if needed
                )
                

    @classmethod
    async def fetch(cls, query: str, *args):
        """Fetch rows from the database."""
        if cls._pool is None:
            raise RuntimeError("Database connection pool is not initialized.")
        async with cls._pool.acquire() as connection:
            return await connection.fetch(query, *args)

    @classmethod
    async def execute(cls, query: str, *args):
        """Execute a query in the database."""
        if cls._pool is None:
            raise RuntimeError("Database connection pool is not initialized.")
        async with cls._pool.acquire() as connection:
            return await connection.execute(query, *args)

    @classmethod
    async def close(cls):
        """Close the database connection pool."""
        if cls._pool is not None:
            await cls._pool.close()
            cls._pool = None
            

# Function to update PostgreSQL table with vector embeddings
async def update_postgres_with_embeddings():
    try:
        logging.info("Connecting to the database...")
        await Database.init()  # Initialize the database connection pool
        logging.info("Database connection established.")
        
        # Fetch rows where vector_embedding is NULL, joining to get email addresses
        rows = await Database.fetch(
            '''
            SELECT e.message_id,
                   sender.emailaddress AS sender_email,
                   recipient.emailaddress AS recipient_email,
                   e.subject,
                   e.body
            FROM emails e
            LEFT JOIN emails_recipients sender ON CAST(e.from AS uuid) = sender.contactid
            LEFT JOIN emails_recipients recipient ON CAST(e.to AS uuid) = recipient.contactid
            WHERE e.vector_embedding IS NULL
            '''
        )
        
        for row in rows:
            unique_column = row["message_id"]
            sender = row["sender_email"]
            recipient = row["recipient_email"]
            subject = row["subject"]
            body = row["body"]
            try:
                # print(f"Processing message_id: {unique_column}")
                # print(f"Sender: {sender}")
                # print(f"Recipient: {recipient}")
                # print(f"Subject: {subject}")
                # print(f"Body: {body}")
                # Combine 'from', 'to', 'subject', and 'body' into a single string
                combined_content = f"From: {sender}\nTo: {recipient}\nSubject: {subject}\nBody: {body}"
                # print(f"Combined content: {combined_content}")
                # Preprocess the combined content
                preprocessed_content = preprocess_text(combined_content)
                # print(f"Preprocessed content: {preprocessed_content}")
                # Store the preprocessed content in the database
                await Database.execute(
                    'UPDATE emails SET preprocessed_content = $1 WHERE "message_id" = $2',
                    preprocessed_content, unique_column
                )
                # Get embedding for the preprocessed content
                embedding = get_embedding(preprocessed_content)
                # print(f"Embedding vector: {embedding}")
                # Convert embedding to a string format
                embedding_str = '[' + ','.join(map(str, embedding)) + ']'
                # Update the table with the vector embedding
                await Database.execute(
                    'UPDATE emails SET vector_embedding = $1 WHERE "message_id" = $2',
                    embedding_str, unique_column
                )
                logging.info(f"Successfully updated row with ID: {unique_column}")
            except Exception as e:
                logging.error(f"Error updating row with ID {unique_column}: {e}", exc_info=True)
        
        logging.info("All rows processed successfully.")
    except Exception as e:
        logging.error(f"Database operation error: {e}", exc_info=True)
    finally:
        try:
            logging.info("Closing connection...")
            await Database.close()  # Close the database connection pool
            logging.info("Connection closed.")
        except Exception as e:
            logging.error(f"Error closing database resources: {e}", exc_info=True)

# Function to update PostgreSQL table with vector embeddings for specific message IDs
async def update_postgres_with_embeddings_for_ids(message_ids):
    await Database.init()
    rows = await Database.fetch(
        '''
        SELECT e."message_id", 
               sender.emailaddress AS sender_email, 
               recipient.emailaddress AS recipient_email, 
               e.subject, 
               e.body
        FROM emails e
        LEFT JOIN emails_recipients sender ON CAST(e.from AS uuid) = sender.contactid
        LEFT JOIN emails_recipients recipient ON CAST(e.to AS uuid) = recipient.contactid
        WHERE e."message_id" = ANY($1::text[])
        ''',
        message_ids
    )
    for row in rows:
        unique_column = row["message_id"]
        sender = row["sender_email"]
        recipient = row["recipient_email"]
        subject = row["subject"]
        body = row["body"]
        try:
            combined_content = f"From: {sender}\nTo: {recipient}\nSubject: {subject}\nBody: {body}"
            preprocessed_content = preprocess_text(combined_content)
            await Database.execute(
                'UPDATE emails SET preprocessed_content = $1 WHERE message_id = $2',
                preprocessed_content, unique_column
            )
            embedding = get_embedding(preprocessed_content)
            embedding_str = '[' + ','.join(map(str, embedding)) + ']'
            await Database.execute(
                'UPDATE emails SET vector_embedding = $1 WHERE "message_id" = $2',
                embedding_str, unique_column
            )
        except Exception as e:
            logging.error(f"Error updating row with ID {unique_column}: {e}", exc_info=True)
    await Database.close()


semaphore = asyncio.Semaphore(10)  # You can adjust the limit as needed

async def safe_db_call(coro, *args, **kwargs):
    async with semaphore:
        return await coro(*args, **kwargs)

# Usage:
# await safe_db_call(Database.execute, 'UPDATE emails SET ...', param1, param2)

if __name__ == "__main__":
    logging.info("Starting the script...")
    try:
        asyncio.run(update_postgres_with_embeddings())
    except Exception as e:
        logging.error(f"Error running update_postgres_with_embeddings: {e}", exc_info=True)
