# Gate P2P Campaign Monitor

Бот проверяет англоязычный раздел [Gate P2P Announcements](https://www.gate.com/announcements/p2p), отправляет отдельное сообщение о каждой новой кампании и завершает работу. Для запуска нужны Python 3.10+, пользовательский systemd и исходящий HTTPS. Приложение использует Requests, Beautiful Soup, SQLite, python-dotenv и Telegram Bot API. Автотесты работают на pytest.

## Как работает проверка

- Бот получает все страницы категории через [официальный API Gate Announcements](https://www.gate.com/docs/developers/apiv4/en/announcement/). Для этого запроса ключ Gate не нужен. Список сверяется с заявленным API общим количеством. Если страница пуста, список изменился во время обхода или достигнут лимит страниц, проверка возвращает ошибку, а частичный список не сохраняется.
- SQLite хранит ID из URL, время обнаружения, дату публикации, признак кампании, состояние, время и количество попыток отправки. При первом полном обходе бот по умолчанию сохраняет исходный список без уведомлений. Технические публикации фильтруются, сомнительные помечаются «Возможная P2P-кампания». В обычной проверке бот запрашивает HTML новых статей и использует заголовок и описание API, если HTML недоступен. Поля об условиях и регионах содержат выдержки на языке источника.
- В Telegram уходит только подтверждённое или возможное новое объявление о кампании, если не включён режим всех публикаций. Публикация получает статус `sent` после успешного ответа `sendMessage`. При сбое отправка остаётся в очереди и возобновляется при следующем запуске. Если Telegram доставил сообщение, но ответ потерялся, повтор при следующей проверке может создать дубликат.
- Список запрашивается целиком при каждом запуске, поэтому бот обнаруживает новые объявления на следующих страницах после длительного перерыва, пока они доступны в архиве API. Обычная и ручная проверки одной базы используют общую блокировку.

## Установка на Ubuntu Server

Войдите на сервер по SSH под обычным пользователем с доступом к `sudo`. Подойдут версии Ubuntu Server с Python 3.10+ и systemd. Установите зависимости и клонируйте проект.

```bash
sudo apt update
sudo apt install -y git python3 python3-venv ca-certificates tzdata nano
git clone https://github.com/Kuklindal/gate_campaigns.git
cd gate_campaigns
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
if [ ! -e .env ]; then (umask 077; cp .env.example .env); fi
chmod 600 .env
```

### Создание бота и получение chat ID

1. Откройте [@BotFather](https://t.me/BotFather), отправьте `/newbot` и пройдите шаги создания. Сохраните выданный токен локально в `.env`.

   ```bash
   nano .env
   ```

2. В личном чате с новым ботом нажмите **Start** и отправьте сообщение. Для группы добавьте бота и отправьте команду `/start@имя_бота` в этой группе. Для канала добавьте бота как администратора с правом публиковать сообщения. Для публичного канала можно сразу задать `TELEGRAM_CHAT_ID=@имя_канала`. Для получения числового ID канала опубликуйте в нём новое сообщение после добавления бота.
3. Следующая команда выводит тип чата и его ID из недавних обновлений бота. Для личного чата скопируйте число со знаком, как оно выведено. Для группы или закрытого канала сохраните минус перед ID. [Справка Telegram Bot API](https://core.telegram.org/bots/api#getupdates)

   ```bash
   .venv/bin/python - <<'PY'
   import requests
   from config import load_config

   token = load_config().telegram_bot_token
   if not token:
       raise SystemExit("Сначала укажите TELEGRAM_BOT_TOKEN в .env")

   try:
       response = requests.get(
           f"https://api.telegram.org/bot{token}/getUpdates",
           timeout=30,
           allow_redirects=False,
       )
       body = response.json()
   except (requests.RequestException, ValueError):
       raise SystemExit("Не удалось прочитать обновления Telegram") from None
   if not body.get("ok"):
       raise SystemExit(f"Telegram отклонил getUpdates, HTTP {response.status_code}")
   for update in body.get("result", []):
       message = update.get("message") or update.get("channel_post")
       if message:
           print(message["chat"]["type"], message["chat"]["id"])
   PY
   ```

4. Укажите найденный идентификатор в `TELEGRAM_CHAT_ID` и проверьте настройки, получение объявлений и доставку.

   ```bash
   nano .env
   .venv/bin/python main.py --check-config
   .venv/bin/python main.py --dry-run
   .venv/bin/python main.py --test-telegram
   ```

   В чате должно появиться тестовое сообщение. `--dry-run` показывает предварительную классификацию по заголовкам и описаниям Gate. Оба режима не изменяют SQLite.

### Конфигурация

Значения берутся из `.env` в корне проекта. Одноимённые переменные окружения имеют приоритет.

| Параметр | По умолчанию | Назначение |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | пусто | Токен BotFather |
| `TELEGRAM_CHAT_ID` | пусто | Числовой ID чата или `@username` канала |
| `GATE_URL` | `https://www.gate.com/announcements/p2p` | Адрес раздела P2P и базовый адрес ссылок на статьи |
| `DATABASE_PATH` | `data/campaigns.db` | Абсолютный путь или путь от корня проекта |
| `NOTIFY_ON_FIRST_RUN` | `false` | Отправить подходящие записи из всего доступного списка при первом успешном обходе. Установка `true` на существующей базе не переотправляет старые записи |
| `NOTIFY_ALL_P2P` | `false` | Уведомлять обо всех новых публикациях раздела, включая технические |
| `REQUEST_TIMEOUT` | `30` | Таймаут соединения и чтения HTTP в секундах |
| `MAX_RETRIES` | `3` | Число повторов после первой временной ошибки; `0` отключает повторы внутри запроса |
| `MAX_PAGES` | `20` | Максимум страниц по 50 публикаций за обход |
| `LOG_LEVEL` | `INFO` | Уровень от `DEBUG` до `CRITICAL` |
| `CAMPAIGN_KEYWORDS` | встроенный список | Переопределение ключевых слов и фраз через запятую. Пустое значение использует встроенные правила |

### Первый запуск и расписание

Обычный запуск один раз выполнит проверку и создаст базу. При настройках по умолчанию он завершится без уведомлений.

```bash
.venv/bin/python main.py
bash deploy/install.sh
systemctl --user list-timers --all gate-campaigns.timer
loginctl show-user "$USER" -p Linger
```

Скрипт устанавливает пользовательские unit-файлы, включает `loginctl enable-linger` и запускает таймер. Если политика сервера требует прав администратора для lingering, включите его через `sudo`, затем повторите установку от обычного пользователя.

```bash
sudo loginctl enable-linger "$USER"
bash deploy/install.sh
```

Таймер работает ежедневно в 09:00 `Asia/Krasnoyarsk`. `Persistent=true` запускает пропущенную проверку при включении таймера. Процесс Python работает только во время выполнения проверки. [Документация systemd.timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)

Для изменения расписания откройте локальное переопределение.

```bash
systemctl --user edit gate-campaigns.timer
```

Например, для ежедневной проверки в 10:30 по Красноярску вставьте следующее. Пустая строка `OnCalendar=` очищает исходное расписание.

```ini
[Timer]
OnCalendar=
OnCalendar=*-*-* 10:30:00 Asia/Krasnoyarsk
```

Затем примените настройку и проверьте время следующего запуска.

```bash
systemctl --user daemon-reload
systemctl --user restart gate-campaigns.timer
systemctl --user list-timers --all gate-campaigns.timer
systemd-analyze calendar '*-*-* 10:30:00 Asia/Krasnoyarsk'
```

Исходное расписание можно также изменить в `deploy/gate-campaigns.timer` и повторно выполнить `bash deploy/install.sh`. Пользовательское переопределение удобнее при обновлениях через Git.

### Проверка работы и логи

```bash
.venv/bin/python main.py --help
.venv/bin/python main.py --dry-run
.venv/bin/python main.py --test-telegram
systemctl --user start gate-campaigns.service
systemctl --user status gate-campaigns.service --no-pager
systemctl --user list-timers --all gate-campaigns.timer
journalctl --user -u gate-campaigns.service -n 100 --no-pager
```

После успешной проверки `Type=oneshot` служба обычно имеет состояние `inactive (dead)`, а таймер показывает следующий запуск. Прогресс, число публикаций и ошибки видны в journald.

### Обновление, остановка и удаление

```bash
git pull --ff-only
bash deploy/install.sh
systemctl --user list-timers --all gate-campaigns.timer
```

Для временной остановки отключите таймер. Чтобы снова включить расписание, выполните `systemctl --user enable --now gate-campaigns.timer`.

```bash
systemctl --user disable --now gate-campaigns.timer
```

Для удаления установленных unit-файлов выполните следующий скрипт. Он сохраняет `.env` и SQLite. Пользовательские переопределения и lingering остаются доступны другим пользовательским службам.

```bash
bash deploy/uninstall.sh
```

## Диагностика

| Симптом | Действие |
|---|---|
| `401` Telegram | Проверьте токен в `.env` и выполните `--test-telegram` |
| `400` или `403` Telegram | Проверьте chat ID, нажмите **Start** в личном чате и проверьте права бота в группе или канале |
| `getUpdates` возвращает пустой список | Отправьте новое сообщение после добавления бота. При активном webhook используйте отдельного бота для мониторинга |
| `429` | Дождитесь срока из `Retry-After`. Длинные задержки Telegram сохраняются в SQLite и учитываются при следующей отправке |
| Gate: `403`, HTML вместо JSON, пустой ответ | Проверьте `--dry-run` с сервера. Для ошибок списка бот возвращает ненулевой код. Если недоступна только HTML-статья, бот запишет предупреждение и использует данные списка |
| Достигнут `MAX_PAGES` | Увеличьте значение в `.env` и повторите `--dry-run` |
| Установщик просит запустить его от обычного пользователя | Клонируйте проект в домашний каталог обычного пользователя. Если первый обход уже выполнен из-под root, скопируйте `.env` и SQLite с правами владельца новой копии. Включите lingering для этого пользователя и запустите установщик в его пользовательской сессии |
| `Failed to connect to bus` | Войдите по SSH непосредственно под пользователем службы, проверьте lingering и выполните `systemctl --user list-timers` в его сессии |
| Ошибка SQLite или прав доступа | Проверьте `DATABASE_PATH` и права пользователя на каталог базы. Если идёт другой обход, дождитесь его завершения |

## Разработка и тесты

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
bash -n deploy/install.sh && bash -n deploy/uninstall.sh
```

Тесты подменяют HTTP-запросы и используют локальный HTML. Для отдельной сетевой проверки запустите `.venv/bin/python main.py --dry-run`. Для проверки доставки нужен действующий токен и chat ID.

| Файлы | Назначение |
|---|---|
| `main.py`, `config.py` | CLI, настройки и порядок выполнения проверки |
| `parser.py`, `classifier.py` | Пагинация, HTML и классификация |
| `database.py` | SQLite и блокировка |
| `http_client.py`, `telegram_client.py` | HTTP-повторы и сообщения |
| `deploy/` | Пользовательские unit-файлы и скрипты |
| `tests/` | Автоматические тесты |
