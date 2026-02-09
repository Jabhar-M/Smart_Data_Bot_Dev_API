# Third-party imports
from pydantic import BaseModel, Field, ConfigDict
from typing import Annotated

#Third-party imports
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import InjectedToolCallId
from langchain.tools import InjectedState


class QueryHubToolInput(BaseModel):
    user_input: str = Field(description="Input query given by the user(Note:strictly follow the user's input without adding any extra information or context).")
    search_terms: str = Field(description="Search terms extracted from the user's query, used to identify and match relevant database schemas, tables, or columns during search operations. Should be concise and contextually relevant to improve retrieval accuracy.")
    tool_call_id: Annotated[str, InjectedToolCallId] = Field(default=None)
    state: Annotated[dict, InjectedState] = Field(default=None)

class WebSearchToolInput(BaseModel):
    search_term: str = Field(description="detailed instruction for web search")

class VisualizationToolInput(BaseModel):
    instrution: str = Field(description="Instruction given by the user.")
    data: str = Field(description="Data to be visualized in detail.")
    tool_call_id: Annotated[str, InjectedToolCallId] = Field(default=None)

class VisualizationToolOutput(BaseModel):
    """
    Defines the structured output for the Visualization Tool.
    It specifies the next state in the workflow and the generated Plotly code for the visualization.
    """
    plotly_code: str = Field(
        description="The generated Plotly code for the visualization."
    )

class ExecuteSQLQueryToolInput(BaseModel):
    sql_query: str = Field(description="The complete single SQL query to execute against the database. Must be syntactically valid PostgreSQL.")
    is_vector_search: bool = Field(
        default=False,
        description="Indicates whether the SQL query is a vector search query. If True, the query should include a vector search operation. need to be false as default."
    )
    search_term: str = Field(
        default="Not applicable",
        description="Search term for vector search queries. This should be used when is_vector_search is True."
    )
    tool_call_id: Annotated[str, InjectedToolCallId] = Field(default=None)
    state: Annotated[dict, InjectedState] = Field(default=None)
    config: RunnableConfig = Field(default=None)


class FetchTableSchemaToolInput(BaseModel):
    search_term: str = Field(description="Search term to find specific tables or columns in the table schema or table name.")
    tool_call_id: Annotated[str, InjectedToolCallId] = Field(...)
    state: Annotated[dict, InjectedState] = Field(...)
    config: RunnableConfig = Field(...)
