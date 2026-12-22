# AI Creative Studio Platform — Master Build Plan (`MASTER_PLAN.md`)

> **Source of Truth:** Derived from [`AGENTS.md`](AGENTS.md) and [`project_context.md`](project_context.md).  
> **Status:** Planning complete — **no application code built yet**. Execute strictly on `dev` until **MVP v1** is complete and verified.

---

## 1. Git Branching, Commit & Push Policy

| Branch | Purpose | Rule |
| :--- | :--- | :--- |
| `dev` | Active development branch (MVP v1) | **All work happens here until MVP v1 sign-off.** Commit every meaningful update; push at the end of every milestone. |
| `staged` | Pre-production / QA / UAT staging | Created at initial commit baseline. Do **not** merge or commit here until MVP v1 is ready for release testing. |
| `prod` | Production releases | Created at initial commit baseline. Protected release branch; updated only via approved promotion from `staged`. |

### Workflow Cadence
1. **Every update:** Stage and commit on `dev` with Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, `test:`, `refactor:`).
   - Example: `git add <files>` → `git commit -m "feat(backend): add multi-tenant client_id filter to brand RAG"`
2. **Every milestone completion:**
   - Verify milestone acceptance criteria & to-do checklist are 100% checked.
   - Update checkbox statuses in `MASTER_PLAN.md` and commit.
   - Create an annotated milestone tag on `dev` (optional, recommended: `v0.1.0-m1`, etc.).
   - Push `dev` to `origin`: `git push origin dev` (and tags if created).
3. **MVP v1 promotion (only after M8 sign-off):**
   - `dev` → PR/merge into `staged` → QA/compliance verification → PR/merge into `prod` → tag `v1.0.0`.

```mermaid
flowchart LR
    M0["M0: Repo & Governance"] --> M1["M1: Local Infra & DB"]
    M1 --> M2["M2: Core API, Vault & Model Registry"]
    M2 --> M3["M3: Chained RAG & Safe Browser Agent"]
    M2 --> M4["M4: Headless ComfyUI & Async Worker"]
    M3 --> M5["M5: LangGraph, HITL & Fan-Out"]
    M4 --> M5
    M5 --> M6["M6: Compliance & Export Pipeline"]
    M5 --> M7["M7: Frontend Web UI"]
    M6 --> M7
    M7 --> M8["M8: MVP v1 Verification & Release"]
    M8 -. "Promote: dev -> staged -> prod" .-> M9["M9: AWS Terraform (Phase 2)"]
    M9 --> M10["M10: Video I2V Pipeline (Phase 2+)"]
    M10 --> M11["M11: LoRA Training & Scale"]
```

---

## 2. Target Architecture & End-to-End Flow

```mermaid
flowchart TD
    UI["Frontend UI (Campaign Builder + MeitY Banner + HITL Canvas)"]
    API["FastAPI Backend (Validation + State + Enqueue Only)"]
    DB[("PostgreSQL 16 + pgvector (State, RAG, Checkpoints)")]
    S3[("MinIO / Amazon S3 (Logos, Packshots, LoRAs, Outputs)")]
    Q[["Redis / Amazon SQS + DLQ"]]
    W["Async Worker (Consumes Jobs, Calls ComfyUI)"]
    CG["Headless ComfyUI (Versioned JSON Workflows)"]
    LG["LangGraph Orchestrator"]

    UI -->|"POST campaign prompt"| API
    API --> LG
    LG -->|"1. Intent & Entity Extraction"| DB
    LG -->|"2a. Festival RAG"| DB
    LG -->|"2b. Client Brand Vault RAG (client_id isolated)"| DB
    LG -->|"2b. Packshots / LoRAs"| S3
    LG -->|"2c. Safe Browser Trend Agent (robots.txt)"| LG
    LG -->|"3. Campaign Synthesizer (Zero Hallucination)"| DB
    LG -->|"4. Enqueue Batch 1 (1:1 Previews)"| Q
    Q --> W
    W -->|"HTTP/WS"| CG
    CG --> W
    W -->|"Upload previews"| S3
    W -->|"Progress event"| UI
    LG -->|"5. Hard Pause: interrupt_before=[aspect_ratio_fanout]"| UI
    UI -->|"Explicit APPROVED + user_id + timestamp"| API
    API -->|"6. Enqueue Batch 2 (1:1, 4:5, 9:16, 16:9)"| Q
    Q --> W
    W -->|"Export + ASCI Label + C2PA/EXIF + Spec Watermark"| S3
    S3 -->|"Download / Preview"| UI
```

---

## 3. Non-Negotiable Rules Traceability Matrix

| Rule Category | Requirement | Enforced In |
| :--- | :--- | :--- |
| **1:1 Local–AWS Parity** | `boto3` + `S3_ENDPOINT_URL` (unset on AWS), `DATABASE_URL`, no hardcoded `localhost`/disk paths | M1, M2, M4, M9 |
| **Non-Blocking FastAPI** | FastAPI only validates, updates LangGraph state, and enqueues jobs; worker runs ComfyUI HTTP/WS | M2, M4, M5 |
| **Versioned Workflows** | `backend/app/workflows/*.json`; mutate only mapped node IDs; no dynamic string concatenation | M4, M5 |
| **VRAM-Aware Config** | `BASE_MODEL_NAME`, `MAX_BATCH_SIZE`, quantization (`FP8`/`GGUF`); 6–8 GB local, 24 GB+ AWS | M1, M4, M9 |
| **Zero Secrets** | `.env.local` (gitignored) locally; AWS Secrets Manager / SSM in Terraform | M0, M1, M9 |
| **IaC Only** | All AWS infra defined strictly in `infra/terraform/` | M9 |
| **Tenant Isolation** | Every `pgvector` query & S3/LoRA lookup filters by `client_id` | M2, M3, M8 |
| **Mandatory HITL Gate** | `interrupt_before=["aspect_ratio_fanout"]`; requires `approval_status == "APPROVED"` + `user_id` + timestamp | M5, M7, M8 |
| **Zero Hallucinations** | Only verified Brand Vault or prompt discounts/pricing/nutrition/claims | M3, M8 |
| **Product/Logo Fidelity** | Anchor logos/packshots via transparent PNG compositing, IP-Adapter/multi-ref, or client LoRA | M4, M5, M8 |
| **Festival Sensitivity** | Cross-check regional/religious iconography; flag sensitive outputs for human review | M3, M7, M8 |
| **Safe Browser Scraping** | Respect `robots.txt` + rate limits; structural metadata only (never competitor artwork) | M3, M8 |
| **ASCI SGC Rules** | Block prohibited claims/deepfakes/AI doctors; enforce *"Visual/Audio created using AI"* & *"Sponsored by [Brand]"* labels where required | M3, M6, M7, M8 |
| **MeitY IT Rules 2026** | UI warning banner + C2PA / EXIF / IPTC provenance metadata + video/audio disclosures | M6, M7, M8, M10 |
| **Model Licensing** | Default Apache 2.0/MIT (`Qwen-Image`, `GLM-Image`, `FLUX.2 [klein]`); gate `COMMERCIAL_ALLOWED=false` | M2, M4, M7, M8 |
| **Trademark / Spec** | Separate `Contracted Client` vs `Internal Demo / Spec`; auto-watermark `"SPEC / INTERNAL PITCH ONLY"` | M2, M6, M7, M8 |

---

## 4. Confirmed Architecture Decisions (Locked Before Milestone 1)

- [x] **Frontend framework:** Next.js (App Router) + Tailwind CSS
- [x] **Local queue backend:** Redis (Streams/PubSub + worker loop; SQS adapter ready for AWS)
- [x] **LLM provider for Intent & Campaign Synthesizer:** Configurable via `LLM_PROVIDER` env var (default Gemini/OpenAI, pluggable)
- [x] **Local GPU VRAM tier:** 6–8 GB VRAM (`lowvram`, FP8/GGUF quantized defaults)
- [x] **Browser trend agent engine:** Playwright (self-hosted, zero API cost)
- [x] **Auth strategy for MVP v1:** Lightweight JWT + RBAC (`admin`, `creative`, `reviewer`)
- [x] **Doc hygiene cleanup:** Fix `S##` typo on line 5 of `AGENTS.md` and align `context.md` vs `project_context.md` reference in `project_context.md`

---

## 5. Milestones, Tasks, Sub-Tasks & To-Do Checklist

### Milestone 0 — Repository Governance, Branching & Scaffolding
**Goal:** Lock down the 3-branch workflow, secret hygiene, monorepo directory skeleton, and linting/testing baseline.  
**Branch:** `dev` | **Exit Gate:** Clean monorepo layout, `.gitignore`, pre-commit hygiene, committed & pushed to `origin/dev`.

#### Task 0.1 — Branching & Git Hygiene
- [x] Verify `dev` branch tracks `origin/dev`
- [x] Create local `staged` and `prod` branches at initial commit baseline (`d3347c0`)
- [x] Draft `MASTER_PLAN.md` and commit on `dev`
- [x] Push `staged` and `prod` baseline branches to `origin` (after user confirmation)
- [x] Configure commit message conventions & PR/release checklist (`CONTRIBUTING.md` or README section)

#### Task 0.2 — Monorepo Directory Structure & Config Files
- [x] Create skeleton directories:
  - [x] `frontend/`
  - [x] `backend/app/api/`, `backend/app/agents/`, `backend/app/services/`, `backend/app/models/`, `backend/app/schemas/`, `backend/app/workflows/`, `backend/app/compliance/`, `backend/tests/`
  - [x] `worker/app/`, `worker/tests/`
  - [x] `comfyui/scripts/`
  - [x] `infra/terraform/modules/{vpc,data,ecs_app,gpu_worker}/` and `infra/terraform/environments/prod/`
  - [x] `scripts/` (seed scripts, DB init, local helper commands)
- [x] Add `.gitignore` covering `.env.local`, `.env`, `*.safetensors`, `*.ckpt`, `*.gguf`, `node_modules/`, `.next/`, `__pycache__/`, `.venv/`, MinIO/Postgres volumes
- [x] Add `.env.example` (zero secrets, documented env vars for local & AWS parity)
- [x] Add `pyproject.toml` / Ruff / Black / pytest configuration and basic `Makefile` (or PowerShell `scripts/dev.ps1`)
- [x] Clean up minor markdown typos (`AGENTS.md` line 5 `S##`, `project_context.md` monorepo doc name) if approved

#### Task 0.3 — Milestone 0 Wrap-Up
- [x] Add and commit all M0 scaffolding updates on `dev`
- [x] Push `dev` to `origin` (`git push origin dev`)

---

### Milestone 1 — Local Infrastructure, Data Layer & Storage Parity
**Goal:** Bring up the complete local Docker stack (`postgres+pgvector`, `minio`, `redis`/`sqs`, stubs for `backend`, `worker`, `frontend`) with 1:1 AWS parity via environment variables.  
**Branch:** `dev` | **Exit Gate:** `docker compose up` brings all core infra services healthy; Alembic migrations run cleanly; S3/MinIO bucket init & queue smoke tests pass.

#### Task 1.1 — Environment & Configuration Contract
- [x] Define Pydantic `Settings` config shared pattern for `backend` and `worker`:
  - [x] `DATABASE_URL`
  - [x] `S3_ENDPOINT_URL` (optional; unset on AWS)
  - [x] `S3_BUCKET_ASSETS`, `S3_BUCKET_MODELS`, `S3_BUCKET_EXPORTS`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`
  - [x] `QUEUE_BACKEND` (`redis` | `sqs`), `REDIS_URL`, `SQS_QUEUE_URL`, `SQS_DLQ_URL`
  - [x] `COMFYUI_BASE_URL`, `BASE_MODEL_NAME`, `MAX_BATCH_SIZE`, `MODEL_QUANTIZATION`
  - [x] `LLM_PROVIDER`, `LLM_MODEL`, `EMBEDDING_MODEL`
  - [x] `COMMERCIAL_LICENSE_KEYS_JSON` (optional map of licensed non-commercial weights)
- [x] Create local `.env.local` template instructions (`docs/local-env-setup.md`, `.env.local` gitignored)

#### Task 1.2 — Docker Compose Stack (`docker-compose.yml`)
- [x] `postgres` service using `pgvector/pgvector:pg16` with healthcheck & named volume
- [x] `minio` service with console port, healthcheck, named volume, and one-shot `minio-init` job creating buckets (`brand-assets`, `client-loras`, `campaign-outputs`, `comfy-workflows`)
- [x] `redis` service with healthcheck (per confirmed Decision 2)
- [x] Profiled container definitions for `backend`, `worker`, `frontend`, and GPU-profiled `comfyui`
- [x] Ensure zero hardcoded `localhost` inter-service URLs (use Docker DNS service names via env vars)

#### Task 1.3 — PostgreSQL Schema & Migrations (Alembic + `pgvector`)
- [x] Enable `vector` and `pgcrypto` extensions in initial migration
- [x] Design & migrate core tables:
  - [x] `users` (`id`, `email`, `role`, `created_at`)
  - [x] `clients` (`id`, `name`, `profile_type` enum `CONTRACTED_CLIENT` | `INTERNAL_SPEC`, `authorization_doc_ref`, `hex_palette`, `typography_rules`, `brand_guidelines`, `allowed_claims`, `disclaimer_text`, `is_active`, `created_at`)
  - [x] `client_assets` (`id`, `client_id` FK, `asset_type` `logo|packshot|lora|reference`, `s3_key`, `mime_type`, `metadata_json`, `sha256`, `created_at`)
  - [x] `festival_knowledge` (`id`, `festival_name`, `region`, `dates_json`, `motifs_json`, `color_palette_json`, `tone`, `cultural_redlines_json`, `embedding vector(...)`, `updated_at`)
  - [x] `brand_knowledge_chunks` (`id`, `client_id` FK **mandatory index**, `source_type`, `content`, `metadata_json`, `embedding vector(...)`, `created_at`)
  - [x] `campaign_knowledge_links` (synthesized Brand × Festival × Trend relationships persisted back to KB, scoped by `client_id`)
  - [x] `model_registry` (`id`, `model_key`, `display_name`, `model_filename`, `license_name`, `commercial_allowed` bool, `requires_license_key` bool, `min_vram_gb`, `task_type` `poster|photoreal|style|video`, `is_default`, `env_override_key`)
  - [x] `style_presets` (`id`, `style_key`, `label`, `workflow_template`, `lora_s3_key`, `prompt_prefix`, `prompt_suffix`, `default_model_key`, `is_active`)
  - [x] `campaigns` (`id`, `client_id` FK, `created_by`, `prompt`, `status`, `langgraph_thread_id`, `extracted_intent_json`, `campaign_brief_json`, `cultural_flags_json`, `asci_flags_json`, `created_at`, `updated_at`)
  - [x] `campaign_concepts` (`id`, `campaign_id` FK, `batch_type` `PREVIEW|FANOUT`, `aspect_ratio`, `style_key`, `model_key`, `seed`, `prompt_used`, `s3_key`, `is_winner`, `disclosure_label`, `spec_watermark_applied`, `provenance_embedded`, `created_at`)
  - [x] `campaign_approvals` (`id`, `campaign_id` FK, `concept_id` FK, `approval_status` `APPROVED|REJECTED|CHANGES_REQUESTED`, `user_id` FK, `notes`, `edited_copy_json`, `created_at`)
  - [x] `jobs` (`id`, `campaign_id` FK, `client_id` FK, `job_type`, `status` `QUEUED|RUNNING|SUCCEEDED|FAILED|DLQ`, `payload_json`, `result_json`, `error_message`, `attempts`, `created_at`, `updated_at`)
  - [x] `audit_logs` (`id`, `actor_user_id`, `client_id`, `action`, `resource_type`, `resource_id`, `metadata_json`, `created_at`)
- [x] Add LangGraph PostgreSQL checkpoint tables setup (`backend/app/db/checkpoint.py`)
- [x] Add HNSW indexes on vector columns + composite `(client_id, ...)` indexes

#### Task 1.4 — Seed Data Scripts
- [x] Seed `model_registry` with:
  - [x] `Qwen-Image` (Apache 2.0, `COMMERCIAL_ALLOWED=true`, default poster/typography)
  - [x] `GLM-Image` (MIT, `COMMERCIAL_ALLOWED=true`)
  - [x] `FLUX.2 [klein] 4B` (Apache 2.0, `COMMERCIAL_ALLOWED=true`, fast previews)
  - [x] `FLUX.2 [dev]` (`COMMERCIAL_ALLOWED=false` unless active commercial license configured)
  - [x] `SDXL` / `SD 3.5 Large` (flagged with accurate license metadata)
- [x] Seed `style_presets`: *B&W Line Sketch*, *Minimalist Vector*, *Hyper-Realistic Studio*, *Festive 3D*
- [x] Seed initial Indian Festival Core Memory entries (Christmas, Diwali, Sankranti, Holi, Eid, Onam, Navratri, Pongal, Ganesh Chaturthi) including regional nuances & cultural sensitivity redlines
- [x] Seed 1 sample `INTERNAL_SPEC` demo profile (e.g., Maggi demo for spec pitch) and 1 synthetic `CONTRACTED_CLIENT` profile with dummy packshot/logo + verified claims

#### Task 1.5 — Milestone 1 Wrap-Up
- [x] Verify clean live boot from scratch (`docker compose down -v` → `up` → migrate → double-run seed)
- [x] Add `include_object` filter in `backend/alembic/env.py` to ignore LangGraph `checkpoint*` tables
- [x] Validate `docker compose config --quiet` and `python -m compileall` across all M1 modules
- [x] Commit all M1 changes on `dev` and push `origin dev`

---

### Milestone 2 — Core Backend API, Multi-Tenant Brand Vault & Model Registry
**Goal:** Build FastAPI service foundation, storage/queue abstraction layers, multi-tenant Brand Vault CRUD, auth/RBAC, and commercial model license gating — strictly without any synchronous GPU calls.  
**Branch:** `dev` | **Exit Gate:** All CRUD + isolation + license gating API endpoints work and pass pytest unit/integration tests.

#### Task 2.1 — Storage & Queue Parity Abstractions (`backend/app/services/`)
- [x] `storage.py`: `boto3` S3 client using `S3_ENDPOINT_URL` (unset on AWS)
  - [x] Upload/download bytes & streams, presigned GET/PUT URLs, existence check, delete, SHA-256 checksum
  - [x] Enforce tenant-prefixed keys (`clients/{client_id}/logos/...`, `clients/{client_id}/packshots/...`, `clients/{client_id}/loras/...`, `campaigns/{client_id}/{campaign_id}/...`)
  - [x] Reject any path traversal or cross-client key access
- [x] `queue.py`: Abstract `QueueClient` interface (`enqueue`, `consume`, `ack`, `nack_or_dlq`)
  - [x] `RedisQueueClient` implementation for local dev
  - [x] `SQSQueueClient` implementation ready for AWS (zero code changes on swap)
- [x] `events.py`: Pub/Sub event bus for job status & HITL updates (Redis Pub/Sub locally → WebSocket/SSE stream)

#### Task 2.2 — Authentication, RBAC & Audit Logging
- [x] Minimal JWT auth (PyJWT + Argon2 via `pwdlib`) with `user_id` and role (`admin`, `creative`, `reviewer`)
- [x] Tenant-access & RBAC dependencies (`get_current_user`, `require_roles`)
- [x] Reusable `record_audit_log()` service recording approvals, brand asset uploads, model overrides, and exports

#### Task 2.3 — Client Brand Vault API
- [x] `POST/GET/PATCH /api/v1/clients` — create/manage `CONTRACTED_CLIENT` vs `INTERNAL_SPEC` profiles
  - [x] Require `authorization_doc_ref` metadata when profile is `CONTRACTED_CLIENT`
  - [x] Auto-flag `requires_spec_watermark=true` for `INTERNAL_SPEC`
- [x] `POST/GET/DELETE /api/v1/clients/{client_id}/assets` — upload/list transparent PNG logos, packshots, and `.safetensors` LoRA weights via `boto3`
  - [x] Validate transparent PNG alpha channel for logos/packshots
  - [x] Validate allowed extensions and max upload sizes
- [x] `POST /api/v1/clients/{client_id}/knowledge/ingest` — chunk and store brand guidelines/approved claims in `brand_knowledge_chunks` scoped strictly to `client_id`
- [x] `GET /api/v1/clients/{client_id}/knowledge` — list indexed brand knowledge chunks (strictly filtered by `client_id`)

#### Task 2.4 — Model Registry & Style Preset API (License Gating)
- [x] `GET /api/v1/models` — list models with license status, commercial eligibility, and VRAM requirements
- [x] `enforce_commercial_license(model_key, client_profile_type)` guardrail:
  - [x] Block `COMMERCIAL_ALLOWED=false` models for `CONTRACTED_CLIENT` live campaigns unless active license key is present in env/config
  - [x] Default all jobs to Apache 2.0 / MIT commercial-safe models
- [x] `GET /api/v1/styles` — list Style Radio Button presets mapped to workflow templates & default models
- [x] `GET /api/v1/health` & `/api/v1/ready` — DB, S3/MinIO, and Queue health probes

#### Task 2.5 — Backend Test Suite (M2)
- [x] Tests verifying strict `client_id` tenant isolation on asset keys and DB reads (`test_storage_isolation.py`)
- [x] Tests verifying `COMMERCIAL_ALLOWED=false` model rejection on `CONTRACTED_CLIENT` jobs (`test_license_guard.py`)
- [x] Tests verifying `INTERNAL_SPEC` / `CONTRACTED_CLIENT` schema rules & JWT secret enforcement (`test_schemas_and_auth.py`)
- [x] Tests verifying FastAPI never imports or calls ComfyUI directly + Alembic `checkpoint*` filter + zero hardcoded `localhost` (`test_architecture_invariants.py`)
- [ ] Run full suite (`test_storage_isolation.py` & `test_schemas_and_auth.py`) inside backend `.venv` / Docker container with `backend/requirements.txt` installed (`8/8` pure-Python tests green locally)

#### Task 2.6 — Milestone 2 Wrap-Up
- [x] Commit all M2 updates on `dev` and push `origin dev`

---

### Milestone 3 — Chained RAG, Safe Browser Trend Agent & Campaign Synthesizer
**Goal:** Build the independent knowledge retrieval agents (Festival Core Memory, Client Brand Vault, Safe Browser Trend Agent) and the grounded Campaign Synthesizer with cultural & ASCI guardrails.  
**Branch:** `dev` | **Exit Gate:** Given a prompt (e.g., *"Create poster & post for Maggi for coming festival Christmas"*), the agents produce a grounded, schema-validated JSON Campaign Brief with cultural/ASCI flags and zero hallucinated claims.

#### Task 3.1 — Intent & Entity Extraction Agent (`backend/app/agents/intent.py`)
- [x] Define Pydantic output schema: `brand_query`, `client_id`, `festival_or_event`, `style_key`, `target_platforms`, `aspect_ratios`, `explicit_user_offers_or_claims`, `language`, `tone_override`
- [x] Structured LLM extraction via pluggable `LLM_PROVIDER` (`llm.py`: Gemini, OpenAI, Anthropic, Ollama)
- [x] Reject ambiguous or disallowed inputs (e.g., deepfake/impersonation/NCII requests per MeitY rules) early with `DisallowedPromptError`
- [x] Verify embedding dimension parity (`gemini-embedding-001` with `outputDimensionality=1536` matching `0001_initial_schema.py` `Vector(1536)`, rejecting `text-embedding-004` 768-dim mismatch)

#### Task 3.2 — Festival Core Memory RAG (`backend/app/agents/festival_rag.py`)
- [x] Embedding + vector similarity query over `festival_knowledge` (with case-insensitive DB fallback)
- [x] Return structured motifs, color palettes, dates, regional variations, tone guidelines, and `cultural_redlines`
- [x] Cultural Sensitivity Checker (`cultural_checks.py`):
  - [x] Detect mismatched regional/religious iconography (e.g., Pongal vs kite motifs)
  - [x] Flag deity placement near consumable/alcohol/meat packaging & Eid + alcohol/pork
  - [x] Flag stereotyping risk and set `requires_cultural_human_review=true` with explicit reasons

#### Task 3.3 — Local Client Brand Vault RAG (`backend/app/agents/brand_rag.py`)
- [x] Strict mandatory keyword-only `client_id: uuid.UUID` filter on `clients`, `client_assets`, and `brand_knowledge_chunks`
- [x] Fetch brand hex codes, typography rules, verified `allowed_claims`, transparent PNG logos, packshot `s3_key`s, and client LoRA `s3_key`
- [x] Never return or reference another tenant's assets/chunks

#### Task 3.4 — Safe Social / Browser Trend Agent (`backend/app/agents/browser_agent.py`)
- [x] Implement `robots.txt` checker (`RobotsGuard`) with caching and fail-closed behavior (skip disallowed/unreadable paths)
- [x] Implement per-domain rate limiter, short timeout cap, and clean User-Agent identification
- [x] Extract **only structural metadata** using Playwright (aborting `image`/`media`/`font`/`stylesheet` requests):
  - [x] Layout archetypes, color palette hex codes, hook formats, caption tone, hashtag themes
- [x] **Hard Block:** Never download, store, or forward competitor images/artwork into image-to-image inputs
- [x] Graceful degradation to fallback `StructuralTrendMetadata` payload on timeout, robots disallow, or error

#### Task 3.5 — Campaign Synthesizer & Guardrails (`backend/app/agents/synthesizer.py`)
- [x] Merge Brand DNA + Festival context + Structural Trends into strict Pydantic `CampaignBrief` (`extra="forbid"`):
  - [x] `visual_prompt`, `negative_prompt`, `headline_copy`, `subheadline_copy`, `cta_text`, `social_caption`, `hashtags`, `anchored_assets`
  - [x] `asci_disclosure_required`, `cultural_redline_flags`, `verified_claims_used`, `stripped_unverified_claims`, `requires_cultural_human_review`, `requires_spec_watermark`, `asci_compliance`
- [x] **Zero-Hallucination Claim Validator:** Retain only claims grounded in Brand Vault or user prompt; strip invented discounts/prices/percentages/claims
- [x] **ASCI Prohibited-Content Classifier:** Block fabricated testimonials, exaggerated before/after claims, fake real facilities, unauthorized likenesses/deepfakes, and fictional authority figures (e.g., AI doctor)
- [x] Persist synthesized Brand × Festival × Trend summary back to `campaign_knowledge_links` (scoped by `client_id`)

#### Task 3.6 — Agent Unit & Guardrail Tests (M3)
- [x] Test embedding dimension parity across `0001_initial_schema.py`, `Settings`, `.env.example`, and mocked Gemini provider (`test_embedding_parity.py`)
- [x] Test `robots.txt` disallow, fail-closed error, timeout graceful fallback, and zero-image extraction (`test_browser_agent.py`)
- [x] Test offline mocked LLM `CampaignBrief` output, zero-hallucination stripping, ASCI blocker, MeitY refusal, cultural redlines, and mandatory `client_id` isolation (`test_synthesizer_and_guardrails.py`)

#### Task 3.7 — Milestone 3 Wrap-Up
- [x] Run offline pytest suite (`23 passed in 0.33s`) and `python -m compileall`
- [x] Commit all M3 updates on `dev` and push `origin dev`

---

### Milestone 4 — Headless ComfyUI Engine, Versioned Workflows & Async Worker
**Goal:** Containerize headless ComfyUI with VRAM-aware env switching, create versioned JSON workflow templates for every style and aspect ratio, anchor logos/packshots cleanly, and build the async `worker` service.  
**Branch:** `dev` | **Exit Gate:** Worker consumes a mock job from queue, loads a versioned JSON template, renders an image via ComfyUI (or deterministic test adapter when GPU absent), composites the anchored brand logo/packshot, uploads to MinIO, and emits completion events.

#### Task 4.1 — ComfyUI Container & Weight Sync (`comfyui/`)
- [ ] Write CUDA-based `comfyui/Dockerfile` (pin PyTorch/CUDA & ComfyUI commit hash)
- [ ] Write `comfyui/scripts/sync_weights.py` / `.sh` using `boto3` (`S3_ENDPOINT_URL` compatible) to sync base models & LoRAs to local cache/NVMe
- [ ] Support VRAM-aware flags (`--lowvram`, `--medvram`, `--fp8_e4m3fn-unet`, GGUF support) driven strictly by env vars (`VRAM_MODE`, `BASE_MODEL_NAME`, `MAX_BATCH_SIZE`)
- [ ] Document local 6–8 GB VRAM vs AWS 24 GB+ VRAM env presets

#### Task 4.2 — Versioned ComfyUI API Workflow Templates (`backend/app/workflows/`)
- [ ] Create JSON manifest `backend/app/workflows/manifest.json` explicitly mapping template names → mutable node IDs (`prompt`, `negative_prompt`, `seed`, `width`, `height`, `model_name`, `lora_name`, `lora_strength`, `reference_image`, `batch_size`)
- [ ] Author preview `1:1` Style Radio Button templates:
  - [ ] `style_bw_line_sketch_1x1.json`
  - [ ] `style_minimalist_vector_1x1.json`
  - [ ] `style_hyper_realistic_studio_1x1.json`
  - [ ] `style_festive_3d_1x1.json`
- [ ] Author Aspect-Ratio Fan-Out outpainting/recomposition templates:
  - [ ] `fanout_1x1_carousel.json`
  - [ ] `fanout_4x5_ig_feed.json`
  - [ ] `fanout_9x16_reels_story.json`
  - [ ] `fanout_16x9_youtube_linkedin.json`
- [ ] Include IP-Adapter / multi-reference node slots for product packshots
- [ ] Write workflow template validator test (valid JSON, all mapped node IDs exist, zero dynamic string concatenation)

#### Task 4.3 — ComfyUI Client & Asset Compositing (`worker/app/`)
- [ ] `comfyui_client.py`: async HTTP/WebSocket client (queue prompt, upload input reference/packshot image, stream execution progress, handle retries/timeouts/OOM recovery, fetch outputs)
- [ ] `workflow_loader.py`: strict loader that clones JSON template and mutates *only* explicitly mapped node IDs from `manifest.json`
- [ ] `compositor.py` (Pillow/OpenCV):
  - [ ] Deterministic alpha-compositing anchor step for verified transparent PNG brand logos & product packshots (ensuring diffusion never distorts logos/packaging)
  - [ ] Safe-zone layout awareness across `1:1`, `4:5`, `9:16`, and `16:9`
  - [ ] Optional headline/CTA typography overlay fallback if model text rendering needs crisp lock-up
- [ ] `mock_adapter.py`: gated dev/CI mode (`COMFYUI_MOCK_MODE=true`) producing deterministic labeled sample images so end-to-end orchestration tests pass in CPU-only CI

#### Task 4.4 — Async Worker Service (`worker/app/main.py`)
- [ ] Consumer loop reading from abstracted `QueueClient` (Redis locally / SQS on AWS)
- [ ] Job handlers:
  - [ ] `GENERATE_CONCEPT_PREVIEWS` (Batch 1: 3–4 fast `1:1` previews using `MAX_BATCH_SIZE` chunking)
  - [ ] `ASPECT_RATIO_FANOUT` (Batch 2: render `1:1`, `4:5`, `9:16`, `16:9` from approved winning concept + source seed/image)
- [ ] Dynamic client LoRA loader: download `clients/{client_id}/loras/{name}.safetensors` from S3/MinIO to ephemeral cache (never cross-tenant)
- [ ] Upload generated outputs to `s3://{bucket}/campaigns/{client_id}/{campaign_id}/...` via `boto3`
- [ ] Update job & concept rows in PostgreSQL + publish real-time progress events
- [ ] Graceful shutdown (`SIGTERM`), idempotency keys, exponential backoff retries, and Dead-Letter Queue (DLQ) routing

#### Task 4.5 — Milestone 4 Wrap-Up
- [ ] Smoke-test workflow mutation + worker pipeline (and real GPU run if local GPU available)
- [ ] Commit all M4 updates on `dev` and push `origin dev`

---

### Milestone 5 — LangGraph Orchestration, HITL Gate & Multi-Aspect-Ratio Fan-Out
**Goal:** Wire the complete 6-step LangGraph state machine with PostgreSQL checkpointing, parallel RAG + browser retrieval, hard HITL interrupt before fan-out, and real-time WebSocket/SSE updates.  
**Branch:** `dev` | **Exit Gate:** End-to-end campaign run pauses at `interrupt_before=["aspect_ratio_fanout"]`; unauthorized/unapproved fan-out calls are strictly rejected; explicit approval with `user_id` + timestamp resumes fan-out into all 4 ratios.

#### Task 5.1 — LangGraph State & Checkpointer (`backend/app/agents/graph.py`)
- [ ] Define typed `CampaignState` (`campaign_id`, `client_id`, `user_id`, `prompt`, `intent`, `festival_ctx`, `brand_ctx`, `trend_ctx`, `brief`, `preview_job_id`, `preview_concepts`, `approval_status`, `approved_concept_id`, `approved_by_user_id`, `approved_at`, `edited_copy`, `fanout_job_ids`, `fanout_outputs`, `compliance_flags`, `errors`)
- [ ] Configure `PostgresSaver` checkpointer using `DATABASE_URL`
- [ ] Wire nodes & edges:
  1. `extract_intent`
  2. Parallel fan-out: `festival_rag` ‖ `brand_rag` ‖ `browser_trend_agent`
  3. `synthesize_brief` (with claim validator, cultural sensitivity check, ASCI check, KB persistence)
  4. `enqueue_preview_batch` (enqueues Batch 1 job, records `job_id`, awaits completion signal via state resume)
  5. **Hard Gate:** `interrupt_before=["aspect_ratio_fanout"]`
  6. `aspect_ratio_fanout` (validates `approval_status == "APPROVED"`, `approved_by_user_id`, `approved_at`, then enqueues Batch 2 jobs for `1:1`, `4:5`, `9:16`, `16:9`)

#### Task 5.2 — Campaign & HITL API Endpoints (`backend/app/api/`)
- [ ] `POST /api/v1/campaigns` — validate client/model/style/prompt, create campaign row, kick off LangGraph run asynchronously, return `campaign_id` + `thread_id` + `status`
- [ ] `GET /api/v1/campaigns` & `GET /api/v1/campaigns/{id}` — list/get status, brief, flags, previews, fan-out outputs (with presigned S3/MinIO URLs)
- [ ] `POST /api/v1/campaigns/{id}/approve` — HITL approval endpoint:
  - [ ] Verify reviewer role / auth
  - [ ] Enforce mandatory acknowledgment if `requires_cultural_human_review` or ASCI disclosure flag is set
  - [ ] Record `campaign_approvals` row (`approval_status == "APPROVED"`, `user_id`, UTC timestamp, selected `concept_id`, optional edited copy)
  - [ ] Update LangGraph checkpoint state and resume execution past `aspect_ratio_fanout`
- [ ] `POST /api/v1/campaigns/{id}/reject` — request regeneration/changes with feedback notes (records audit log, loops back cleanly without triggering fan-out)
- [ ] `GET /api/v1/campaigns/{id}/stream` (SSE) & `WS /api/v1/ws/campaigns/{id}` — push live stage progress, preview readiness, HITL pause notification, and fan-out completion

#### Task 5.3 — Internal Worker Callback / Reconciliation
- [ ] Implement job-completion listener or internal signed callback endpoint so LangGraph cleanly progresses after Batch 1 preview jobs complete and transitions to HITL pause
- [ ] Prevent double-enqueue / race conditions with row-level status checks

#### Task 5.4 — Orchestration & HITL Tests (M5)
- [ ] Test that calling fan-out directly without `approval_status == "APPROVED"` fails with HTTP 409 / guard exception
- [ ] Test that approval records `user_id`, timestamp, and `concept_id` in both DB and checkpoint
- [ ] Test state persistence survives FastAPI restart mid-HITL pause
- [ ] Test rejection does not trigger Batch 2 fan-out

#### Task 5.5 — Milestone 5 Wrap-Up
- [ ] Commit all M5 updates on `dev` and push `origin dev`

---

### Milestone 6 — Legal Compliance & Multi-Ratio Export Pipeline
**Goal:** Enforce India ASCI SGC guidelines, MeitY IT Amendment Rules 2026 provenance metadata, and Contracted-vs-Spec watermark rules inside the export pipeline.  
**Branch:** `dev` | **Exit Gate:** Exported assets carry required visual AI disclosures, C2PA/EXIF/IPTC provenance metadata, `"SPEC / INTERNAL PITCH ONLY"` watermark for uncontracted brands, and a downloadable campaign bundle (ZIP + copy/captions JSON).

#### Task 6.1 — Compliance Policy Engine (`backend/app/compliance/`)
- [ ] `asci_policy.py`: classify each output into:
  - [ ] `PROHIBITED` (hard block)
  - [ ] `DISCLOSURE_REQUIRED` (virtual/AI influencer, consented likeness/voice, fabricated realistic setting affecting product understanding, unbuilt/future product) → require visible *"Visual/Audio created using AI"*
  - [ ] `SPONSORED_REQUIRED` (paid AI product recommendations) → require *"Sponsored by [Brand]"*
  - [ ] `EXEMPT` (routine color/lighting edits, decorative/ambient backgrounds, obvious fantastical effects, AI ad copy/captions)
- [ ] `trademark_policy.py`: auto-enable `"SPEC / INTERNAL PITCH ONLY"` watermark for `INTERNAL_SPEC` profiles

#### Task 6.2 — Visual Labelling & Watermarking (`worker/app/compliance_stamp.py`)
- [ ] Apply legible, ratio-safe ASCI disclosure badge (`"Visual created using AI"` / `"Sponsored by [Brand]"`) without overlapping brand logo or key product area
- [ ] Apply diagonal/corner semi-transparent `"SPEC / INTERNAL PITCH ONLY"` watermark for uncontracted third-party trademarks (cannot be toggled off by non-admin UI)

#### Task 6.3 — Provenance Metadata Embedding (`worker/app/provenance.py`)
- [ ] Embed EXIF/IPTC AI-origin tags (`DigitalSourceType: trainedAlgorithmicMedia`, generator/model name, license, campaign ID, UTC timestamp, `client_profile_type`) into PNG/JPEG exports
- [ ] Integrate **C2PA / Content Credentials** manifest signing where feasible (`c2pa-python` or configured signing cert via env vars; graceful fallback + flag logged if signing key absent in local dev)
- [ ] Add verification helper to inspect embedded tags/manifests in tests

#### Task 6.4 — Campaign Export Bundle API
- [ ] `POST /api/v1/campaigns/{id}/export` — verify HITL approval + compliance checks complete, build downloadable ZIP containing:
  - [ ] `1x1_carousel.png`, `4x5_ig_feed.png`, `9x16_reels_story.png`, `16x9_youtube_linkedin.png`
  - [ ] `copy_and_captions.json` + `README_COMPLIANCE.md` (disclosures used, claims cited, model license, C2PA/EXIF status)
- [ ] Return presigned S3/MinIO download URL and record audit log entry

#### Task 6.5 — Compliance Tests (M6)
- [ ] Test `INTERNAL_SPEC` exports always contain the `"SPEC / INTERNAL PITCH ONLY"` watermark
- [ ] Test `DISCLOSURE_REQUIRED` exports always render the disclosure label
- [ ] Test provenance tags are readable from exported image bytes
- [ ] Test export endpoint rejects unapproved campaigns

#### Task 6.6 — Milestone 6 Wrap-Up
- [ ] Commit all M6 updates on `dev` and push `origin dev`

---

### Milestone 7 — Frontend Web UI (Campaign Builder, HITL Canvas & Exporter)
**Goal:** Build a crisp, responsive web UI covering brand management, compliance notices, prompt-to-campaign builder, live progress streaming, HITL approval canvas, and multi-ratio exporter.  
**Branch:** `dev` | **Exit Gate:** Full browser workflow from brand selection → prompt submission → live previews → HITL approval → multi-ratio download works cleanly against local backend.

#### Task 7.1 — Frontend Foundation & Design System
- [ ] Scaffold frontend project (`frontend/`) with Tailwind CSS (Next.js or React + Vite per Decision 1)
- [ ] Configure API base URL via env var (`NEXT_PUBLIC_API_URL` / `VITE_API_URL`, zero hardcoded prod URLs)
- [ ] Build layout shell, navigation, auth session handling, and dark/light studio theme
- [ ] **Mandatory MeitY IT Rules 2026 Warning Banner:** Persistent, clear notice prohibiting deepfakes, impersonation, non-consensual intimate imagery (NCII), and deceptive synthetic depictions of real individuals/events

#### Task 7.2 — Brand Vault & Model Admin Views
- [ ] Brand list with explicit badge: **Contracted Client** vs **Internal Demo / Spec**
- [ ] Brand creation/edit form (hex colors, typography rules, verified allowed claims, disclaimer, authorization doc ref)
- [ ] Asset uploader for transparent PNG logos, packshots, and `.safetensors` LoRAs
- [ ] Brand knowledge document/text ingester
- [ ] Model selector showing commercial license badges (lock/disable `COMMERCIAL_ALLOWED=false` models on live contracted client campaigns with tooltip explaining why)

#### Task 7.3 — Campaign Builder View
- [ ] Natural-language prompt input bar (with example: *"Create poster & post for Maggi for coming festival Christmas"*)
- [ ] Client Brand selector dropdown
- [ ] **Style Radio Buttons:** *B&W Line Sketch*, *Minimalist Vector*, *Hyper-Realistic Studio*, *Festive 3D* (visual cards showing style description)
- [ ] Target platforms / aspect ratio summary (`1:1`, `4:5`, `9:16`, `16:9`)
- [ ] Compliance toggles (Paid recommendation, realistic fabricated setting, AI influencer, consented likeness) feeding the ASCI policy engine
- [ ] Submit button → transitions smoothly to live Campaign Workspace

#### Task 7.4 — Live Pipeline Tracker & HITL Approval Canvas
- [ ] Subscribe to WebSocket/SSE stream showing real-time node progress:
  - [ ] Intent Extracted → Festival RAG / Brand RAG / Trend Agent → Brief Synthesized → Generating 1:1 Previews → **Paused for Human Review** → Fanning Out Ratios → Complete
- [ ] Display synthesized Campaign Brief (visual prompt, headline copy, caption, hashtags, cited claims, trend structural metadata)
- [ ] Highlight **Cultural Sensitivity** and **ASCI Disclosure** warnings prominently with required reviewer acknowledgment checkbox
- [ ] **HITL Canvas:** Side-by-side grid of 3–4 `1:1` concept previews, zoom/compare, select winner, inline copy editor (headline/CTA/caption/hashtags), **Approve & Fan Out** / **Request Regeneration** actions

#### Task 7.5 — Multi-Ratio Exporter View
- [ ] Live preview cards for `1:1` (Carousel), `4:5` (IG Feed), `9:16` (Reels/Stories/Shorts), `16:9` (YouTube/LinkedIn)
- [ ] Show visual badges for applied **AI Disclosure Label**, **Spec Watermark**, and **C2PA/EXIF Provenance**
- [ ] One-click download per ratio + **Download Full Campaign Bundle (ZIP)** + copy-to-clipboard captions/hashtags
- [ ] Campaign history list with status badges and audit trail panel

#### Task 7.6 — Milestone 7 Wrap-Up
- [ ] Verify responsive desktop/tablet layouts, error states, empty states, and accessibility basics
- [ ] Commit all M7 updates on `dev` and push `origin dev`

---

### Milestone 8 — MVP v1 End-to-End Integration, Verification & Release Gate
**Goal:** Validate the complete MVP v1 against every functional, security, multi-tenant, legal, and compliance requirement before promoting `dev → staged → prod`.  
**Branch:** `dev` | **Exit Gate:** All checks pass, MVP v1 demo recorded/verified, `dev` pushed with release tag candidate; ready for user sign-off to merge into `staged`.

#### Task 8.1 — End-to-End Acceptance Run
- [ ] Run full scenario A (`INTERNAL_SPEC` demo): *"Create poster & post for Maggi for coming festival Christmas"*
  - [ ] Confirms all 3 parallel RAG/browser agents run
  - [ ] Confirms zero competitor artwork downloaded
  - [ ] Confirms 3–4 `1:1` previews render and pipeline hard-pauses
  - [ ] Confirms fan-out blocked before approval
  - [ ] Confirms approval with `user_id` + timestamp triggers `1:1`, `4:5`, `9:16`, `16:9`
  - [ ] Confirms `"SPEC / INTERNAL PITCH ONLY"` watermark + provenance tags embedded
- [ ] Run full scenario B (`CONTRACTED_CLIENT`): verified brand packshot/logo + verified claims + commercial-safe model (`Qwen-Image` / `FLUX.2 [klein]`)
  - [ ] Confirms logo/packshot fidelity via anchoring
  - [ ] Confirms no unverified claims/pricing appear in copy
  - [ ] Confirms `FLUX.2 [dev]` (unlicensed) is blocked

#### Task 8.2 — Security & Compliance Audit Checklist
- [ ] Secret scan (zero API keys, tokens, passwords, AWS creds committed anywhere in git history)
- [ ] Tenant isolation test (Client A vs Client B across DB queries, `pgvector`, S3 keys, LoRAs)
- [ ] ASCI prohibited-content suite passes
- [ ] MeitY warning banner, disclosure labels & provenance metadata verified on exported bytes
- [ ] Dockerfiles & `.env` parity check (zero hardcoded `localhost` or local container disk paths)
- [ ] Verify FastAPI handles load without blocking on GPU inference

#### Task 8.3 — Documentation & Release Handoff
- [ ] Write `README.md` with architecture summary, quickstart (`docker compose up`), env setup, and troubleshooting
- [ ] Write `docs/compliance-checklist.md` for agency reviewers (ASCI + MeitY 2026 sign-off SOP)
- [ ] Write `docs/runbook-local.md` (local VRAM tuning, adding a new client LoRA, adding a new Style Radio Button workflow)
- [ ] Commit final MVP v1 updates on `dev`, push `origin dev`, and request approval to promote `dev → staged → prod`

---

### Milestone 9 (Phase 2) — AWS Cloud Migration via Terraform (Zero App Rewrites)
**Goal:** Deploy the exact same Docker images to AWS using Terraform with 1:1 service parity and scale-to-zero GPU economics.  
**Branch:** Feature/Phase 2 work after MVP v1 release | **Exit Gate:** `terraform plan/apply` builds staging & prod environments; SQS triggers EC2 Spot GPU ASG `0 → N → 0`; end-to-end smoke test passes on AWS.

#### Task 9.1 — Terraform Foundation (`infra/terraform/`)
- [ ] Remote state backend (S3 + DynamoDB state locking)
- [ ] `modules/vpc/`: VPC, public/private subnets, NAT gateway, security groups, VPC endpoints (S3, SQS, Secrets Manager, ECR)
- [ ] IAM least-privilege roles (ECS task roles, GPU worker instance profile, CI/CD OIDC deploy role)
- [ ] Secrets Manager / SSM Parameter Store definitions (zero hardcoded secrets)

#### Task 9.2 — Data & Storage Module (`infra/terraform/modules/data/`)
- [ ] Amazon RDS PostgreSQL 16 with `pgvector` (multi-AZ option, automated backups, encrypted at rest)
- [ ] Private S3 buckets (`brand-assets`, `client-loras`, `campaign-outputs`, `model-weights`) + versioning + lifecycle policies
- [ ] CloudFront distribution with Origin Access Control (OAC) for approved exports
- [ ] Amazon SQS primary queue + Dead-Letter Queue (DLQ) + CloudWatch alarms

#### Task 9.3 — ECS App Module (`infra/terraform/modules/ecs_app/`)
- [ ] ECR repositories for `frontend`, `backend`, `worker`, `comfyui`
- [ ] Application Load Balancer (ALB) + ACM TLS cert + WAF rules
- [ ] ECS Fargate services for `frontend` and `backend` with auto-scaling & health checks

#### Task 9.4 — GPU Worker Module (`infra/terraform/modules/gpu_worker/`)
- [ ] Launch template for `g5.xlarge` / `g6e.xlarge` Spot instances (with On-Demand fallback policy)
- [ ] Boot `user_data` script: run `aws s3 sync` to pull model weights to local NVMe SSD, launch `comfyui` + `worker`
- [ ] Auto Scaling Group scaling policies driven by SQS `ApproximateNumberOfMessagesVisible` (`0 → N → 0`)
- [ ] Spot interruption notice handling (graceful job requeue via SQS visibility timeout)

#### Task 9.5 — Environment Stacks & CI/CD
- [ ] `infra/terraform/environments/staging/` and `infra/terraform/environments/prod/`
- [ ] GitHub Actions workflows: lint/test on PR, build & push Docker images to ECR, deploy `staged` on merge to `staged`, gated manual approval deploy to `prod`
- [ ] Zero-code-change parity verification (`S3_ENDPOINT_URL` unset, `QUEUE_BACKEND=sqs`, `DATABASE_URL` pointing to RDS)

---

### Milestone 10 (Phase 2+) — Short-Form Video Ads & Audio Disclosures
**Goal:** Extend approved `9:16` posters into short-form animated video ads via `Wan` / `LTX-Video` with MeitY/ASCI audio & visual disclosures.

- [ ] Add `Wan` / `LTX-Video` entries to `model_registry` with verified commercial licensing metadata
- [ ] Create versioned ComfyUI I2V workflow template (`backend/app/workflows/video_i2v_9x16.json`)
- [ ] Add video rendering job type (`GENERATE_SHORT_VIDEO`) in async `worker` with chunked progress streaming
- [ ] Implement prominent visual disclosure overlay + prefixed audio disclosure for realistic synthetic speech/scenes (MeitY IT Rules 2026)
- [ ] Embed C2PA / container provenance metadata into MP4 exports
- [ ] Add Video Generation action & preview player in Frontend Exporter for approved `9:16` posters

---

### Milestone 11 (Future / Scale) — Client LoRA Training, Observability & Optimization
**Goal:** Productize client onboarding and harden platform economics, observability, and reliability.

- [ ] Automated client LoRA training job pipeline (dataset validation → consent verification → isolated GPU job → `.safetensors` upload to `clients/{client_id}/loras/` → registry link)
- [ ] OpenTelemetry tracing, structured JSON logs, Prometheus/CloudWatch dashboards (GPU utilization, queue depth, render latency, cost-per-campaign)
- [ ] Cost & quota controls per `client_id` (preview caps, monthly GPU-minute budgets)
- [ ] Multi-region / vernacular Indian language copy & festival calendar expansion
- [ ] Automated regression visual-quality benchmark suite (logo distortion score, text legibility OCR check)

---

## 6. Quick Reference — Key Commands (To Be Finalized in M0/M1)

```powershell
# Always verify branch before starting work (must be `dev` until MVP v1)
git branch --show-current

# Commit every meaningful update
git add <changed-files>
git commit -m "<type>(<scope>): <concise summary>"

# Push at every completed milestone
git push origin dev
```
