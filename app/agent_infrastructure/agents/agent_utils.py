"""
Langraph nodes and graphs reference:
1. Langgraph - https://langchain-ai.github.io/langgraph/how-tos/#tool-calling

Tools design based reference:
1. Base model with tool decorator design - https://python.langchain.com/docs/how_to/custom_tools/  
2. Updating the state from tool - https://langchain-ai.github.io/langgraph/how-tos/update-state-from-tools/

Structured output design:
1. Structured output - https://python.langchain.com/docs/how_to/structured_output/
"""


# Standard library imports
from datetime import datetime
from typing import Annotated
from typing import Any, Dict

# Third-party imports
from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain.tools import tool, InjectedState
from langchain_core.tools import InjectedToolCallId
from langgraph.types import Command

# Local application imports
from app.schemas.langraph_tool_states import (
    QueryHubToolInput, 
    VisualizationToolInput
)
from app.agent_infrastructure.agents.sql_generator_agent import sql_generator_agent
from app.agent_infrastructure.agents.visulization_agent import visualization_agent


###########################   Tool 1: QueryHub  ###########################
@tool(
    name_or_callable="DataHub",
    description=(
        "DataHub is a unified query tool that seamlessly retrieves and processes data from multiple systems, including CRM (Hubspot), HR (Rippling), recruitment (Jobdiva), "
        "financial platforms (Business Central), PRI SharePoint documents (vector-based), and PRI mails (vector-based). "
        "It allows you to run queries across diverse data sources and get consolidated insights in one place."
    ),
    args_schema=QueryHubToolInput
)
async def DataHub_tool(
                    user_input: str,
                    search_terms: str,
                    tool_call_id: Annotated[str, InjectedToolCallId] = None,
                    state: Annotated[dict, InjectedState] = None,
                    ):
    date = state.get("date", datetime.now().strftime("%Y-%B-%d %H:%M:%S")) 
    sql_state = {
        "prompt": user_input,
        "session_id": state.get("session_id", ""),
        "augmented_prompt": "",
        "search_terms": search_terms,
        "email": state.get("email", ""),
        "messages": [],
        "db_schema": [],
        "query_results": [],
        "generated_sql": [],
        "agent_type": "SQLGeneratorAgent",
        "file": None,
        "date": date
    }
    
    config_values: Dict[str, Any] = {"run_name": "SQL_Generator_Agent"}
    try:
        response = await sql_generator_agent.ainvoke(sql_state, config=config_values)
        messages = response["messages"][-1].content
        file = response.get("file", None)
        result_message = f"Here are the results for your input:\n{messages}\n"
        if file:
            result_message += f"You can download the file here: {file}, Note: It's mandatory to attach the file in user response in markdown format."
        result = result_message
        generated_sql = response.get("generated_sql", [])
    except Exception as e:
        result = f"Oops! Something went wrong while executing the query. Error details: {str(e)}."
        generated_sql = []
    return Command(
        update={
            "messages": [ToolMessage(result, tool_call_id=tool_call_id)],
            "generated_sql": generated_sql
        }
    )



#############################   Tool 5: VisualizationTool/ blob   ###########################
# Visualization tool generates a report based on the provided Plotly code.
   
@tool(
    name_or_callable="VisualizationTool",
    description="Generates a vizulization report",
    args_schema=VisualizationToolInput,
)
 
async def visualization_tool(
    instrution: str,
    data: str,
    tool_call_id: Annotated[str, InjectedToolCallId],
):
    user_input = f"Instruction: {instrution}\nData: {data}"
    messages = [{"role": "user", "content": user_input}]
    visualization_agent_state = {
        "messages": messages,
    }
    try:
        config_values: Dict[str, Any] = {"run_name": "Visualization_Agent"}
        response = await visualization_agent.ainvoke(visualization_agent_state, config=config_values)
        result = response["messages"][-1].content
    except Exception as e:
        result = f"Oops! Something went wrong while executing the query. Error details: {str(e)}. Please try again later."
    return Command(
        update={
            "messages": [ToolMessage(result, tool_call_id=tool_call_id)]
        }
    )
 