#!/usr/bin/env python3
"""
Mock inference runner for testing queue, cancellation, failure handling,
and timeouts without needing to load 134GB weights on GPU.
"""
import argparse
import os
import signal
import sys
import time
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=str, default="")
    parser.add_argument("--model-path", type=str, default="")
    parser.add_argument("--model-variant", type=str, default="")
    parser.add_argument("--num-gpus", type=int, default=1)
    parser.add_argument("--encoder-parallel", type=str, default="auto")
    parser.add_argument("--performance-mode", type=str, default="memory")
    parser.add_argument("--layerwise-offload-components", type=str, default="")
    parser.add_argument("--dit-offload-prefetch-size", type=int, default=1)
    parser.add_argument("--dit-layerwise-resident-layers", type=int, default=4)
    parser.add_argument("--layerwise-resident-layers", type=str, default="")
    parser.add_argument("--enable-torch-compile", type=str, default="false")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--num-inference-steps", type=int, default=50)
    parser.add_argument("--prompt", type=str, required=True)
    parser.add_argument("--output-file-path", type=str, required=True)
    parser.add_argument("--save-output", action="store_true")

    args, unknown = parser.parse_known_args()

    output_path = Path(args.output_file_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"[{time.strftime('%m-%d %H:%M:%S')}] [MockInference] Starting mock generation for prompt: {args.prompt[:60]}", flush=True)
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] [MockInference] PID: {os.getpid()}, PGID: {os.getpgrp()}", flush=True)

    # Simulate model loading stage
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] Loading pipeline modules...", flush=True)
    for i in range(1, 4):
        time.sleep(0.5)
        print(f"[{time.strftime('%m-%d %H:%M:%S')}] Loading module {i}/3...", flush=True)

    # Simulate failure if prompt requested
    if "FAIL_TEST" in args.prompt:
        time.sleep(0.5)
        print(f"[{time.strftime('%m-%d %H:%M:%S')}] ERROR: Simulated failure triggered by prompt keyword FAIL_TEST", file=sys.stderr, flush=True)
        sys.exit(2)

    # Simulate layerwise offload config
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] Configuring layerwise offload for transformer (50 layers)...", flush=True)
    time.sleep(0.5)

    # Simulate denoising steps
    steps = min(args.num_inference_steps, 10)
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] [MiniMaxH3DenoisingStage] started (simulated {steps} steps)...", flush=True)
    for step in range(1, steps + 1):
        time.sleep(0.3)
        pct = int(step / steps * 100)
        print(f"minimax_h3 denoise: {pct}%|{'█' * (pct // 10)}| {step}/{steps}", flush=True)

    # Simulate decoding stage
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] [MiniMaxH3DecodingStage] started...", flush=True)
    time.sleep(0.5)
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] [MiniMaxH3DecodingStage] finished in 0.5 seconds", flush=True)

    # Create dummy valid MP4 or copy an existing template if available
    sample_mp4 = Path("/mnt/data/majiale/v-studio-data/stage1/run-kRWD1b1P/cat-beach.mp4")
    if sample_mp4.exists():
        with open(sample_mp4, "rb") as sf, open(output_path, "wb") as df:
            df.write(sf.read(204800))  # Write valid mp4 header & partial stream (>10KB)
    else:
        # Generate minimal fake mp4 bytes
        with open(output_path, "wb") as f:
            f.write(b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41" + b"\x00" * 20000)

    print(f"[{time.strftime('%m-%d %H:%M:%S')}] Output saved to {output_path}", flush=True)
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] Pixel data generated successfully", flush=True)
    print(f"[{time.strftime('%m-%d %H:%M:%S')}] Memory usage - Max peak: 18210.00 MB", flush=True)

if __name__ == "__main__":
    main()
