#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
H3_ENV="${H3_ENV:-/mnt/data/majiale/conda-envs/h3-sglang}"
H3_ROOT="${H3_ROOT:-/mnt/data/majiale/MiniMax-H3}"
DATA_ROOT="${DATA_ROOT:-/mnt/data/majiale/v-studio-data}"
export PATH="$H3_ENV/bin:$PATH"
export CUDA_HOME="$H3_ENV/lib/python3.12/site-packages/nvidia/cu13"
export PATH="$CUDA_HOME/bin:$PATH"
export LD_LIBRARY_PATH="$CUDA_HOME/lib:$CUDA_HOME/lib64:${LD_LIBRARY_PATH:-}"
export XDG_CACHE_HOME="$DATA_ROOT/cache"
export SGLANG_CACHE_DIR="$XDG_CACHE_HOME/sglang"
export HF_HOME="$XDG_CACHE_HOME/huggingface"
export PIP_CACHE_DIR="$XDG_CACHE_HOME/pip"
export TORCHINDUCTOR_CACHE_DIR="$XDG_CACHE_HOME/sglang/inductor"
export TRITON_CACHE_DIR="$XDG_CACHE_HOME/sglang/triton"
export SGLANG_DIFFUSION_CACHE_ROOT="$XDG_CACHE_HOME/sgl_diffusion"
export PYTHONUNBUFFERED=1
mkdir -p "$DATA_ROOT/stage1"
RUN_DIR="$(mktemp -d "$DATA_ROOT/stage1/run-XXXXXXXX")"
printf 'Output and logs: %s\n' "$RUN_DIR"

sglang generate \
  --config "$SCRIPT_DIR/h3-smoke.json" \
  --model-path "$H3_ROOT" \
  --model-variant fl2va \
  --num-gpus 1 \
  --encoder-parallel auto \
  --performance-mode memory \
  --layerwise-offload-components dit,text_encoder,vae \
  --dit-offload-prefetch-size 1 \
  --dit-layerwise-resident-layers 4 \
  --layerwise-resident-layers video_vae=36 \
  --enable-torch-compile false \
  --seed 42 \
  --num-inference-steps 50 \
  --prompt "A small orange cat walks slowly along a sunny beach, cinematic natural lighting. Gentle ocean waves wash onto the sand." \
  --output-file-path "$RUN_DIR/cat-beach.mp4" \
  --save-output 2>&1 | tee "$RUN_DIR/generate.log"
