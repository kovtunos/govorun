"""Install the pinned official Silero model; the running app never downloads it."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import urllib.request

MODEL = "v5_6_ru.pt"
URL = f"https://models.silero.ai/models/tts/ru/{MODEL}"
SHA256 = "04cc9b1d08ce38bcaa9d02c488d80d3e6806d17f7eaa7c95982f36a3cbf50b2e"


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main() -> None:
    data = Path(os.environ.get("GOVORUN_DATA_DIR", Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "govorun"))
    destination = Path(os.environ.get("GOVORUN_MODEL", data / "models" / MODEL))
    if destination.exists():
        if checksum(destination) != SHA256:
            raise SystemExit(f"Контрольная сумма {destination} не совпадает. Файл не изменён. Проверь его перед повторной установкой.")
        print(f"Модель уже установлена и проверена: {destination}")
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".part", delete=False) as output:
            temporary = Path(output.name)
            print(f"Загружаю {URL}", flush=True)
            with urllib.request.urlopen(URL, timeout=120) as response:
                shutil.copyfileobj(response, output)
        if checksum(temporary) != SHA256:
            raise SystemExit("Контрольная сумма загрузки не совпадает. Модель не установлена.")
        temporary.replace(destination)
        print(f"Модель установлена и проверена: {destination}")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
