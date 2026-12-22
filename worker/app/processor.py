"""Pure, dependency-injected worker job processor (queue -> render -> post-process -> S3 -> event)."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from worker.app.comfyui_adapter import TARGET_ASPECT_DIMENSIONS, ComfyUIAdapter, RenderRequest
from worker.app.postprocessor import PostProcessOptions, postprocess_render
from worker.app.workflow_loader import WorkflowLoader

logger = logging.getLogger(__name__)

FANOUT_TEMPLATE_BY_RATIO: dict[str, str] = {
    "1:1": "fanout_1x1_carousel.json",
    "4:5": "fanout_4x5_ig_feed.json",
    "9:16": "fanout_9x16_reels_story.json",
    "16:9": "fanout_16x9_youtube_linkedin.json",
}

STYLE_TEMPLATE_BY_KEY: dict[str, str] = {
    "bw_line_sketch": "style_bw_line_sketch_1x1.json",
    "minimalist_vector": "style_minimalist_vector_1x1.json",
    "hyper_realistic_studio": "style_hyper_realistic_studio_1x1.json",
    "festive_3d": "style_festive_3d_1x1.json",
}


class StoragePort(Protocol):
    def download_bytes(self, bucket: str, s3_key: str) -> bytes: ...
    def upload_bytes(self, bucket: str, s3_key: str, data: bytes, *, content_type: str) -> str: ...


class EventPort(Protocol):
    def publish(self, campaign_id: str, event_type: str, data: dict[str, Any]) -> None: ...


@dataclass(frozen=True)
class RenderedAssetResult:
    aspect_ratio: str
    s3_key: str
    seed: int
    sha256: str
    provenance: dict[str, str]
    spec_watermark_applied: bool
    asci_disclosure_required: bool


def _assert_tenant_key(s3_key: str, client_id: str) -> None:
    if not s3_key or ".." in s3_key or "\\" in s3_key or s3_key.startswith("/"):
        raise ValueError(f"Invalid S3 key '{s3_key}'.")
    if not s3_key.startswith((f"clients/{client_id}/", f"campaigns/{client_id}/")):
        raise PermissionError(f"Cross-tenant S3 key rejected for client '{client_id}': {s3_key}")


class WorkerProcessor:
    def __init__(
        self,
        *,
        workflow_loader: WorkflowLoader,
        adapter: ComfyUIAdapter,
        storage: StoragePort,
        events: EventPort,
        bucket_assets: str = "brand-assets",
        bucket_exports: str = "campaign-outputs",
        default_model_name: str = "qwen-image-fp8.safetensors",
        max_batch_size: int = 1,
    ) -> None:
        self.workflow_loader = workflow_loader
        self.adapter = adapter
        self.storage = storage
        self.events = events
        self.bucket_assets = bucket_assets
        self.bucket_exports = bucket_exports
        self.default_model_name = default_model_name
        self.max_batch_size = max_batch_size

    def _optional_download(self, s3_key: str | None, client_id: str, bucket: str) -> bytes | None:
        if not s3_key:
            return None
        _assert_tenant_key(s3_key, client_id)
        return self.storage.download_bytes(bucket, s3_key)

    def _resolve_template(self, payload: dict[str, Any], aspect_ratio: str) -> str:
        job_type = payload["job_type"]
        if job_type == "ASPECT_RATIO_FANOUT":
            return str(payload.get("workflow_template") or FANOUT_TEMPLATE_BY_RATIO[aspect_ratio])
        style_key = str(payload.get("style_key", "minimalist_vector"))
        return str(
            payload.get("workflow_template")
            or STYLE_TEMPLATE_BY_KEY.get(style_key, "style_minimalist_vector_1x1.json")
        )

    def process_job(self, payload: dict[str, Any]) -> list[RenderedAssetResult]:
        job_id = str(payload.get("job_id") or uuid.uuid4())
        campaign_id = str(payload["campaign_id"])
        client_id = str(payload["client_id"])
        job_type = str(payload["job_type"])

        prompt = str(payload.get("prompt", ""))
        negative_prompt = str(
            payload.get(
                "negative_prompt",
                "garbled text, distorted logo, fake watermark, altered packaging, low quality",
            )
        )
        style_key = str(payload.get("style_key", "minimalist_vector"))
        model_key = str(payload.get("model_key", "qwen-image"))
        model_name = str(payload.get("model_filename") or self.default_model_name)
        license_name = str(payload.get("license_name", "Apache 2.0"))
        client_profile_type = str(payload.get("client_profile_type", "INTERNAL_SPEC"))
        requires_spec_watermark = bool(payload.get("requires_spec_watermark", False))
        asci_disclosure_required = bool(payload.get("asci_disclosure_required", False))
        disclosure_label = str(payload.get("disclosure_label") or "Visual created using AI")
        sponsored_label = payload.get("sponsored_label")

        brand_logo_bytes = self._optional_download(
            payload.get("logo_s3_key"), client_id, self.bucket_assets
        )
        packshot_bytes = self._optional_download(
            payload.get("packshot_s3_key"), client_id, self.bucket_assets
        )
        reference_bytes = self._optional_download(
            payload.get("reference_s3_key"), client_id, self.bucket_exports
        )

        if job_type == "GENERATE_CONCEPT_PREVIEWS":
            seeds = [int(s) for s in payload.get("seeds", [101, 202, 303])]
            targets = [("1:1", seed) for seed in seeds]
            batch_prefix = "preview"
        elif job_type == "ASPECT_RATIO_FANOUT":
            base_seed = int(payload.get("seed", 42))
            ratios = [str(r) for r in payload.get("aspect_ratios", ["1:1", "4:5", "9:16", "16:9"])]
            targets = [(ratio, base_seed) for ratio in ratios]
            batch_prefix = "fanout"
        else:
            raise ValueError(f"Unsupported worker job_type '{job_type}'.")

        self.events.publish(
            campaign_id,
            "job.started",
            {"job_id": job_id, "job_type": job_type, "total_outputs": len(targets)},
        )

        results: list[RenderedAssetResult] = []
        for idx, (aspect_ratio, seed) in enumerate(targets):
            width, height = TARGET_ASPECT_DIMENSIONS[aspect_ratio]
            template_name = self._resolve_template(payload, aspect_ratio)

            mutations: dict[str, Any] = {
                "model_name": model_name,
                "prompt": prompt,
                "negative_prompt": negative_prompt,
                "seed": seed,
            }
            if job_type == "GENERATE_CONCEPT_PREVIEWS":
                mutations["width"] = width
                mutations["height"] = height
                mutations["batch_size"] = min(1, self.max_batch_size)
            else:
                mutations["reference_image"] = "approved_concept.png"

            workflow = self.workflow_loader.build_workflow(template_name, mutations)
            raw_png = self.adapter.render(
                RenderRequest(
                    workflow=workflow,
                    aspect_ratio=aspect_ratio,
                    style_key=style_key,
                    prompt=prompt,
                    seed=seed,
                    reference_image_bytes=reference_bytes,
                )
            )

            # Deterministic post-processor runs identically for BOTH mock and live renders.
            final_png, provenance = postprocess_render(
                raw_png,
                PostProcessOptions(
                    requires_spec_watermark=requires_spec_watermark,
                    asci_disclosure_required=asci_disclosure_required,
                    disclosure_label=disclosure_label,
                    sponsored_label=str(sponsored_label) if sponsored_label else None,
                    model_key=model_key,
                    license_name=license_name,
                    campaign_id=campaign_id,
                    client_profile_type=client_profile_type,
                    style_key=style_key,
                    aspect_ratio=aspect_ratio,
                    seed=seed,
                    brand_logo_bytes=brand_logo_bytes,
                    packshot_bytes=packshot_bytes,
                ),
            )

            safe_ratio = aspect_ratio.replace(":", "x")
            s3_key = f"campaigns/{client_id}/{campaign_id}/{batch_prefix}_{safe_ratio}_{idx + 1}.png"
            _assert_tenant_key(s3_key, client_id)
            sha256 = self.storage.upload_bytes(
                self.bucket_exports,
                s3_key,
                final_png,
                content_type="image/png",
            )
            results.append(
                RenderedAssetResult(
                    aspect_ratio=aspect_ratio,
                    s3_key=s3_key,
                    seed=seed,
                    sha256=sha256,
                    provenance=provenance,
                    spec_watermark_applied=requires_spec_watermark,
                    asci_disclosure_required=asci_disclosure_required,
                )
            )
            self.events.publish(
                campaign_id,
                "render.completed",
                {
                    "job_id": job_id,
                    "aspect_ratio": aspect_ratio,
                    "s3_key": s3_key,
                    "seed": seed,
                    "index": idx + 1,
                    "total": len(targets),
                },
            )

        self.events.publish(
            campaign_id,
            "job.succeeded",
            {
                "job_id": job_id,
                "job_type": job_type,
                "outputs": [
                    {
                        "aspect_ratio": r.aspect_ratio,
                        "s3_key": r.s3_key,
                        "seed": r.seed,
                        "sha256": r.sha256,
                        "spec_watermark_applied": r.spec_watermark_applied,
                        "asci_disclosure_required": r.asci_disclosure_required,
                    }
                    for r in results
                ],
            },
        )
        return results
