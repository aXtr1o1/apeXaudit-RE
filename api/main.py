"""
FastAPI application main file.
"""

import logging
from pathlib import Path
from typing import Dict, Any

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from .schemas import TranscriptionResponse
from .transcription import transcribe_audio
from .scoring import score_transcript
from .reporting import generate_report

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Audio Transcription and Review API")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify allowed origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Audio Transcription and Review API",
        "version": "1.0.0",
        "endpoints": {
            "transcribe": "/transcribe-audio",
            "score": "/score-transcript",
            "report": "/generate-report"
        }
    }


@app.post("/transcribe-audio", response_model=TranscriptionResponse)
async def transcribe_audio_endpoint(file: UploadFile = File(...)):
    """
    Transcribe audio file endpoint.
    
    Accepts an audio file and returns transcription with speaker-wise segments and timing.
    """
    logger.info(f"Received transcription request for file: {file.filename}")
    
    # Create temporary directory for uploaded files
    tmp_dir = Path(".tmp_audio")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    
    # Save uploaded file temporarily
    audio_path = tmp_dir / file.filename
    
    try:
        # Save uploaded file
        with open(audio_path, "wb") as f:
            content = await file.read()
            f.write(content)
        
        logger.info(f"Saved uploaded file to: {audio_path}")
        
        # Transcribe audio
        transcription_result = await transcribe_audio(audio_path)
        
        logger.info(f"Transcription completed for {file.filename}")
        logger.info(f"Found {len(transcription_result['speaker_segments'])} speaker segments")
        
        # Return transcription response
        return JSONResponse(content=transcription_result)
        
    except ValueError as e:
        logger.error(f"Transcription error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing audio file {file.filename}: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Error processing audio file: {str(e)}"
        )
    finally:
        # Clean up temporary file
        try:
            if audio_path.exists():
                audio_path.unlink()
                logger.info(f"Cleaned up temporary file: {audio_path}")
        except Exception as e:
            logger.warning(f"Could not clean up temporary file: {e}")


@app.post("/score-transcript")
async def score_transcript_endpoint(transcript_data: Dict[str, Any]):
    """
    Score transcript endpoint using OpenAI.
    
    Accepts transcript data and returns scoring results with yes/no/na responses
    converted to scores based on the Empire rubric.
    
    Expected input:
    {
        "transcription": "Full transcript text...",
        "speaker_segments": [...] (optional)
    }
    """
    logger.info("Received score transcript request")
    
    try:
        score_result = score_transcript(transcript_data)
        return JSONResponse(content=score_result)
    except ValueError as e:
        logger.error(f"Validation error: {str(e)}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error scoring transcript: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Error scoring transcript: {str(e)}"
        )


@app.post("/generate-report")
async def generate_report_endpoint(
    transcript_data: Dict[str, Any],
    score_data: Dict[str, Any]
):
    """
    Generate report endpoint (dummy - to be implemented later).
    
    Accepts transcript and score data and returns a report.
    """
    logger.info("Received generate report request")
    
    try:
        report_result = generate_report(transcript_data, score_data)
        return JSONResponse(content=report_result)
    except Exception as e:
        logger.error(f"Error generating report: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"Error generating report: {str(e)}"
        )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
