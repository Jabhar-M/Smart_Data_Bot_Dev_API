import asyncio
import sys
import tempfile
import os

async def execute_python_code(code, timeout=30):
    """
    Execute Python code asynchronously with proper timeout handling.
    
    Args:
        code (str): Python code to execute
        timeout (int): Maximum execution time in seconds (default: 30)
    
    Returns:
        str: Output from code execution or error message
    """
    temp_file = None
    try:
        # Create a temporary file for better error handling and complex code
        with tempfile.NamedTemporaryFile(mode='w', suffix='.py', delete=False, encoding='utf-8') as f:
            f.write(code)
            temp_file = f.name
        
        # Create subprocess asynchronously
        process = await asyncio.create_subprocess_exec(
            sys.executable, temp_file,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        
        try:
            # Wait for process with timeout
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), 
                timeout=timeout
            )
        except asyncio.TimeoutError:
            # Kill process if it times out
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            return f"Error: Code execution timed out after {timeout} seconds"
        
        # Return results based on exit code
        if process.returncode == 0:
            output = stdout.decode('utf-8')
            return output if output.strip() else "Code executed successfully (no output)"
        else:
            error_output = stderr.decode('utf-8')
            return f"Error executing code: {error_output}"
            
    except Exception as e:
        return f"Error executing code: {str(e)}"
    finally:
        # Cleanup temporary file
        if temp_file and os.path.exists(temp_file):
            try:
                os.unlink(temp_file)
            except Exception:
                pass  # Ignore cleanup errors