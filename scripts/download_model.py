"""Download the BGE-M3 int8 ONNX embedding model (torch-free).

Needed once per machine (or cloud build) before first run. The model dir
`data/models/bge-m3-int8/` is git-ignored, so fresh clones must run this.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

BASE = "https://huggingface.co/Xenova/bge-m3/resolve/main"
DEST = Path(__file__).resolve().parents[1] / "data" / "models" / "bge-m3-int8"

FILES = [
    ("onnx/model_int8.onnx", "model_int8.onnx"),
    ("tokenizer.json", "tokenizer.json"),
]


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    for remote, local in FILES:
        target = DEST / local
        if target.exists():
            print(f"exists, skipping: {local} ({target.stat().st_size:,} bytes)")
            continue
        url = f"{BASE}/{remote}"
        print(f"downloading {url}")
        t0 = time.time()
        with httpx.stream("GET", url, follow_redirects=True, timeout=900.0) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            done = 0
            with target.open("wb") as f:
                for chunk in resp.iter_bytes(chunk_size=4 * 1024 * 1024):
                    f.write(chunk)
                    done += len(chunk)
                    print(f"\r  {done / 1e6:.0f}/{total / 1e6:.0f} MB", end="", flush=True)
        print(f"\n  saved {local} in {time.time() - t0:.0f}s ({target.stat().st_size:,} bytes)")
    print("done:", DEST)


if __name__ == "__main__":
    main()
