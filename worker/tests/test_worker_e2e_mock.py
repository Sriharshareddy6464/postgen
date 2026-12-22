"""End-to-end offline mocked worker tests (queue -> mock/live render -> post-process -> S3 -> event)."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from PIL import Image

from worker.app.comfyui_adapter import (
    TARGET_ASPECT_DIMENSIONS,
    LiveComfyUIAdapter,
    MockComfyUIAdapter,
    RenderRequest,
    get_comfyui_adapter,
)
from worker.app.config import WorkerSettings
from worker.app.postprocessor import read_provenance_metadata
from worker.app.processor import WorkerProcessor
from worker.app.workflow_loader import WorkflowLoader

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / "backend" / "app" / "workflows"


class InMemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def download_bytes(self, bucket: str, s3_key: str) -> bytes:
        return self.objects[(bucket, s3_key)]

    def upload_bytes(self, bucket: str, s3_key: str, data: bytes, *, content_type: str) -> str:
        self.objects[(bucket, s3_key)] = data
        return hashlib.sha256(data).hexdigest()


class InMemoryEvents:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def publish(self, campaign_id: str, event_type: str, data: dict[str, Any]) -> None:
        self.events.append((campaign_id, event_type, data))


def _make_rgba_png(color: tuple[int, int, int, int] = (255, 200, 0, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (64, 64), color=color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.unit
@pytest.mark.compliance
def test_e2e_mocked_worker_fanout_job() -> None:
    storage = InMemoryStorage()
    events = InMemoryEvents()
    client_id = "client-a"
    campaign_id = "camp-xmas-1"

    logo_key = f"clients/{client_id}/logos/brand.png"
    ref_key = f"campaigns/{client_id}/{campaign_id}/preview_1x1_1.png"
    storage.objects[("brand-assets", logo_key)] = _make_rgba_png()
    storage.objects[("campaign-outputs", ref_key)] = _make_rgba_png((40, 80, 120, 255))

    processor = WorkerProcessor(
        workflow_loader=WorkflowLoader(WORKFLOWS_DIR),
        adapter=MockComfyUIAdapter(),
        storage=storage,
        events=events,
    )

    payload = {
        "job_id": "job-fanout-1",
        "job_type": "ASPECT_RATIO_FANOUT",
        "client_id": client_id,
        "campaign_id": campaign_id,
        "prompt": "Warm Christmas poster with festive lights",
        "style_key": "festive_3d",
        "model_key": "qwen-image",
        "model_filename": "qwen-image-fp8.safetensors",
        "license_name": "Apache 2.0",
        "client_profile_type": "INTERNAL_SPEC",
        "requires_spec_watermark": True,
        "asci_disclosure_required": True,
        "disclosure_label": "Visual created using AI",
        "seed": 123,
        "aspect_ratios": ["1:1", "4:5", "9:16", "16:9"],
        "logo_s3_key": logo_key,
        "reference_s3_key": ref_key,
    }

    results = processor.process_job(payload)
    assert len(results) == 4

    for res in results:
        raw = storage.objects[("campaign-outputs", res.s3_key)]
        with Image.open(io.BytesIO(raw)) as img:
            assert img.size == TARGET_ASPECT_DIMENSIONS[res.aspect_ratio]
        meta = read_provenance_metadata(raw)
        assert meta["postgen_ai_origin"] == "true"
        assert meta["postgen_spec_watermark"] == "true"
        assert meta["postgen_asci_disclosure"] == "Visual created using AI"

    event_types = [e[1] for e in events.events]
    assert event_types[0] == "job.started"
    assert event_types.count("render.completed") == 4
    assert event_types[-1] == "job.succeeded"


@pytest.mark.unit
@pytest.mark.compliance
def test_worker_rejects_cross_tenant_logo_key() -> None:
    processor = WorkerProcessor(
        workflow_loader=WorkflowLoader(WORKFLOWS_DIR),
        adapter=MockComfyUIAdapter(),
        storage=InMemoryStorage(),
        events=InMemoryEvents(),
    )
    with pytest.raises(PermissionError, match="Cross-tenant S3 key"):
        processor.process_job(
            {
                "job_type": "GENERATE_CONCEPT_PREVIEWS",
                "client_id": "client-a",
                "campaign_id": "camp-1",
                "logo_s3_key": "clients/client-b/logos/stolen.png",
            }
        )


@pytest.mark.unit
def test_adapter_toggle_and_live_http_flow_mocked() -> None:
    mock_settings = WorkerSettings(comfyui_mode="mock")
    assert mock_settings.worker_concurrency == 1
    assert isinstance(get_comfyui_adapter(mock_settings), MockComfyUIAdapter)

    live_settings = WorkerSettings(comfyui_mode="live", comfyui_base_url="http://comfyui:8188")
    assert isinstance(get_comfyui_adapter(live_settings), LiveComfyUIAdapter)

    fake_png = _make_rgba_png()
    mock_http = MagicMock()
    prompt_resp = MagicMock()
    prompt_resp.json.return_value = {"prompt_id": "pid-001"}
    history_resp = MagicMock()
    history_resp.json.return_value = {
        "pid-001": {
            "status": {"status_str": "success"},
            "outputs": {"8": {"images": [{"filename": "out.png", "subfolder": "", "type": "output"}]}},
        }
    }
    view_resp = MagicMock(content=fake_png)
    mock_http.post.return_value = prompt_resp
    mock_http.get.side_effect = [history_resp, view_resp]

    live_adapter = LiveComfyUIAdapter(
        base_url="http://comfyui:8188",
        poll_interval_sec=0.01,
        timeout_sec=5.0,
        http_client=mock_http,
    )
    rendered = live_adapter.render(
        RenderRequest(
            workflow={"1": {"class_type": "CheckpointLoaderSimple", "inputs": {}}},
            aspect_ratio="1:1",
            style_key="minimalist_vector",
            prompt="test",
            seed=1,
        )
    )
    assert rendered == fake_png
