"""Static architecture guardrail tests enforcing AGENTS.md invariants."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.unit
@pytest.mark.compliance
def test_fastapi_never_imports_comfyui_or_websockets() -> None:
    """FastAPI must only validate requests, update state, and enqueue jobs."""
    api_files = list((REPO_ROOT / "backend" / "app" / "api").glob("*.py"))
    api_files.append(REPO_ROOT / "backend" / "app" / "main.py")

    forbidden = {"comfyui", "websockets", "torch", "diffusers"}
    for path in api_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden, f"{path} imports forbidden module {root}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in forbidden, f"{path} imports forbidden module {root}"


@pytest.mark.unit
@pytest.mark.compliance
def test_alembic_env_ignores_langgraph_checkpoint_tables() -> None:
    env_py = (REPO_ROOT / "backend" / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "include_object" in env_py
    assert 'LANGGRAPH_TABLE_PREFIX = "checkpoint"' in env_py
    assert "startswith(LANGGRAPH_TABLE_PREFIX)" in env_py


@pytest.mark.unit
@pytest.mark.compliance
def test_no_hardcoded_localhost_in_backend_app() -> None:
    app_dir = REPO_ROOT / "backend" / "app"
    for path in app_dir.rglob("*.py"):
        content = path.read_text(encoding="utf-8")
        assert "localhost" not in content, f"Hardcoded localhost found in {path}"
        assert "127.0.0.1" not in content, f"Hardcoded 127.0.0.1 found in {path}"
