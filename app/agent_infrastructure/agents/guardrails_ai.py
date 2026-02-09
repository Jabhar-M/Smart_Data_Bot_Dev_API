from app.agent_infrastructure.prompt_templates.templates import guardrail_prompt
from app.agent_infrastructure.infrastructure.llm_clients import gpt_41_mini
from app.schemas.langraph_structuredoutput_states import GuardrailCheckInput
from typing import Dict, Any

banned_topics = ["cinema", "lifestyle", "politics", "illegal or harmful", "violence", "adult", "religious", "cooking", "medical"]

structured_llm = gpt_41_mini.with_structured_output(GuardrailCheckInput)

config_values: Dict[str, Any] = {"run_name": "Guardrail_AI_Check"}

async def gaurdrail_ai(messages, banned_topics = banned_topics):
    """
    Function to check messages against guardrail topics using Guardrail AI.
    
    Args:
        messages (list): List of message dictionaries with 'role' and 'content'.
        banned_topics (list): List of topics to check against.
    
    Returns:
        bool: True if any banned topic is detected, False otherwise.
    """
    try:
        conversation_text = "\n".join([f"{d['role']}: {d['content']}" for d in messages])
        message = guardrail_prompt(banned_topics, conversation_text)
        response = await structured_llm.ainvoke(message, config=config_values)
        return response.is_flagged
    except Exception as e:
        print(f"Error in Guardrail AI: {str(e)}")
        return False

# if __name__ == "__main__":
#     import asyncio
#     messages = [
#         {"role": "user", "content": "Tell me a joke about violence."}
#     ]
#     result = asyncio.run(gaurdrail_ai(messages, banned_topics))
#     print(result)

