# Third-party imports
import asyncpg
from langsmith import traceable
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from dateparser.search import search_dates

# Standard library imports
import json
import asyncio
from typing import Any, List
from datetime import datetime, timedelta

# Local application imports
from app.agent_infrastructure.infrastructure.llm_clients import gpt_text_embedding_3
from app.core.logging import logger
from app.core.config import settings
from app.utils.sqlquery_validator import is_read_only_sql


_TRANSIENT_ERRORS = (asyncpg.PostgresError, asyncio.TimeoutError) # Added asyncio.TimeoutError for robustness

def with_retry() -> Any:
    """Exponential-back-off (0.2 s → 5 s, 5 tries) for transient errors."""
    return retry(
        retry=retry_if_exception_type(_TRANSIENT_ERRORS),
        wait=wait_exponential(multiplier=0.2, min=0.2, max=5),
        stop=stop_after_attempt(5),
        reraise=True,
    )

def get_last_n_days_range(n):
    end = datetime.now()
    start = end - timedelta(days=n)
    return start, end

class Database:
    _pool: asyncpg.Pool | None = None
    _init_lock: asyncio.Lock = asyncio.Lock()
    DEFAULT_SCHEMA: str = settings.DEFAULT_SCHEMA

    # ── life-cycle ───────────────────────────────────────────────────────── #
    @classmethod
    async def init(
        cls,
        *,
        min_size:int = 7,
        max_size:int = 20,
        max_lifetime:int = 200, # seconds
        stmt_cache:int = 1024,
    ) -> None:
        """Create the global asyncpg pool once, thread-safely."""
        logger.info("Acquiring DB init lock...")
        async with cls._init_lock:
            if cls._pool is None or cls._pool._closed: 
                logger.info("Initializing DB pool...")
                try:
                    cls._pool = await asyncpg.create_pool(
                        host     = "smartbot-dev-psqldb-server.postgres.database.azure.com",
                        port     = "5432",
                        database = "Smartbot-DB",
                        user     = "sdbadmin",
                        password = "Db@Ad$25PRI$$",
                        ssl      = "require",
                        min_size = min_size,
                        max_size = max_size,
                        max_inactive_connection_lifetime = max_lifetime,
                        statement_cache_size             = stmt_cache,
                        timeout=30 
                    )
                    logger.info("Connected to Postgres – pool %s‒%s", min_size, max_size)
                except Exception as e:
                    logger.critical(f"Failed to initialize DB pool: {e}", exc_info=True)
                    raise

    @classmethod
    async def close(cls) -> None:
        logger.info("Closing DB pool...")
        async with cls._init_lock: 
            if cls._pool and not cls._pool._closed:
                try:
                    await cls._pool.close()
                    cls._pool = None
                    logger.info("Pool closed")
                except Exception as e:
                    logger.error(f"Error closing DB pool: {e}", exc_info=True)
            else:
                logger.info("DB pool already closed or not initialized.")

    # ── generic helpers ─────────────────────────────────────────────────── #
    @classmethod
    @with_retry()
    async def fetch(cls, query:str, *args) -> list[asyncpg.Record]:
        if cls._pool is None or cls._pool._closed:
            raise RuntimeError("Database pool is not initialized or is closed.")
        async with cls._pool.acquire() as con:
            return await con.fetch(query, *args)

    @classmethod
    @with_retry()
    async def fetchrow(cls, query:str, *args) -> asyncpg.Record|None:
        if cls._pool is None or cls._pool._closed:
            raise RuntimeError("Database pool is not initialized or is closed.")
        async with cls._pool.acquire() as con:
            return await con.fetchrow(query, *args)

    @classmethod
    @with_retry()
    async def execute(cls, query:str, *args) -> str:
        if cls._pool is None or cls._pool._closed:
            raise RuntimeError("Database pool is not initialized or is closed.")
        async with cls._pool.acquire() as con:
            return await con.execute(query, *args)
    
    @classmethod
    @traceable
    @with_retry()
    async def execute_queries(cls, queries: List[str], *args) -> List[list]:
        """Execute a list of SQL queries in parallel and return the results."""
        try:
            tasks = [cls.execute_query(query, *args) for query in queries]
            results = await asyncio.gather(*tasks)
            logger.info(f"Successfully executed {len(queries)} queries in parallel.")
            return results
        except RuntimeError as e:
            logger.error(f"Database pool error when executing queries: {e}")
            raise 
        except Exception as e:
            logger.error(f"Error executing queries: {e}", exc_info=True)
            return [f"Error: {e}"]

    @classmethod
    async def execute_query(cls, query: str, *args) -> list:
        """Execute a single query and return the fetched rows."""
        if not is_read_only_sql(query):
            raise ValueError("Only read-only SQL queries (e.g., SELECT, WITH) are allowed.")
        if cls._pool is None or cls._pool._closed:
            raise RuntimeError("Database pool is not initialized or is closed.")
        async with cls._pool.acquire() as con:
            rows = await con.fetch(query, *args)
            return [dict(row) for row in rows]

    @classmethod
    @with_retry()
    async def ping(cls) -> bool:
        """Ping the database to check if it is available."""
        if cls._pool is None or cls._pool._closed:
            logger.warning("Ping failed: Database pool is not initialized or is closed.")
            return False
        try:
            async with cls._pool.acquire(timeout=5) as con: 
                result = await con.fetch("SELECT 1;") 
                if result:
                    logger.info("Ping successful – Database is available.")
                    return True
        except Exception as e:
            logger.error(f"Ping failed: {e}", exc_info=True)
            return False
        return False 


    @classmethod
    async def insert_session_history(cls, session_id, email, user_name, prompt, response, state, agent_type):
        """Insert chat session history."""
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for insert_session_history.")
            async with cls._pool.acquire() as con:
                insert_query = """
                INSERT INTO pri_chat_sessions (session_id, email, user_name, role, content, state, agent_type) 
                VALUES ($1, $2, $3, $4, $5, $6, $7);
                """
                data = [
                    (session_id, email, user_name, "user", prompt, None, agent_type), 
                    (session_id, email, user_name, "assistant", response, json.dumps(state), agent_type)
                ]
                await con.executemany(insert_query, data)
                logger.info(f"Successfully inserted session history for email: {email}, user: {user_name}")
        except Exception as e:
            logger.error(f"Error inserting session history for email {email}: {e}", exc_info=True)
            raise # Re-raise if appropriate for your error handling strategy

    @classmethod
    async def get_session_history(cls, session_id, email, agent_type, limit):
        """Retrieve chat session history."""
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for get_session_history.")
            async with cls._pool.acquire() as con:
                query = """
                        SELECT role, content
                        FROM (
                            SELECT id, role, content
                            FROM pri_chat_sessions
                            WHERE email = $1 AND agent_type = $2 AND session_id = $4 
                            ORDER BY id DESC
                            LIMIT $3
                        ) AS subquery
                        ORDER BY id ASC;
                    """
                results = await con.fetch(query, email, agent_type, limit, session_id) 
                logger.info(f"Successfully retrieved session history for email: {email}, limit: {limit}")

                return [
                    {
                        "role": row['role'],
                        "content": row['content']
                    }
                    for row in results
                ]
        except Exception as e:
            logger.error(f"Error retrieving session history for email {email}: {e}", exc_info=True)
            return []
    
    @classmethod
    async def insert_user(cls, email: str, user_name: str, role: str) -> None:
        """Insert a new user into chat_pri_users."""
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for insert_user.")
            async with cls._pool.acquire() as con:
                insert_query = """
                    INSERT INTO chat_pri_users (email, name, user_role) 
                    VALUES ($1, $2, $3);
                """
                data = (email, user_name, role)
                await con.execute(insert_query, *data)
                logger.info(f"Successfully inserted user: {email}, {user_name}, {role}")
        except Exception as e:
            logger.error(f"Error inserting user {email}: {e}", exc_info=True)
            raise

    @classmethod
    async def check_email_exists(cls, email: str) -> tuple[bool, list]:
        """Check if email exists and fetch data."""
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for check_email_exists.")
            async with cls._pool.acquire() as con:
                query_pri_user = """
                    SELECT hs_owner_id, rp_manager_id, email, "firstName", "lastName"
                    FROM chat_pri_users
                    WHERE LOWER(email) LIKE LOWER($1)
                    LIMIT 1;
                """
                search_email = "%" + email + "%"
                pri_result = await con.fetch(query_pri_user, search_email)
                hs_owner_data = [dict(row) for row in pri_result]
                exists = len(hs_owner_data) > 0
                return exists, hs_owner_data
        except Exception as e:
            logger.error(f"Error checking email existence: {e}", exc_info=True)
            return False, [] # Return False and empty list on error
            
            
    @classmethod
    async def vector_search_sharepoint(
        cls, 
        search_query: str, 
        result_limit: int, 
        folder_path: str = None, 
        offset: int = 0, 
        sharepoint_site: str = None
    ):
        """
        If folder_path is specified, return all files in that folder (no semantic search).
        If not, perform semantic search across all files.
        If sharepoint_site is provided, it always filters by sharepoint_site.
        Supports pagination.
        """
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for vector_search_sharepoint.")
            async with cls._pool.acquire() as con:
                params = []
                param_idx = 1 # Keep track of parameter index
                
                if folder_path:
                    sql_parts = ["""
                        SELECT id, file_name, file_link, content, folder_path, folder_path_id
                        FROM sharepoint_data_final
                        WHERE (
                            LOWER(folder_path) LIKE '%/' || LOWER(${})
                            OR LOWER(folder_path) LIKE '%\\' || LOWER(${})
                            OR LOWER(folder_path) = LOWER(${})
                        )
                    """.format(param_idx, param_idx, param_idx)]
                    params.append(folder_path)
                    param_idx += 1

                    if sharepoint_site:
                        sql_parts.append(f" AND sharepoint_site = ${param_idx}")
                        params.append(sharepoint_site)
                        param_idx += 1
                    
                    sql_parts.append(f" OFFSET ${param_idx} LIMIT ${param_idx + 1};")
                    params.extend([offset, result_limit])

                    sql = "".join(sql_parts)

                else:
                    query_embedding = await gpt_text_embedding_3.aembed_query(search_query)
                    query_vector_str = '[' + ','.join(map(str, query_embedding)) + ']'
                    
                    sql_parts = [f"""
                        SELECT id, file_name, file_link, content, folder_path, folder_path_id,
                            1 - (vector_embedding <=> ${param_idx}) AS similarity
                        FROM sharepoint_data_final
                    """]
                    params.append(query_vector_str)
                    param_idx += 1

                    if sharepoint_site:
                        sql_parts.append(f" WHERE sharepoint_site = ${param_idx}")
                        params.append(sharepoint_site)
                        param_idx += 1
                        
                    sql_parts.append(f" ORDER BY similarity DESC OFFSET ${param_idx} LIMIT ${param_idx + 1};")
                    params.extend([offset, result_limit])
                    
                    sql = "".join(sql_parts)

                results = await con.fetch(sql, *params)
                files_list = [
                    {
                        "file_name": row['file_name'],
                        "file_link": row['file_link'],
                        "content": row['content'],
                        "folder_path": row['folder_path'],
                        "folder_path_id": row['folder_path_id']
                    }
                    for row in results
                ]
                excel_file_url = None
                response = {
                    "files": files_list,
                    "file": excel_file_url
                }
                return response
        except Exception as e:
            logger.error(f"Error during async vector search for '{search_query}': {e}", exc_info=True)
            return [str(e)]


    @classmethod
    async def vector_search_mail(cls, search_query: str, result_limit: int):
        """Perform vector search in Mail data, supporting date filters and keyword-based recency filter."""
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for vector_search_mail.")
            async with cls._pool.acquire() as con:
                query_lower = search_query.lower()
                recency_keywords = ["latest", "new", "recent", "most recent", "newest", "last", "recently", "today", "yesterday"]
                recency_result_limit = max(result_limit, 20)
                
                if any(word in query_lower for word in recency_keywords):
                    dates = search_dates(search_query)
                    params = []
                    where_clause = ""
                    param_idx = 1
                    if dates:
                        date_obj = dates[0][1]
                        start = date_obj.replace(hour=0, minute=0, second=0, microsecond=0)
                        end = date_obj.replace(hour=23, minute=59, second=59, microsecond=999999)
                        where_clause = f'WHERE "received_time" >= ${param_idx} AND "received_time" <= ${param_idx + 1}'
                        params.extend([start, end])
                        param_idx += 2
                    
                    sql = f'''
                        SELECT "from", "to", "subject", "body", "received_time"
                        FROM emails
                        {where_clause}
                        ORDER BY "received_time" DESC
                        LIMIT ${param_idx};
                    '''
                    params.append(recency_result_limit)
                    results = await con.fetch(sql, *params)
                    return [
                        {
                            "from": row['from'],
                            "to": row['to'],
                            "subject": row['subject'],
                            "body": row['body'],
                            "received_time": row['received_time'].isoformat() if isinstance(row['received_time'], datetime) else row['received_time']
                        }
                        for row in results
                    ]
                
                semantic_result_limit = max(result_limit, 20)
                query_embedding = await gpt_text_embedding_3.aembed_query(search_query)
                query_vector_str = '[' + ','.join(map(str, query_embedding)) + ']'
                dates = search_dates(search_query)
                params = [query_vector_str]
                where_clause = ""
                param_idx = 2 # Start from 2 because $1 is for vector
                if dates:
                    date_obj = dates[0][1]
                    start = date_obj.replace(hour=0, minute=0, second=0, microsecond=0)
                    end = date_obj.replace(hour=23, minute=59, second=59, microsecond=999999)
                    where_clause = f'WHERE "received_time" >= ${param_idx} AND "received_time" <= ${param_idx + 1}'
                    params.extend([start, end])
                    param_idx += 2
                
                sql = f'''
                    SELECT "from", "to", "subject", "body", "received_time",
                        1 - (vector_embedding <=> $1) AS similarity
                    FROM emails
                    {where_clause}
                    ORDER BY similarity DESC, "received_time" DESC
                    LIMIT ${param_idx};
                '''
                params.append(semantic_result_limit)
                results = await con.fetch(sql, *params)
                return [
                    {
                        "from": row['from'],
                        "to": row['to'],
                        "subject": row['subject'],
                        "body": row['body'],
                        "received_time": row['received_time'].isoformat() if isinstance(row['received_time'], datetime) else row['received_time']
                    }
                    for row in results
                ]
        except Exception as e:
            logger.error(f"Error during async vector search for '{search_query}': {e}", exc_info=True)
            return [str(e)]
        

    @classmethod
    async def insert_prompt_data(cls, prompt: str, sql_query: str, tool: str) -> str:
        """Insert prompt, SQL, tool, and embedded prompt vector into known_good_sql."""
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for insert_prompt_data.")
            embedding_vector = await gpt_text_embedding_3.aembed_query(prompt)
            if not isinstance(embedding_vector, list):
                logger.warning("Error generating embedding for prompt.")
                return "Error generating embedding for prompt."

            embedding_string = '[' + ','.join(map(str, embedding_vector)) + ']'

            insert_query = """
                INSERT INTO known_good_sql (prompt, sql_query, tool, embedded_prompt)
                VALUES ($1, $2, $3, $4);
            """
            data = (prompt, sql_query, tool, embedding_string)
            async with cls._pool.acquire() as con:
                await con.execute(insert_query, *data)
                logger.info(f"Inserted prompt data for prompt: {prompt}")
            return "Success"
        except Exception as e:
            logger.error(f"Error inserting prompt data: {e}", exc_info=True)
            return f"Error: {e}"
            
    @classmethod
    async def fetch_top_k_sql(cls, prompt_embedding_str: str, k: int) -> list:
        """Fetch top-k similar SQL queries for a prompt and tool using vector similarity."""
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for fetch_top_k_sql.")

            sql = """
                    SELECT prompt, sql_query
                    FROM known_good_sql
                    WHERE embedded_prompt IS NOT NULL
                    ORDER BY embedded_prompt <=> $1
                    LIMIT $2;
                """
            params = (prompt_embedding_str, k)
            async with cls._pool.acquire() as con:
                results = await con.fetch(sql, *params)
                response = ""
                for idx, item in enumerate(results, 1):
                    response += f"{idx}.\nPrompt : {item['prompt']}\nSQL query : {item['sql_query']}\n"
                return response
        except Exception as e:
            logger.error(f"Error fetching top-k SQL: {e}", exc_info=True)
            return []
    
    @classmethod
    async def fetch_relevent_table_metadata(cls, input_vector: str, k: int) -> list:
        # Removed ensure_connected()
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for fetch_relevent_table_metadata.")
            sql = """
                SELECT table_name, table_description, 1 - (embedding <=> $1) AS similarity
                FROM table_schema_embeddings
                ORDER BY similarity DESC
                LIMIT $2;
            """
            async with cls._pool.acquire() as con:
                results = await con.fetch(sql, input_vector, k)
                return [
                    {
                        "table": row["table_name"],
                        "description": row["table_description"]
                    }
                    for row in results
                ]
        except Exception as e:
            logger.error(f"Error fetching relevant table metadata: {e}", exc_info=True)
            return []
        
    @classmethod
    async def fetch_relevent_columns_metadata(cls, input_vector: str, table_name: str, k: int) -> list:

        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed for fetch_relevent_columns_metadata.")
            
            qualified_table_name = table_name if "." in table_name else f"{cls.DEFAULT_SCHEMA}.{table_name}"
            
            sql = """
                WITH top_k_similar AS (
                    SELECT id
                    FROM column_schema_embeddings
                    WHERE LOWER(table_name) = LOWER($2)
                    ORDER BY embedding <=> $1
                    LIMIT $3
                )
                SELECT
                    column_name,
                    column_type,
                    column_description,
                    nullable,
                    primary_key,
                    foreign_key,
                    enum_labels
                FROM column_schema_embeddings
                WHERE LOWER(table_name) = LOWER($2)
                AND (
                    primary_key = true
                    OR foreign_key IS NOT NULL
                    OR column_name = 'data_source'
                    OR id IN (SELECT id FROM top_k_similar)
                );
            """
            async with cls._pool.acquire() as con:
                full_result = await con.fetch(sql, input_vector, qualified_table_name, k)
                return [
                    {
                        "name": row["column_name"],
                        "data_type": row["column_type"],
                        "comment": row["column_description"],
                        **({"nullable": True} if row["nullable"] else {}),
                        **({"primary_key": True} if row["primary_key"] else {}),
                        **({"foreign_key": row["foreign_key"]} if row["foreign_key"] is not None else {}),
                        **({"enum_labels": row["enum_labels"]} if row["enum_labels"] is not None else {}),
                    }
                    for row in full_result
                ]
        except Exception as e:
            logger.error(f"Error fetching relevant columns metadata: {e}", exc_info=True)
            return []
        
            
    @classmethod
    async def _fetch_relevent_columns_for_multiple_tables(cls, input_vector: str, table_names: list[str], k: int) -> dict[str, list]:
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed.")

            qualified_table_names = [
                name if "." in name else f"{cls.DEFAULT_SCHEMA}.{name}"
                for name in table_names
            ]
            
            table_name_map = {
                q_name.lower(): o_name
                for q_name, o_name in zip(qualified_table_names, table_names)
            }

            sql = """
                WITH ranked_similar_columns AS (
                    SELECT
                        id,
                        table_name,
                        ROW_NUMBER() OVER(PARTITION BY table_name ORDER BY embedding <=> $1) as rn
                    FROM column_schema_embeddings
                    WHERE table_name = ANY($2)
                )
                SELECT
                    c.table_name,
                    c.column_name,
                    c.column_type,
                    c.column_description,
                    c.nullable,
                    c.primary_key,
                    c.foreign_key,
                    c.enum_labels
                FROM column_schema_embeddings c
                LEFT JOIN ranked_similar_columns r ON c.id = r.id
                WHERE c.table_name = ANY($2)
                AND (
                    c.primary_key = true
                    OR c.foreign_key IS NOT NULL
                    OR c.column_name = 'data_source'
                    OR (r.rn IS NOT NULL AND r.rn <= $3)
                );
            """
            async with cls._pool.acquire() as con:
                full_result = await con.fetch(sql, input_vector, qualified_table_names, k)

                columns_by_table = {name: [] for name in table_names}
                for row in full_result:
                    db_table_name_lower = row["table_name"].lower()
                    original_table_name = table_name_map.get(db_table_name_lower)
                    
                    if original_table_name:
                        column_data = {
                            "name": row["column_name"],
                            "data_type": row["column_type"],
                            "comment": row["column_description"],
                            **({"nullable": True} if row["nullable"] else {}),
                            **({"primary_key": True} if row["primary_key"] else {}),
                            **({"foreign_key": row["foreign_key"]} if row["foreign_key"] is not None else {}),
                            **({"enum_labels": row["enum_labels"]} if row["enum_labels"] is not None else {}),
                        }
                        columns_by_table[original_table_name].append(column_data)

                return columns_by_table
        except Exception as e:
            logger.error(f"Error fetching relevant columns for multiple tables: {e}", exc_info=True)
            return {name: [] for name in table_names}

    @classmethod
    async def fetch_relevent_metadata(cls, prompt_embedding_str: str, table_limit: int, column_limit: int) -> list:
        try:

            tables = await cls.fetch_relevent_table_metadata(prompt_embedding_str, table_limit)
 
            if not tables:
                return []

            table_names = [table["table"] for table in tables]
            columns_by_table = await cls._fetch_relevent_columns_for_multiple_tables(
                prompt_embedding_str, table_names, column_limit
            )
 
            for table in tables:
                table["columns"] = columns_by_table.get(table["table"], [])
            return tables
 
        except Exception as e:
            logger.error(f"Error in fetching combined metadata: {e}", exc_info=True)
            return []

    @classmethod
    async def fetch_relevent_metadata_by_columns_first(cls, prompt_embedding_str: str, table_limit: int = 5, column_limit_per_table: int = 10) -> list:
        """
        Optimized reverse approach: Find most relevant columns first, group by tables, 
        then return top tables with their relevant columns.
        
        Args:
            prompt_embedding_str: Vector embedding string of the user prompt
            table_limit: Maximum number of tables to return (default: 5)
            column_limit_per_table: Maximum columns per table (default: 10)
        
        Returns:
            List of dictionaries with table metadata and their most relevant columns
        """
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed.")

            async with cls._pool.acquire() as con:
                # Optimized single query that combines column ranking and table descriptions
                optimized_sql = """
                    WITH ranked_columns AS (
                        SELECT 
                            c.table_name,
                            c.column_name,
                            c.column_type,
                            c.column_description,
                            c.nullable,
                            c.primary_key,
                            c.foreign_key,
                            c.enum_labels,
                            1 - (c.embedding <=> $1) AS similarity,
                            ROW_NUMBER() OVER (
                                PARTITION BY c.table_name 
                                ORDER BY 
                                    CASE 
                                        WHEN c.primary_key = true THEN 0
                                        WHEN c.foreign_key IS NOT NULL THEN 1
                                        WHEN c.column_name = 'data_source' THEN 2
                                        ELSE 3
                                    END,
                                    1 - (c.embedding <=> $1) DESC
                            ) as rn
                        FROM column_schema_embeddings c
                    ),
                    table_relevance AS (
                        SELECT 
                            table_name,
                            AVG(similarity) as avg_similarity,
                            COUNT(*) as relevant_column_count,
                            MAX(similarity) as max_similarity,
                            -- Pre-calculate ranking to avoid Python sorting
                            ROW_NUMBER() OVER (
                                ORDER BY 
                                    AVG(similarity) DESC,
                                    MAX(similarity) DESC,
                                    COUNT(*) DESC
                            ) as table_rank
                        FROM ranked_columns 
                        WHERE rn <= $2
                        GROUP BY table_name
                    ),
                    top_tables AS (
                        SELECT table_name 
                        FROM table_relevance 
                        WHERE table_rank <= $3
                    )
                    SELECT 
                        r.table_name,
                        r.column_name,
                        r.column_type,
                        r.column_description,
                        r.nullable,
                        r.primary_key,
                        r.foreign_key,
                        r.enum_labels,
                        tr.avg_similarity,
                        tr.table_rank,
                        t.table_description,
                        -- Strip schema prefix for output
                        CASE 
                            WHEN r.table_name LIKE '%.%' THEN 
                                SUBSTRING(r.table_name FROM POSITION('.' IN r.table_name) + 1)
                            ELSE r.table_name 
                        END as display_table_name
                    FROM ranked_columns r
                    JOIN table_relevance tr ON r.table_name = tr.table_name
                    JOIN top_tables tt ON r.table_name = tt.table_name
                    LEFT JOIN table_schema_embeddings t ON r.table_name = t.table_name
                    WHERE r.rn <= $2
                    ORDER BY 
                        tr.table_rank,
                        r.rn;
                """
                
                column_results = await con.fetch(
                    optimized_sql, 
                    prompt_embedding_str, 
                    column_limit_per_table,
                    table_limit
                )

                if not column_results:
                    return []

                # Optimized result building - single pass through data
                tables_metadata = {}
                
                for row in column_results:
                    table_name = row['table_name']
                    display_name = row['display_table_name']
                    
                    if table_name not in tables_metadata:
                        tables_metadata[table_name] = {
                            "table": display_name,
                            "description": row['table_description'] or "",
                            "columns": [],
                            "_rank": row['table_rank']  # For final sorting verification
                        }
                    
                    # Build column data efficiently
                    column_data = {
                        "name": row["column_name"],
                        "data_type": row["column_type"], 
                        "comment": row["column_description"]
                    }
                    
                    # Add optional fields only if they exist (more efficient than conditional spread)
                    if row["nullable"]:
                        column_data["nullable"] = True
                    if row["primary_key"]:
                        column_data["primary_key"] = True
                    if row["foreign_key"] is not None:
                        column_data["foreign_key"] = row["foreign_key"]
                    if row["enum_labels"] is not None:
                        column_data["enum_labels"] = row["enum_labels"]
                    
                    tables_metadata[table_name]["columns"].append(column_data)

                # Convert to list and sort by pre-calculated rank (already sorted by SQL)
                result = list(tables_metadata.values())
                result.sort(key=lambda x: x["_rank"])  # Minimal sorting needed
                
                # Clean up internal ranking field
                for table in result:
                    del table["_rank"]

                return result

        except Exception as e:
            logger.error(f"Error in fetching metadata by columns first: {e}", exc_info=True)
            return []

    @classmethod
    async def fetch_hybrid_relevent_metadata(cls, prompt_embedding_str: str, table_limit: int = 15, column_limit: int = 15) -> list:
        """
        Ultra-optimized combined approach: Merges table-based and column-based relevance 
        to get the most comprehensive and relevant database schema metadata.
        
        Args:
            prompt_embedding_str: Vector embedding string of the user prompt
            table_limit: Maximum number of unique tables to return (default: 15)
            column_limit: Maximum columns per table (default: 15)
        
        Returns:
            List of dictionaries with the most relevant table metadata and columns,
            combining both table relevance and column relevance approaches
        """
        try:
            if cls._pool is None or cls._pool._closed:
                raise RuntimeError("Database pool is not initialized or is closed.")

            async with cls._pool.acquire() as con:
                # Single ultra-optimized query combining both approaches
                combined_sql = """
                    WITH 
                    -- Step 1: Rank tables by table-level relevance
                    table_relevance AS (
                        SELECT 
                            table_name,
                            table_description,
                            1 - (embedding <=> $1) AS table_similarity,
                            ROW_NUMBER() OVER (ORDER BY 1 - (embedding <=> $1) DESC) as table_rank
                        FROM table_schema_embeddings
                    ),
                    -- Step 2: Rank columns by column-level relevance within each table
                    column_relevance AS (
                        SELECT 
                            c.table_name,
                            c.column_name,
                            c.column_type,
                            c.column_description,
                            c.nullable,
                            c.primary_key,
                            c.foreign_key,
                            c.enum_labels,
                            1 - (c.embedding <=> $1) AS column_similarity,
                            ROW_NUMBER() OVER (
                                PARTITION BY c.table_name 
                                ORDER BY 
                                    CASE 
                                        WHEN c.primary_key = true THEN 0
                                        WHEN c.foreign_key IS NOT NULL THEN 1
                                        WHEN c.column_name = 'data_source' THEN 2
                                        ELSE 3
                                    END,
                                    1 - (c.embedding <=> $1) DESC
                            ) as column_rank_in_table
                        FROM column_schema_embeddings c
                    ),
                    -- Step 3: Calculate table relevance from column performance (get the columns are relevant to the tables)
                    table_from_columns AS (
                        SELECT 
                            table_name,
                            AVG(column_similarity) as avg_column_similarity,
                            MAX(column_similarity) as max_column_similarity,
                            COUNT(*) as relevant_column_count,
                            ROW_NUMBER() OVER (
                                ORDER BY 
                                    AVG(column_similarity) DESC,
                                    MAX(column_similarity) DESC,
                                    COUNT(*) DESC
                            ) as column_based_rank
                        FROM column_relevance 
                        WHERE column_rank_in_table <= $3
                        GROUP BY table_name
                    ),
                    -- Step 4: Combine and rank tables using both approaches
                    combined_table_ranking AS (
                        SELECT 
                            COALESCE(tr.table_name, tfc.table_name) as table_name,
                            tr.table_description,
                            COALESCE(tr.table_similarity, 0) as table_similarity,
                            COALESCE(tr.table_rank, 999999) as table_rank,
                            COALESCE(tfc.avg_column_similarity, 0) as avg_column_similarity,
                            COALESCE(tfc.column_based_rank, 999999) as column_based_rank,
                            -- Combined relevance score: 60% column relevance + 40% table relevance
                            (COALESCE(tfc.avg_column_similarity, 0) * 0.6 + 
                             COALESCE(tr.table_similarity, 0) * 0.4) as combined_score,
                            ROW_NUMBER() OVER (
                                ORDER BY 
                                    (COALESCE(tfc.avg_column_similarity, 0) * 0.6 + 
                                     COALESCE(tr.table_similarity, 0) * 0.4) DESC,
                                    COALESCE(tfc.avg_column_similarity, 0) DESC,
                                    COALESCE(tr.table_similarity, 0) DESC
                            ) as final_rank
                        FROM table_relevance tr
                        FULL OUTER JOIN table_from_columns tfc ON tr.table_name = tfc.table_name
                    ),
                    -- Step 5: Select top tables
                    top_tables AS (
                        SELECT table_name, table_description, final_rank
                        FROM combined_table_ranking 
                        WHERE final_rank <= $2
                    )
                    -- Step 6: Get columns for top tables with deduplication
                    SELECT DISTINCT
                        cr.table_name,
                        cr.column_name,
                        cr.column_type,
                        cr.column_description,
                        cr.nullable,
                        cr.primary_key,
                        cr.foreign_key,
                        cr.enum_labels,
                        cr.column_similarity,
                        tt.table_description,
                        tt.final_rank,
                        cr.column_rank_in_table,
                        -- Strip schema prefix for clean output
                        CASE 
                            WHEN cr.table_name LIKE '%.%' THEN 
                                SUBSTRING(cr.table_name FROM POSITION('.' IN cr.table_name) + 1)
                            ELSE cr.table_name 
                        END as display_table_name
                    FROM column_relevance cr
                    JOIN top_tables tt ON cr.table_name = tt.table_name
                    WHERE cr.column_rank_in_table <= $3
                    ORDER BY 
                        tt.final_rank,
                        cr.column_rank_in_table;
                """
                
                # Execute the optimized query
                results = await con.fetch(
                    combined_sql, 
                    prompt_embedding_str, 
                    table_limit,
                    column_limit
                )

                if not results:
                    return []

                # Ultra-fast result building with deduplication
                tables_metadata = {}
                seen_columns = set()  # Track (table_name, column_name) for deduplication
                
                for row in results:
                    table_name = row['table_name']
                    display_name = row['display_table_name']
                    column_key = (table_name, row['column_name'])
                    
                    # Skip duplicate columns
                    if column_key in seen_columns:
                        continue
                    seen_columns.add(column_key)
                    
                    # Initialize table if not seen before
                    if table_name not in tables_metadata:
                        tables_metadata[table_name] = {
                            "table": display_name,
                            "description": row['table_description'] or "",
                            "columns": [],
                            "_rank": row['final_rank']
                        }
                    
                    # Build column data efficiently
                    column_data = {
                        "name": row["column_name"],
                        "data_type": row["column_type"], 
                        "comment": row["column_description"]
                    }
                    
                    # Add optional fields conditionally for maximum efficiency
                    if row["nullable"]:
                        column_data["nullable"] = True
                    if row["primary_key"]:
                        column_data["primary_key"] = True
                    if row["foreign_key"] is not None:
                        column_data["foreign_key"] = row["foreign_key"]
                    if row["enum_labels"] is not None:
                        column_data["enum_labels"] = row["enum_labels"]
                    
                    tables_metadata[table_name]["columns"].append(column_data)

                # Convert to final result format
                result = list(tables_metadata.values())
                result.sort(key=lambda x: x["_rank"])  # Sort by combined relevance rank
                
                # Clean up internal ranking fields
                for table in result:
                    del table["_rank"]
                    # Ensure we don't exceed column limit per table
                    table["columns"] = table["columns"][:column_limit]

                return result[:table_limit]

        except Exception as e:
            logger.error(f"Error in fetching combined relevant metadata: {e}", exc_info=True)
            return []

    @classmethod
    async def fetch_table_and_columns_metadata(cls, TABLES, DEFAULT_SCHEMA="public"):
        """
        Fetch all table and column metadata for the specified tables.
        Args:
            TABLES (list): List of table names to fetch metadata for.
            DEFAULT_SCHEMA (str): Default schema to use if not specified in the table name.
        Returns:
            list: List of dictionaries containing table and column metadata.
        """
        if cls._pool is None or cls._pool._closed:
            raise RuntimeError("Database pool is not initialized or is closed for fetch_table_and_columns_metadata.")
        
        # Build a mapping from input order for sorting later
        fqtn_list = [
            t if "." in t else f"{DEFAULT_SCHEMA}.{t}"
            for t in TABLES
        ]
        fqtn_order = {fqtn: idx for idx, fqtn in enumerate(fqtn_list)}

        async with cls._pool.acquire() as con: # Acquire connection once for multiple fetches if possible
            # ------------------------------------------------------------------ tables
            tables_data = await con.fetch(
                """
                SELECT n.nspname, c.relname, obj_description(c.oid)
                FROM   pg_class        c
                JOIN   pg_namespace    n ON n.oid = c.relnamespace
                WHERE  (n.nspname || '.' || c.relname) = ANY($1)
                  AND  c.relkind = 'r';
                """,
                fqtn_list
            )

            result = []
            for schema, table, tbl_comment in tables_data:
                fqtn = f"{schema}.{table}"

                # ---------------------------------------------------------- foreign keys
                fk_map_rows = await con.fetch( # Use the same connection
                    """
                    SELECT
                        kcu.column_name,
                        ccu.table_schema AS ref_schema,
                        ccu.table_name   AS ref_table,
                        ccu.column_name  AS ref_column
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON kcu.constraint_name   = tc.constraint_name
                     AND kcu.constraint_schema = tc.constraint_schema
                    JOIN information_schema.constraint_column_usage ccu
                      ON ccu.constraint_name   = tc.constraint_name
                     AND ccu.constraint_schema = tc.constraint_schema
                    WHERE tc.constraint_type   = 'FOREIGN KEY'
                      AND kcu.table_schema     = $1
                      AND kcu.table_name       = $2;
                    """,
                    schema, table
                )

                fk_map = {
                    col: {
                        "references_schema": ref_schema,
                        "references_table":  ref_table,
                        "references_column": ref_column,
                    }
                    for col, ref_schema, ref_table, ref_column in fk_map_rows
                }

                # ------------------------------------------------------------- columns
                col_rows = await con.fetch( # Use the same connection
                    """
                    SELECT
                        a.attname,
                        format_type(a.atttypid, a.atttypmod)  AS pretty_type,
                        a.atttypid                            AS type_oid,
                        col_description(a.attrelid, a.attnum),
                        CASE WHEN a.attnotnull THEN 'NO'  ELSE 'YES' END AS nullable,
                        CASE WHEN EXISTS (
                            SELECT 1 FROM pg_index i
                            WHERE  i.indrelid = a.attrelid
                            AND    i.indisprimary
                            AND    a.attnum = ANY(i.indkey)
                        ) THEN 'Yes' ELSE 'No' END AS is_pk
                    FROM pg_attribute a
                    WHERE a.attrelid   = $1::regclass
                      AND a.attnum   > 0
                      AND NOT a.attisdropped
                    ORDER BY a.attnum;
                    """,
                    fqtn
                )

                # -------- 1) pre‑fetch any ENUM labels needed for this table --------
                enum_type_oids = [row[2] for row in col_rows]      # third column is type_oid
                enum_labels_rows = []
                if enum_type_oids: # Only fetch if there are enum types
                    enum_labels_rows = await con.fetch( # Use the same connection
                        """
                        SELECT t.oid, e.enumlabel
                        FROM   pg_type   t
                        JOIN   pg_enum   e ON e.enumtypid = t.oid
                        WHERE  t.oid = ANY($1);
                        """,
                        enum_type_oids
                    )

                enum_labels = {}
                for oid, label in enum_labels_rows:
                    enum_labels.setdefault(oid, []).append(label)

                # -------- 2) build column dicts -------------------------------------
                cols = []
                for name, dtype, type_oid, comment, nullable, is_pk in col_rows:
                    col = {
                        "name": name,
                        "data_type": dtype,
                    }
                    if comment:
                        col["comment"] = comment
                    if nullable == "NO":
                        col["is_nullable"] = nullable
                    if is_pk == "Yes":
                        col["is_primary_key"] = is_pk
                    if name in fk_map:
                        col["foreign_key"] = fk_map[name]

                    if type_oid in enum_labels:
                        col["enum_labels"] = enum_labels[type_oid]

                    cols.append(col)

                result.append(
                    {
                        "table": fqtn,
                        "description": tbl_comment,
                        "columns": cols,
                    }
                )
            # Sort result according to the input order
            result.sort(key=lambda x: fqtn_order.get(x["table"], 1e9))
            return result