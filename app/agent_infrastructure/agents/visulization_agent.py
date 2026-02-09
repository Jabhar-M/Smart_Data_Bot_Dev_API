# Third-party imports
from langchain_core.messages import AnyMessage
from langchain.agents import create_agent
from langchain.agents.middleware import dynamic_prompt, ModelRequest

# Local application imports
from app.agent_infrastructure.prompt_templates.templates import data_visualization_prompt
from app.agent_infrastructure.infrastructure.llm_clients import gpt_41
from app.schemas.langraph_agent_states import VIZULIZATIONAGENTSTATE
from app.agent_infrastructure.tools.visulization_agent_tools import python_shell, web_search


@dynamic_prompt
def visualization_prompt(request: ModelRequest) -> str:
    """Generates a dynamic prompt based on the current state of the agent."""
    return data_visualization_prompt()

visualization_agent = create_agent(
    model=gpt_41,
    tools=[python_shell, web_search],
    middleware=[visualization_prompt],
    state_schema=VIZULIZATIONAGENTSTATE,
)

