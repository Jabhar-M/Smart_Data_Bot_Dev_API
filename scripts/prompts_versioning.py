"""
This script is used to push the prompt templates to LangChain Hub.
1. Langsmith - https://docs.smith.langchain.com/prompt_engineering/how_to_guides/manage_prompts_programatically

"""

from app.agent_infrastructure.prompt_templates.templates import (
    PRI_agent_system_prompt,
    SQLGenerator_prompt
)
from app.core.config import settings
from langchain import hub as prompts
from langchain_core.prompts import ChatPromptTemplate

test_contact = {}
test_date = '2025-01-01'
test_limit = 5
test_topk_table_schema = {}
test_example_queries = {}
PRI_agent_system_prompt_template = PRI_agent_system_prompt(
    contact_information=test_contact,
    date=test_date
)

response_data_limit = 10000
SQLGenerator_prompt_template = SQLGenerator_prompt(
    date=test_date,
    table_schemas=test_topk_table_schema,
    top_k_sql=test_example_queries,
    regular_limit=response_data_limit,
    vector_limit=100
)

# Versioning the prompts
def push_pri_agent_system_prompt():
    """
    Push the prompt to LangChain Hub
    """
    try:
        prompt = ChatPromptTemplate.from_template(PRI_agent_system_prompt_template[0]["content"])
        url = prompts.push("pri-agent-system-prompt",
            prompt,
            tags=[settings.ENVIRONMENT]
            )
        print(f"Prompt pushed to LangChain Hub: {url}")
    except Exception as e:
        if "Nothing to commit: prompt has not changed since latest commit" in str(e):
            print("PRI Agent prompt - No changes detected: prompt has not changed since the last commit.")
        else:
            print(f"PRI Agent prompt - Error pushing prompt to LangChain Hub: {e}")
        pass

def push_sql_generator_prompt():
    """
    Push the prompt to LangChain Hub
    """
    try:
        prompt = ChatPromptTemplate.from_template(SQLGenerator_prompt_template[0]["content"])
        url = prompts.push(
            "sql-generator-prompt",
            prompt,
            tags=[settings.ENVIRONMENT]
            )
        print(f"Prompt pushed to LangChain Hub: {url}")
    except Exception as e:
        if "Nothing to commit: prompt has not changed since latest commit" in str(e):
            print("SQL Generator prompt - No changes detected: prompt has not changed since the last commit.")
        else:
            print(f"SQL Generator prompt - Error pushing prompt to LangChain Hub: {e}")
        pass

if __name__ == "__main__":
    push_pri_agent_system_prompt()
    push_sql_generator_prompt()
