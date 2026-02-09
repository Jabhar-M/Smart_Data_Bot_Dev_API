"""
Database Metadata Indexing Script
This script connects to the database, fetches table and column metadata,
generates embeddings using OpenAI, and stores them in the database.
"""

# Local application imports
from app.db.client import Database as pg_client
from app.agent_infrastructure.infrastructure.llm_clients import gpt_text_embedding_3
from app.core.config import settings
from app.core.logging import logger
from app.utils.preprocessing import preprocess_text_for_embedding

# Third-party imports
from tqdm import tqdm

# Standard library imports
import asyncio
import os
import json

async def index_metadata(
                        INCLUDE_DATA_LIST: list = None,
                        DELETE_ALL_OLD_INDEX: bool = False,
                        DELETE_OLD_DATA_LIST: list = None
                        ):
    """
    Indexes metadata from the database and stores it in the table_schema_embeddings and column_schema_embeddings tables.
    Args:
        INCLUDE_DATA_LIST (list): List of data sources to include. If None, all data sources are included.
        DELETE_ALL_OLD_INDEX (bool): If True, deletes all old data from the table_schema_embeddings and column_schema_embeddings tables.
        DELETE_OLD_DATA_LIST (list): List of data sources to delete old data for. If None, no old data is deleted.
    """
    logger.info("Initializing database client...")
    await pg_client.init()
    json_path = os.path.join(os.path.dirname(__file__), '..', 'core', 'tablelist.json')
    logger.info(f"Loading table list from {json_path}")
    with open(json_path, 'r') as f:
        tools_list = json.load(f)

    if DELETE_ALL_OLD_INDEX:
        logger.info("Deleting old data from table_schema_embeddings and column_schema_embeddings tables...")
        delete_table_query = """
            DELETE FROM table_schema_embeddings;
        """
        await pg_client.execute(delete_table_query)
        delete_columns_query = """
            DELETE FROM column_schema_embeddings;
        """
        await pg_client.execute(delete_columns_query)
        logger.info("Old data deleted.")
    

    if DELETE_OLD_DATA_LIST and isinstance(DELETE_OLD_DATA_LIST, list):
        logger.info(f"Deleting old data for data sources: {DELETE_OLD_DATA_LIST}")
        delete_query = """
            DELETE FROM table_schema_embeddings WHERE data_source = $1;
        """
        delete_columns_query = """
            DELETE FROM column_schema_embeddings WHERE data_source = $1;
        """
        for source in DELETE_OLD_DATA_LIST:
            logger.info(f"Deleting old data for data source: {source}")
            await pg_client.execute(delete_query, source)
            await pg_client.execute(delete_columns_query, source)

        
    if INCLUDE_DATA_LIST:
        logger.info(f"Filtering data sources to include only: {INCLUDE_DATA_LIST}")
        # Normalize and use set for case-insensitive matching
        include_set = set(d.strip().lower() for d in INCLUDE_DATA_LIST)
        tools_list = {k: v for k, v in tools_list.items() if k.strip().lower() in include_set}
        if not tools_list:
            logger.warning(f"No data sources found in the INCLUDE_DATA_LIST: {INCLUDE_DATA_LIST}")
    logger.info(f"Processing {len(tools_list)} data sources...")

    for source, table in tqdm(tools_list.items(), desc="Data Sources"):
        datasource: str = source
        table_list: list = table

        logger.info(f"Fetching metadata for data source: {datasource}")
        fetch_table_and_column_metadata = await pg_client.fetch_table_and_columns_metadata(
            table_list
        )
        logger.info(f"Found {len(fetch_table_and_column_metadata)} tables in {datasource}")
        for item in tqdm(fetch_table_and_column_metadata, desc=f"Tables in {datasource}", leave=False):
            table_name = item["table"]
            table_description = item["description"]
            
            table_text_emb = f"{table_name} {table_description}"
            table_text_emb = preprocess_text_for_embedding(table_text_emb)
            
            logger.info(f"Generating embedding for table: {table_name}")
            table_embedding = await gpt_text_embedding_3.aembed_query(table_text_emb)
            table_embedding_str = '[' + ','.join(map(str, table_embedding)) + ']'
            insert_table_query = """
            INSERT INTO table_schema_embeddings (data_source, table_name, table_description, embedding)
            VALUES ($1, $2, $3, $4);
        """
            table_values = (
                datasource,
                table_name,
                table_description,
                table_embedding_str
            )
            logger.debug(f"Inserting table embedding for {table_name}")
            await pg_client.execute(insert_table_query, *table_values)
            for col_item in tqdm(item["columns"], desc=f"Columns in {table_name}", leave=False):
                column_name = col_item.get("name", None)
                data_type = col_item.get("data_type", None)
                column_description = col_item.get("comment", None)
                is_nullable = col_item.get("is_nullable", None)
                is_primary_key = col_item.get("is_primary_key", None)
                foreign_key = col_item.get("foreign_key", None)
                enum_labels = col_item.get("enum_labels", None)
                
                column_text_emb = f"{column_name} {column_description}"
                column_text_emb = preprocess_text_for_embedding(column_text_emb)

                if column_description == "NA":
                    continue
                
                if is_primary_key == "Yes":
                    is_primary_key = True
                else:
                    is_primary_key = False
                
                if foreign_key:
                    foreign_key = json.dumps(foreign_key)

                if is_nullable == "NO":
                    is_nullable = True
                else:
                    is_nullable = False
                logger.info(f"Generating embedding for column: {column_name} in table: {table_name}")
                column_embedding = await gpt_text_embedding_3.aembed_query(column_text_emb)
                column_embedding_str = '[' + ','.join(map(str, column_embedding)) + ']'

                insert_columns_query = """
            INSERT INTO column_schema_embeddings (data_source, table_name, column_name, column_type, column_description, nullable,
                                                  primary_key, foreign_key, enum_labels, embedding)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10);"""
                columns_values = (
                    datasource,
                    table_name,
                    column_name,
                    data_type,
                    column_description,
                    is_nullable,
                    is_primary_key,
                    foreign_key,
                    enum_labels,
                    column_embedding_str
                )
                logger.debug(f"Inserting column embedding for {column_name} in {table_name}")
                await pg_client.execute(insert_columns_query, *columns_values)

    logger.info("Closing database client.")
    await pg_client.close()
    logger.info("Metadata indexing completed.")

if __name__ == "__main__":
    print("Starting metadata indexing...")
    INCLUDE_DATA_LIST = [item.strip() for item in settings.DATABASE_METADATA_INDEXING_DATA.split(",") if item]
    DELETE_OLD_DATA_LIST = [item.strip() for item in settings.DELETE_OLD_DATA_LIST.split(",") if item]
    DELETE_ALL_OLD_INDEX = settings.DELETE_ALL_OLD_INDEX

    print(f"INCLUDE_DATA_LIST: {INCLUDE_DATA_LIST}")
    print(f"DELETE_OLD_DATA_LIST: {DELETE_OLD_DATA_LIST}")
    print(f"DELETE_OLD_DATA: {DELETE_ALL_OLD_INDEX}")

    user_input = input("Are you sure you want to proceed with the metadata indexing⚠️?\nNote: It may delete the table_schema_embeddings and column_schema_embeddings.\n(yes/no): ").strip().lower()

    if user_input == 'yes':
        print("Proceeding with metadata indexing...")
        asyncio.run(index_metadata(
            INCLUDE_DATA_LIST=None,
            DELETE_ALL_OLD_INDEX=True,
            DELETE_OLD_DATA_LIST=None
        ))
        print("Metadata indexing completed.")
    else:
        print("Operation cancelled.")