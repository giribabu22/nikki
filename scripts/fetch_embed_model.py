"""Download the memory-recall embedding model once (about 87 MB).

Run:  python scripts/fetch_embed_model.py

Pinned to a fixed revision of sentence-transformers/all-MiniLM-L6-v2
(Apache-2.0): its tokenizer and the publisher's ONNX export, run with
onnxruntime (no torch). Afterwards set NIKKI_EMBED_RECALL=true to use it; the
app itself never downloads models silently.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nikki.mind import embed_model  # noqa: E402

if __name__ == "__main__":
    print(f"Fetching {embed_model.REPO} @ {embed_model.REVISION[:8]} ...")
    print("Ready:", embed_model.fetch())
    print("Loads:", embed_model.install())
