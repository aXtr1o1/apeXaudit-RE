"""
FastAPI application main file.
"""

import asyncio
import json
import logging
import uuid
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from .call_analysis_pipeline import run_full_pipeline
from .config import OPENAI_BASE_URL, OPENAI_MODEL
from .database import extract_agent_name, save_full_pipeline_result
from .schemas import TranscriptionResponse
from .transcription import transcribe_audio
from .transcription_stream import stream_transcribe_audio

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

LLM_HOST = urlparse(OPENAI_BASE_URL).netloc
logger.info("LLM endpoint: %s | model: %s", LLM_HOST, OPENAI_MODEL)

app = FastAPI(title="Audio Transcription and Review API")

# CORS — allow all origins in development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─────────────────────────────────────────────────────────────────────────────
# Error handlers
# ─────────────────────────────────────────────────────────────────────────────

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Handle request validation errors with better logging."""
    logger.error("Request validation error: %s", exc.errors())
    logger.error("Request content type: %s", request.headers.get("content-type", "Not set"))
    return JSONResponse(
        status_code=400,
        content={"detail": str(exc), "errors": exc.errors()},
    )


# ─────────────────────────────────────────────────────────────────────────────
# Root
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    """Lists all available endpoints."""
    return {
        "message": "Audio Transcription and Review API",
        "version": "1.0.0",
        "llm": {"host": LLM_HOST, "model": OPENAI_MODEL},
        "endpoints": {
            "transcribe":              "/transcribe-audio",
            "transcribe_stream":       "/transcribe-audio-stream",
            "analyze_call":            "/analyze-call",
            "report_and_score_stream": "/report-and-score-stream",
            "score":                   "/score-transcript",
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _sse_message(event: str, data: Dict[str, Any]) -> str:
    """Format one SSE frame."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _tmp_path(filename: str) -> Path:
    """Return a path inside .tmp_audio/, creating the directory if needed."""
    tmp = Path(".tmp_audio")
    tmp.mkdir(parents=True, exist_ok=True)
    return tmp / filename


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 1 — Transcription only (sync)
# ─────────────────────────────────────────────────────────────────────────────

@app.post("/transcribe-audio")
async def transcribe_audio_endpoint(
    request: Request,
    file: UploadFile = File(...),
):
    """
    Transcribe an audio file via .
    Returns the full transcript text plus speaker-wise segments with timestamps.
    No scoring or analysis — transcription only.
    """
    logger.info("Transcribe request — content-type: %s", request.headers.get("content-type"))

    filename   = file.filename or f"audio_{uuid.uuid4().hex[:8]}"
    audio_path = _tmp_path(filename)

    try:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        audio_path.write_bytes(content)
        logger.info("Saved %d bytes → %s", len(content), audio_path)

        result = await transcribe_audio(audio_path)
        logger.info(
            "Transcription done — %d segments",
            len(result.get("speaker_segments", [])),
        )
        return JSONResponse(content=result)

    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Transcription error for %s", filename)
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        if audio_path.exists():
            audio_path.unlink()


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 2 — Transcription only (streaming SSE)
# ─────────────────────────────────────────────────────────────────────────────

@app.post("/transcribe-audio-stream")
async def transcribe_audio_stream_endpoint(file: UploadFile = File(...)):
    """
    Streaming transcription via  REST async API.

    Uses the async STT API (stt-async-v3) which handles full-length
    pre-recorded files reliably.  The WebSocket RT API is designed for
    live microphone input and truncates long files.

    SSE events:
        transcript_token    → progress message while  processes
        transcript_complete → final transcript + all segments
        error               → something went wrong
    """
    filename   = file.filename or f"audio_{uuid.uuid4().hex[:8]}"
    audio_path = _tmp_path(filename)

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    audio_path.write_bytes(content)

    async def event_generator():
        try:
            # Yield an initial progress message so the UI knows we're working
            yield _sse_message(
                "transcript_token",
                {"tokens": [{"text": "Processing full high-fidelity transcription (might take 10-20 seconds)... "}]},
            )

            # transcribe_audio is an `async def` but runs synchronous
            # requests internally (upload, poll, fetch).  Run it in a
            # separate thread with its own event loop to avoid blocking.
            def run_sync():
                new_loop = asyncio.new_event_loop()
                asyncio.set_event_loop(new_loop)
                return new_loop.run_until_complete(transcribe_audio(audio_path))

            result = await asyncio.to_thread(run_sync)
            result["event"] = "transcript_complete"

            yield _sse_message("transcript_complete", result)
        except Exception as exc:
            logger.exception("Transcribe stream error")
            yield _sse_message("error", {"message": str(exc)})
        finally:
            try:
                if audio_path.exists():
                    audio_path.unlink()
            except Exception:
                pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 3 — Full pipeline (sync)
# ─────────────────────────────────────────────────────────────────────────────

@app.post("/analyze-call")
async def analyze_call_endpoint(
    request: Request,
    file: UploadFile = File(...),
):
    """
    Full call analysis pipeline — single blocking response.

    Flow:
        1. Transcribe via  → speaker segments + timestamps
        2. run_full_pipeline():
               - align emotions to segments (disabled/neutral)
               - tag segments: start / mid / close
               - OpenAI analysis: soft skills + stage summaries +
                 failure moments + emotional insights
               - compute agent score (per-skill + weighted overall)
               - build final report
        3. score_transcript_main() → granular rubric scoring + engagement curve
        4. generate_report() → qualitative summaries for PDF/Excel export
        5. classify_lead() → HOT / WARM / COLD lead classification
        6. Extract agent name → get or create agent in DB
        7. Save all results to Supabase
        8. Return full result
    """
    filename   = file.filename or f"audio_{uuid.uuid4().hex[:8]}"
    audio_path = _tmp_path(filename)
    logger.info("Analyze call — file: %s", filename)

    try:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        audio_path.write_bytes(content)
        logger.info("Saved %d bytes → %s", len(content), audio_path)

        # ── Step 1: Transcription ──────────────────────────────────────────
        transcription_result = await transcribe_audio(audio_path)
        segments             = transcription_result.get("speaker_segments", [])
        transcription_text   = transcription_result.get("transcription", "")
        duration             = transcription_result.get("duration", 0.0)

        if not segments:
            raise HTTPException(
                status_code=422,
                detail="Transcription returned no segments — cannot run analysis.",
            )
        logger.info("Transcription done — %d segments", len(segments))

        # ── Step 2: Full pipeline (emotion + stage + OpenAI) ──────────────
        result = await asyncio.to_thread(run_full_pipeline, segments, audio_path)
        logger.info(
            "Pipeline done — score: %d/100 (%s)",
            result["report"]["agent_score"]["overall_score"],
            result["report"]["agent_score"]["overall_grade"],
        )

        # ── Step 3: Granular rubric scoring + engagement curve ─────────────
        score_data: Optional[Dict[str, Any]] = None
        try:
            from .scoring_v2 import score_transcript_main
            logger.info("Running rubric scoring (v2)...")
            score_data = await asyncio.to_thread(
                score_transcript_main,
                {
                    "transcription":    transcription_text,
                    "speaker_segments": segments,
                },
            )
            result["score_data"] = score_data
            logger.info(
                "Rubric scoring done — %s/%s (%.1f%%)",
                score_data.get("total_score"),
                score_data.get("total_points"),
                score_data.get("percentage", 0),
            )
        except Exception as score_exc:
            logger.warning("Rubric scoring failed (non-fatal): %s", score_exc)

        # ── Step 4: Qualitative report (summaries for PDF/Excel export) ────
        try:
            from .reporting import generate_report
            logger.info("Generating qualitative report...")
            transcript_data = {
                "transcription":    transcription_text,
                "speaker_segments": segments,
            }
            qualitative_report = await asyncio.to_thread(
                generate_report,
                transcript_data,
                score_data or result["report"],
            )
            result["qualitative_report"] = qualitative_report
            logger.info("Qualitative report generated successfully.")
        except Exception as report_exc:
            logger.warning("Qualitative report generation failed (non-fatal): %s", report_exc)
            result["qualitative_report"] = None

        # ── Step 5: Lead heat classification ──────────────────────────────
        try:
            from .lead_classification import classify_lead
            logger.info("Classifying lead...")
            lead_classification = classify_lead(
                pipeline_result=result,
                score_data=score_data,
                transcription=transcription_text,
            )
            result["lead_classification"] = lead_classification
            logger.info(
                "Lead classified: %s (score: %d/100)",
                lead_classification["classification"],
                lead_classification["score"],
            )
        except Exception as lead_exc:
            logger.warning("Lead classification failed (non-fatal): %s", lead_exc)
            result["lead_classification"] = None

        # ── Step 6: Extract agent name ─────────────────────────────────────
        agent_name: Optional[str] = extract_agent_name(transcription_text)
        if agent_name:
            logger.info("Agent name extracted: '%s'", agent_name)
        else:
            logger.info("Agent name could not be extracted — call saved without agent link.")

        # ── Step 7: Save to Supabase ───────────────────────────────────────
        call_id: Optional[str] = None
        try:
            call_id = await asyncio.to_thread(
                save_full_pipeline_result,
                filename,
                duration,
                transcription_text,
                result,
                agent_name,
            )
            logger.info("Saved to Supabase — call_id: %s", call_id)
        except Exception as db_exc:
            logger.error("Supabase save failed for %s: %s", filename, db_exc)
            logger.error("Supabase error type: %s", type(db_exc).__name__)
            logger.error("Supabase error detail: %s", str(db_exc))
                # ── Step 8: Generate and upload PDF + Excel reports ───────────────
        try:
            from .export_report import generate_and_upload_reports
            logger.info("Generating audit reports...")
            report_urls = await asyncio.to_thread(
                generate_and_upload_reports, call_id
            )
            result["pdf_url"]   = report_urls.get("pdf_url")
            result["excel_url"] = report_urls.get("excel_url")
            logger.info("Reports uploaded — PDF: %s", report_urls.get("pdf_url"))
        except Exception as export_exc:
            logger.warning("Report export failed (non-fatal): %s", export_exc)
            result["pdf_url"]   = None
            result["excel_url"] = None

        result["call_id"] = call_id
        return JSONResponse(content=result)

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Error in /analyze-call for %s", filename)
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        if audio_path.exists():
            audio_path.unlink()
            logger.info("Cleaned up tmp file: %s", audio_path)


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 4 — Report + score stream (existing flow)
# ─────────────────────────────────────────────────────────────────────────────

@app.post("/report-and-score-stream")
async def report_and_score_stream_endpoint(transcript_data: Dict[str, Any]):
    """
    Takes an already-transcribed call and streams report + scoring.

    Flow:
        1. Stream report text token by token (report_token events)
        2. Send report_complete with full summaries
        3. Run scoring (blocking) → send score_complete

    Expected input:
    {
        "transcription":    "Full transcript text...",
        "speaker_segments": [...] (optional)
    }
    """
    transcription = transcript_data.get("transcription", "").strip()
    if not transcription:
        raise HTTPException(status_code=400, detail="Transcript is empty.")

    async def event_generator():
        try:
            from .reporting import generate_report_stream
            from .scoring_v2 import score_transcript_main

            # 1) Stream report first
            report_complete_payload: Optional[Dict[str, Any]] = None
            for item in generate_report_stream(transcript_data, score_data=None):
                if "chunk" in item:
                    yield _sse_message("report_token", item)
                elif "complete" in item:
                    report_complete_payload = item["complete"]
                    yield _sse_message("report_complete", report_complete_payload)

            # 2) Run scoring in thread
            score_result = await asyncio.to_thread(
                score_transcript_main,
                {
                    "transcription":    transcript_data.get("transcription", ""),
                    "speaker_segments": transcript_data.get("speaker_segments", []),
                    "version":          "v2",
                },
            )

            agent_summary = (
                (report_complete_payload or {})
                .get("summaries", {})
                .get("agent_summary")
            )
            score_result["logic_trace"] = {
                "agent_summary":      agent_summary,
                "engagement_summary": (
                    (score_result.get("engagement_curve") or {}).get("engagement_summary")
                ),
            }
            yield _sse_message("score_complete", score_result)

        except Exception as exc:
            logger.exception("Report and score stream error")
            yield _sse_message("error", {"message": str(exc)})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 5 — Score transcript only
# ─────────────────────────────────────────────────────────────────────────────

@app.post("/score-transcript")
async def score_transcript_endpoint(transcript_data: Dict[str, Any]):
    """
    Score a transcript against the rubric using OpenAI.

    No audio required — works on already-transcribed text.

    Expected input:
    {
        "transcription":    "Full transcript text...",
        "speaker_segments": [...] (optional),
        "version":          "v2" (optional, defaults to v2)
    }
    """
    version = transcript_data.get("version", "v2").lower()
    logger.info("Score transcript request (version: %s)", version)

    try:
        from .scoring_v2 import score_transcript_main
        return JSONResponse(content=score_transcript_main(transcript_data))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error("Scoring error: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))

@app.post("/export-report/{call_id}")
async def export_report_endpoint(call_id: str):
    """
    Generate PDF + Excel audit pack for a call and upload to Supabase Storage.
    Returns download URLs. Frontend shows these as download buttons.
    """
    try:
        from .export_report import generate_and_upload_reports
        urls = await asyncio.to_thread(generate_and_upload_reports, call_id)
        return JSONResponse(content=urls)
    except Exception as exc:
        logger.exception("Export failed for call %s", call_id)
        raise HTTPException(status_code=500, detail=str(exc))
# ─────────────────────────────────────────────────────────────────────────────
# Entrypoint
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)