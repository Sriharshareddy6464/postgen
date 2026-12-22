"""ComfyUI adapter interface behind `COMFYUI_MODE=mock|live`."""

from __future__ import annotations

import hashlib
import io
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx
from PIL import Image, ImageDraw

from worker.app.config import WorkerSettings

# All target dimensions are strictly positive multiples of 8.
TARGET_ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "4:5": (896, 1120),
    "9:16": (720, 1280),
    "16:9": (1280, 720),
}


@dataclass(frozen=True)
class RenderRequest:
    workflow: dict[str, Any]
    aspect_ratio: str
    style_key: str
    prompt: str
    seed: int
    reference_image_bytes: bytes | None = None
    reference_image_name: str = "approved_concept.png"


class ComfyUIError(RuntimeError):
    """Raised when live ComfyUI submission, polling, or image fetch fails."""


class ComfyUIAdapter(ABC):
    @abstractmethod
    def render(self, request: RenderRequest) -> bytes:
        """Execute a validated API workflow and return raw PNG bytes."""


class MockComfyUIAdapter(ComfyUIAdapter):
    """Deterministic Pillow renderer at exact target aspect ratios for offline/CI runs."""

    def render(self, request: RenderRequest) -> bytes:
        if request.aspect_ratio not in TARGET_ASPECT_DIMENSIONS:
            raise ValueError(f"Unsupported aspect ratio '{request.aspect_ratio}'.")
        width, height = TARGET_ASPECT_DIMENSIONS[request.aspect_ratio]

        digest = hashlib.sha256(
            f"{request.prompt}|{request.seed}|{request.style_key}|{request.aspect_ratio}".encode()
        ).digest()
        c1 = (40 + digest[0] % 140, 40 + digest[1] % 140, 60 + digest[2] % 140)
        c2 = (80 + digest[3] % 150, 70 + digest[4] % 150, 90 + digest[5] % 150)

        img = Image.new("RGB", (width, height), color=c1)
        draw = ImageDraw.Draw(img)
        # Subtle deterministic diagonal gradient bands.
        steps = 12
        band_h = max(1, height // steps)
        for i in range(steps):
            ratio = i / max(steps - 1, 1)
            rgb = (
                int(c1[0] + (c2[0] - c1[0]) * ratio),
                int(c1[1] + (c2[1] - c1[1]) * ratio),
                int(c1[2] + (c2[2] - c1[2]) * ratio),
            )
            draw.rectangle([0, i * band_h, width, (i + 1) * band_h], fill=rgb)

        # Decorative center pedestal frame reserving anchor space for logo/packshot.
        pad_x = int(width * 0.14)
        pad_y = int(height * 0.14)
        draw.rounded_rectangle(
            [pad_x, pad_y, width - pad_x, height - pad_y],
            radius=28,
            outline=(255, 255, 255),
            width=3,
        )
        draw.text(
            (pad_x + 24, pad_y + 24),
            f"MOCK RENDER | {request.style_key} | {request.aspect_ratio} | seed={request.seed}",
            fill=(255, 255, 255),
        )

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()


class LiveComfyUIAdapter(ComfyUIAdapter):
    """Async HTTP `/prompt` + `/history/{prompt_id}` + `/view` client for headless ComfyUI."""

    def __init__(
        self,
        *,
        base_url: str,
        poll_interval_sec: float = 1.0,
        timeout_sec: float = 180.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not base_url or not base_url.strip():
            raise ComfyUIError("COMFYUI_BASE_URL must be configured when COMFYUI_MODE=live.")
        self.base_url = base_url.rstrip("/")
        self.poll_interval_sec = poll_interval_sec
        self.timeout_sec = timeout_sec
        self._http = http_client or httpx.Client(timeout=30.0)

    def _upload_reference_image(self, image_bytes: bytes, filename: str) -> None:
        resp = self._http.post(
            f"{self.base_url}/upload/image",
            files={"image": (filename, image_bytes, "image/png")},
            data={"overwrite": "true"},
        )
        resp.raise_for_status()

    def _submit_prompt(self, workflow: dict[str, Any]) -> str:
        resp = self._http.post(f"{self.base_url}/prompt", json={"prompt": workflow})
        resp.raise_for_status()
        prompt_id = resp.json().get("prompt_id")
        if not prompt_id:
            raise ComfyUIError("ComfyUI /prompt response did not contain 'prompt_id'.")
        return str(prompt_id)

    def _poll_history(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout_sec
        while time.monotonic() < deadline:
            resp = self._http.get(f"{self.base_url}/history/{prompt_id}")
            resp.raise_for_status()
            history = resp.json()
            entry = history.get(prompt_id)
            if isinstance(entry, dict):
                status_info = entry.get("status", {})
                if status_info.get("status_str") == "error":
                    raise ComfyUIError(f"ComfyUI execution failed for prompt {prompt_id}: {status_info}")
                outputs = entry.get("outputs", {})
                if outputs:
                    return entry
            time.sleep(self.poll_interval_sec)
        raise ComfyUIError(f"Timed out waiting for ComfyUI prompt {prompt_id} after {self.timeout_sec}s.")

    def _fetch_first_image(self, history_entry: dict[str, Any]) -> bytes:
        outputs = history_entry.get("outputs", {})
        for node_output in outputs.values():
            images = node_output.get("images", []) if isinstance(node_output, dict) else []
            if images:
                img_meta = images[0]
                resp = self._http.get(
                    f"{self.base_url}/view",
                    params={
                        "filename": img_meta["filename"],
                        "subfolder": img_meta.get("subfolder", ""),
                        "type": img_meta.get("type", "output"),
                    },
                )
                resp.raise_for_status()
                return resp.content
        raise ComfyUIError("ComfyUI history completed without output images.")

    def render(self, request: RenderRequest) -> bytes:
        if request.reference_image_bytes is not None:
            self._upload_reference_image(request.reference_image_bytes, request.reference_image_name)
        prompt_id = self._submit_prompt(request.workflow)
        history_entry = self._poll_history(prompt_id)
        return self._fetch_first_image(history_entry)


def get_comfyui_adapter(settings: WorkerSettings) -> ComfyUIAdapter:
    if settings.comfyui_mode == "live":
        return LiveComfyUIAdapter(
            base_url=settings.comfyui_base_url,
            poll_interval_sec=settings.comfyui_poll_interval_sec,
            timeout_sec=settings.comfyui_timeout_sec,
        )
    return MockComfyUIAdapter()
