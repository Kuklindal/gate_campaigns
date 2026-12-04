#!/usr/bin/env bash
set -euo pipefail
umask 077

if (( EUID == 0 )); then
    printf '%s\n' 'Запустите установку от обычного пользователя.' >&2
    exit 1
fi

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
cd -- "$project_dir"

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    printf '%s\n' 'Для установки требуется Python 3.10 или новее.' >&2
    exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -m pip install -r requirements.txt
mkdir -p -- data "$unit_dir"

if [[ ! -e .env && ! -L .env ]]; then
    (set -o noclobber; cat .env.example > .env)
    printf '%s\n' 'Создан .env. Заполните TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID и повторите установку.' >&2
    exit 1
fi
.venv/bin/python main.py --check-config

service_user=$(id -un)
linger=$(loginctl show-user "$service_user" -p Linger --value 2>/dev/null || true)
if [[ "$linger" != yes ]] && ! loginctl enable-linger "$service_user"; then
    printf 'Включите lingering командой sudo loginctl enable-linger %q и повторите установку.\n' "$service_user" >&2
    exit 1
fi

# Escape characters with special meaning in systemd quoted values and specifiers.
if [[ "$project_dir" == *$'\n'* || "$project_dir" == *$'\r'* ]]; then
    printf '%s\n' 'Путь проекта содержит перенос строки.' >&2
    exit 1
fi
unit_path="${project_dir//\\/\\\\}"
unit_path="${unit_path//\"/\\\"}"
unit_path="${unit_path//%/%%}"
while IFS= read -r line || [[ -n "$line" ]]; do
    case "$line" in
        ExecStart=*) printf 'ExecStart=:"%s/.venv/bin/python" "%s/main.py"\n' "$unit_path" "$unit_path" ;;
        *) printf '%s\n' "$line" ;;
    esac
done < deploy/gate-campaigns.service > "$unit_dir/gate-campaigns.service"
install -m 0644 deploy/gate-campaigns.timer "$unit_dir/gate-campaigns.timer"

systemctl --user daemon-reload
systemctl --user enable gate-campaigns.timer
systemctl --user restart gate-campaigns.timer
systemctl --user list-timers --all gate-campaigns.timer
printf '\n%s\n' \
    'Ручная проверка: systemctl --user start gate-campaigns.service' \
    'Логи: journalctl --user -u gate-campaigns.service -n 100 --no-pager' \
    'Расписание: systemctl --user list-timers --all gate-campaigns.timer'
