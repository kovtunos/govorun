#!/usr/bin/env bash
# Install from a checkout without sudo or changing the user's library.
set -euo pipefail

service=1
case "${1:-}" in
  "") ;;
  --no-service) service=0 ;;
  -h|--help)
    printf '%s\n' 'Использование: bash scripts/install.sh [--no-service]' \
      'По умолчанию: зависимости, модель, сборка и пользовательский systemd-сервис.' \
      '--no-service: подготовить приложение без установки или перезапуска сервиса.'
    exit 0
    ;;
  *) printf 'Неизвестный аргумент: %s\n' "$1" >&2; exit 2 ;;
esac
if (( $# > 1 )); then
  printf '%s\n' 'Слишком много аргументов. См. --help.' >&2
  exit 2
fi

fail() { printf '%s\n' "$1" >&2; exit 1; }
[[ "$(uname -s)" == Linux ]] || fail 'Говорун рассчитан на Linux.'
for tool in uv node npm; do
  command -v "$tool" >/dev/null 2>&1 || fail "Не найден $tool. Установи зависимости запуска по README.md."
done
node -e 'const [major, minor] = process.versions.node.split(".").map(Number); process.exit(major > 22 || (major === 22 && minor >= 12) ? 0 : 1)' \
  || fail 'Нужен Node.js 22.12+; рекомендуется актуальная LTS-версия.'
if (( service )); then
  command -v systemctl >/dev/null 2>&1 || fail 'Не найден systemctl. Для ручного запуска используй --no-service.'
fi

root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$root"
printf '%s\n' 'Устанавливаю Python-зависимости из uv.lock…'
uv sync --frozen --python 3.12
printf '%s\n' 'Проверяю или загружаю модель Silero…'
.venv/bin/python scripts/download_model.py
printf '%s\n' 'Устанавливаю зависимости интерфейса из package-lock.json…'
npm --prefix frontend ci
printf '%s\n' 'Собираю интерфейс…'
npm --prefix frontend run build
if (( service )); then
  .venv/bin/python scripts/install_service.py
else
  printf '%s\n' 'Приложение подготовлено. Пользовательский сервис не изменён.' \
    "Ручной запуск из $root:" \
    '.venv/bin/python -m uvicorn govorun.app:app --host 127.0.0.1 --port 8234'
fi
