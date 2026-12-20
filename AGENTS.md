# AI Creative Studio Platform — Agent Rules & Compliance (`AGENTS.md`)

This document defines the mandatory engineering rules for AI coding assistants, runtime guardrails for the LangGraph agentic pipeline, and legal/regulatory compliance requirements for commercial ad generation in India.

S## 1. Coding Agent Rules (IDE & Repository Standards)

All code generated for this repository must strictly adhere to the following rules:

1. **Strict 1:1 Local-to-AWS Parity:**
   * Never hardcode `localhost` URLs, local container disk paths, or AWS-only SDK assumptions.
   * All object storage operations must use `boto3` with a configurable `S3_ENDPOINT_URL` (pointing to MinIO locally and unset for Amazon S3 in production).
   * All database and vector operations must use `DATABASE_URL` (`pgvector` locally and Amazon RDS PostgreSQL in production).
2. **Never Block FastAPI with GPU Inference:**
   * FastAPI endpoints must *only* validate requests, update LangGraph state, and enqueue jobs to Redis/SQS.
   * All ComfyUI HTTP/WebSocket communication and image/video rendering must execute asynchronously inside the `worker` service.
3. **Versioned ComfyUI Workflow Templates:**
   * Never construct ComfyUI node graphs via dynamic string concatenation in Python.
   * Store base ComfyUI API JSON templates in `backend/app/workflows/*.json` and mutate only explicitly mapped node IDs (e.g., prompt text, seed, LoRA weight path, aspect ratio dimensions).
4. **VRAM-Aware Environment Switching:**
   * Model filenames, quantization formats (`FP8` / `GGUF`), and batch sizes must be read from environment variables (`BASE_MODEL_NAME`, `MAX_BATCH_SIZE`).
   * Local development must support consumer GPUs (6–8 GB VRAM), while AWS production scales to 24 GB+ GPUs without code changes.
5. **Zero Secrets in Code or Dockerfiles:**
   * Never commit Hugging Face tokens, LLM API keys, database passwords, or AWS credentials.
   * Inject secrets exclusively via `.env.local` (gitignored) locally and AWS Secrets Manager / SSM Parameter Store in Terraform.
6. **Infrastructure as Code Only:**
   * Never rely on manual AWS Console configuration. All VPCs, RDS instances, S3 buckets, SQS queues, IAM roles, ECS services, and GPU Auto Scaling Groups must be defined in `infra/terraform/`.

---

## 2. Runtime Creative Agent Rules (LangGraph & Chained RAG)

Enforce these guardrails inside LangGraph nodes, system prompts, and validation middleware:

1. **Strict Multi-Tenant Brand Isolation:**
   * Every `pgvector` RAG query and S3/MinIO LoRA lookup **must** filter by `client_id`.
   * Client A's brand guidelines, hex codes, product packshots, or custom LoRAs must never leak into Client B's campaign context.
2. **Mandatory Human-in-the-Loop (HITL) Gate:**
   * The LangGraph state machine must hard-pause (`interrupt_before=["aspect_ratio_fanout"]`) after generating low-cost `1:1` concept previews.
   * Multi-aspect-ratio fan-out (`1:1`, `4:5`, `9:16`, `16:9`) is strictly blocked until an explicit `approval_status == "APPROVED"` event is recorded with `user_id` and timestamp.
3. **Zero Hallucinated Claims or Pricing:**
   * The Campaign Synthesizer LLM may only include discounts, pricing, nutritional facts, or product claims explicitly present in the verified Client Brand Vault or the user's prompt.
4. **Product & Logo Fidelity:**
   * Never allow a diffusion model to redraw a client's logo or product packaging purely from text prompts.
   * Always anchor brand assets using verified transparent PNGs/packshots (via compositing, IP-Adapter/multi-reference nodes, or a trained client LoRA).
5. **Indian Festival Cultural Sensitivity:**
   * The Festival RAG node must cross-check regional and religious iconography (avoiding mismatched symbols, disrespectful placement of deities on consumable packaging, or cultural stereotyping) and flag sensitive outputs for mandatory human review.
6. **Safe Social/Browser Scraping:**
   * The browser trend agent must respect `robots.txt` and rate limits.
   * Extract **only structural metadata** (trending layouts, color palettes, hook formats, caption tone). Never download or feed competitor copyrighted artwork directly into image-to-image generation.

---

## 3. Legal, Regulatory & Commercial Licensing Rules (India)

Because this platform generates commercial advertising assets in India, the following compliance checks must be built into the UI, model registry, and export pipeline:

### A. ASCI Guidelines on Synthetically Generated Content (SGC) in Advertising
* **Strictly Prohibited (Even with an AI Label):**
  * Fabricating customer testimonials, reviews, or endorsements.
  * Exaggerating product performance or before/after results through synthetic visuals.
  * Depicting non-existent locations or facilities as real (e.g., fake restaurant/hotel interiors).
  * Using unauthorized copyrighted work, deepfakes, or any real person's likeness/voice without documented written consent.
  * Generating fictional authority figures (e.g., an AI doctor endorsing a health product).
* **Mandatory AI Disclosure Label:**
  * The asset exporter must support and enforce visible labels (e.g., *"Visual/Audio created using AI"*) whenever an ad uses virtual/AI influencers, consented likeness/voice cloning, fabricated realistic settings affecting product understanding, or unbuilt/future products (e.g., 3D real-estate renders).
  * Paid AI-generated product recommendations must be labeled *"Sponsored by [Brand]"*.
* **Exempt from Labelling:** Routine color/lighting edits, decorative/ambient backgrounds, obvious fantastical effects, and AI-generated ad copy/captions.

### B. India IT Amendment Rules, 2026 (MeitY — Synthetically Generated Information)
* **User-Facing Warning Banner:** The web UI must display a clear notice prohibiting deepfakes, impersonation, non-consensual intimate imagery (NCII), and deceptive synthetic depictions of real individuals or events.
* **Provenance Metadata:** Embed technical provenance metadata (such as **C2PA / Content Credentials** or EXIF/IPTC AI-origin tags) into exported posters and videos wherever technically feasible.
* **Video/Audio Disclosures:** For short-form video ads containing realistic synthetic speech or scenes, include prominent visual disclosure and prefixed audio disclosure where required.

### C. Model Weights & Commercial Licensing
* **Commercial-Safe Default:** Default all client production jobs to permissive open-weight models (**Apache 2.0 / MIT**, such as `Qwen-Image`, `GLM-Image`, or `FLUX.2 [klein]`).
* **License Gating:** Flag non-commercial weights (such as `FLUX.2 [dev]` without a paid commercial license) with `COMMERCIAL_ALLOWED=false` in the model registry so they cannot be selected for live client campaigns unless an active commercial license is configured.

### D. Trademark & Client Authorization
* **Contracted vs. Spec Work:** Separate `"Contracted Client"` profiles (verified brand authorization on file) from `"Internal Demo / Spec"` profiles (e.g., pitch decks for third-party brands).
* Automatically apply a `"SPEC / INTERNAL PITCH ONLY"` watermark to uncontracted third-party trademarks so they are never accidentally published to live social media accounts.