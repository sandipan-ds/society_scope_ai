"""Download and verify the BGE-M3 int8 ONNX embedding model (torch-free).

Needed once per machine (or cloud build) before first run. The model dir
`data/models/bge-m3-int8/` is git-ignored, so fresh clones must run this.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import httpx

BASE = "https://huggingface.co/Xenova/bge-m3/resolve/main"
DEST = Path(__file__).resolve().parents[1] / "data" / "models" / "bge-m3-int8"

FILES = [
    (
        "onnx/model_int8.onnx",
        "model_int8.onnx",
        "a206e10e995aa2a833924bcd725ba5dd6c3425cd34bac3cf2b5677cd2a1c51d6",
    ),
    (
        "tokenizer.json",
        "tokenizer.json",
        "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790",
    ),
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    for remote, local, expected_hash in FILES:
        target = DEST / local
        if target.exists():
            actual = _sha256(target)
            if actual == expected_hash:
                print(f"verified, skipping: {local} ({target.stat().st_size:,} bytes)")
                continue
            print(f"checksum mismatch on existing {local}; re-downloading...")
            target.unlink()

        url = f"{BASE}/{remote}"
        print(f"downloading {url}")
        t0 = time.time()
        with httpx.stream("GET", url, follow_redirects=True, timeout=900.0) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            done = 0
            tmp = target.with_suffix(".part")
            with tmp.open("wb") as f:
                for chunk in resp.iter_bytes(chunk_size=4 * 1024 * 1024):
                    f.write(chunk)
                    done += len(chunk)
                    print(f"\r  {done / 1e6:.0f}/{total / 1e6:.0f} MB", end="", flush=True)
        actual = _sha256(tmp)
        if actual != expected_hash:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"SHA-256 mismatch for {local}: expected {expected_hash}, got {actual}")
        tmp.replace(target)
        print(f"\n  saved & verified {local} in {time.time() - t0:.0f}s ({target.stat().st_size:,} bytes)")
    print("done:", DEST)


if __name__ == "__main__":
    main()
