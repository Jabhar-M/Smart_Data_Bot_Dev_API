# Third-party imports
from langchain_core.tools import tool

# Local application imports
from app.agent_infrastructure.infrastructure.llm_clients import gemini_2o_flash
from app.schemas.langraph_tool_states import WebSearchToolInput
from app.utils.python_exec import execute_python_code
from app.agent_infrastructure.tools.utils import cleanup_image, upload_image_to_blob

# Standard library imports
from datetime import datetime
import os


@tool(
    name_or_callable="web_search",
    description="A tool for searching the web to find relevant information for Python Plotly visualization code generation. In case of syntax error in the generated code, use this tool to find the correct syntax.",
    args_schema=WebSearchToolInput,
)
async def web_search(
    search_term: str,
):
    """Handle WebSearch tool processing."""
    try:
        preprocessed_messages = [{"role": "user", "content": f"Perform a web search for the following query and provide concise, relevant information that can assist in generating accurate Plotly visualization code. Focus on finding code snippets, usage examples, and best practices related to Plotly. Query: {search_term}"}]
        response = await gemini_2o_flash.ainvoke(
            preprocessed_messages,
            tools=[{"google_search": {}}],
        )
        return response.content
    except Exception as search_error:
        return "Web search service is currently unavailable. Please try again later. " + str(search_error),



@tool(
    name_or_callable="python_shell",
    description="A Python shell tool that executes Python code, including Plotly code, in a secure environment. Input should be valid Python code. The code will be executed asynchronously, and return the generated image. If errors occur, they will be handled appropriately.",
)
async def python_shell(
    code: str,
):
    try:

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        image_name = f"chart_{timestamp}.png"
        default_image_name = "plotly.png"
        output_plotly = await execute_python_code(code)
        if os.path.exists(default_image_name):
            with open(default_image_name, "rb") as image_file:
                image_data = image_file.read()
            image_url = await upload_image_to_blob(image_data, image_name)

            if image_url:
                response = f"Report generated successfully and uploaded to blob storage. The URL returned to the user: {image_url}"
            else:
                response = "Failed to upload the report image to Azure Blob Storage."
        else:
            response = f"Failed to generate a report. No output file was created by Plotly. {output_plotly}"
        return response
    except Exception as e:
        return f"An error occurred while executing the Plotly code: {str(e)}"
    finally:
        cleanup_image(default_image_name)
    