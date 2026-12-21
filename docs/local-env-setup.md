# Local Environment Setup (`.env.local`)

Copy `.env.example` to `.env.local` before running the local Docker stack or seed scripts:

```powershell
Copy-Item .env.example .env.local
```

Then update these placeholder values in `.env.local` (never commit `.env.local`):

1. `JWT_SECRET_KEY` — generate a strong random secret (e.g., 32+ hex chars).
2. `INTERNAL_CALLBACK_SECRET` — generate a separate random secret.
3. `POSTGRES_PASSWORD` & `DATABASE_URL` — use a matching local password.
   - Inside Docker containers, keep host `postgres` (`postgresql+psycopg://postgen:<pw>@postgres:5432/postgen`).
   - When running Alembic or `seed_db.py` directly from your host machine, override `DATABASE_URL` to point to `127.0.0.1:5432` in your shell session.
4. `AWS_ACCESS_KEY_ID` & `AWS_SECRET_ACCESS_KEY` — set local MinIO credentials (8+ char password).
5. `LLM_API_KEY` — set your Gemini / OpenAI / Anthropic key (or leave empty if using `LLM_PROVIDER=ollama`).
6. `SEED_ADMIN_PASSWORD` — choose a local dev password for the seeded admin account.

## Starting Services

```powershell
# Core infra only (Postgres+pgvector, MinIO + bucket init, Redis)
docker compose --env-file .env.local up -d postgres minio minio-init redis

# Full app stack (once M2/M4/M7 Dockerfiles are wired)
docker compose --env-file .env.local --profile app up -d --build

# Include NVIDIA GPU ComfyUI container
docker compose --env-file .env.local --profile app --profile gpu up -d --build
```
