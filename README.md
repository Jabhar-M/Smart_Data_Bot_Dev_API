# Smart Data Bot Dev AI API

This project is an AI Agent-based FastAPI server.

## Setup Guide (Windows)

### 1. UV Installation Guide

#### Step 1: Open PowerShell in Administrator Mode
Run the following command in PowerShell (ensure you're in Administrator mode):

```
$powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

#### Step 2: Restart Your Computer
After the installation completes, restart your computer.

#### Step 3: Create a Virtual Environment Using UV

1. Create the virtual environment:
   ```
   uv venv .venv
   ```
2. Activate the virtual environment:
   ```
   .venv\Scripts\activate
   ```
3. Install required packages:
   ```
   uv pip install -r pyproject.toml
   ```

### 2. Reload the Code
After installing dependencies, reload VS Code using `Developer: Reload Window` (Ctrl+Shift+P > type `reload window`).

### 3. Run the FastAPI Server

You have two options to start the server:

#### Option 1: Using the Terminal
Start the server with:
```
uvicorn app.main:app --reload --port 8001
```
#### Option 2: Using VS Code Debugger (Recommended)
After completing the setup, you can simply **press `F5` in VS Code** to launch the FastAPI server in debug mode.  
This uses the pre-configured `.vscode/launch.json` to:
- Start the server with hot-reload
- Load environment variables from `.env`
- Enable breakpoints and debugging features

**No need to run any terminal command—just press `F5`!**

### 4. Access the API

Open your browser and go to:

[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

This will open the interactive Swagger UI for the API.

---

For any issues, please check the logs or raise an issue in the repository.
