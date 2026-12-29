"""Fetches the two small speech models of Vosk into studio/speech. Needed once, afterwards the voice works without the internet.

Usage: python tools/get_speech.py
Both models: https://alphacephei.com/vosk/models, licence Apache 2.0.
"""
import hashlib
import io
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

PLACE = Path(__file__).resolve().parents[1] / "studio/speech"
MODELS = {"en": ("vosk-model-small-en-us-0.15", "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"),
          "ru": ("vosk-model-small-ru-0.22", "961d5ff98a17f4aa6de69864d0aa71fa5bac682301d2b5d17a3f24c5c99a46d4")}


def main():
    for language, (name, known) in MODELS.items():
        target = PLACE / language
        if target.exists():
            print(f"{language}: already there")
            continue
        print(f"{language}: {name}...", flush=True)
        with urllib.request.urlopen(f"https://alphacephei.com/vosk/models/{name}.zip", timeout=60) as answer:
            content = answer.read()
        if hashlib.sha256(content).hexdigest() != known:
            sys.exit(f"{name}: the file differs from the one that was checked, nothing was changed")
        part = PLACE / f"{language}.part"
        shutil.rmtree(part, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(content)) as packed:
            packed.extractall(part)
        (part / name).rename(target)
        part.rmdir()
        print(f"{language}: ready, {sum(file.stat().st_size for file in target.rglob('*')) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
