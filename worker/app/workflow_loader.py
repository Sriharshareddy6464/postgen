"""Versioned ComfyUI API-format workflow loader with strict node whitelist.

Security & Engineering Invariants (AGENTS.md Section 1.3):
- Never constructs ComfyUI node graphs via dynamic string concatenation.
- Mutates ONLY explicitly mapped `(node_id, input_key)` pairs from `manifest.json`.
- Validates every node's `class_type` against the manifest whitelist before submission.
- Enforces `width` and `height` as positive multiples of 8.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


class WorkflowValidationError(ValueError):
    """Raised when a ComfyUI workflow template or mutation violates schema/whitelist rules."""


def _validate_multiple_of_8(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise WorkflowValidationError(f"'{name}' must be an integer, got {type(value).__name__}.")
    if value <= 0 or value % 8 != 0:
        raise WorkflowValidationError(f"'{name}' must be a positive multiple of 8, got {value}.")
    return value


class WorkflowLoader:
    def __init__(self, workflows_dir: str | Path = "backend/app/workflows") -> None:
        self.workflows_dir = Path(workflows_dir)
        manifest_path = self.workflows_dir / "manifest.json"
        if not manifest_path.is_file():
            raise WorkflowValidationError(f"Workflow manifest not found at '{manifest_path}'.")
        self.manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.allowed_class_types: frozenset[str] = frozenset(
            self.manifest.get("allowed_class_types", [])
        )
        self.templates: dict[str, Any] = self.manifest.get("templates", {})

    def validate_whitelist(self, workflow: dict[str, Any]) -> None:
        if not isinstance(workflow, dict) or not workflow:
            raise WorkflowValidationError("Workflow JSON must be a non-empty object.")
        for node_id, node in workflow.items():
            if not isinstance(node, dict):
                raise WorkflowValidationError(f"Node '{node_id}' must be an object.")
            class_type = node.get("class_type")
            if not isinstance(class_type, str) or class_type not in self.allowed_class_types:
                raise WorkflowValidationError(
                    f"Disallowed ComfyUI class_type '{class_type}' on node '{node_id}'."
                )
            if not isinstance(node.get("inputs"), dict):
                raise WorkflowValidationError(f"Node '{node_id}' is missing an 'inputs' object.")

    def load_template(self, template_name: str) -> dict[str, Any]:
        if template_name not in self.templates:
            raise WorkflowValidationError(f"Unknown workflow template '{template_name}'.")
        template_path = self.workflows_dir / template_name
        if not template_path.is_file():
            raise WorkflowValidationError(f"Workflow template file missing: '{template_path}'.")
        workflow = json.loads(template_path.read_text(encoding="utf-8"))
        self.validate_whitelist(workflow)
        return copy.deepcopy(workflow)

    def build_workflow(
        self,
        template_name: str,
        mutations: dict[str, Any],
    ) -> dict[str, Any]:
        """Clone a versioned API template and mutate ONLY manifest-mapped node inputs."""
        workflow = self.load_template(template_name)
        meta = self.templates[template_name]
        mutable_fields: dict[str, dict[str, str]] = meta.get("mutable_fields", {})

        for field_name, raw_value in mutations.items():
            if raw_value is None:
                continue
            if field_name not in mutable_fields:
                raise WorkflowValidationError(
                    f"Mutation field '{field_name}' is not whitelisted for template '{template_name}'."
                )

            value = raw_value
            if field_name in {"width", "height"}:
                value = _validate_multiple_of_8(field_name, value)
            elif field_name in {"pad_left", "pad_top", "pad_right", "pad_bottom"}:
                if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value % 8 != 0:
                    raise WorkflowValidationError(
                        f"'{field_name}' must be a non-negative multiple of 8, got {value}."
                    )
            elif field_name == "seed":
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise WorkflowValidationError(f"'seed' must be a non-negative integer, got {value}.")
            elif field_name == "batch_size":
                if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                    raise WorkflowValidationError(f"'batch_size' must be >= 1, got {value}.")
            elif field_name == "lora_strength":
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not (0.0 <= float(value) <= 2.0):
                    raise WorkflowValidationError(f"'lora_strength' must be within [0.0, 2.0], got {value}.")
                value = float(value)

            mapping = mutable_fields[field_name]
            node_id = mapping["node_id"]
            input_key = mapping["input_key"]
            if node_id not in workflow:
                raise WorkflowValidationError(
                    f"Manifest node_id '{node_id}' missing in template '{template_name}'."
                )
            workflow[node_id]["inputs"][input_key] = value

        # Re-validate after mutation so graph invariants remain intact.
        self.validate_whitelist(workflow)
        return workflow
