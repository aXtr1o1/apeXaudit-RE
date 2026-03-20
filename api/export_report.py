"""
export_report.py — PDF + Excel Audit Pack Generator
=====================================================
Generates a PDF audit pack and Excel report from call data stored in Supabase.
Uploads both files to Supabase Storage and returns their public URLs.
These URLs are then saved back to the calls table for frontend download.

Entry point:
    generate_and_upload_reports(call_id) -> Dict[str, str]
    Returns: {"pdf_url": "...", "excel_url": "..."}

PDF sections:
    1. Call Summary (agent, date, duration, score, lead)
    2. Qualitative Summary (overall, agent overview, client)
    3. Agent Performance (well performed + areas of improvement)
    4. Soft Skills Breakdown (per skill with evidence + timestamp)
    5. Rubric Scoring Detail (per parameter with rationale + evidence)
    6. Failure Moments (with transcript snippets)
    7. Emotional Insights
    8. Emotion Analytics (distribution)
    9. Full Transcript (speaker by speaker with emotion + stage)

Excel has the same sections across sheets.
"""

import io
import json
import logging
import os
import tempfile
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Data fetcher — pulls everything from Supabase for a given call_id
# ─────────────────────────────────────────────────────────────────────────────

def _fetch_call_data(call_id: str) -> Dict[str, Any]:
    """Fetch all data for a call from Supabase."""
    from .database import get_supabase
    db = get_supabase()

    # calls + agent join
    call_resp = db.table("calls").select(
        "*, agents(name)"
    ).eq("id", call_id).single().execute()
    call = call_resp.data or {}

    # call_analysis
    analysis_resp = db.table("call_analysis").select("*").eq(
        "call_id", call_id
    ).order("created_at", desc=True).limit(1).execute()
    analysis = analysis_resp.data[0] if analysis_resp.data else {}
    analysis_id = analysis.get("id")

    soft_skills, failure_moments, emotional_insights, emotion_analytics, rubric_scores, segments = [], {}, [], [], [], []

    if analysis_id:
        soft_skills = (
            db.table("soft_skill_scores").select("*")
            .eq("call_analysis_id", analysis_id).execute().data or []
        )
        fm_data = (
            db.table("failure_moments").select("*")
            .eq("call_analysis_id", analysis_id).execute().data or []
        )
        failure_moments = fm_data

        emotional_insights = (
            db.table("emotional_insights").select("*")
            .eq("call_analysis_id", analysis_id).execute().data or []
        )

        ea_data = (
            db.table("emotion_analytics").select("*")
            .eq("call_analysis_id", analysis_id).execute().data or []
        )
        emotion_analytics = ea_data[0] if ea_data else {}

        rubric_scores = (
            db.table("rubric_scores").select("*")
            .eq("call_analysis_id", analysis_id).execute().data or []
        )

    segments = (
        db.table("call_segments").select("*")
        .eq("call_id", call_id)
        .order("start_time").execute().data or []
    )

    return {
        "call":               call,
        "analysis":           analysis,
        "soft_skills":        soft_skills,
        "failure_moments":    failure_moments,
        "emotional_insights": emotional_insights,
        "emotion_analytics":  emotion_analytics,
        "rubric_scores":      rubric_scores,
        "segments":           segments,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _fmt_time(seconds: float) -> str:
    """Format seconds as MM:SS."""
    try:
        s = float(seconds or 0)
        return f"{int(s // 60)}:{int(s % 60):02d}"
    except Exception:
        return "0:00"


def _grade_color(grade: str) -> tuple:
    """Return (R, G, B) 0-1 for grade."""
    return {
        "A": (0.1, 0.6, 0.1),
        "B": (0.2, 0.7, 0.3),
        "C": (0.9, 0.6, 0.0),
        "D": (0.9, 0.3, 0.0),
        "F": (0.8, 0.1, 0.1),
    }.get(grade or "F", (0.5, 0.5, 0.5))


def _lead_color(classification: str) -> tuple:
    return {
        "HOT":  (0.85, 0.2, 0.1),
        "WARM": (0.95, 0.6, 0.1),
        "COLD": (0.2, 0.4, 0.8),
    }.get(classification or "COLD", (0.5, 0.5, 0.5))


def _rating_color(rating: str) -> tuple:
    return {
        "good":             (0.1, 0.6, 0.1),
        "needs_improvement":(0.9, 0.6, 0.0),
        "poor":             (0.8, 0.1, 0.1),
    }.get(rating or "poor", (0.5, 0.5, 0.5))


def _clean(text: Any, max_len: int = 1000) -> str:
    """Clean text for PDF/Excel — strip markdown bold, truncate."""
    if not text:
        return ""
    s = str(text)
    s = s.replace("**", "").replace("__", "")
    return s[:max_len] + ("..." if len(s) > max_len else "")


# ─────────────────────────────────────────────────────────────────────────────
# PDF Generator
# ─────────────────────────────────────────────────────────────────────────────

def _generate_pdf(data: Dict[str, Any]) -> bytes:
    """Generate PDF audit pack. Returns PDF bytes."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
        PageBreak, HRFlowable,
    )

    call       = data["call"]
    analysis   = data["analysis"]
    agent_name = (call.get("agents") or {}).get("name") or "Unknown"
    filename   = call.get("audio_filename", "Unknown")
    duration   = call.get("duration_seconds", 0)
    created_at = call.get("created_at", "")[:10]
    score      = analysis.get("overall_score", 0)
    grade      = analysis.get("overall_grade", "F")
    lead       = call.get("lead_classification", "UNKNOWN")
    lead_score = call.get("lead_score", 0)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=20*mm, rightMargin=20*mm,
        topMargin=20*mm, bottomMargin=20*mm,
    )

    styles = getSampleStyleSheet()
    style_title    = ParagraphStyle("Title2",    fontSize=18, fontName="Helvetica-Bold",  spaceAfter=6)
    style_h1       = ParagraphStyle("H1",        fontSize=14, fontName="Helvetica-Bold",  spaceAfter=4, spaceBefore=10)
    style_h2       = ParagraphStyle("H2",        fontSize=11, fontName="Helvetica-Bold",  spaceAfter=3, spaceBefore=6)
    style_body     = ParagraphStyle("Body",      fontSize=9,  fontName="Helvetica",       spaceAfter=3, leading=13)
    style_small    = ParagraphStyle("Small",     fontSize=8,  fontName="Helvetica",       spaceAfter=2, textColor=colors.grey)
    style_evidence = ParagraphStyle("Evidence",  fontSize=8,  fontName="Helvetica-Oblique", spaceAfter=2,
                                    leftIndent=10, textColor=colors.HexColor("#444444"))

    story = []

    def section(title: str):
        story.append(Spacer(1, 4*mm))
        story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cccccc")))
        story.append(Paragraph(title, style_h1))

    def kv_table(rows: List[tuple]) -> Table:
        """Two-column key-value table."""
        tbl = Table(
            [[Paragraph(f"<b>{k}</b>", style_body), Paragraph(str(v), style_body)] for k, v in rows],
            colWidths=[50*mm, 120*mm],
        )
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f5f5f5")),
            ("GRID",       (0, 0), (-1, -1), 0.3, colors.HexColor("#dddddd")),
            ("VALIGN",     (0, 0), (-1, -1), "TOP"),
            ("PADDING",    (0, 0), (-1, -1), 4),
        ]))
        return tbl

    # ── Cover ─────────────────────────────────────────────────────────────
    story.append(Paragraph("apeXaudit — Call Audit Report", style_title))
    story.append(Paragraph(f"Generated: {datetime.now().strftime('%d %b %Y %H:%M')}", style_small))
    story.append(Spacer(1, 4*mm))

    g_r, g_g, g_b = _grade_color(grade)
    l_r, l_g, l_b = _lead_color(lead)

    summary_rows = [
        ("Agent",        agent_name),
        ("File",         filename),
        ("Date",         created_at),
        ("Duration",     f"{int(duration // 60)}m {int(duration % 60)}s"),
        ("Overall Score",f"{score}/100  Grade: {grade}"),
        ("Lead",         f"{lead}  (score: {lead_score}/100)"),
        ("Lead Reasoning", _clean(call.get("lead_reasoning", ""), 200)),
    ]
    story.append(kv_table(summary_rows))

    # ── 1. Qualitative Summary ─────────────────────────────────────────────
    section("1. Call Summary")
    overall_summary = _clean(analysis.get("overall_summary", "Not available"), 800)
    story.append(Paragraph(overall_summary, style_body))

    section("2. Agent Summary")
    agent_overview = _clean(analysis.get("agent_overview", "Not available"), 600)
    story.append(Paragraph(agent_overview, style_body))

    well = json.loads(analysis.get("well_performed", "[]") or "[]")
    areas = json.loads(analysis.get("areas_of_improvement", "[]") or "[]")

    if well:
        story.append(Paragraph("<b>Well Performed:</b>", style_h2))
        for item in well:
            story.append(Paragraph(f"• {_clean(item, 300)}", style_body))

    if areas:
        story.append(Paragraph("<b>Areas of Improvement:</b>", style_h2))
        for item in areas:
            story.append(Paragraph(f"• {_clean(item, 300)}", style_body))

    section("3. Client Summary")
    client_summary = _clean(analysis.get("client_summary", "Not available"), 600)
    story.append(Paragraph(client_summary, style_body))

    # ── 2. Soft Skills ────────────────────────────────────────────────────
    section("4. Soft Skills Breakdown")
    if data["soft_skills"]:
        ss_data = [["Skill", "Rating", "Stage", "Timestamp", "Evidence"]]
        for ss in data["soft_skills"]:
            r, g, b = _rating_color(ss.get("rating", ""))
            ss_data.append([
                ss.get("skill", "").replace("_", " ").title(),
                ss.get("rating", "").replace("_", "\n"),
                ss.get("stage", ""),
                _fmt_time(ss.get("timestamp", 0)),
                _clean(ss.get("evidence", ""), 200),
            ])
        ss_tbl = Table(ss_data, colWidths=[30*mm, 25*mm, 18*mm, 18*mm, 79*mm])
        ss_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
            ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
            ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE",   (0, 0), (-1, -1), 8),
            ("GRID",       (0, 0), (-1, -1), 0.3, colors.HexColor("#dddddd")),
            ("VALIGN",     (0, 0), (-1, -1), "TOP"),
            ("PADDING",    (0, 0), (-1, -1), 4),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9f9f9")]),
        ]))
        story.append(ss_tbl)
    else:
        story.append(Paragraph("No soft skill data available.", style_body))

    # ── 3. Rubric Scoring ─────────────────────────────────────────────────
    section("5. Rubric Scoring Detail")
    story.append(PageBreak())
    if data["rubric_scores"]:
        for rs in data["rubric_scores"]:
            pct = rs.get("percentage", 0)
            is_na = rs.get("is_na", False)
            score_text = "N/A (full points)" if is_na else f"{rs.get('score', 0)}/{rs.get('max_points', 0)} ({pct:.0f}%)"
            story.append(Paragraph(
                f"<b>{rs.get('parameter_name', rs.get('parameter_id', ''))}</b> — {score_text}",
                style_h2,
            ))
            rationale = _clean(rs.get("rationale", ""), 600)
            if rationale:
                story.append(Paragraph(rationale, style_body))
            evidence = rs.get("evidence")
            if evidence:
                try:
                    ev_list = json.loads(evidence) if isinstance(evidence, str) else evidence
                    for ev in ev_list[:3]:
                        story.append(Paragraph(f"↳ {_clean(ev, 200)}", style_evidence))
                except Exception:
                    pass
            v_notes = _clean(rs.get("validation_notes", ""), 400)
            if v_notes:
                story.append(Paragraph(f"<i>Validation: {v_notes}</i>", style_small))
            story.append(Spacer(1, 2*mm))
    else:
        story.append(Paragraph("No rubric scoring data available.", style_body))

    # ── 4. Failure Moments ────────────────────────────────────────────────
    section("6. Failure Moments")
    story.append(PageBreak())
    if data["failure_moments"]:
        for fm in data["failure_moments"]:
            story.append(Paragraph(
                f"<b>[{fm.get('stage', '').upper()} | {_fmt_time(fm.get('timestamp', 0))}]</b>",
                style_h2,
            ))
            story.append(Paragraph(
                f"↳ \"{_clean(fm.get('transcript_snippet', ''), 300)}\"",
                style_evidence,
            ))
            story.append(Paragraph(_clean(fm.get("explanation", ""), 400), style_body))
            story.append(Spacer(1, 2*mm))
    else:
        story.append(Paragraph("No failure moments recorded.", style_body))

    # ── 5. Emotional Insights ─────────────────────────────────────────────
    section("7. Emotional Insights")
    if data["emotional_insights"]:
        for ei in data["emotional_insights"]:
            story.append(Paragraph(
                f"<b>[{ei.get('stage', '').upper()} | {_fmt_time(ei.get('timestamp', 0))} | {ei.get('speaker', '')}]</b>",
                style_h2,
            ))
            story.append(Paragraph(_clean(ei.get("observation", ""), 400), style_body))
    else:
        story.append(Paragraph("No emotional insights recorded.", style_body))

    # ── 6. Emotion Analytics ──────────────────────────────────────────────
    section("8. Emotion Analytics")
    ea = data["emotion_analytics"]
    if ea:
        story.append(Paragraph(_clean(ea.get("summary", ""), 400), style_body))
        try:
            dist = json.loads(ea.get("emotion_distribution", "{}") or "{}")
            if dist:
                dist_rows = [["Emotion", "Percentage"]] + [
                    [k.title(), f"{v:.1f}%"] for k, v in sorted(dist.items(), key=lambda x: -x[1])
                ]
                dist_tbl = Table(dist_rows, colWidths=[60*mm, 40*mm])
                dist_tbl.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
                    ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
                    ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE",   (0, 0), (-1, -1), 9),
                    ("GRID",       (0, 0), (-1, -1), 0.3, colors.HexColor("#dddddd")),
                    ("PADDING",    (0, 0), (-1, -1), 5),
                ]))
                story.append(dist_tbl)
        except Exception:
            pass
    else:
        story.append(Paragraph("No emotion analytics available.", style_body))

    # ── 7. Full Transcript ────────────────────────────────────────────────
    section("9. Full Transcript")
    story.append(PageBreak())
    if data["segments"]:
        seg_data = [["Time", "Speaker", "Stage", "Emotion", "Text"]]
        for seg in data["segments"]:
            seg_data.append([
                f"{_fmt_time(seg.get('start_time', 0))}",
                seg.get("speaker", ""),
                seg.get("stage", ""),
                seg.get("emotion", "neutral"),
                _clean(seg.get("text", ""), 300),
            ])
        seg_tbl = Table(seg_data, colWidths=[15*mm, 20*mm, 15*mm, 18*mm, 102*mm])
        seg_tbl.setStyle(TableStyle([
            ("BACKGROUND",   (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
            ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
            ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE",     (0, 0), (-1, -1), 7.5),
            ("GRID",         (0, 0), (-1, -1), 0.3, colors.HexColor("#dddddd")),
            ("VALIGN",       (0, 0), (-1, -1), "TOP"),
            ("PADDING",      (0, 0), (-1, -1), 3),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9f9f9")]),
        ]))
        story.append(seg_tbl)
    else:
        story.append(Paragraph("No transcript segments available.", style_body))

    doc.build(story)
    return buf.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# Excel Generator
# ─────────────────────────────────────────────────────────────────────────────

def _generate_excel(data: Dict[str, Any]) -> bytes:
    """Generate Excel audit pack. Returns xlsx bytes."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()

    # ── Styles ────────────────────────────────────────────────────────────
    hdr_font  = Font(bold=True, color="FFFFFF", size=10)
    hdr_fill  = PatternFill("solid", fgColor="2C3E50")
    sub_fill  = PatternFill("solid", fgColor="ECF0F1")
    key_font  = Font(bold=True, size=9)
    body_font = Font(size=9)
    wrap      = Alignment(wrap_text=True, vertical="top")
    thin      = Side(style="thin", color="DDDDDD")
    border    = Border(left=thin, right=thin, top=thin, bottom=thin)

    def hdr_row(ws, row: int, values: list, col_start: int = 1):
        for i, v in enumerate(values):
            cell = ws.cell(row=row, column=col_start + i, value=v)
            cell.font = hdr_font
            cell.fill = hdr_fill
            cell.alignment = wrap
            cell.border = border

    def body_row(ws, row: int, values: list, col_start: int = 1, alt: bool = False):
        fill = PatternFill("solid", fgColor="F9F9F9") if alt else None
        for i, v in enumerate(values):
            cell = ws.cell(row=row, column=col_start + i, value=str(v) if v is not None else "")
            cell.font = body_font
            cell.alignment = wrap
            cell.border = border
            if fill:
                cell.fill = fill

    def kv_row(ws, row: int, key: str, value: str):
        k = ws.cell(row=row, column=1, value=key)
        k.font = key_font
        k.fill = sub_fill
        k.border = border
        v = ws.cell(row=row, column=2, value=value)
        v.font = body_font
        v.alignment = wrap
        v.border = border
        ws.row_dimensions[row].height = max(15, min(60, len(str(value)) // 4))

    def set_col_widths(ws, widths: list):
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    call       = data["call"]
    analysis   = data["analysis"]
    agent_name = (call.get("agents") or {}).get("name") or "Unknown"

    # ── Sheet 1: Summary ──────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Summary"
    set_col_widths(ws, [25, 60])

    ws.merge_cells("A1:B1")
    title_cell = ws["A1"]
    title_cell.value = "apeXaudit — Call Audit Report"
    title_cell.font = Font(bold=True, size=14, color="2C3E50")
    title_cell.alignment = Alignment(horizontal="center")

    r = 2
    summary_rows = [
        ("Agent",          agent_name),
        ("File",           call.get("audio_filename", "")),
        ("Date",           call.get("created_at", "")[:10]),
        ("Duration",       f"{int((call.get('duration_seconds',0) or 0) // 60)}m {int((call.get('duration_seconds',0) or 0) % 60)}s"),
        ("Overall Score",  f"{analysis.get('overall_score', 0)}/100  Grade: {analysis.get('overall_grade', 'F')}"),
        ("Lead",           f"{call.get('lead_classification', '')}  score: {call.get('lead_score', 0)}/100"),
        ("Lead Reasoning", _clean(call.get("lead_reasoning", ""), 300)),
        ("",               ""),
        ("Overall Summary", _clean(analysis.get("overall_summary", ""), 800)),
        ("Agent Overview",  _clean(analysis.get("agent_overview", ""), 600)),
        ("Client Summary",  _clean(analysis.get("client_summary", ""), 600)),
    ]
    for key, val in summary_rows:
        kv_row(ws, r, key, val)
        r += 1

    well  = json.loads(analysis.get("well_performed", "[]") or "[]")
    areas = json.loads(analysis.get("areas_of_improvement", "[]") or "[]")

    if well:
        ws.cell(row=r, column=1, value="Well Performed").font = Font(bold=True)
        ws.cell(row=r, column=2, value="\n".join(f"• {_clean(x, 200)}" for x in well)).alignment = wrap
        ws.row_dimensions[r].height = max(15, len(well) * 18)
        r += 1

    if areas:
        ws.cell(row=r, column=1, value="Areas of Improvement").font = Font(bold=True)
        ws.cell(row=r, column=2, value="\n".join(f"• {_clean(x, 200)}" for x in areas)).alignment = wrap
        ws.row_dimensions[r].height = max(15, len(areas) * 18)
        r += 1

    # ── Sheet 2: Soft Skills ──────────────────────────────────────────────
    ws2 = wb.create_sheet("Soft Skills")
    set_col_widths(ws2, [20, 18, 12, 12, 35, 35])
    hdr_row(ws2, 1, ["Skill", "Rating", "Stage", "Timestamp", "Evidence", "Explanation"])
    for i, ss in enumerate(data["soft_skills"], 2):
        body_row(ws2, i, [
            ss.get("skill", "").replace("_", " ").title(),
            ss.get("rating", ""),
            ss.get("stage", ""),
            _fmt_time(ss.get("timestamp", 0)),
            _clean(ss.get("evidence", ""), 400),
            _clean(ss.get("explanation", ""), 400),
        ], alt=(i % 2 == 0))

    # ── Sheet 3: Rubric Scores ────────────────────────────────────────────
    ws3 = wb.create_sheet("Rubric Scores")
    set_col_widths(ws3, [30, 10, 10, 10, 8, 50, 50])
    hdr_row(ws3, 1, ["Parameter", "Score", "Max", "Pct %", "NA", "Rationale", "Validation Notes"])
    for i, rs in enumerate(data["rubric_scores"], 2):
        body_row(ws3, i, [
            rs.get("parameter_name", rs.get("parameter_id", "")),
            rs.get("score", 0),
            rs.get("max_points", 0),
            f"{rs.get('percentage', 0):.1f}%",
            "Yes" if rs.get("is_na") else "No",
            _clean(rs.get("rationale", ""), 800),
            _clean(rs.get("validation_notes", ""), 600),
        ], alt=(i % 2 == 0))
        ws3.row_dimensions[i].height = 60

    # ── Sheet 4: Failure Moments ──────────────────────────────────────────
    ws4 = wb.create_sheet("Failure Moments")
    set_col_widths(ws4, [12, 10, 40, 50])
    hdr_row(ws4, 1, ["Stage", "Timestamp", "Transcript Snippet", "Explanation"])
    for i, fm in enumerate(data["failure_moments"], 2):
        body_row(ws4, i, [
            fm.get("stage", ""),
            _fmt_time(fm.get("timestamp", 0)),
            _clean(fm.get("transcript_snippet", ""), 400),
            _clean(fm.get("explanation", ""), 500),
        ], alt=(i % 2 == 0))
        ws4.row_dimensions[i].height = 45

    # ── Sheet 5: Emotional Insights ───────────────────────────────────────
    ws5 = wb.create_sheet("Emotional Insights")
    set_col_widths(ws5, [12, 12, 15, 60])
    hdr_row(ws5, 1, ["Stage", "Timestamp", "Speaker", "Observation"])
    for i, ei in enumerate(data["emotional_insights"], 2):
        body_row(ws5, i, [
            ei.get("stage", ""),
            _fmt_time(ei.get("timestamp", 0)),
            ei.get("speaker", ""),
            _clean(ei.get("observation", ""), 500),
        ], alt=(i % 2 == 0))
        ws5.row_dimensions[i].height = 40

    # ── Sheet 6: Emotion Analytics ────────────────────────────────────────
    ws6 = wb.create_sheet("Emotion Analytics")
    set_col_widths(ws6, [20, 15, 15, 60])
    ea = data["emotion_analytics"]
    hdr_row(ws6, 1, ["Emotion", "Percentage", "Duration (s)", "Summary"])
    r = 2
    if ea:
        dist = json.loads(ea.get("emotion_distribution", "{}") or "{}")
        durs = json.loads(ea.get("emotion_durations", "{}") or "{}")
        summary = _clean(ea.get("summary", ""), 500)
        for emotion, pct in sorted(dist.items(), key=lambda x: -x[1]):
            body_row(ws6, r, [
                emotion.title(),
                f"{pct:.1f}%",
                f"{durs.get(emotion, 0):.1f}s",
                summary if r == 2 else "",
            ], alt=(r % 2 == 0))
            r += 1

    # ── Sheet 7: Full Transcript ──────────────────────────────────────────
    ws7 = wb.create_sheet("Transcript")
    set_col_widths(ws7, [8, 14, 10, 14, 70])
    hdr_row(ws7, 1, ["Time", "Speaker", "Stage", "Emotion", "Text"])
    for i, seg in enumerate(data["segments"], 2):
        body_row(ws7, i, [
            _fmt_time(seg.get("start_time", 0)),
            seg.get("speaker", ""),
            seg.get("stage", ""),
            seg.get("emotion", "neutral"),
            _clean(seg.get("text", ""), 500),
        ], alt=(i % 2 == 0))

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# Supabase Storage uploader
# ─────────────────────────────────────────────────────────────────────────────

def _upload_to_storage(
    file_bytes: bytes,
    bucket: str,
    path: str,
    content_type: str,
) -> str:
    """
    Upload file to Supabase Storage and return public URL.
    Creates bucket if it doesn't exist.
    """
    from .database import get_supabase
    db = get_supabase()

    try:
        db.storage.from_(bucket).upload(
            path=path,
            file=file_bytes,
            file_options={"content-type": content_type, "upsert": "true"},
        )
    except Exception as e:
        # If bucket doesn't exist, create it then retry
        if "not found" in str(e).lower() or "does not exist" in str(e).lower():
            db.storage.create_bucket(bucket, options={"public": True})
            db.storage.from_(bucket).upload(
                path=path,
                file=file_bytes,
                file_options={"content-type": content_type, "upsert": "true"},
            )
        else:
            raise

    url = db.storage.from_(bucket).get_public_url(path)
    return url


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────────

def generate_and_upload_reports(call_id: str) -> Dict[str, str]:
    """
    Generate PDF and Excel audit packs for a call, upload to Supabase Storage,
    and save the URLs back to the calls table.

    Args:
        call_id: UUID of the call from the calls table.

    Returns:
        {"pdf_url": "...", "excel_url": "..."}
    """
    logger.info("Generating audit reports for call: %s", call_id)

    # 1 — Fetch all data
    data = _fetch_call_data(call_id)
    call = data["call"]
    filename_base = call.get("audio_filename", call_id).replace(" ", "_").replace(".wav", "").replace(".mp3", "")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_stem = f"{filename_base}_{timestamp}"

    # 2 — Generate PDF
    logger.info("Generating PDF...")
    pdf_bytes = _generate_pdf(data)
    pdf_path  = f"reports/{call_id}/{file_stem}.pdf"
    pdf_url   = _upload_to_storage(pdf_bytes, "audit-reports", pdf_path, "application/pdf")
    logger.info("PDF uploaded: %s", pdf_url)

    # 3 — Generate Excel
    logger.info("Generating Excel...")
    xlsx_bytes = _generate_excel(data)
    xlsx_path  = f"reports/{call_id}/{file_stem}.xlsx"
    xlsx_url   = _upload_to_storage(xlsx_bytes, "audit-reports", xlsx_path,
                                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    logger.info("Excel uploaded: %s", xlsx_url)

    # 4 — Save URLs back to calls table
    from .database import get_supabase
    db = get_supabase()
    db.table("calls").update({
        "pdf_report_url":   pdf_url,
        "excel_report_url": xlsx_url,
    }).eq("id", call_id).execute()
    logger.info("Report URLs saved to calls table for call: %s", call_id)

    return {"pdf_url": pdf_url, "excel_url": xlsx_url}
