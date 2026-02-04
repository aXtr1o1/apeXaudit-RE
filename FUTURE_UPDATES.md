# apeXaudit — Next Feature Pack (Structured Scope)

## Objective
Extend the current FastAPI + React call-auditing system into a **scalable, multi-tenant, CRM-integrated** platform that:
- processes calls in bulk,
- writes actionable insights back to CRM,
- supports per-company scripts/rubrics/reckoners,
- classifies lead intent (Hot/Warm/Cold),
- orchestrates site visits + follow-ups,
- enforces **immediate CTA** to prevent lead leakage.

---

## Scope Overview (Epics)

### Epic A — Ingestion & Scale: Bulk Audio Batch Processing
**Goal:** Process large volumes of call audios reliably with full observability.

**Capabilities**
- Bulk upload (multi-file, zip, folder drag-drop)
- Async processing pipeline (queue + workers)
- Retry + failure handling (poison queue / dead-letter)
- Per-call status tracking (Queued → Transcribing → Scoring → Reporting → Completed/Failed)
- Batch dashboard (progress, errors, re-run failed)

**Outputs**
- Transcript (speaker diarized)
- Scoring JSON (V1/V2)
- Report JSON/PDF/HTML (as applicable)
- Engagement curve + key moments

---

### Epic B — CRM Data Pipeline: CRM → Backend → CRM (Bi-directional)
**Goal:** Pull calls + context from CRM, run analysis, push results back as fields/tasks/tags.

**Inbound (CRM → Backend)**
- Lead metadata (lead_id, agent_id, project_id, campaign/source)
- Call recording URL or file reference
- Call timestamp + duration + disposition (if present)
- Optional: existing notes / follow-up history

**Processing (Backend)**
- Transcription + diarization
- Rubric scoring (NA logic)
- Intent classification (Hot/Warm/Cold)
- Knowledge validation (reckoner/FAQ claim checks)
- Action recommendations + CTA enforcement

**Outbound (Backend → CRM)**
- Scores: overall + section-wise
- Tags: compliance risk, misinfo risk, script deviation
- Hot/Warm/Cold label + confidence + reason codes
- Next actions (tasks) with due time + owner
- Links: report view + evidence timestamps
- Site visit status (if applicable): scheduled/rescheduled/no-show

**Integration Lanes**
- Lane A (fast): CSV export/import or webhook-based push
- Lane B (native): API integration + near real-time write-back + RBAC

---

### Epic C — Multi-Tenant Self-Serve Configuration: Upload Script + Reckoner + Rubrics
**Goal:** Support multiple real estate companies/projects with their own documents and scoring logic.

**Uploads per Tenant/Project**
- Call script (PDF/DOCX/TXT)
- Ready Reckoner / FAQ (PDF/Excel)
- Rubric YAML (categories, weights, NA rules)

**System Automation**
- Document parsing + normalization
- “Rubric Compiler”: validates YAML + produces structured scoring prompts
- Versioning:
  - rubric_version
  - script_version
  - reckoner_version
- Audit trail: who updated what, when, and why

**Safety/Governance**
- Prompt-injection resistant ingestion
- Allow-listed knowledge pack sources
- Strict schemas + validation errors surfaced in UI

---

### Epic D — Lead Intent Intelligence: Hot / Warm / Cold Classification
**Goal:** Convert call outcomes into an intent label that drives prioritization.

**Outputs**
- Label: Hot / Warm / Cold
- Confidence: 0–1
- Reason codes:
  - budget confirmed / timeline near / decision maker present / objection severity
  - next step agreed / site visit proposed / follow-up window set

**CRM Write-back**
- Update lead priority + disposition suggestion
- Create “Follow-up SLA” task based on label

---

### Epic E — Site Visit Orchestration: Calendar + WhatsApp + Location + Reschedule Tracking
**Goal:** If site visit is proposed, reduce drop-offs by auto-scheduling + reminders + change tracking.

**Detection**
- Identify “site visit proposed” moment (timestamp evidence)
- Extract: preferred date/time window, locality, project, agent name

**Actions**
- Generate calendar invite (ICS / Google Calendar / Outlook)
- Send reminders (email/SMS first; WhatsApp optional)
- Include location:
  - Google Maps link / pin if site location is configured per project

**Change Tracking**
- Detect postpone/prepone/reschedule intent from subsequent calls/messages
- Update calendar + CRM tasks
- Notify agent/team lead on reschedule or no-show

**Notes**
- WhatsApp flows depend on template/opt-in policies; implement as Phase 2 if needed.

---

### Epic F — Immediate CTA Enforcement: Prevent Lead Leakage After Call
**Goal:** Ensure every call produces an immediate actionable next step, or escalates.

**What “Immediate CTA” means**
- System generates next-best-actions within minutes:
  - “Call back in 2 hours”
  - “Send brochure + pricing sheet”
  - “Book site visit for Saturday 11am”
  - “Clarify objection: loan eligibility / location / timeline”
- Auto-creates CRM task(s) with SLA timer (e.g., 15–30 mins for Hot)

**Leakage Controls**
- Escalation if no action taken:
  - remind agent → notify TL → reassign lead (configurable)
- Dashboards:
  - “Calls analyzed but no follow-up created”
  - “Hot leads untouched after SLA”

---

## Standard Data Objects (Recommended)
- **Tenant**
- **Project**
- **RubricPack** (rubric + script + reckoner + versions)
- **Call**
- **CallAnalysis**
- **EvidenceSpan** (start_ts, end_ts, speaker, quote)
- **NextAction**
- **SiteVisitEvent**
- **CRMWritebackEvent** (idempotent)

---

## Acceptance Gates (Non-Negotiable)
- Idempotent processing (re-run doesn’t duplicate CRM updates)
- Audit logs for rubric/script/reckoner changes
- Per-tenant isolation (data + configs)
- Queue reliability: retries + dead-letter handling
- Evidence-backed scoring (every critical flag must cite timestamps)
- SLA/CTA enforcement metrics visible in dashboard

---

## Assumptions
- CRM provides: lead identifiers + call metadata + access to recordings (URL/file)
- Each tenant can supply: script + reckoner + rubric owner for governance
- Site locations are available per project (for map links)

---

## Deliverable Sequence (Suggested)
1) Bulk batch pipeline + status dashboard  
2) CRM lane A (export/import) + write-back schema  
3) Multi-tenant uploads + rubric compiler + versioning  
4) Hot/Warm/Cold + reason codes + CRM tagging  
5) Immediate CTA enforcement + SLA escalation  
6) Site visit orchestration (calendar first, WhatsApp next)

---
    