
# Standard library imports
import operator
from typing import Annotated, TypedDict

# Third-party imports
from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

#PRI Agent State
class PRIAGENTSTATE(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    session_id: str
    email: str
    firstName: str
    user_info: dict
    date: str
    generated_sql: Annotated[list, operator.add]
    agent_type: str

#SQL Agent State
class SQLAGENTSTATE(TypedDict):
    prompt: str
    session_id: str
    search_terms: str
    email: str
    messages: Annotated[list, add_messages]
    db_schema: Annotated[list, operator.add]
    generated_sql: Annotated[list, operator.add]
    query_results: Annotated[list, operator.add]
    agent_type: str
    file: str
    date: str

#Visualization Agent State
class VIZULIZATIONAGENTSTATE(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


