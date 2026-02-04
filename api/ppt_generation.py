"""
PPTX generation with dynamic templates and layout mapping.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Inches, Pt

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent / "ppt_templates"
MANIFEST_PATH = TEMPLATES_DIR / "manifest.json"

_FORMAT_RE = re.compile(r"\{([^{}]+)\}")


def list_templates() -> List[Dict[str, Any]]:
    """Return template metadata from manifest or directory scan."""
    if MANIFEST_PATH.exists():
        manifest = _read_json(MANIFEST_PATH)
        return manifest.get("templates", [])
    templates = []
    for path in TEMPLATES_DIR.glob("*.json"):
        if path.name == "manifest.json":
            continue
        try:
            data = _read_json(path)
            templates.append(
                {
                    "id": data.get("id", path.stem),
                    "name": data.get("name", path.stem),
                    "description": data.get("description", ""),
                    "file": path.name,
                }
            )
        except Exception as exc:
            logger.warning("Skipping template %s: %s", path, exc)
    return templates


def generate_pptx_bytes(
    template_id: str,
    data: Dict[str, Any],
    mode: Optional[str] = None,
) -> Tuple[bytes, str]:
    """Generate a PPTX file from a template and input data."""
    template, template_path = _load_template(template_id)
    pptx = _build_presentation(template, template_path, data, mode)
    buffer = io.BytesIO()
    pptx.save(buffer)
    filename = f"{template_id}-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.pptx"
    return buffer.getvalue(), filename


def _build_presentation(
    template: Dict[str, Any],
    template_path: Path,
    data: Dict[str, Any],
    mode: Optional[str],
) -> Presentation:
    base_pptx = template.get("base_pptx")
    pptx_path = _resolve_asset_path(template_path.parent, base_pptx) if base_pptx else None
    if pptx_path and pptx_path.exists():
        prs = Presentation(str(pptx_path))
    else:
        prs = Presentation()
        page = template.get("page", {})
        width_in = page.get("width_in")
        height_in = page.get("height_in")
        if width_in and height_in:
            prs.slide_width = Inches(float(width_in))
            prs.slide_height = Inches(float(height_in))

    slide_width_in = prs.slide_width / 914400
    slide_height_in = prs.slide_height / 914400

    default_layout_index = template.get("default_layout_index", 6)
    slides = template.get("slides", [])
    for slide_cfg in slides:
        layout_index = slide_cfg.get("layout_index", default_layout_index)
        if layout_index >= len(prs.slide_layouts):
            layout_index = 0
        slide = prs.slides.add_slide(prs.slide_layouts[layout_index])

        background = slide_cfg.get("background")
        if background:
            _add_background(slide, background, slide_width_in, slide_height_in, template_path.parent)

        elements = slide_cfg.get("elements", [])
        for element in elements:
            _render_element(
                slide,
                element,
                data,
                slide_width_in,
                slide_height_in,
                template_path.parent,
            )

    return prs


def _render_element(
    slide,
    element: Dict[str, Any],
    data: Dict[str, Any],
    slide_width_in: float,
    slide_height_in: float,
    template_dir: Path,
) -> None:
    element_type = element.get("type", "text")
    if element_type == "image":
        _add_image_element(slide, element, slide_width_in, slide_height_in, template_dir)
        return

    text_value = _resolve_text_value(element, data)
    if element_type == "list":
        _add_list_element(slide, element, text_value, slide_width_in, slide_height_in)
        return

    _add_text_element(slide, element, text_value, slide_width_in, slide_height_in)


def _add_background(slide, background: Dict[str, Any], width_in: float, height_in: float, template_dir: Path) -> None:
    img_data = background.get("data")
    img_path = background.get("path")
    if img_data:
        stream = _decode_base64(img_data)
        if stream:
            slide.shapes.add_picture(stream, Inches(0), Inches(0), Inches(width_in), Inches(height_in))
            return
    if img_path:
        resolved = _resolve_asset_path(template_dir, img_path)
        if resolved and resolved.exists():
            slide.shapes.add_picture(str(resolved), Inches(0), Inches(0), Inches(width_in), Inches(height_in))


def _add_image_element(
    slide,
    element: Dict[str, Any],
    slide_width_in: float,
    slide_height_in: float,
    template_dir: Path,
) -> None:
    x = _parse_length(element.get("x"), slide_width_in)
    y = _parse_length(element.get("y"), slide_height_in)
    w = _parse_length(element.get("w"), slide_width_in)
    h = _parse_length(element.get("h"), slide_height_in)
    img_data = element.get("data")
    img_path = element.get("path")
    if img_data:
        stream = _decode_base64(img_data)
        if stream:
            slide.shapes.add_picture(stream, x, y, w, h)
            return
    if img_path:
        resolved = _resolve_asset_path(template_dir, img_path)
        if resolved and resolved.exists():
            slide.shapes.add_picture(str(resolved), x, y, w, h)


def _add_text_element(
    slide,
    element: Dict[str, Any],
    text_value: str,
    slide_width_in: float,
    slide_height_in: float,
) -> None:
    x = _parse_length(element.get("x"), slide_width_in)
    y = _parse_length(element.get("y"), slide_height_in)
    w = _parse_length(element.get("w"), slide_width_in)
    h = _parse_length(element.get("h"), slide_height_in)
    shape = slide.shapes.add_textbox(x, y, w, h)
    text_frame = shape.text_frame
    text_frame.clear()
    text_frame.word_wrap = True
    if element.get("auto_fit"):
        text_frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    p = text_frame.paragraphs[0]
    p.text = text_value or ""
    _apply_text_style(p, element)


def _add_list_element(
    slide,
    element: Dict[str, Any],
    text_value: Any,
    slide_width_in: float,
    slide_height_in: float,
) -> None:
    x = _parse_length(element.get("x"), slide_width_in)
    y = _parse_length(element.get("y"), slide_height_in)
    w = _parse_length(element.get("w"), slide_width_in)
    h = _parse_length(element.get("h"), slide_height_in)
    shape = slide.shapes.add_textbox(x, y, w, h)
    text_frame = shape.text_frame
    text_frame.clear()
    text_frame.word_wrap = True
    if element.get("auto_fit"):
        text_frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
    items = text_value if isinstance(text_value, list) else []
    if not items:
        items = [str(text_value)] if text_value else []
    for idx, item in enumerate(items):
        paragraph = text_frame.paragraphs[0] if idx == 0 else text_frame.add_paragraph()
        paragraph.text = str(item)
        paragraph.level = 0
        paragraph.font.size = Pt(element.get("font", {}).get("size", 14))
        _apply_text_style(paragraph, element)


def _apply_text_style(paragraph, element: Dict[str, Any]) -> None:
    font_cfg = element.get("font", {})
    if font_cfg.get("size"):
        paragraph.font.size = Pt(font_cfg["size"])
    if font_cfg.get("name"):
        paragraph.font.name = font_cfg["name"]
    if font_cfg.get("bold") is True:
        paragraph.font.bold = True
    if font_cfg.get("italic") is True:
        paragraph.font.italic = True
    if font_cfg.get("color"):
        paragraph.font.color.rgb = _parse_color(font_cfg["color"])
    align = element.get("align")
    if align:
        paragraph.alignment = _parse_alignment(align)


def _resolve_text_value(element: Dict[str, Any], data: Dict[str, Any]) -> Any:
    if "text" in element:
        return str(element.get("text") or "")
    if "template" in element:
        return _render_template(str(element.get("template") or ""), data)
    data_key = element.get("data_key")
    if data_key:
        value = _get_value(data, data_key)
        if value is None:
            return ""
        return value
    return ""


def _render_template(template: str, data: Dict[str, Any]) -> str:
    def replacer(match: re.Match) -> str:
        key = match.group(1).strip()
        value = _get_value(data, key)
        return "" if value is None else str(value)

    return _FORMAT_RE.sub(replacer, template)


def _get_value(data: Any, key_path: str) -> Any:
    current = data
    for part in key_path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list):
            try:
                index = int(part)
            except ValueError:
                return None
            if index < 0 or index >= len(current):
                return None
            current = current[index]
        else:
            return None
    return current


def _parse_length(value: Any, total_in: float):
    if value is None:
        return Inches(0)
    if isinstance(value, (int, float)):
        return Inches(float(value))
    if isinstance(value, str) and value.strip().endswith("%"):
        percentage = float(value.strip().replace("%", ""))
        return Inches(total_in * (percentage / 100.0))
    return Inches(float(value))


def _parse_alignment(value: str):
    value = value.lower()
    if value == "center":
        return PP_ALIGN.CENTER
    if value == "right":
        return PP_ALIGN.RIGHT
    if value == "justify":
        return PP_ALIGN.JUSTIFY
    return PP_ALIGN.LEFT


def _parse_color(value: str) -> RGBColor:
    value = value.strip().lstrip("#")
    return RGBColor.from_string(value.upper())


def _decode_base64(data: str) -> Optional[io.BytesIO]:
    try:
        if "," in data:
            data = data.split(",", 1)[1]
        decoded = base64.b64decode(data)
        return io.BytesIO(decoded)
    except Exception as exc:
        logger.warning("Invalid base64 image data: %s", exc)
        return None


def _load_template(template_id: str) -> Tuple[Dict[str, Any], Path]:
    if not TEMPLATES_DIR.exists():
        raise FileNotFoundError("Template directory not found")

    manifest = MANIFEST_PATH if MANIFEST_PATH.exists() else None
    if manifest:
        manifest_data = _read_json(manifest)
        for item in manifest_data.get("templates", []):
            if item.get("id") == template_id:
                template_file = item.get("file") or f"{template_id}.json"
                path = TEMPLATES_DIR / template_file
                if path.exists():
                    return _read_json(path), path
                raise FileNotFoundError(f"Template file not found: {path}")

    fallback_path = TEMPLATES_DIR / f"{template_id}.json"
    if fallback_path.exists():
        return _read_json(fallback_path), fallback_path
    raise FileNotFoundError(f"Template '{template_id}' not found")


def _read_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _resolve_asset_path(template_dir: Path, relative: Optional[str]) -> Optional[Path]:
    if not relative:
        return None
    candidate = Path(relative)
    if candidate.is_absolute():
        return candidate
    return template_dir / candidate
