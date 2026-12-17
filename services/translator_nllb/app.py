"""Micro-service HTTP léger NLLB-200 CTranslate2 int8 (optionnel pour déploiement Docker, zéro torch)."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import List

import ctranslate2
import sentencepiece as spm
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

MODEL_DIR = Path(os.environ.get("NLLB_MODEL_DIR", "/models/nllb-200-distilled-600M-ct2-int8"))
CPU_THREADS = max(1, int(os.environ.get("OMP_NUM_THREADS", "4")))

app = FastAPI(title="OpenVeille Sovereign NLLB-200 CPU Translator", version="1.0.0")
_LOCK = threading.Lock()
_SEM = threading.BoundedSemaphore(1)
_TRANSLATOR = None
_SPM = None


def _get_engine():
    global _TRANSLATOR, _SPM
    with _LOCK:
        if _TRANSLATOR is not None:
            return _TRANSLATOR, _SPM
        spm_file = MODEL_DIR / "sentencepiece.bpe.model"
        if not (MODEL_DIR / "model.bin").is_file() or not spm_file.is_file():
            raise RuntimeError(f"Modèle NLLB int8 absent dans {MODEL_DIR}")
        sp = spm.SentencePieceProcessor()
        sp.load(str(spm_file))
        tr = ctranslate2.Translator(
            str(MODEL_DIR),
            device="cpu",
            compute_type="int8",
            inter_threads=1,
            intra_threads=CPU_THREADS,
        )
        _TRANSLATOR = tr
        _SPM = sp
        return tr, sp


class TranslateRequest(BaseModel):
    texts: List[str] = Field(..., min_length=1, max_length=32)
    src_lang: str = Field(..., min_length=4, max_length=16)
    tgt_lang: str = Field(default="fra_Latn", min_length=4, max_length=16)


@app.get("/health")
def health():
    ready = (MODEL_DIR / "model.bin").is_file() and (MODEL_DIR / "sentencepiece.bpe.model").is_file()
    return {"status": "ok" if ready else "model_missing", "model_dir": str(MODEL_DIR), "threads": CPU_THREADS}


@app.post("/translate")
def translate(payload: TranslateRequest):
    try:
        translator, sp = _get_engine()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    tokenized = [[payload.src_lang] + sp.encode(t, out_type=str)[:460] + ["</s>"] for t in payload.texts]
    prefixes = [[payload.tgt_lang] for _ in payload.texts]
    with _SEM:
        results = translator.translate_batch(
            tokenized,
            target_prefix=prefixes,
            beam_size=2,
            max_decoding_length=460,
            no_repeat_ngram_size=3,
        )
    out = []
    for res in results:
        toks = res.hypotheses[0] if res.hypotheses else []
        if toks and toks[0] == payload.tgt_lang:
            toks = toks[1:]
        out.append(sp.decode(toks).strip())
    return {"translations": out}
