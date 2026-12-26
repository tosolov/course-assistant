from __future__ import annotations

from pathlib import Path
from typing import Optional

from app.config import materials_dir

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".heic"}
MAX_PPTX_IMAGES = 15
MAX_PDF_RENDER_PAGES = 30
PDF_RENDER_DPI = 110


def detect_material_kind(filename: str) -> Optional[str]:
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext == ".pptx":
        return "pptx"
    if ext == ".pdf":
        return "pdf"
    return None


def _iter_shapes_recursive(shapes):
    for shape in shapes:
        yield shape
        if hasattr(shape, "shapes"):
            yield from _iter_shapes_recursive(shape.shapes)


def _ext_from_content_type(content_type: str, fallback: str = ".png") -> str:
    ct = (content_type or "").lower()
    if "jpeg" in ct or "jpg" in ct:
        return ".jpg"
    if "png" in ct:
        return ".png"
    if "webp" in ct:
        return ".webp"
    if "gif" in ct:
        return ".gif"
    if "bmp" in ct:
        return ".bmp"
    return fallback


def extract_pptx(path: str | Path, out_dir: Path) -> tuple[str, list[str]]:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    prs = Presentation(str(path))
    slide_blocks: list[str] = []
    image_paths: list[str] = []

    for idx, slide in enumerate(prs.slides, 1):
        lines: list[str] = []
        for shape in _iter_shapes_recursive(slide.shapes):
            if getattr(shape, "has_text_frame", False) and shape.text_frame is not None:
                t = shape.text_frame.text.strip()
                if t:
                    lines.append(t)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        lines.append(" | ".join(cells))
            if len(image_paths) < MAX_PPTX_IMAGES and (
                shape.shape_type == MSO_SHAPE_TYPE.PICTURE or hasattr(shape, "image")
            ):
                try:
                    img = shape.image
                    ext = _ext_from_content_type(getattr(img, "content_type", ""))
                    if getattr(img, "ext", None):
                        ext = "." + str(img.ext).lstrip(".").lower()
                    img_file = out_dir / f"img_{len(image_paths) + 1:02d}{ext}"
                    img_file.write_bytes(img.blob)
                    image_paths.append(str(img_file))
                except Exception:
                    pass

        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"[备注] {notes}")

        body = "\n".join(lines) if lines else "(无文字内容)"
        slide_blocks.append(f"第{idx}页:\n{body}")

    return "\n\n".join(slide_blocks), image_paths


def extract_pdf(path: str | Path, out_dir: Path) -> tuple[str, list[str]]:
    import fitz

    doc = fitz.open(str(path))
    try:
        pages_text: list[str] = []
        total_chars = 0
        for i, page in enumerate(doc, 1):
            t = page.get_text("text").strip()
            total_chars += len(t)
            pages_text.append(f"第{i}页:\n{t}")

        full_text = "\n\n".join(pages_text)
        image_paths: list[str] = []
        page_count = len(doc)
        avg_chars = (total_chars / page_count) if page_count > 0 else 0.0

        if page_count > 0 and avg_chars < 100:
            for i in range(min(MAX_PDF_RENDER_PAGES, page_count)):
                pix = doc[i].get_pixmap(dpi=PDF_RENDER_DPI)
                img_file = out_dir / f"page_{i + 1:03d}.png"
                pix.save(str(img_file))
                image_paths.append(str(img_file))

        return full_text, image_paths
    finally:
        doc.close()


def process_material(material_id: int, kind: str, src_path: Path) -> tuple[str, str, list[str]]:
    """Extract text and images into data/materials/{id}/. Returns (extracted_text, text_path, image_paths)."""
    out_dir = materials_dir() / str(material_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    if kind == "image":
        return "", "", [str(src_path)]

    if kind == "pptx":
        text, images = extract_pptx(src_path, out_dir)
        text_file = out_dir / "text.txt"
        text_file.write_text(text, encoding="utf-8")
        return text, str(text_file), images

    if kind == "pdf":
        text, images = extract_pdf(src_path, out_dir)
        text_file = out_dir / "text.txt"
        text_file.write_text(text, encoding="utf-8")
        return text, str(text_file), images

    raise ValueError(f"Unsupported material kind: {kind}")
