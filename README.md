## In‑person Sales Review System

This project is an end‑to‑end call‑review system for **in‑person / phone sales conversations**.  
It provides:

- **Real‑time transcription** (Tamil + English, with code‑mixing) using Soniox
- **Speaker diarization** (Agent vs Customer) with a clean, conversational transcript UI
- **AI scoring** against a detailed real‑estate sales rubric
- **Streaming qualitative report** (overall summary, agent overview, client summary, sentiment)
- A modern **React UI** that walks through: Choose Audio → Transcription → Report → AI Scoring

---

## 1. Project structure

- `api/` – FastAPI backend
  - `transcription.py` – async Soniox transcription with diarization
  - `transcription_stream.py` – real‑time WebSocket transcription
  - `scoring_v2.py` – advanced rubric‑based scoring and engagement curve
  - `reporting.py` – OpenAI/Azure‑OpenAI powered report + summaries (streaming)
  - `main.py` – FastAPI app, SSE streaming endpoints
- `ui/` – React SPA (Create React App + Tailwind‑style classes)
  - `src/App.js` – main UI: pipeline, transcript, scoring, report

---

## 2. Prerequisites

- **Python**: 3.10+ (3.11 recommended)
- **Node.js**: 18+ and **npm**
- A **Soniox** account + API key for STT
- An **OpenAI** or **Azure OpenAI** key for scoring/reporting

---

## 3. Backend setup (FastAPI)

From the project root:

```bash
python -m venv .venv
.venv\Scripts\activate  # Windows PowerShell
# or: source .venv/bin/activate  # macOS/Linux

pip install --upgrade pip
pip install -r requirements.txt
```

### 3.1 Required environment variables

Create a `.env` file in the project root (there is already one in this repo – update values as needed) and set:

```env
# Soniox
SONIOX_API_KEY=your_soniox_key_here
SONIOX_API_BASE_URL=https://api.soniox.com
SONIOX_MODEL_ID=stt-async-v3
SONIOX_WS_URL=wss://stt-rt.soniox.com/transcribe-websocket
SONIOX_RT_MODEL=stt-rt-v3

# OpenAI / Azure OpenAI (either AZURE_KEY or OPENAI_API_KEY)
AZURE_KEY=your_azure_openai_key_here
AZURE_ENDPOINT=https://your-azure-endpoint/openai/v1
OPENAI_MODEL=gpt-4o-mini  # or other compatible chat model

# Optional: fall back if not using Azure
OPENAI_API_KEY=your_openai_key_here
```

> The transcription config is tuned for **bilingual Tamil + English calls** and will keep each language in its original script (no translation).

### 3.2 Run the API

```bash
uvicorn api.main:app --reload --host 0.0.0.0 --port 8000
```

The API will expose (among others):

- `POST /transcribe-audio` – async transcription with diarization
- `POST /transcribe-audio-stream` – streaming transcription (Server‑Sent Events)
- `POST /report-and-score-stream` – **report‑first** streaming endpoint:
  - Streams report tokens and completes the summaries
  - Then runs AI scoring and sends `score_complete`

---

## 4. Frontend setup (React UI)

From the project root:

```bash
cd ui
npm install
```

Set the backend API URL for the UI (in `.env` under `ui/` or via shell):

```env
REACT_APP_API_URL=http://localhost:8000
```

Then start the dev server:

```bash
npm start
```

The UI will be available at `http://localhost:3000`.

---

## 5. Using the system

1. **Choose Audio (Step 1)**  
   - Click **“Choose Audio File”** and select a WAV/MP3/M4A file.  
   - Transcription starts automatically.

2. **Transcription (Step 2)**  
   - Watch the **Interactive Transcript** update in real time.  
   - Speakers are normalized to `Speaker 1`, `Speaker 2`, etc.  
   - Mixed Tamil/English segments are kept in their respective languages.  
   - When transcription finishes, the pipeline status shows “Transcription Complete”.

3. **Generate Report & Score**  
   - Click **“Generate Report & Score”** in the `Source Assets` panel.
   - The UI advances to **Report (Step 3)**:
     - A streaming **Engagement Curve** view with an **Overall Summary** heading.
     - **Agent Scorecard** (overview, strengths, improvements).
     - **Client Outcome** (Client Summary + key score tiles).
   - When the report is done, AI scoring runs; once complete, **AI Scoring (Step 4)** unlocks.

4. **AI Scoring (Step 4)**  
   - View overall percentage, per‑category scores, and detailed parameter‑level rationales and evidence in **Inspect Metrics**.
   - You can also download:
     - A **PDF**-ready print view (via “Download Report (PDF)”)
     - A JSON “analysis pack” with transcript + scoring + report.

---

## 6. Linting & code quality

This repo includes:

- **Python**: type‑checking / lint hints via Pyright (used in this workspace)
- **Frontend**: ESLint (see `ui/package.json`, `npm run lint`)

Recent cleanup performed:

- Removed unused PPT generation code, schemas, and dependencies
- Removed unused React state (`modalTab`, PPT template state)
- Verified there are **no outstanding linter errors** in:
  - `api/` (Python backend)
  - `ui/src` (React frontend)

You can re‑run frontend linting any time with:

```bash
cd ui
npm run lint
```

---

## 7. Notes & limitations

- STT quality, language choice, and diarization are ultimately controlled by **Soniox**; this project configures it for bilingual Tamil/English but cannot fully override the model’s behaviour.
- Scoring and reporting depend on **OpenAI/Azure** models; keep model names up‑to‑date and keys secure.

For production use, you should:

- Lock dependency versions as needed,
- Restrict CORS origins in `api/main.py`,
- Put the backend behind HTTPS and authenticated gateways.