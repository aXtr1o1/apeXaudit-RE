# PPT Templates

Templates are JSON files that describe slide layouts, background images, and editable text boxes.
Use these to map data into different PowerPoint designs without changing code.

## Structure

- `manifest.json` lists available templates shown in the UI.
- Each template JSON can define:
  - `page.width_in`, `page.height_in` (optional slide size)
  - `base_pptx` (optional native PPTX to load layouts from)
  - `default_layout_index` (slide layout index)
  - `slides[]` with `background` and `elements`

## Element Types

- `text`: Single text box
- `list`: Bullet list (array values)
- `image`: Image box with `path` or base64 `data`

## Example Element

```
{
  "type": "text",
  "template": "{report.summaries.overall_summary}",
  "x": 0.8,
  "y": 1.2,
  "w": 11.8,
  "h": 3.0,
  "font": { "size": 18, "color": "000000" }
}
```

## Notes

- `background.path` and `image.path` are resolved relative to this folder.
- If `base_pptx` exists, its layouts are used (native mode).
- Missing image assets are ignored (no hard failure).
