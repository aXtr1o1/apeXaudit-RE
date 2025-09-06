# GSquare Deal Review System

Evaluate sales/support calls using transcript analysis and audio cues. A FastAPI backend powers the API and a React app provides a simple dashboard.

## What It Does

- Transcribes uploaded audio (with diarization) via ElevenLabs STT
- Scores transcripts against a YAML rubric using an LLM (OpenAI or Bedrock)
- Uses consensus scoring (default 2 runs) for stability
- Detects client emotion from text and audio; fuses both into one label
- Computes basic audio metrics (talk-time share, pace, pauses) and flags poor segments
- Stores reviews in a local SQLite DB and supports comments

## Quick Start

Prereqs: Python 3.10+, Node 18+, API keys for OpenAI (or Bedrock), ElevenLabs, and AWS (for SER).

1) Backend

```
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate    # macOS/Linux
pip install -r requirements.txt

# .env at repo root (example)
OPENAI_API_KEY=...
ELEVENLABS_API_KEY=...
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=us-east-1
SAGEMAKER_SER_ENDPOINT_NAME=your-ser-endpoint

uvicorn api.main:app --reload --port 8000
```

2) Frontend

```
cd ui
npm install
# Optional: ui/.env → REACT_APP_API_BASE=http://localhost:8000
npm start
```

Open http://localhost:3000

## Configuration

- File: `api/config.py`
  - `provider`: `openai` (default) or `bedrock`
  - `model_id`, `temperature`, `max_tokens`
  - `consensus_attempts`: default 2
  - `rubric_path`: YAML rubric file

- SER (Speech Emotion Recognition)
  - Served by your AWS SageMaker endpoint
  - Set `SAGEMAKER_SER_ENDPOINT_NAME` in `.env`
  - Backend fuses audio SER with text emotion into a single label (e.g., Frustrated + Fearful → Distressed)

## API (used by UI)

- POST `/transcribe-audio` — multipart `file` → `{ transcript, language_code, file }`
- POST `/score` — `{ text }` → rubric scores
- POST `/review-deal` — `{ text, deal_info }` → full review and stores it
- POST `/final-report` — `{ text, deal_info }` → summary, agent+client reports
- POST `/final-report-audio` — multipart `file` (+ optional `transcript`, query: `deal_id`, `client_name`, `sales_rep`, optional `call_date`) → final report with `audio_analysis`
- GET `/deals` — recent deals
- GET `/deals/{deal_id}` — deal details
- GET/POST `/deals/{deal_id}/comments` — list/add comments

Response highlight (`/final-report-audio`): `audio_analysis`

- `audio_sentiment`: single consolidated label
- `ser_prediction`: details (raw fused, audio top, text emotion, weights, full distribution)
- `audio_metrics`: talk-time share, long pauses, speaker stats
- `poor_segments`: array of flagged agent segments

## Notes

- Do not commit real API keys. Use a local `.env`.
- SQLite DB is stored in `deal_reviews.db`.
- Temporary audio is written to `.tmp_audio` and cleaned up per request.

## License

MIT — see [LICENSE](LICENSE)
