# Headless ComfyUI GPU Container (VRAM-aware local 6-8GB & AWS 24GB+ parity)
FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04

ARG COMFYUI_COMMIT=master
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VRAM_MODE=lowvram \
    MODEL_QUANTIZATION=fp8

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.11 python3-pip git libgl1 libglib2.0-0 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/comfyui

RUN git clone https://github.com/comfyanonymous/ComfyUI.git . \
    && git checkout ${COMFYUI_COMMIT} \
    && pip3 install --upgrade pip \
    && pip3 install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124 \
    && pip3 install -r requirements.txt boto3

COPY scripts/sync_weights.py /opt/comfyui/scripts/sync_weights.py
COPY scripts/entrypoint.sh /opt/comfyui/scripts/entrypoint.sh
RUN chmod +x /opt/comfyui/scripts/entrypoint.sh

EXPOSE 8188

ENTRYPOINT ["/opt/comfyui/scripts/entrypoint.sh"]
