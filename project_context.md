# AI Creative Studio Platform — Project Context

## 1. Overview & Problem Statement
Our AI studio produces short-form/long-form ads, social media posts, posters, and campaign visuals for contracted local and enterprise clients. Currently, researching brand identity, festival trends, generating concepts, getting client approval, and resizing assets across social platforms is fragmented and manual.

**The Solution:** An end-to-end, containerized web application powered by **Agentic Chained RAG**, **Human-in-the-Loop (HITL)** approval, and **Headless ComfyUI** inference. From a single prompt (e.g., *"Create poster & post for Maggi for coming festival Christmas"*), the system researches the brand and festival independently, synthesizes a campaign brief, generates style-controlled concepts for human selection, and fans out the approved visual into all required social media aspect ratios.

---

## 2. End-to-End Agentic Workflow (LangGraph)

1. **Intent & Entity Extraction:** Parses the user prompt into `Brand` (e.g., Maggi or a contracted local client), `Event/Festival` (e.g., Christmas, Diwali, Sankranti), `Style` (selected via radio button), and `Target Platforms`.
2. **Parallel Chained RAG + Browser Retrieval:**
   - **Festival Core Memory (`pgvector`):** Retrieves pre-indexed Indian festival knowledge (cultural motifs, color palettes, tone, regional nuances, dates).
   - **Local Client Brand Vault (`pgvector` + S3/MinIO):** Retrieves client hex codes, typography rules, logos, product packshots, and client-specific LoRA weights.
   - **Live Social/Browser Agent (Playwright / Firecrawl):** Fetches current trending ad formats, layouts, and competitor posts across social platforms for the brand and festival separately.
3. **Synthesis & Knowledge Persistence:** An LLM merges Brand DNA + Festival context + Live trends into a structured JSON Campaign Brief (visual prompt, headline copy, social caption, hashtags) and saves the synthesized relationship back to the Knowledge Base.
4. **Concept Generation (Batch 1 — Preview):** Sends the brief + selected **Style Radio Button** config to ComfyUI via the async worker to generate 3–4 fast `1:1` concept previews.
5. **Human-in-the-Loop (HITL Pause):** LangGraph persists state to PostgreSQL and pauses. The frontend displays the previews via WebSockets/SSE. The user selects the winning concept (and optionally edits copy).
6. **Multi-Aspect Ratio Fan-Out (Batch 2 — Production):** Upon approval, the worker triggers parallel ComfyUI outpainting/recomposition workflows to render the winning concept into `1:1` (Carousel), `4:5` (IG Feed), `9:16` (Reels/Stories/Shorts), and `16:9` (YouTube/LinkedIn) without distorting logos or products.

---

## 3. Tech Stack & Model Strategy

### Application & Orchestration
- **Frontend:** Next.js (or React + Vite) + Tailwind CSS (Prompt bar, Brand selector, Style Radio Buttons, HITL Approval Canvas, Multi-Ratio Exporter).
- **Backend API:** FastAPI (Python 3.11) + WebSockets/SSE.
- **Agentic Orchestrator:** LangGraph with PostgreSQL checkpointing.
- **Database & Vector Store:** PostgreSQL 16 + `pgvector` (App state, RAG embeddings, LangGraph checkpoints).
- **Async Queue & Pub/Sub:** Redis (local) / Amazon SQS (AWS).
- **Object Storage:** MinIO (local) / Amazon S3 + CloudFront (AWS).

### Generative Engine (Headless ComfyUI + Hugging Face)
Models are decoupled from the app and routed dynamically via ComfyUI API JSON templates:
- **Primary Poster & Typography Model:** `Qwen-Image` (Apache 2.0) / `GLM-Image` (MIT) for commercial-safe, accurate text rendering.
- **Photorealism & Multi-Reference:** `FLUX.2 [dev]` (commercial license required for agency use) or `FLUX.2 [klein] 4B` (Apache 2.0, fast previews).
- **Style Ecosystem:** `SDXL` / `SD 3.5 Large` for broad LoRA & ControlNet support.
- **Short-Form Video (Future/Phase 2):** `Wan` / `LTX-Video` (Image-to-Video from approved `9:16` posters).

### Style Radio Buttons & Client Brands
- Each frontend radio button (e.g., *B&W Line Sketch*, *Minimalist Vector*, *Hyper-Realistic Studio*, *Festive 3D*) maps to a ComfyUI JSON workflow + Style LoRA + prompt wrapper.
- Contracted local brands are stored as lightweight LoRAs (`.safetensors`) + packshot assets in S3/MinIO and injected dynamically at runtime.

---

## 4. Monorepo Structure

```text
ai-studio-platform/
├── project_context.md         # This file (architecture & rules)
├── docker-compose.yml         # Phase 1: Full local stack
├── .env.local                 # Local endpoints & dev quantized model names
├── frontend/                  # Web UI (Campaign Builder + HITL Canvas)
├── backend/                   # FastAPI + LangGraph
│   └── app/
│       ├── agents/            # Brand RAG, Festival RAG, Browser Agent, Synthesizer
│       ├── services/          # S3/MinIO client, Queue client, ComfyUI client
│       └── workflows/         # ComfyUI API JSON templates (styles & aspect ratios)
├── worker/                    # Async consumer: Queue -> ComfyUI -> S3/MinIO
├── comfyui/                   # Custom CUDA Dockerfile + weight sync script
└── infra/terraform/           # Phase 2: AWS IaC
    ├── modules/
    │   ├── vpc/               # VPC, subnets, NAT
    │   ├── data/              # RDS (pgvector), S3 buckets, SQS queues
    │   ├── ecs_app/           # ALB, ECS Fargate (Frontend + Backend)
    │   └── gpu_worker/        # G5/G6e Spot ASG, SQS scale-to-zero, NVMe S3 sync
    └── environments/prod/
```

---

## 5. Development Phases & Local-to-AWS Parity

**Phase 1 (Local Dockerized):** Build and validate the entire end-to-end pipeline locally using `docker-compose.yml` with NVIDIA Container Toolkit.  
**Phase 2 (AWS Cloud via Terraform):** Migrate to AWS with zero application code rewrites by maintaining 1:1 service parity.

| Layer | Phase 1 (Local Docker) | Phase 2 (AWS via Terraform) | Parity Mechanism |
| :--- | :--- | :--- | :--- |
| **Database + RAG** | `pgvector/pgvector:pg16` | Amazon RDS PostgreSQL (`pgvector`) | `DATABASE_URL` env var |
| **Object Storage** | MinIO container | Amazon S3 + CloudFront | `boto3` + `S3_ENDPOINT_URL` (unset on AWS) |
| **Job Queue** | Redis (or LocalStack SQS) | Amazon SQS + DLQ | Abstracted Queue Service |
| **Web & API** | `frontend` & `backend` containers | AWS ECS Fargate + ALB | Same Docker images via ECR |
| **GPU Inference** | Local `comfyui` container | EC2 ASG (`g5.xlarge`/`g6e.xlarge` Spot) | Same GPU image; SQS scales `0 -> N -> 0` |

---

## 6. Core Engineering Rules
1. **Never Run Inference Synchronously:** FastAPI must only enqueue jobs and return a `job_id`. The `worker` handles all ComfyUI HTTP/WebSocket communication.
2. **S3-First Asset Handling:** All brand logos, LoRAs, and generated posters are read/written via `boto3` (pointing to MinIO locally and S3 in production). Never rely on local container disk paths across services.
3. **VRAM-Aware Model Switching:** Keep model filenames in `.env` (`BASE_MODEL_NAME`). Use quantized/small models locally for fast iteration, and swap to full-precision/large weights on AWS GPUs.
4. **Scale-to-Zero GPU Economics:** On AWS, GPU instances must boot via user-data script (`aws s3 sync` weights to local NVMe SSD) and auto-scale down to `0` when SQS is empty.