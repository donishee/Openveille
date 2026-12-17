#!/usr/bin/env python3
"""
Installation et conversion unique du moteur souverain NLLB-200-distilled-600M en CTranslate2 `int8` CPU.
Compatible tour Windows (sans GPU) et macOS/Linux.

Ce script est à exécuter UNE SEULE FOIS sur la machine cible (nécessite ~2 Go temporaires pour la conversion,
puis le modèle final `int8` ne pèse que ~620 Mo dans `./models/nllb-200-distilled-600M-ct2-int8`).

Prérequis ponctuels de conversion :
    pip install ctranslate2 sentencepiece transformers torch huggingface_hub
    python scripts/setup_local_nllb.py

Après conversion, `torch` et `transformers` ne sont PLUS nécessaires à l'exécution d'OpenVeille :
seuls `ctranslate2` et `sentencepiece` suffisent !
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


DEFAULT_MODEL_ID = "facebook/nllb-200-distilled-600M"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent.parent / "models" / "nllb-200-distilled-600M-ct2-int8"


def _download_sentencepiece(model_id: str, out_dir: Path) -> Path:
    from huggingface_hub import hf_hub_download

    spm_src = Path(hf_hub_download(repo_id=model_id, filename="sentencepiece.bpe.model"))
    spm_dst = out_dir / "sentencepiece.bpe.model"
    shutil.copy2(spm_src, spm_dst)
    return spm_dst


def _run_smoke_test(out_dir: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.services.local_nllb import translate_texts_embedded

    samples = [
        ("eng_Latn", "Djibouti port authorities announced new maritime security measures in the Red Sea."),
        ("arb_Arab", "أعلنت السلطات في جيبوتي عن تعزيز الأمن البحري في مضيق باب المندب."),
        ("amh_Ethi", "የጅቡቲ እና የኢትዮጵያ መንግስታት የንግድ ትብብርን ለማጠናከር ተስማሙ።"),
        ("som_Latn", "Dowladda Jabuuti ayaa ku dhawaaqday qorshe cusub oo lagu xoojinayo amniga badda."),
    ]
    print("\n=== Smoke test local NLLB-200 int8 CPU (EN / AR / AM / SO -> FR) ===")
    for src_code, sample in samples:
        res = translate_texts_embedded([sample], src_code, "fra_Latn", model_dir=str(out_dir), cpu_threads=4)
        translated = res[0] if res else "[ÉCHEC]"
        print(f"  [{src_code}] -> {translated}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Convertir NLLB-200-distilled-600M en CTranslate2 int8 CPU.")
    parser.add_argument("--model", default=DEFAULT_MODEL_ID, help="ID HuggingFace du modèle NLLB-200")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Dossier de sortie du modèle quantifié int8")
    parser.add_argument("--quantization", default="int8", choices=["int8", "int8_float32", "float32"])
    parser.add_argument("--skip-convert", action="store_true", help="Lancer uniquement le smoke test")
    args = parser.parse_args()

    out_dir = Path(args.out_dir).resolve()
    if not args.skip_convert:
        out_dir.mkdir(parents=True, exist_ok=True)
        print(f"[1/3] Conversion de {args.model} ({args.quantization}) vers {out_dir}...")
        cmd = [
            sys.executable,
            "-m",
            "ctranslate2.converters.transformers",
            "--model",
            args.model,
            "--output_dir",
            str(out_dir),
            "--quantization",
            args.quantization,
            "--force",
        ]
        subprocess.run(cmd, check=True)
        print("[2/3] Copie du tokenizer SentencePiece...")
        _download_sentencepiece(args.model, out_dir)

    print("[3/3] Validation de la traduction hors-ligne...")
    _run_smoke_test(out_dir)

    print("\n[OK] Modèle souverain NLLB-200 int8 prêt !")
    print("Dans votre fichier .env, activez :")
    print("  TRANSLATION_PROVIDER=local_nllb")
    print("  ALLOW_UNOFFICIAL_TRANSLATE_FALLBACK=false")
    print(f"  NLLB_MODEL_DIR={out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
