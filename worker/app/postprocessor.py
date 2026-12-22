"""Deterministic Pillow-based post-processor run identically for mock & live renders.

Stages:
1. Composite verified client packshot & transparent logo PNGs without distortion.
2. Stamp semi-transparent `"SPEC / INTERNAL PITCH ONLY"` watermark when required.
3. Apply legible visible ASCI AI-disclosure / sponsorship badge when required.
4. Embed AI-origin provenance metadata (PNG `tEXt` chunks + EXIF metadata tags).
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

SPEC_WATERMARK_TEXT = "SPEC / INTERNAL PITCH ONLY"
DEFAULT_ASCI_LABEL = "Visual created using AI"


@dataclass(frozen=True)
class PostProcessOptions:
    requires_spec_watermark: bool = False
    asci_disclosure_required: bool = False
    disclosure_label: str = DEFAULT_ASCI_LABEL
    sponsored_label: str | None = None
    model_key: str = "qwen-image"
    license_name: str = "Apache 2.0"
    campaign_id: str = ""
    client_profile_type: str = "INTERNAL_SPEC"
    style_key: str = ""
    aspect_ratio: str = "1:1"
    seed: int = 0
    brand_logo_bytes: bytes | None = None
    packshot_bytes: bytes | None = None


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fit_rgba(overlay_bytes: bytes, max_w: int, max_h: int) -> Image.Image:
    with Image.open(io.BytesIO(overlay_bytes)) as raw:
        rgba = raw.convert("RGBA")
        rgba.thumbnail((max(max_w, 1), max(max_h, 1)), Image.Resampling.LANCZOS)
        return rgba.copy()


def _composite_brand_assets(canvas: Image.Image, opts: PostProcessOptions) -> Image.Image:
    width, height = canvas.size
    if opts.packshot_bytes:
        packshot = _fit_rgba(opts.packshot_bytes, int(width * 0.42), int(height * 0.48))
        px = (width - packshot.width) // 2
        py = int(height * 0.52) - (packshot.height // 2)
        canvas.alpha_composite(packshot, dest=(px, max(0, py)))

    if opts.brand_logo_bytes:
        logo = _fit_rgba(opts.brand_logo_bytes, int(width * 0.22), int(height * 0.14))
        margin_x = max(20, int(width * 0.04))
        margin_y = max(20, int(height * 0.04))
        lx = width - logo.width - margin_x
        ly = margin_y
        canvas.alpha_composite(logo, dest=(max(0, lx), margin_y))
    return canvas


def _apply_spec_watermark(canvas: Image.Image) -> Image.Image:
    width, height = canvas.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font_size = max(18, min(width, height) // 18)
    font = _load_font(font_size)

    bbox = draw.textbbox((0, 0), SPEC_WATERMARK_TEXT, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]

    step_x = max(tw + 80, width // 2)
    step_y = max(th + 120, height // 3)
    for y in range(0, height + step_y, step_y):
        for x in range(-tw // 2, width + step_x, step_x):
            draw.text((x, y), SPEC_WATERMARK_TEXT, fill=(220, 38, 38, 115), font=font)

    rotated = overlay.rotate(24, resample=Image.Resampling.BICUBIC, expand=False)
    canvas.alpha_composite(rotated)
    return canvas


def _apply_asci_disclosure_badge(canvas: Image.Image, label: str) -> Image.Image:
    width, height = canvas.size
    text = label.strip() or DEFAULT_ASCI_LABEL
    font_size = max(13, min(width, height) // 46)
    font = _load_font(font_size)

    draw = ImageDraw.Draw(canvas)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x = max(10, font_size // 2)
    pad_y = max(6, font_size // 3)
    margin = max(16, int(min(width, height) * 0.03))

    x0 = margin
    y1 = height - margin
    y0 = max(margin, y1 - th - (pad_y * 2))
    x1 = min(width - margin, x0 + tw + (pad_x * 2))

    badge_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(badge_layer)
    bdraw.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=(15, 23, 42, 205), outline=(255, 255, 255, 180), width=1)
    bdraw.text((x0 + pad_x, y0 + pad_y - bbox[1]), text, fill=(255, 255, 255, 255), font=font)
    canvas.alpha_composite(badge_layer)
    return canvas


def build_provenance_chunks(opts: PostProcessOptions) -> dict[str, str]:
    timestamp = datetime.now(UTC).isoformat()
    label_used = ""
    if opts.asci_disclosure_required:
        label_used = opts.sponsored_label or opts.disclosure_label or DEFAULT_ASCI_LABEL
    manifest = {
        "digital_source_type": "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia",
        "ai_origin": True,
        "generator": "PostGen AI Creative Studio",
        "model_key": opts.model_key,
        "license_name": opts.license_name,
        "campaign_id": opts.campaign_id,
        "client_profile_type": opts.client_profile_type,
        "style_key": opts.style_key,
        "aspect_ratio": opts.aspect_ratio,
        "seed": opts.seed,
        "spec_watermark_applied": opts.requires_spec_watermark,
        "asci_disclosure_required": opts.asci_disclosure_required,
        "asci_disclosure_label": label_used,
        "timestamp_utc": timestamp,
    }
    return {
        "DigitalSourceType": manifest["digital_source_type"],
        "postgen_ai_origin": "true",
        "postgen_model_key": opts.model_key,
        "postgen_license": opts.license_name,
        "postgen_campaign_id": opts.campaign_id,
        "postgen_spec_watermark": str(opts.requires_spec_watermark).lower(),
        "postgen_asci_disclosure": label_used,
        "postgen_provenance_json": json.dumps(manifest, sort_keys=True),
    }


def postprocess_render(image_bytes: bytes, opts: PostProcessOptions) -> tuple[bytes, dict[str, str]]:
    """Run deterministic brand compositing, watermarking, ASCI labeling, and provenance embedding."""
    with Image.open(io.BytesIO(image_bytes)) as base:
        canvas = base.convert("RGBA")

    canvas = _composite_brand_assets(canvas, opts)

    if opts.requires_spec_watermark:
        canvas = _apply_spec_watermark(canvas)

    if opts.asci_disclosure_required:
        label = opts.disclosure_label or DEFAULT_ASCI_LABEL
        if opts.sponsored_label and opts.sponsored_label not in label:
            label = f"{label} | {opts.sponsored_label}"
        canvas = _apply_asci_disclosure_badge(canvas, label)

    provenance = build_provenance_chunks(opts)
    pnginfo = PngImagePlugin.PngInfo()
    for key, value in provenance.items():
        pnginfo.add_text(key, value)

    # Also embed EXIF Software & ImageDescription tags for standard viewers.
    exif = Image.Exif()
    exif[0x0131] = "PostGen AI Creative Studio (trainedAlgorithmicMedia)"
    exif[0x010E] = provenance["postgen_provenance_json"]

    out = io.BytesIO()
    canvas.convert("RGB").save(out, format="PNG", pnginfo=pnginfo, exif=exif.tobytes())
    return out.getvalue(), provenance


def read_provenance_metadata(png_bytes: bytes) -> dict[str, str]:
    """Read embedded PNG `tEXt` provenance metadata back from image bytes."""
    with Image.open(io.BytesIO(png_bytes)) as img:
        return {str(k): str(v) for k, v in (img.text or {}).items()}
