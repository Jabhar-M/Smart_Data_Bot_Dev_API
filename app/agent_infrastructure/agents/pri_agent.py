

# Third-party imports
from langchain.agents import create_agent
from langchain.agents.middleware import dynamic_prompt, ModelRequest


# Local application imports
from app.agent_infrastructure.prompt_templates.templates import PRI_agent_system_prompt
from app.agent_infrastructure.infrastructure.llm_clients import gpt_41
from app.agent_infrastructure.agents.agent_utils import DataHub_tool, visualization_tool
from app.schemas.langraph_agent_states import PRIAGENTSTATE

@dynamic_prompt
def PRI_agent_prompt(request: ModelRequest) -> str:
    user_info = request.state.get("user_info")
    date = request.state.get("date")
    return PRI_agent_system_prompt(user_info, date)

pri_agent = create_agent(
    model=gpt_41,
    tools=[DataHub_tool, visualization_tool],
    middleware=[PRI_agent_prompt],
    state_schema=PRIAGENTSTATE
)