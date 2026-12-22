#!/usr/bin/env bash
set -euo pipefail

# Optional weight sync from MinIO / Amazon S3 before launching ComfyUI.
if [[ -n "${S3_BUCKET_MODELS:-}" && "${SYNC_WEIGHTS_ON_BOOT:-false}" == "true" ]]; then
  python3 /opt/comfyui/scripts/sync_weights.py
fi

VRAM_FLAG="--lowvram"
case "${VRAM_MODE:-lowvram}" in
  lowvram)  VRAM_FLAG="--lowvram" ;;
  medvram)  VRAM_FLAG="--medvram" ;;
  highvram) VRAM_FLAG="--highvram" ;;
esac

exec python3 /opt/comfyui/main.py \
  --listen 0.0.0.0 \
  --port 8188 \
  --disable-auto-launch \
  "${VRAM_FLAG}"
