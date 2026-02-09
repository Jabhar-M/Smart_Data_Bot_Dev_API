
# Third-party imports
from fastapi import APIRouter, HTTPException, File, UploadFile, Depends

# Local application imports
from app.agent_infrastructure.infrastructure.llm_clients import gpt_4o_transcribe
from app.core.security import verify_token
from app.core.logging import logger

# Standard library imports
import os

router = APIRouter()

@router.post("/transcription", dependencies=[Depends(verify_token)])
async def transcription(id: str, file: UploadFile = File(...)):
    """
    Transcribe an uploaded audio file using GPT-4o transcribe model.
    
    Args:
        id: Unique identifier for the transcription request
        file: Uploaded audio file to transcribe
        
    Returns:
        Dict containing the request ID and generated transcript text
        
    Raises:
        HTTPException: 500 if transcription fails or encounters an error
    """
    os.makedirs("temp_files", exist_ok=True)
    file_location = f"temp_files/{file.filename}"
    audio_file = None
    try:
        with open(file_location, "wb") as f:
            f.write(await file.read())

        with open(file_location, "rb") as audio_file:
            transcript = gpt_4o_transcribe.audio.transcriptions.create(
                model="gpt-4o-transcribe",
                file=audio_file,
                response_format="text",
                prompt="The following is a transcription of an audio file. Please transcribe the content accurately. Note: Mostly the audio file contains English language. If there are other languages, please identify and transcribe them accordingly.",
                temperature=0.0
        )
        logger.info(f"Enpoint-'/transcription', Transcription completed for file ID: {id}")
        return {"id": id, "transcript": transcript}
    except Exception as e:
        logger.error(f"Error during transcription for file ID {id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Error during transcription: {str(e)}")
    finally:
        if os.path.exists(file_location):
            try:
                os.remove(file_location)
            except Exception:
                pass

