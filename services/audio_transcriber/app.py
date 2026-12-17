"""Micro-service isolé optionnel faster-whisper int8 CPU (zéro accès /data ni secrets, file sérialisée 1)."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from faster_whisper import WhisperModel

MODEL_DEFAULT = os.environ.get("AUDIO_WHISPER_MODEL", "small")
CPU_THREADS = max(1, int(os.environ.get("OMP_NUM_THREADS", "4")))
MODELS_DIR = os.environ.get("WHISPER_MODELS_DIR", "/models")
MAX_BYTES = 50 * 1024 * 1024

app = FastAPI(title="OpenVeille Isolated Whisper CPU Transcriber", version="1.0.0")
_LOCK = threading.Lock()
_SEM = threading.BoundedSemaphore(1)
_MODELS = {}


def _get_model(name: str) -> WhisperModel:
    with _LOCK:
        if name not in _MODELS:
            _MODELS[name] = WhisperModel(
                name,
                device="cpu",
                compute_type="int8",
                cpu_threads=CPU_THREADS,
                download_root=MODELS_DIR,
            )
        return _MODELS[name]


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_DEFAULT, "threads": CPU_THREADS}


@app.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: str = Form(default="fr"),
    model: str = Form(default=MODEL_DEFAULT),
):
    lang = language.strip().lower()
    if lang in ("aa", "aar", "afar"):
        raise HTTPException(status_code=400, detail="L'afar (aa) n'est pas pris en charge par Whisper.")
    if lang not in ("fr", "en", "ar", "am", "so"):
        raise HTTPException(status_code=400, detail=f"Langue non autorisée : {lang}")

    suffix = Path(file.filename or "audio.mp3").suffix.lower() or ".mp3"
    fd, tmp_path = tempfile.mkstemp(prefix="wsp_", suffix=suffix)
    total = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise HTTPException(status_code=413, detail="Fichier > 50 Mo.")
                out.write(chunk)

        mdl = _get_model(model if model in ("tiny", "base", "small", "medium") else MODEL_DEFAULT)
        with _SEM:
            segments, info = mdl.transcribe(tmp_path, language=lang, vad_filter=True, beam_size=3)
            lines = []
            for seg in segments:
                txt = (seg.text or "").strip()
                if txt:
                    m, s = divmod(max(0, int(seg.start)), 60)
                    lines.append(f"[{m:02d}:{s:02d}] {txt}")
        return {"transcript": "\n".join(lines), "duration_sec": float(getattr(info, "duration", 0.0) or 0.0)}
    finally:
        await file.close()
        if os.path.isfile(tmp_path):
            os.remove(tmp_path)
