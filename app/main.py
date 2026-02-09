# Standard library imports
import traceback
from contextlib import asynccontextmanager

# Third-party imports
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

# Local application imports
from app.core.config import settings
from app.api.v1.router import api_router
from app.core.logging import logger
from app.db.client import Database


@asynccontextmanager
async def lifespan(app: FastAPI):
    await Database.init()
    yield
    await Database.close()

app = FastAPI(
    title=settings.PROJECT_NAME,
    description=settings.PROJECT_DESCRIPTION,
    summary=settings.PROJECT_SUMMARY,
    version=settings.PROJECT_VERSION,
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=settings.CORS_ALLOW_METHODS,
    allow_headers=settings.CORS_ALLOW_HEADERS,
)

app.include_router(api_router, prefix="/api")

@app.get("/")
def read_root():
    logger.info("Root endpoint accessed")
    return {"message": "Welcome to the PRI Globals application!"}

@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    error_message = "An unexpected error occurred."
    logger.error(f"Exception: {str(exc)} | Path: {request.url.path}")
    logger.error(traceback.format_exc()) 

    return JSONResponse(
        status_code=500,
        content={"message": error_message},
    )
