

# Standard library imports
import asyncio

import json
from datetime import datetime
from typing import Annotated

# Local application imports
from app.agent_infrastructure.infrastructure.llm_clients import gpt_41, gpt_text_embedding_3
from app.agent_infrastructure.prompt_templates.templates import SQLGenerator_prompt, scehma_filteration
from app.schemas.langraph_agent_states import SQLAGENTSTATE
from app.schemas.langraph_tool_states import ExecuteSQLQueryToolInput
from app.db.client import Database as pg_client
from app.core.config import settings
from app.agent_infrastructure.tools.utils import upload_to_sharepoint, truncate_and_format_results
from app.utils.preprocessing import preprocess_text_for_embedding

# Third-party imports
from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain.tools import tool, InjectedState
from langchain_core.tools import InjectedToolCallId
from langgraph.prebuilt import ToolNode
from langgraph.types import Command
from langgraph.graph import StateGraph, START, END


# Constants
DATA_CUTOFF_THRESHOLD_MODEL = settings.DATACUTOFF_THRESOLD_FOR_MODEL
MAXIMUM_QUERY_DATA_LIMIT = settings.MAXIMUM_QUERY_DATA_LIMIT
MAXIMUM_QUERY_DATA_LIMIT_VECTOR = settings.MAXIMUM_QUERY_DATA_LIMIT_VECTORSEARCH



# Tools
@tool(
    name_or_callable="ExecuteSQLQuery",
    description="This tool executes a SQL query against the database and returns the results.",
    args_schema=ExecuteSQLQueryToolInput
)
async def ExecuteSQLQueryTool(sql_query: str, is_vector_search: bool = None, search_term: str = None,
                              tool_call_id: Annotated[str, InjectedToolCallId] = None,
                              state: Annotated[dict, InjectedState] = None,
                              config: RunnableConfig = None):
    print("sql_query ----\n", sql_query, "\n-----")
    if is_vector_search:
        vector_embedding = await gpt_text_embedding_3.aembed_query(search_term)
        vector_embedding_str = '[' + ','.join(map(str, vector_embedding)) + ']'
        result = await pg_client.execute_query(sql_query, vector_embedding_str)
    else:
        result = await pg_client.execute_query(query=sql_query)
    
    truncated_result, display_note = truncate_and_format_results(result)
    displayed_results = (
        "Here are the results from the executed queries:\n"
        "###\n"
        f"{truncated_result}\n"
        "###\n"
        f"{display_note}"
    )

    return Command(
        update={
            "generated_sql": [sql_query],
            "query_results": [result],
            "messages": [ToolMessage(str(displayed_results), tool_call_id=tool_call_id)]
        }
    )


# Workflow Configuration
async def should_continue(state: SQLAGENTSTATE):
    messages = state["messages"]
    last_message = messages[-1]
    if last_message.tool_calls:
        return "tools"
    return END

tools = [ExecuteSQLQueryTool]
tool_node = ToolNode(tools)
model_with_tools = gpt_41.bind_tools(tools)

async def database_schema_filter(prompt: str, history: list, db_schema_list: list) -> list:

    messages = scehma_filteration(
        user_query=prompt,
        history=history,
        db_schema_list=db_schema_list
    )
    try:
        response = await gpt_41.ainvoke(messages)
    except Exception as e:
        print(f"Error in schema filtering with GPT: {e}")
        return db_schema_list
    
    json_response = response.content
    try:
        raw_filtered_schema = json.loads(json_response)
        filtered_tables = []
        all_table_lookup = {table.get("table", ""): table for table in db_schema_list}
        for table_name in raw_filtered_schema:
            if table_name in all_table_lookup:
                full_table = all_table_lookup[table_name]
                filtered_tables.append({
                    "table": table_name,
                    "description": full_table.get("description", ""),
                    "columns": full_table.get("columns", [])
                })
        return filtered_tables
    except json.JSONDecodeError as e:
        print(f"Error parsing JSON response in schema filtering: {e}")
        return db_schema_list



async def get_session(state: SQLAGENTSTATE):
    email = state.get("email", "")
    session_id = state.get("session_id", "")
    search_terms = state.get("search_terms", "")
    agent_type = state.get("agent_type", "SQLGeneratorAgent")
    prompt = state.get("prompt", "")
    date = state.get("date", "")
    preprocessed_search_terms = preprocess_text_for_embedding(search_terms)
    prompt_embedding = await gpt_text_embedding_3.aembed_query(preprocessed_search_terms)
    if not isinstance(prompt_embedding, list):
        return "failed to generate embedding"

    prompt_embedding_str = '[' + ','.join(map(str, prompt_embedding)) + ']'

    tasks = [
        pg_client.get_session_history(session_id, email, agent_type, 10),
        pg_client.fetch_hybrid_relevent_metadata(prompt_embedding_str, 18, 30),
        pg_client.fetch_top_k_sql(prompt_embedding_str, 7)
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    history = results[0] if not isinstance(results[0], Exception) else []
    db_schema = results[1] if not isinstance(results[1], Exception) else []
    known_good_sql = results[2] if not isinstance(results[2], Exception) else []

    system_prompt_content = SQLGenerator_prompt(date, db_schema, known_good_sql, MAXIMUM_QUERY_DATA_LIMIT, MAXIMUM_QUERY_DATA_LIMIT_VECTOR)
    messages = system_prompt_content + history + [{"role": "user", "content": prompt}]
    state["messages"] = messages
    return state


async def insert_session(state: SQLAGENTSTATE):
    query_results = state["query_results"]
    generated_sql = state["generated_sql"]
    assistant_response = state['messages'][-1].content
    
    if generated_sql and "Generated sql" not in assistant_response:
        response = f"Generated sql queries: {generated_sql}\n\nResponse: {assistant_response}"
    else:
        response = assistant_response
    
    session_id = state["session_id"]
    email = state["email"]
    prompt = state["prompt"]
    agent_type = state["agent_type"]
    state["file"] = await upload_to_sharepoint("user", query_results, DATA_CUTOFF_THRESHOLD_MODEL)
    asyncio.create_task(
        pg_client.insert_session_history(session_id, email, None, prompt, response, None, agent_type)
    )
    return state

async def sql_agent(state: SQLAGENTSTATE):
    messages = state["messages"]
    try:
        response = await model_with_tools.ainvoke(messages)
        return {"messages": [response]}
    except Exception as e:
        error_str = str(e)
        if "content management policy" in error_str or "ResponsibleAIPolicyViolation" in error_str or "content_filter" in error_str:
            user_message = (
                "Your request was blocked by Azure OpenAI's content management policy. "
                "Please rephrase your prompt and try again. "
                "[Learn more about content filtering](https://go.microsoft.com/fwlink/?linkid=2198766)."
            )
            return {"messages": [{"role": "assistant", "content": user_message}]}
        return {"messages": [{"role": "assistant", "content": f"An error occurred: {error_str}"}]}

def configure_workflow():
    workflow = StateGraph(SQLAGENTSTATE)
    workflow.add_node("get_session", get_session)
    workflow.add_node("sql_agent", sql_agent)
    workflow.add_node("tools", tool_node)
    workflow.add_node("insert_session", insert_session)

    workflow.add_edge(START, "get_session")
    workflow.add_edge("get_session", "sql_agent")
    workflow.add_conditional_edges(
        "sql_agent", should_continue, {"tools": "tools", END: "insert_session"}
    )
    workflow.add_edge("tools", "sql_agent")
    workflow.add_edge("insert_session", END)

    return workflow.compile()

sql_generator_agent = configure_workflow()

