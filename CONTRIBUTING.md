# Contributing & Release Workflow (`CONTRIBUTING.md`)

This repository follows a strict 3-branch model and compliance-first engineering workflow defined in [`AGENTS.md`](AGENTS.md) and [`MASTER_PLAN.md`](MASTER_PLAN.md).

## 1. Branch Strategy

| Branch | Purpose | Rule |
| :--- | :--- | :--- |
| `dev` | Active development (MVP v1) | All commits stay on `dev` until MVP v1 sign-off. |
| `staged` | Pre-production / QA / UAT | Updated only by promoting tested milestones from `dev`. |
| `prod` | Production releases | Protected branch; updated only from `staged` after sign-off. |

## 2. Commit & Push Cadence

- **Every update:** Stage and commit on `dev` using Conventional Commits:
  - `feat(<scope>): ...` — new functionality
  - `fix(<scope>): ...` — bug fix
  - `docs(<scope>): ...` — documentation updates
  - `chore(<scope>): ...` — tooling, scaffolding, config
  - `test(<scope>): ...` — unit, integration, or compliance tests
  - `refactor(<scope>): ...` — internal restructure without behavior change
- **Every completed milestone:**
  1. Check off all milestone items in `MASTER_PLAN.md` and commit.
  2. Run lint/tests (`./scripts/dev.ps1 lint` and `./scripts/dev.ps1 test`).
  3. Push `dev` to `origin`: `git push origin dev`.

## 3. Pre-Commit & PR Compliance Checklist

- [ ] No secrets, tokens, keys, `.env.local`, or model weights staged.
- [ ] Zero hardcoded `localhost` URLs or local disk paths in application code.
- [ ] All object storage calls use `boto3` + `S3_ENDPOINT_URL`.
- [ ] FastAPI endpoints never invoke ComfyUI synchronously.
- [ ] All `pgvector` queries and S3/LoRA lookups filter strictly by `client_id`.
- [ ] ComfyUI changes use versioned JSON templates in `backend/app/workflows/*.json`.
- [ ] Commercial model license gating (`COMMERCIAL_ALLOWED`) and ASCI/MeitY rules respected.
