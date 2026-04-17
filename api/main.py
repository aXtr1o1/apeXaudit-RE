"""
FastAPI application main file.
"""

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from .call_analysis_pipeline import run_full_pipeline
from .database import extract_agent_name, save_full_pipeline_result, save_scoring_result
from .schemas import TranscriptionResponse
from .transcription import transcribe_audio
from .transcription_stream import stream_transcribe_audio
from .reporting import generate_report
from .scoring_v2 import score_transcript_main
from .central_dashboard import router as central_router, build_central_cache
from .dashboard import router as dashboard_router, build_cache
# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Lifespan — replaces deprecated @app.on_event("startup")
# ─────────────────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        # get_running_loop() is correct inside an async context (Python 3.10+)
        # get_event_loop() is deprecated and raises DeprecationWarning / fails in 3.12
        loop = asyncio.get_running_loop()

        # Build both caches in background thread pool so startup is non-blocking
        loop.run_in_executor(None, build_cache)
        loop.run_in_executor(None, build_central_cache)

        logger.info("All dashboard caches triggered on startup.")

    except Exception as e:
        logger.warning("Cache build failed (non-fatal): %s", e)

    yield


app = FastAPI(title="Audio Transcription and Review API", lifespan=lifespan)

# CORS must be registered BEFORE routers — middleware added after routes
# may not wrap those routes correctly, causing preflight failures from the frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(central_router)
app.include_router(dashboard_router)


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


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch-all for any unhandled exceptions — prevents raw 500s leaking internals."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# ─────────────────────────────────────────────────────────────────────────────
# Root
# ─────────────────────────────────────────────────────────────────────────────

@app.get(
    "/",
    responses={
        200: {"description": "API info and available endpoints returned successfully"},
    },
)
async def root():
    """Lists all available endpoints."""
    return {
        "message": "Audio Transcription and Review API",
        "version": "1.0.0",
        "endpoints": {
            "transcribe":              "/transcribe-audio",
            "transcribe_stream":       "/transcribe-audio-stream",
            "analyze_call":            "/analyze-call",
            "report_and_score_stream": "/report-and-score-stream",
            "score":                   "/score-transcript",
            "export_report":           "/export-report/{call_id}",
            "dashboard":               "/dashboard/central",
            "dashboard_legacy":        "/dashboard/overview",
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

@app.post(
    "/transcribe-audio",
    responses={
        200: {"description": "Transcription completed — returns transcript text and speaker segments"},
        400: {"description": "Bad request — uploaded file is empty or audio is invalid"},
        500: {"description": "Internal transcription error — Soniox or server failure"},
    },
)
async def transcribe_audio_endpoint(
    request: Request,
    file: UploadFile = File(...),
):
    """
    Transcribe an audio file via Soniox.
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

    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid audio file: {exc}")
    except Exception as exc:
        logger.exception("Transcription error for %s", filename)
        raise HTTPException(status_code=500, detail="Internal transcription error")
    finally:
        if audio_path.exists():
            audio_path.unlink()


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 2 — Transcription only (streaming SSE)
# ─────────────────────────────────────────────────────────────────────────────

@app.post(
    "/transcribe-audio-stream",
    responses={
        200: {"description": "SSE stream opened — emits transcript_token, transcript_complete, or error events"},
        400: {"description": "Bad request — uploaded file is empty"},
    },
)
async def transcribe_audio_stream_endpoint(file: UploadFile = File(...)):
    """
    Streaming transcription via Soniox WebSocket.

    SSE events:
        transcript_token    → live token as Soniox recognises it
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
            async for ev in stream_transcribe_audio(audio_path):
                event_type = ev.get("event", "transcript_complete")
                if event_type == "token":
                    event_type = "transcript_token"
                yield _sse_message(event_type, ev)
        except Exception as exc:
            logger.exception("Transcribe stream error")
            yield _sse_message("error", {"message": str(exc)})
        finally:
            if audio_path.exists():
                audio_path.unlink()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 3 — Full pipeline (sync)
# ─────────────────────────────────────────────────────────────────────────────

@app.post(
    "/analyze-call",
    responses={
        200: {"description": "Full analysis completed — returns transcript, scores, report, lead classification, and report URLs"},
        400: {"description": "Bad request — uploaded file is empty or input data is invalid"},
        422: {"description": "Unprocessable — transcription returned no segments, cannot run analysis"},
        500: {"description": "Internal server error — pipeline, scoring, or database failure"},
    },
)
async def analyze_call_endpoint(
    request: Request,
    file: UploadFile = File(...),
):
    """
    Full call analysis pipeline — single blocking response.

    Flow:
        1.  Transcribe via Soniox → speaker segments + timestamps
        2.  run_full_pipeline() → emotions + stage + OpenAI analysis
        3.  score_transcript_main() → Empire rubric scoring + engagement curve
        4.  generate_report() → qualitative summaries
        5.  classify_lead() → HOT / WARM / COLD
        6.  Extract agent name
        7.  Save all results to Supabase
        8.  Generate + upload PDF + Excel reports
        9.  Refresh dashboard cache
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

        # ── Step 3: Empire rubric scoring + engagement curve ───────────────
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

        # ── NEWLY ADDED: Fatal error override ─────────────────────────────
        # Runs after Step 3 (outside the try block so it is safe even if scoring
        # partially failed). Checks project_knowledge_accuracy for a 0 score and,
        # if found, forces overall_score → 0 and grade → F so a fatal factual mistake
        # by the agent is always reflected in their final score regardless of soft skills.
        #
        # Also extracts the structured fatal_errors_detail list from scoring_v2's
        # new validation_notes format so each specific fatal error type is stored
        # (wrong_pricing, wrong_project_name, wrong_plot_size, wrong_approval, wrong_location)
        # and surfaced individually on the dashboard per agent per call.
        if score_data:
            fatal_triggered = False
            fatal_errors_detail = []

            for c in score_data.get("criteria_scores", []):
                # Fixed typo from earlier attempt: "project_knowlege_accuracy" → correct spelling
                if c.get("id") == "project_knowledge_accuracy" and c.get("points_awarded", 1) == 0:
                    fatal_triggered = True
                    # fatal_errors_detail is populated by compile_final_report() in scoring_v2.py
                    # Each entry: {"type": str, "agent_said": str, "correct_value": str, "timestamp": str}
                    fatal_errors_detail = c.get("fatal_errors_detail", [])
                    break

            if fatal_triggered:
                result["report"]["agent_score"]["overall_score"]      = 0
                result["report"]["agent_score"]["overall_grade"]       = "F"
                result["report"]["agent_score"]["fatal_error"]         = True
                # Store the full structured breakdown — which of the 5 fatal errors fired,
                # what the agent said, what the correct value was, and at what timestamp.
                result["report"]["agent_score"]["fatal_errors_detail"] = fatal_errors_detail
                # Human-readable summary listing all fatal error types that were triggered
                fatal_types = [e.get("type", "unknown") for e in fatal_errors_detail]
                result["report"]["agent_score"]["fatal_reason"] = (
                    f"project_knowledge_accuracy scored 0 — "
                    f"fatal error(s) detected: {', '.join(fatal_types) if fatal_types else 'see validation_notes'}"
                )
                logger.warning(
                    "Fatal error override triggered — overall score set to 0/F. "
                    "Fatal types: %s",
                    fatal_types,
                )
        # ── Step 4: Qualitative report ─────────────────────────────────────

        try:
            from .reporting import generate_report
            logger.info("Generating qualitative report...")
            qualitative_report = await asyncio.to_thread(
                generate_report,
                {
                    "transcription":    transcription_text,
                    "speaker_segments": segments,
                },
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
        name_payload = extract_agent_name(transcription_text, filename)
        agent_name: Optional[str] = name_payload.get("agent_name")
        if agent_name:
            logger.info(
                "Agent name extracted: '%s' (client: '%s')",
                agent_name,
                name_payload.get("client_name"),
            )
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

        # ── Step 8: Generate and upload PDF + Excel reports ────────────────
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

        # ── Step 9: Refresh dashboard cache ──────────────────────────────
        try:
            from .central_dashboard import build_central_cache
            _loop = asyncio.get_running_loop()
            _loop.run_in_executor(None, build_central_cache)
            _loop.run_in_executor(None, build_cache)
        except Exception:
            pass  # Non-fatal — cache will refresh on next TTL

        result["call_id"] = call_id
        return JSONResponse(content=result)

    except HTTPException:
        raise
    except ValueError as exc:
        logger.error("Invalid input in /analyze-call for %s: %s", filename, exc)
        raise HTTPException(status_code=400, detail=f"Invalid input data: {exc}")
    except Exception as exc:
        logger.exception("Error in /analyze-call for %s", filename)
        raise HTTPException(status_code=500, detail="Internal server error during analysis")
    finally:
        if audio_path.exists():
            audio_path.unlink()
            logger.info("Cleaned up tmp file: %s", audio_path)


# ─────────────────────────────────────────────────────────────────────────────
# Dashboard cache filter endpoints (legacy — kept for backward compatibility)
# Full dashboard endpoints are registered via dashboard_router above
# ─────────────────────────────────────────────────────────────────────────────

@app.get(
    "/dashboard/filter/score-range",
    responses={
        200: {"description": "Filtered calls returned — matched by overall score within given range"},
        500: {"description": "Internal server error — cache read or filter failure"},
    },
)
async def dashboard_filter_score_range(min_score: float = 0, max_score: float = 100):
    from .dashboard_cache import filter_by_score_range
    results = await asyncio.to_thread(filter_by_score_range, min_score, max_score)
    return JSONResponse(content={"count": len(results), "results": results})


@app.get(
    "/dashboard/filter/emotion",
    responses={
        200: {"description": "Filtered calls returned — matched by dominant emotion"},
        500: {"description": "Internal server error — cache read or filter failure"},
    },
)
async def dashboard_filter_emotion(emotion: str):
    from .dashboard_cache import filter_by_emotion
    results = await asyncio.to_thread(filter_by_emotion, emotion)
    return JSONResponse(content={"count": len(results), "results": results})


@app.get(
    "/dashboard/filter/failure-count",
    responses={
        200: {"description": "Filtered calls returned — matched by minimum failure moment count"},
        500: {"description": "Internal server error — cache read or filter failure"},
    },
)
async def dashboard_filter_failure_count(count: int):
    from .dashboard_cache import filter_by_failure_count
    results = await asyncio.to_thread(filter_by_failure_count, count)
    return JSONResponse(content={"count": len(results), "results": results})



# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 4 — Report + score stream
# ─────────────────────────────────────────────────────────────────────────────

@app.post(
    "/report-and-score-stream",
    responses={
        200: {"description": "SSE stream opened — emits report_token, report_complete, score_complete, or error events"},
        400: {"description": "Bad request — transcript body is empty"},
    },
)
async def report_and_score_stream_endpoint(
    transcript_data: Dict[str, Any],
    transcription_id: Optional[str] = None,
):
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
    transcription_id = transcription_id or transcript_data.get("transcription_id")
    if not transcription:
        raise HTTPException(status_code=400, detail="Transcript is empty.")

    async def event_generator():
        try:
            from .reporting import generate_report_stream
            from .scoring_v2 import score_transcript_main

            report_complete_payload: Optional[Dict[str, Any]] = None
            for item in generate_report_stream(transcript_data, score_data=None):
                if "chunk" in item:
                    yield _sse_message("report_token", item)
                elif "complete" in item:
                    report_complete_payload = item["complete"]
                    yield _sse_message("report_complete", report_complete_payload)

            score_result = await asyncio.to_thread(
                score_transcript_main,
                {
                    "transcription":    transcript_data.get("transcription", ""),
                    "speaker_segments": transcript_data.get("speaker_segments", []),
                    "transcription_id": transcription_id,
                    "version":          "v2",
                },
            )

            if transcription_id:
                duration_seconds = transcript_data.get("duration")
                if duration_seconds is None:
                    segs = transcript_data.get("speaker_segments", []) or []
                    duration_seconds = max((s.get("end_time", 0) for s in segs), default=0)
                try:
                    save_resp = await asyncio.to_thread(
                        save_scoring_result,
                        transcription_id,
                        score_result,
                        duration_seconds,
                    )
                    score_result["db_save"] = save_resp
                except Exception as save_exc:
                    logger.warning("Failed to save scoring result for %s: %s", transcription_id, save_exc)
                    score_result["db_save"] = {
                        "status": "error",
                        "message": "Failed to persist score data",
                        "error": str(save_exc),
                    }
            else:
                score_result["db_save"] = {
                    "status": "skipped",
                    "message": "transcription_id missing; scoring not persisted",
                }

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

@app.post(
    "/score-transcript",
    responses={
        200: {"description": "Scoring completed — returns rubric scores, engagement curve, and grade"},
        400: {"description": "Bad request — invalid transcript data or missing required field"},
        500: {"description": "Internal scoring error — OpenAI or rubric evaluation failure"},
    },
)
async def score_transcript_endpoint(transcript_data: Dict[str, Any]):
    """
    Score a transcript against the Empire rubric using OpenAI.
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
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Missing required field: {exc}")
    except Exception as exc:
        logger.error("Scoring error: %s", exc)
        raise HTTPException(status_code=500, detail="Internal scoring error")


# ─────────────────────────────────────────────────────────────────────────────
# Endpoint 6 — Export PDF + Excel audit pack
# ─────────────────────────────────────────────────────────────────────────────

@app.post(
    "/export-report/{call_id}",
    responses={
        200: {"description": "PDF and Excel audit reports generated and uploaded — returns download URLs"},
        400: {"description": "Bad request — call_id is missing or not a valid UUID"},
        500: {"description": "Internal server error — report generation or Supabase upload failure"},
    },
)
async def export_report_endpoint(call_id: str):
    """
    Generate PDF + Excel audit pack for a call and upload to Supabase Storage.
    Returns download URLs. Useful for regenerating reports for old calls.
    """
    if not call_id or len(call_id) != 36:
        raise HTTPException(status_code=400, detail="Invalid call_id format — expected a UUID.")
    try:
        from .export_report import generate_and_upload_reports
        urls = await asyncio.to_thread(generate_and_upload_reports, call_id)
        return JSONResponse(content=urls)
    except Exception as exc:
        logger.exception("Export failed for call %s", call_id)
        raise HTTPException(status_code=500, detail="Export failed")


# ─────────────────────────────────────────────────────────────────────────────
# Entrypoint
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)