"""Commercial model license gating (AGENTS.md Section 3.C).

Production campaigns for `CONTRACTED_CLIENT` profiles default to permissive
Apache 2.0 / MIT weights (`Qwen-Image`, `GLM-Image`, `FLUX.2 [klein]`).
Non-commercial weights (`COMMERCIAL_ALLOWED=false`, e.g., `FLUX.2 [dev]`) are
blocked unless an active, unexpired commercial license is configured in
`COMMERCIAL_LICENSE_KEYS_JSON`.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from backend.app.config import Settings, get_settings
from backend.app.models.enums import ClientProfileType

if TYPE_CHECKING:
    from backend.app.models.entities import ModelRegistry


class LicenseComplianceError(PermissionError):
    """Raised when a non-commercial model is selected without a valid active license."""


def _is_license_active(license_entry: dict[str, Any] | None) -> bool:
    if not license_entry:
        return False
    license_id = str(license_entry.get("license_id", "")).strip()
    if not license_id:
        return False
    expires_raw = license_entry.get("expires_at")
    if not expires_raw:
        return True
    try:
        expiry = date.fromisoformat(str(expires_raw)[:10])
    except ValueError:
        return False
    return expiry >= datetime.now(UTC).date()


def evaluate_model_commercial_status(
    model: ModelRegistry,
    *,
    settings: Settings | None = None,
) -> tuple[bool, str]:
    """Return `(is_usable_commercially, reason)` for a registry model."""
    if model.commercial_allowed:
        return True, f"Commercial use permitted under {model.license_name}."
    cfg = settings or get_settings()
    entry = cfg.commercial_license_keys.get(model.model_key)
    if _is_license_active(entry):
        return True, f"Active commercial license override configured ({entry['license_id']})."
    return (
        False,
        f"Model '{model.model_key}' ({model.license_name}) has COMMERCIAL_ALLOWED=false "
        "and no active commercial license is configured.",
    )


def enforce_commercial_license(
    model: ModelRegistry,
    client_profile_type: ClientProfileType,
    *,
    settings: Settings | None = None,
) -> None:
    """Block unlicensed non-commercial models on live contracted client campaigns."""
    is_allowed, reason = evaluate_model_commercial_status(model, settings=settings)
    if client_profile_type == ClientProfileType.CONTRACTED_CLIENT and not is_allowed:
        raise LicenseComplianceError(reason)
