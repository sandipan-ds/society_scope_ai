"""Generic torch-free ONNX sentence embedding function for Chroma.

Currently used with BGE-M3 (int8, Xenova export) so Hindi/Marathi queries
AND Marathi document chunks live in the same 1024-dim multilingual space
as English text. Runs on onnxruntime + HF tokenizers only — no PyTorch.

BGE-M3 specifics (per model card): XLM-RoBERTa-large encoder, dense
embedding = CLS token + L2 normalize, no instruction prefixes needed.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from app.config.settings import get_settings


class OnnxSentenceEF:
    """Chroma EmbeddingFunction backed by a local ONNX sentence model."""

    def __init__(
        self,
        model_path: str,
        tokenizer_path: str,
        pooling: str = "cls",  # "cls" (BGE) | "mean" (MiniLM)
        max_length: int = 1024,
    ) -> None:
        self._model_path = Path(model_path)
        self._tokenizer_path = Path(tokenizer_path)
        self._pooling = pooling
        self._max_length = max_length
        self._session = None
        self._tokenizer = None

    def _load(self) -> None:
        if self._session is not None:
            return
        import onnxruntime
        from tokenizers import Tokenizer

        if not self._model_path.exists():
            raise FileNotFoundError(f"ONNX model not found: {self._model_path}")
        # Threads from settings: 1 at runtime (deterministic query-time FP);
        # raised by the re-embed script for bulk-ingestion throughput.
        threads = get_settings().embedding_num_threads
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            str(self._model_path), providers=["CPUExecutionProvider"], sess_options=opts
        )
        self._tokenizer = Tokenizer.from_file(str(self._tokenizer_path))
        self._tokenizer.enable_truncation(max_length=self._max_length)
        self._tokenizer.enable_padding()

    def __call__(self, input: list[str]) -> list[list[float]]:  # noqa: A002
        self._load()
        texts = list(input)
        if not texts:
            return []
        if len(texts) == 1:
            return self._embed_batch(texts)

        # Length-sort into small batches so short chunks aren't padded to 1024 tokens,
        # then restore original order.
        order = sorted(range(len(texts)), key=lambda idx: len(texts[idx]))
        batch_size = 8
        out: list[list[float]] = [[] for _ in texts]
        for start in range(0, len(order), batch_size):
            idxs = order[start : start + batch_size]
            embs = self._embed_batch([texts[i] for i in idxs])
            for i, emb in zip(idxs, embs, strict=True):
                out[i] = emb
        return out

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        encodings = self._tokenizer.encode_batch(texts)

        input_ids = np.array([e.ids for e in encodings], dtype=np.int64)
        attention_mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
        token_type_ids = np.array([e.type_ids for e in encodings], dtype=np.int64)

        feed = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
            "token_type_ids": token_type_ids,
        }
        available = {i.name for i in self._session.get_inputs()}
        feed = {k: v for k, v in feed.items() if k in available}

        last_hidden = self._session.run(None, feed)[0]  # (batch, seq, hidden)

        if self._pooling == "mean":
            mask = attention_mask[..., None].astype(np.float32)
            pooled = (last_hidden * mask).sum(axis=1) / np.clip(mask.sum(axis=1), 1e-9, None)
        else:  # cls
            pooled = last_hidden[:, 0]

        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        normalized = pooled / np.clip(norms, 1e-9, None)
        return normalized.astype(np.float32).tolist()

    def embed_documents(self, input: list[str]) -> list[list[float]]:  # noqa: A002
        return self(input)

    def embed_query(self, input: list[str]) -> list[list[float]]:  # noqa: A002
        return self(input)

    def name(self) -> str:
        return f"onnx-sentence-ef-{self._pooling}"

    def get_config(self) -> dict:
        return {
            "model_path": str(self._model_path),
            "tokenizer_path": str(self._tokenizer_path),
            "pooling": self._pooling,
            "max_length": self._max_length,
        }

    @classmethod
    def build_from_config(cls, config: dict) -> "OnnxSentenceEF":
        return cls(
            model_path=config["model_path"],
            tokenizer_path=config["tokenizer_path"],
            pooling=config.get("pooling", "cls"),
            max_length=config.get("max_length", 1024),
        )


def bge_m3_ef() -> OnnxSentenceEF:
    """Embedding function for the local BGE-M3 int8 model."""
    base = get_settings().models_path / "bge-m3-int8"
    return OnnxSentenceEF(
        model_path=str(base / "model_int8.onnx"),
        tokenizer_path=str(base / "tokenizer.json"),
        pooling="cls",
        max_length=1024,
    )
