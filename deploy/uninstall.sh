#!/usr/bin/env bash
set -euo pipefail

if (( EUID == 0 )); then
    printf '%s\n' 'Запустите удаление от пользователя, который установил службу.' >&2
    exit 1
fi

unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
timer="$unit_dir/gate-campaigns.timer"
service="$unit_dir/gate-campaigns.service"
if [[ -f "$timer" ]]; then
    systemctl --user disable --now gate-campaigns.timer
fi
if [[ -f "$service" ]]; then
    systemctl --user stop gate-campaigns.service
fi
rm -f -- "$timer" "$service"
systemctl --user daemon-reload
printf '%s\n' 'Пользовательские unit-файлы удалены. Данные и конфигурация сохранены.'
