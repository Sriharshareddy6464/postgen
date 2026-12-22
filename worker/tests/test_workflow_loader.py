"""Tests for ComfyUI API-format workflow templates, mutations, and class_type whitelist."""

from __future__ import annotations

from pathlib import Path

import pytest

from worker.app.workflow_loader import WorkflowLoader, WorkflowValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / "backend" / "app" / "workflows"


@pytest.mark.unit
@pytest.mark.compliance
def test_all_versioned_templates_pass_whitelist() -> None:
    loader = WorkflowLoader(WORKFLOWS_DIR)
    assert len(loader.templates) == 8
    for template_name in loader.templates:
        wf = loader.load_template(template_name)
        assert isinstance(wf, dict)
        assert "1" in wf
        loader.validate_whitelist(wf)


@pytest.mark.unit
def test_explicit_mutation_updates_only_mapped_nodes() -> None:
    loader = WorkflowLoader(WORKFLOWS_DIR)
    original = loader.load_template("style_minimalist_vector_1x1.json")
    mutated = loader.build_workflow(
        "style_minimalist_vector_1x1.json",
        {
            "model_name": "glm-image-fp8.safetensors",
            "lora_name": "client_lora.safetensors",
            "lora_strength": 0.75,
            "prompt": "Warm Christmas poster with anchor space",
            "seed": 777,
            "width": 1024,
            "height": 1024,
            "batch_size": 1,
        },
    )

    assert mutated["1"]["inputs"]["ckpt_name"] == "glm-image-fp8.safetensors"
    assert mutated["2"]["inputs"]["lora_name"] == "client_lora.safetensors"
    assert mutated["2"]["inputs"]["strength_model"] == 0.75
    assert mutated["3"]["inputs"]["text"] == "Warm Christmas poster with anchor space"
    assert mutated["6"]["inputs"]["seed"] == 777
    assert mutated["5"]["inputs"]["width"] == 1024
    assert mutated["5"]["inputs"]["height"] == 1024
    # Original unmutated nodes remain identical.
    assert mutated["7"] == original["7"]
    assert mutated["8"] == original["8"]


@pytest.mark.unit
@pytest.mark.compliance
@pytest.mark.parametrize("bad_dim", [513, 1020, 0, -8, True])
def test_dimensions_must_be_positive_multiples_of_8(bad_dim: int | bool) -> None:
    loader = WorkflowLoader(WORKFLOWS_DIR)
    with pytest.raises(WorkflowValidationError):
        loader.build_workflow("style_bw_line_sketch_1x1.json", {"width": bad_dim})
    with pytest.raises(WorkflowValidationError):
        loader.build_workflow("style_bw_line_sketch_1x1.json", {"height": bad_dim})


@pytest.mark.unit
@pytest.mark.compliance
def test_unmapped_mutation_field_rejected() -> None:
    loader = WorkflowLoader(WORKFLOWS_DIR)
    with pytest.raises(WorkflowValidationError, match="not whitelisted"):
        loader.build_workflow("style_festive_3d_1x1.json", {"arbitrary_python_code": "evil()"})


@pytest.mark.unit
@pytest.mark.compliance
def test_disallowed_class_type_rejected() -> None:
    loader = WorkflowLoader(WORKFLOWS_DIR)
    bad_workflow = loader.load_template("style_bw_line_sketch_1x1.json")
    bad_workflow["99"] = {"class_type": "CustomShellExecNode", "inputs": {"cmd": "id"}}
    with pytest.raises(WorkflowValidationError, match="Disallowed ComfyUI class_type"):
        loader.validate_whitelist(bad_workflow)
