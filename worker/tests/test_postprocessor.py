"""Tests for deterministic Pillow post-processor (compositing, watermark, ASCI badge, provenance)."""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from worker.app.postprocessor import (
    DEFAULT_ASCI_LABEL,
    PostProcessOptions,
    postprocess_render,
    read_provenance_metadata,
)


def _make_base_png(width: int = 512, height: int = 512) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(30, 50, 90)).save(buf, format="PNG")
    return buf.getvalue()


def _make_rgba_badge(color: tuple[int, int, int, int], size: tuple[int, int] = (120, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.unit
@pytest.mark.compliance
def test_postprocessor_composites_watermark_asci_and_provenance() -> None:
    base = _make_base_png(512, 512)
    logo = _make_rgba_badge((255, 220, 0, 255), (80, 40))
    packshot = _make_rgba_badge((220, 40, 40, 255), (120, 180))

    plain_png, _ = postprocess_render(base, PostProcessOptions(model_key="qwen-image"))
    stamped_png, provenance = postprocess_render(
        base,
        PostProcessOptions(
            requires_spec_watermark=True,
            asci_disclosure_required=True,
            disclosure_label=DEFAULT_ASCI_LABEL,
            model_key="qwen-image",
            license_name="Apache 2.0",
            campaign_id="camp-123",
            client_profile_type="INTERNAL_SPEC",
            style_key="festive_3d",
            aspect_ratio="1:1",
            seed=42,
            brand_logo_bytes=logo,
            packshot_bytes=packshot,
        ),
    )

    assert stamped_png != plain_png

    with Image.open(io.BytesIO(stamped_png)) as img:
        assert img.size == (512, 512)

    meta = read_provenance_metadata(stamped_png)
    assert meta["postgen_ai_origin"] == "true"
    assert meta["DigitalSourceType"].endswith("/trainedAlgorithmicMedia")
    assert meta["postgen_model_key"] == "qwen-image"
    assert meta["postgen_license"] == "Apache 2.0"
    assert meta["postgen_campaign_id"] == "camp-123"
    assert meta["postgen_spec_watermark"] == "true"
    assert meta["postgen_asci_disclosure"] == DEFAULT_ASCI_LABEL

    parsed = json.loads(meta["postgen_provenance_json"])
    assert parsed["spec_watermark_applied"] is True
    assert parsed["asci_disclosure_required"] is True
    assert provenance["postgen_model_key"] == "qwen-image"


@pytest.mark.unit
@pytest.mark.compliance
def test_contracted_non_disclosed_omits_watermark_and_badge_but_keeps_provenance() -> None:
    base = _make_base_png(256, 256)
    output_png, _ = postprocess_render(
        base,
        PostProcessOptions(
            requires_spec_watermark=False,
            asci_disclosure_required=False,
            model_key="flux2-klein-4b",
            license_name="Apache 2.0",
            campaign_id="camp-live-1",
            client_profile_type="CONTRACTED_CLIENT",
        ),
    )
    meta = read_provenance_metadata(output_png)
    assert meta["postgen_ai_origin"] == "true"
    assert meta["postgen_spec_watermark"] == "false"
    assert meta["postgen_asci_disclosure"] == ""
