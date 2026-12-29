"""Install and enable the user's localhost-only systemd service."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    if not (root / ".venv/bin/python").exists() or not (root / "frontend/dist/index.html").exists():
        raise SystemExit("Сначала установи Python-зависимости и собери frontend (см. README.md).")
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd/user"
    config.mkdir(parents=True, exist_ok=True)
    unit = config / "govorun.service"
    if any(character in str(root) for character in '\n\r"%'):
        raise SystemExit("Путь проекта не должен содержать перевод строки, кавычку или %.")
    content = f'''[Unit]
Description=Govorun local Russian text reader

[Service]
Type=simple
WorkingDirectory={root}
ExecStart="{root}/.venv/bin/python" -m uvicorn govorun.app:app --host 127.0.0.1 --port 8234
Restart=on-failure
UMask=0077
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
'''
    if unit.exists() and unit.read_text() != content:
        raise SystemExit(f"{unit} уже существует с другими настройками. Он не изменён.")
    unit.write_text(content)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "govorun.service"], check=True)
    subprocess.run(["systemctl", "--user", "restart", "govorun.service"], check=True)
    print("Говорун доступен по адресу http://localhost:8234")


if __name__ == "__main__":
    main()
