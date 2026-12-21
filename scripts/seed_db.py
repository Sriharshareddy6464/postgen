"""Idempotent seed script for Milestone 1 local development.

Seeds:
- Model registry (commercial-safe defaults + license-gated non-commercial entries)
- Style radio button presets
- Indian Festival Core Memory (motifs, palettes, regional nuances, cultural redlines)
- 1 INTERNAL_SPEC demo profile (Maggi spec pitch) and 1 synthetic CONTRACTED_CLIENT profile
- Optional local dev users (only when APP_ENV=local and SEED_ADMIN_PASSWORD is set)

Usage:
    python -m scripts.seed_db
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

# Ensure repo root is importable when invoked as a script or module.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pwdlib import PasswordHash  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.app.config import get_settings  # noqa: E402
from backend.app.db.session import get_session_factory  # noqa: E402
from backend.app.models.entities import (  # noqa: E402
    BrandKnowledgeChunk,
    Client,
    FestivalKnowledge,
    ModelRegistry,
    StylePreset,
    User,
)
from backend.app.models.enums import ClientProfileType, ModelTaskType, UserRole  # noqa: E402

password_hasher = PasswordHash.recommended()

MODEL_SEEDS: list[dict[str, Any]] = [
    {
        "model_key": "qwen-image",
        "display_name": "Qwen-Image (Typography & Posters)",
        "model_filename": "qwen-image-fp8.safetensors",
        "license_name": "Apache 2.0",
        "commercial_allowed": True,
        "requires_license_key": False,
        "min_vram_gb": 8,
        "task_type": ModelTaskType.POSTER,
        "is_default": True,
        "env_override_key": "BASE_MODEL_NAME",
    },
    {
        "model_key": "glm-image",
        "display_name": "GLM-Image (Commercial Posters)",
        "model_filename": "glm-image-fp8.safetensors",
        "license_name": "MIT",
        "commercial_allowed": True,
        "requires_license_key": False,
        "min_vram_gb": 8,
        "task_type": ModelTaskType.POSTER,
        "is_default": False,
        "env_override_key": None,
    },
    {
        "model_key": "flux2-klein-4b",
        "display_name": "FLUX.2 [klein] 4B (Fast Previews)",
        "model_filename": "flux2-klein-4b-fp8.safetensors",
        "license_name": "Apache 2.0",
        "commercial_allowed": True,
        "requires_license_key": False,
        "min_vram_gb": 6,
        "task_type": ModelTaskType.PHOTOREAL,
        "is_default": True,
        "env_override_key": "PREVIEW_MODEL_NAME",
    },
    {
        "model_key": "flux2-dev",
        "display_name": "FLUX.2 [dev] (Commercial License Required)",
        "model_filename": "flux2-dev-fp8.safetensors",
        "license_name": "FLUX Non-Commercial License",
        "commercial_allowed": False,
        "requires_license_key": True,
        "min_vram_gb": 16,
        "task_type": ModelTaskType.PHOTOREAL,
        "is_default": False,
        "env_override_key": None,
    },
    {
        "model_key": "sdxl",
        "display_name": "SDXL 1.0 (LoRA & ControlNet Ecosystem)",
        "model_filename": "sdxl_base_1.0.safetensors",
        "license_name": "CreativeML OpenRAIL++",
        "commercial_allowed": True,
        "requires_license_key": False,
        "min_vram_gb": 8,
        "task_type": ModelTaskType.STYLE,
        "is_default": False,
        "env_override_key": None,
    },
    {
        "model_key": "sd3.5-large",
        "display_name": "SD 3.5 Large (Revenue-Gated License)",
        "model_filename": "sd3.5_large_fp8.safetensors",
        "license_name": "Stability AI Community License",
        "commercial_allowed": False,
        "requires_license_key": True,
        "min_vram_gb": 16,
        "task_type": ModelTaskType.STYLE,
        "is_default": False,
        "env_override_key": None,
    },
]

STYLE_SEEDS: list[dict[str, Any]] = [
    {
        "style_key": "bw_line_sketch",
        "label": "B&W Line Sketch",
        "description": "Crisp monochrome editorial ink sketch with generous brand anchor space.",
        "workflow_template": "style_bw_line_sketch_1x1.json",
        "lora_s3_key": None,
        "prompt_prefix": "clean monochrome ink line illustration, editorial sketch aesthetic,",
        "prompt_suffix": "high contrast white paper background, reserved clean space for product packshot and logo",
        "default_model_key": "qwen-image",
        "is_active": True,
    },
    {
        "style_key": "minimalist_vector",
        "label": "Minimalist Vector",
        "description": "Flat modern geometric shapes, crisp brand color blocking, clean typography zones.",
        "workflow_template": "style_minimalist_vector_1x1.json",
        "lora_s3_key": None,
        "prompt_prefix": "minimalist flat vector poster design, bold geometric framing,",
        "prompt_suffix": "balanced negative space, crisp commercial layout, reserved anchor zone for real logo",
        "default_model_key": "qwen-image",
        "is_active": True,
    },
    {
        "style_key": "hyper_realistic_studio",
        "label": "Hyper-Realistic Studio",
        "description": "Commercial tabletop studio lighting with shallow depth of field and festive props.",
        "workflow_template": "style_hyper_realistic_studio_1x1.json",
        "lora_s3_key": None,
        "prompt_prefix": "commercial studio product staging photography, soft key light, crisp shadows,",
        "prompt_suffix": "subtle decorative ambient bokeh, empty center-front stage for anchored packshot PNG",
        "default_model_key": "flux2-klein-4b",
        "is_active": True,
    },
    {
        "style_key": "festive_3d",
        "label": "Festive 3D",
        "description": "Playful stylized 3D diorama with warm holiday lights and tactile materials.",
        "workflow_template": "style_festive_3d_1x1.json",
        "lora_s3_key": None,
        "prompt_prefix": "stylized 3D festive campaign render, tactile matte clay and glass ornaments,",
        "prompt_suffix": "warm celebratory rim lighting, unobstructed hero pedestal for client product packshot",
        "default_model_key": "flux2-klein-4b",
        "is_active": True,
    },
]

FESTIVAL_SEEDS: list[dict[str, Any]] = [
    {
        "festival_name": "Christmas",
        "region": "Pan-India",
        "dates_json": {"month": 12, "day": 25, "season": "Winter"},
        "motifs_json": ["pine tree", "fairy lights", "stars", "snowflakes", "ribbons", "gift boxes", "wreaths"],
        "color_palette_json": ["#B22222", "#1B5E20", "#FFD700", "#FFF8E7"],
        "tone": "warm, joyful, cozy, family-oriented",
        "cultural_redlines_json": [
            "Avoid mocking religious iconography or placing sacred figures on consumable packaging.",
            "Keep messaging inclusive for pan-India audiences celebrating winter/holiday season.",
        ],
        "summary_text": "Christmas in India blends cozy winter warmth, fairy lights, stars, red-green-gold palettes, and family gifting.",
    },
    {
        "festival_name": "Diwali",
        "region": "Pan-India",
        "dates_json": {"month_range": "Oct-Nov", "calendar": "Lunar (Kartik Amavasya)"},
        "motifs_json": ["diyas", "rangoli", "marigold garlands", "lanterns", "subtle sparklers"],
        "color_palette_json": ["#FF8F00", "#8E24AA", "#D32F2F", "#FFD54F"],
        "tone": "radiant, prosperous, celebratory, heartfelt",
        "cultural_redlines_json": [
            "Do not place deities on consumable/disposable packaging or near alcohol/meat.",
            "Avoid depicting unsafe firecracker handling or heavy smoke pollution.",
        ],
        "summary_text": "Diwali celebrates the triumph of light over darkness using diyas, rangoli, marigold garlands, and golden-warm palettes.",
    },
    {
        "festival_name": "Sankranti",
        "region": "South & West India",
        "dates_json": {"month": 1, "day": 14, "season": "Harvest"},
        "motifs_json": ["kites", "sugarcane", "muggu/rangoli", "painted clay pots", "sun rays", "til-gud"],
        "color_palette_json": ["#F9A825", "#E65100", "#2E7D32", "#0288D1"],
        "tone": "bright, grateful, harvest-inspired, uplifting",
        "cultural_redlines_json": [
            "Distinguish regional symbols accurately (kite motifs for Gujarat/Telangana vs Pongal pot for Tamil Nadu).",
        ],
        "summary_text": "Makar Sankranti celebrates harvest and winter solstice transition with kites, sunbeams, sugarcane, and bright saffron-blue palettes.",
    },
    {
        "festival_name": "Holi",
        "region": "North & Pan-India",
        "dates_json": {"month": 3, "calendar": "Lunar (Phalguna Purnima)"},
        "motifs_json": ["gulal powder splashes", "pichkari", "marigold petals", "festive sweets"],
        "color_palette_json": ["#E91E63", "#FFEB3B", "#00BCD4", "#8BC34A"],
        "tone": "playful, vibrant, energetic, unifying",
        "cultural_redlines_json": [
            "Ensure consent-respecting playful imagery; avoid depicting forced color application.",
            "Keep product packshot clean and readable away from heavy color splatters.",
        ],
        "summary_text": "Holi celebrates spring, friendship, and color with organic gulal bursts and playful vibrancy.",
    },
    {
        "festival_name": "Eid",
        "region": "Pan-India",
        "dates_json": {"calendar": "Lunar (Hijri)"},
        "motifs_json": ["crescent moon", "brass lanterns (fanous)", "geometric arches", "dates", "subtle stars"],
        "color_palette_json": ["#004D40", "#D4AF37", "#F5F5DC", "#1A237E"],
        "tone": "serene, generous, graceful, communal",
        "cultural_redlines_json": [
            "Avoid human depictions of sacred figures and never pair Eid motifs with alcohol or pork imagery.",
            "Use respectful crescent, lantern, and Islamic geometric art motifs accurately.",
        ],
        "summary_text": "Eid celebrates gratitude, generosity, and family gatherings with emerald-gold palettes, crescent moons, and glowing lanterns.",
    },
    {
        "festival_name": "Onam",
        "region": "Kerala",
        "dates_json": {"month_range": "Aug-Sep", "calendar": "Malayalam (Chingam)"},
        "motifs_json": ["pookalam floral carpet", "kasavu gold border", "vallam kali boat", "banana leaf"],
        "color_palette_json": ["#FFFDF5", "#D4AF37", "#2E7D32", "#FF7043"],
        "tone": "graceful, abundant, heritage-rich, welcoming",
        "cultural_redlines_json": [
            "Keep Kerala-specific motifs authentic; do not mix with unrelated North Indian festival props.",
        ],
        "summary_text": "Onam celebrates Kerala's harvest heritage with ivory-gold kasavu palettes, intricate pookalam florals, and warm hospitality.",
    },
    {
        "festival_name": "Navratri",
        "region": "Gujarat, West & Pan-India",
        "dates_json": {"month_range": "Sep-Oct", "calendar": "Lunar (Ashwin)"},
        "motifs_json": ["dandiya sticks", "garba swirls", "mirrorwork textiles", "festive lamps"],
        "color_palette_json": ["#C62828", "#F9A825", "#00897B", "#6A1B9A"],
        "tone": "rhythmic, vibrant, spirited, devotional",
        "cultural_redlines_json": [
            "Never depict goddess imagery disrespectfully or on consumable packaging.",
            "Use authentic textiles and Garba/Dandiya motifs without caricaturing regional attire.",
        ],
        "summary_text": "Navratri spans nine vibrant nights of dance, textiles, music, and auspicious jewel-toned palettes.",
    },
    {
        "festival_name": "Pongal",
        "region": "Tamil Nadu",
        "dates_json": {"month": 1, "day": 15, "season": "Harvest"},
        "motifs_json": ["overflowing clay pot", "sugarcane", "kolam patterns", "turmeric plant", "sun motif"],
        "color_palette_json": ["#E65100", "#FFD54F", "#2E7D32", "#FFF3E0"],
        "tone": "thankful, sunlit, earthy, abundant",
        "cultural_redlines_json": [
            "Use authentic Tamil kolam and Pongal clay pot iconography rather than generic kites.",
        ],
        "summary_text": "Pongal honors harvest abundance in Tamil Nadu with sunlit terracotta pots, sugarcane, turmeric leaves, and crisp kolam geometry.",
    },
    {
        "festival_name": "Ganesh Chaturthi",
        "region": "Maharashtra, Karnataka, Telangana & Pan-India",
        "dates_json": {"month_range": "Aug-Sep", "calendar": "Lunar (Bhadrapada)"},
        "motifs_json": ["modak", "marigold toran", "brass lamps", "lotus motifs", "eco-friendly clay accents"],
        "color_palette_json": ["#D84315", "#FFC107", "#FFF8E1", "#6D4C41"],
        "tone": "auspicious, welcoming, devotional, eco-conscious",
        "cultural_redlines_json": [
            "Strictly avoid placing deity depictions directly on consumable food/drink wrappers or disposable items.",
            "Favor respectful ambient festival symbols (lamps, marigolds, lotus, modak) for commercial promos.",
        ],
        "summary_text": "Ganesh Chaturthi marks auspicious new beginnings with warm saffron, marigold florals, brass lamps, and eco-conscious celebrations.",
    },
]


def seed_models(db: Session) -> None:
    for item in MODEL_SEEDS:
        existing = db.scalar(select(ModelRegistry).where(ModelRegistry.model_key == item["model_key"]))
        if existing:
            for k, v in item.items():
                setattr(existing, k, v)
        else:
            db.add(ModelRegistry(**item))


def seed_styles(db: Session) -> None:
    for item in STYLE_SEEDS:
        existing = db.scalar(select(StylePreset).where(StylePreset.style_key == item["style_key"]))
        if existing:
            for k, v in item.items():
                setattr(existing, k, v)
        else:
            db.add(StylePreset(**item))


def seed_festivals(db: Session) -> None:
    for item in FESTIVAL_SEEDS:
        existing = db.scalar(
            select(FestivalKnowledge).where(
                FestivalKnowledge.festival_name == item["festival_name"],
                FestivalKnowledge.region == item["region"],
            )
        )
        if existing:
            for k, v in item.items():
                setattr(existing, k, v)
        else:
            db.add(FestivalKnowledge(**item))


def seed_clients(db: Session) -> None:
    spec_client = db.scalar(select(Client).where(Client.slug == "maggi-demo"))
    if not spec_client:
        spec_client = Client(
            name="Maggi (Internal Spec Demo)",
            slug="maggi-demo",
            profile_type=ClientProfileType.INTERNAL_SPEC,
            authorization_doc_ref=None,
            requires_spec_watermark=True,
            hex_palette=["#FFD100", "#D32F2F", "#1B1B1B"],
            typography_rules={"headline": "Bold Sans", "body": "Clean Grotesque"},
            brand_guidelines="Internal demo / pitch profile only. Always apply SPEC watermark.",
            allowed_claims=["Warm comfort food for festive evenings"],
            disclaimer_text="Internal pitch mockup only. Not an authorized live brand ad.",
        )
        db.add(spec_client)
        db.flush()
        db.add(
            BrandKnowledgeChunk(
                client_id=spec_client.id,
                source_type="brand_guideline",
                content="Yellow-and-red iconic warmth palette; friendly family-oriented evening snack tone.",
                metadata_json={"demo": True},
            )
        )

    contracted_client = db.scalar(select(Client).where(Client.slug == "aura-spice-co"))
    if not contracted_client:
        contracted_client = Client(
            name="Aura Spice Co. (Sample Contracted Client)",
            slug="aura-spice-co",
            profile_type=ClientProfileType.CONTRACTED_CLIENT,
            authorization_doc_ref="CONTRACT-2026-AURA-001",
            requires_spec_watermark=False,
            hex_palette=["#8B1E1E", "#E6A100", "#FAF3E0"],
            typography_rules={"headline": "Editorial Serif", "body": "Geometric Sans"},
            brand_guidelines="Use warm earthy tabletop visuals with anchored transparent logo PNG.",
            allowed_claims=["Single-origin roasted Indian spices", "No artificial colors added"],
            disclaimer_text="Serving suggestion shown.",
        )
        db.add(contracted_client)
        db.flush()
        db.add(
            BrandKnowledgeChunk(
                client_id=contracted_client.id,
                source_type="verified_claims",
                content="Aura Spice Co. offers single-origin roasted Indian spices with no artificial colors added.",
                metadata_json={"verified": True, "source": "CONTRACT-2026-AURA-001"},
            )
        )


def seed_local_admin(db: Session) -> None:
    settings = get_settings()
    if settings.app_env != "local":
        return

    email = os.getenv("SEED_ADMIN_EMAIL", "admin@postgen.local").strip().lower()
    password = os.getenv("SEED_ADMIN_PASSWORD", "").strip()
    if not password or password == "CHANGE_ME_LOCAL_ONLY":
        print("Skipping local admin seed (set a real SEED_ADMIN_PASSWORD in .env.local to seed user).")
        return

    existing = db.scalar(select(User).where(User.email == email))
    if not existing:
        db.add(
            User(
                email=email,
                full_name="Local Studio Admin",
                password_hash=password_hasher.hash(password),
                role=UserRole.ADMIN,
                is_active=True,
            )
        )


def main() -> None:
    session_factory = get_session_factory()
    with session_factory() as db:
        seed_models(db)
        seed_styles(db)
        seed_festivals(db)
        seed_clients(db)
        seed_local_admin(db)
        db.commit()
    print("Seed completed successfully.")


if __name__ == "__main__":
    main()
