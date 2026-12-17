"""
Moteur souverain local NLLB-200 CTranslate2 (`int8` sur CPU — zéro GPU, zéro `torch` en runtime).

Fonctionne dans deux modes au choix :
1. **Mode intégré natif (`embedded_cpu`)** : idéal pour une tour Windows bureautique ou un Mac sans Docker.
   Charge à la demande le répertoire converti `NLLB_MODEL_DIR` (`model.bin` + `sentencepiece.bpe.model`)
   via `ctranslate2` + `sentencepiece` (1 thread inter, `NLLB_CPU_THREADS` intra, verrou `BoundedSemaphore(1)`).
2. **Mode micro-service HTTP (`http_service`)** : si `NLLB_BASE_URL` est configuré (ex. Docker `http://translator-nllb:8090`),
   délègue les lots de phrases via HTTP interne.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("openveille.local_nllb")

_LOAD_LOCK = threading.Lock()
_INFERENCE_SEM = threading.BoundedSemaphore(1)
_CACHED_MODEL_DIR: Optional[str] = None
_CACHED_TRANSLATOR: Any = None
_CACHED_SPM: Any = None


def _is_runtime_installed() -> bool:
    try:
        import ctranslate2  # noqa: F401
        import sentencepiece  # noqa: F401
        return True
    except ImportError:
        return False


def _resolve_model_files(model_dir: str) -> Tuple[Optional[Path], Optional[Path]]:
    if not model_dir:
        return None, None
    base = Path(model_dir).expanduser()
    model_bin = base / "model.bin"
    spm_candidates = [
        base / "sentencepiece.bpe.model",
        base / "spm.model",
        base / "tokenizer.model",
    ]
    spm = next((p for p in spm_candidates if p.is_file()), None)
    return (base if model_bin.is_file() else None), spm


def get_local_nllb_status(model_dir: str = "", base_url: str = "") -> Dict[str, Any]:
    """Diagnostique la disponibilité du moteur souverain local NLLB-200."""
    runtime_ok = _is_runtime_installed()
    model_path, spm_path = _resolve_model_files(model_dir)
    model_ready = bool(model_path and spm_path)
    http_configured = bool((base_url or "").strip())

    if http_configured:
        mode = "http_service"
        ready = True
    elif runtime_ok and model_ready:
        mode = "embedded_cpu"
        ready = True
    else:
        mode = "not_ready"
        ready = False

    return {
        "mode": mode,
        "ready": ready,
        "runtime_installed": runtime_ok,
        "model_dir": model_dir,
        "model_files_present": model_ready,
        "http_base_url": (base_url or "").strip(),
        "loaded_in_memory": _CACHED_TRANSLATOR is not None,
    }


def _ensure_loaded(model_dir: str, cpu_threads: int = 4) -> Tuple[Any, Any]:
    global _CACHED_MODEL_DIR, _CACHED_TRANSLATOR, _CACHED_SPM

    resolved_dir = str(Path(model_dir).expanduser().resolve())
    with _LOAD_LOCK:
        if _CACHED_TRANSLATOR is not None and _CACHED_MODEL_DIR == resolved_dir:
            return _CACHED_TRANSLATOR, _CACHED_SPM

        model_path, spm_path = _resolve_model_files(resolved_dir)
        if not model_path or not spm_path:
            raise FileNotFoundError(
                f"Modèle NLLB-200 int8 introuvable dans '{resolved_dir}'. "
                "Exécutez `python scripts/setup_local_nllb.py` une fois pour convertir le modèle."
            )

        import ctranslate2
        import sentencepiece as spm

        threads = max(1, min(int(cpu_threads or 4), os.cpu_count() or 4))
        logger.info(f"Chargement du moteur souverain NLLB-200 CTranslate2 int8 CPU ({threads} threads) depuis {resolved_dir}...")
        sp = spm.SentencePieceProcessor()
        sp.load(str(spm_path))
        translator = ctranslate2.Translator(
            str(model_path),
            device="cpu",
            compute_type="int8",
            inter_threads=1,
            intra_threads=threads,
        )
        _CACHED_MODEL_DIR = resolved_dir
        _CACHED_TRANSLATOR = translator
        _CACHED_SPM = sp
        return translator, sp


def translate_texts_embedded(
    texts: List[str],
    src_flores: str,
    tgt_flores: str = "fra_Latn",
    *,
    model_dir: str,
    cpu_threads: int = 4,
) -> Optional[List[str]]:
    """Traduit un lot de segments courts (<= 380 tokens) en local sur CPU sans GPU."""
    if not texts:
        return []
    if not _is_runtime_installed():
        return None
    model_path, spm_path = _resolve_model_files(model_dir)
    if not model_path or not spm_path:
        return None

    try:
        translator, sp = _ensure_loaded(model_dir, cpu_threads=cpu_threads)
        tokenized_batch = [[src_flores] + sp.encode(t, out_type=str)[:460] + ["</s>"] for t in texts]
        target_prefixes = [[tgt_flores] for _ in texts]

        with _INFERENCE_SEM:
            results = translator.translate_batch(
                tokenized_batch,
                target_prefix=target_prefixes,
                beam_size=2,
                max_decoding_length=460,
                no_repeat_ngram_size=3,
            )

        out: List[str] = []
        for res in results:
            tokens = res.hypotheses[0] if res.hypotheses else []
            if tokens and tokens[0] == tgt_flores:
                tokens = tokens[1:]
            out.append(sp.decode(tokens).strip())
        return out
    except Exception as exc:
        logger.warning(f"Échec inférence NLLB-200 local CPU ({src_flores}->{tgt_flores}): {exc}")
        return None
