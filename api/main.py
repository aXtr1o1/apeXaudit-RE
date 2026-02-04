"""
FastAPI application main file.
"""

import asyncio
import json
import logging
import uuid
from pathlib import Path
from typing import Dict, Any

from fastapi import FastAPI, UploadFile, File, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError

from .schemas import TranscriptionResponse
from .transcription import transcribe_audio
from .transcription_stream import stream_transcribe_audio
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


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Handle request validation errors with better logging."""
    logger.error(f"Request validation error: {exc.errors()}")
    logger.error(f"Request headers: {dict(request.headers)}")
    logger.error(f"Request content type: {request.headers.get('content-type', 'Not set')}")
    return JSONResponse(
        status_code=400,
        content={"detail": str(exc), "errors": exc.errors()}
    )


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Audio Transcription and Review API",
        "version": "1.0.0",
        "endpoints": {
            "transcribe": "/transcribe-audio",
            "transcribe_stream": "/transcribe-audio-stream",
            "report_and_score_stream": "/report-and-score-stream",
            "score": "/score-transcript",
            "report": "/generate-report"
        }
    }


def _sse_message(event: str, data: Dict[str, Any]) -> str:
    """Format one SSE message (event + data line)."""
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


@app.post("/transcribe-audio-stream")
async def transcribe_audio_stream_endpoint(file: UploadFile = File(...)):
    """
    Streaming transcription only. Upload audio → transcription starts automatically.
    Returns SSE: transcript_token (live), transcript_complete (final transcript + segments).
    """
    filename = file.filename or f"audio_{uuid.uuid4().hex[:8]}"
    logger.info(f"Transcribe stream request for file: {filename}")

    if file is None:
        raise HTTPException(status_code=400, detail="No file provided")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    tmp_dir = Path(".tmp_audio")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    audio_path = tmp_dir / filename
    with open(audio_path, "wb") as f:
        f.write(content)

    async def event_generator():
        try:
            async for ev in stream_transcribe_audio(audio_path):
                event_type = ev.get("event", "transcript_complete")
                # UI expects transcript_token (not "token") for live updates
                if event_type == "token":
                    event_type = "transcript_token"
                yield _sse_message(event_type, ev)
        except Exception as e:
            logger.exception("Transcribe stream error")
            yield _sse_message("error", {"message": str(e)})
        finally:
            try:
                if audio_path.exists():
                    audio_path.unlink()
            except Exception:
                pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/report-and-score-stream")
async def report_and_score_stream_endpoint(transcript_data: Dict[str, Any]):
    """
    Triggered by button: stream REPORT first (text-only), then run AI scoring.
    Report streams as report_token, then report_complete. After that, scoring runs and score_complete is sent.
    (Scoring is heavier; report can be generated from transcript-only and should feel instant/streamy.)
    """
    logger.info("Report and score stream request")

    transcription = transcript_data.get("transcription", "").strip()
    if not transcription:
        raise HTTPException(status_code=400, detail="Transcript is empty")

    async def event_generator():
        try:
            from .scoring_v2 import score_transcript_main
            from .reporting import generate_report_stream

            # 1) Stream report first (transcript-only)
            report_complete_payload: Dict[str, Any] | None = None
            for item in generate_report_stream(transcript_data, score_data=None):
                if "chunk" in item:
                    yield _sse_message("report_token", item)
                elif "complete" in item:
                    report_complete_payload = item["complete"]
                    yield _sse_message("report_complete", report_complete_payload)

            # 2) Run scoring (blocking) in thread after report
            score_result = await asyncio.to_thread(
                score_transcript_main,
                {
                    "transcription": transcript_data.get("transcription", ""),
                    "speaker_segments": transcript_data.get("speaker_segments", []),
                    "version": "v2",
                },
            )

            # Include agent_summary inside a logic trace for better transparency.
            agent_summary = (
                (report_complete_payload or {})
                .get("summaries", {})
                .get("agent_summary")
            )
            score_result["logic_trace"] = {
                "agent_summary": agent_summary,
                "engagement_summary": (score_result.get("engagement_curve") or {}).get("engagement_summary"),
            }
            yield _sse_message("score_complete", score_result)
        except Exception as e:
            logger.exception("Report and score stream error")
            yield _sse_message("error", {"message": str(e)})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/transcribe-audio")
async def transcribe_audio_endpoint(
    request: Request,
    file: UploadFile = File(...)
):
    """
    Transcribe audio file endpoint.
    
    Accepts an audio file and returns transcription with speaker-wise segments and timing.
    """
    # Log request details for debugging
    logger.info(f"Request method: {request.method}")
    logger.info(f"Request content-type: {request.headers.get('content-type', 'Not set')}")
    
    filename = file.filename or f"audio_{uuid.uuid4().hex[:8]}"
    logger.info(f"Received transcription request for file: {filename}")
    logger.info(f"File content type: {file.content_type}")
    logger.info(f"File size: {file.size if hasattr(file, 'size') else 'Unknown'}")
    
    # Validate file was received
    if file is None:
        logger.error("No file received in request")
        raise HTTPException(status_code=400, detail="No file provided in request")
    
    # Create temporary directory for uploaded files
    tmp_dir = Path(".tmp_audio")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    
    # Save uploaded file temporarily - ensure safe filename
    audio_path = tmp_dir / filename
    
    try:
        # Read file content first
        content = await file.read()
        if not content:
            logger.error("Uploaded file is empty")
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        
        logger.info(f"Received file content: {len(content)} bytes")
        
        # Save uploaded file
        with open(audio_path, "wb") as f:
            f.write(content)
        
        logger.info(f"Saved uploaded file to: {audio_path} (size: {len(content)} bytes)")
        
        # Transcribe audio
        transcription_result = await transcribe_audio(audio_path)
        
        logger.info(f"Transcription completed for {filename}")
        logger.info(f"Found {len(transcription_result.get('speaker_segments', []))} speaker segments")
        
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
    
    Supports both V1 (binary yes/no/na) and V2 (granular 0-max scoring).
    
    Expected input:
    {
        "transcription": "Full transcript text...",
        "speaker_segments": [...] (optional),
        "version": "v1" or "v2" (optional, defaults to "v1")
    }
    """
    version = transcript_data.get("version", "v2").lower()
    logger.info(f"Received score transcript request (version: {version})")
    
    try:
        if version == "v2":
            # Use V2 scoring system
            from .scoring_v2 import score_transcript_main
            score_result = score_transcript_main(transcript_data)
        else:
            # Use V1 scoring system (default)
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
