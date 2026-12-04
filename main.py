import argparse
import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import replace

import requests

import database
from classifier import NEWS, Details, classify, extract_details, keyword_pattern
from config import ConfigError, configure_logging, load_config
from http_client import RemoteError
from parser import ParseError, Publication, fetch_article, fetch_publications
from telegram_client import HEADINGS, format_message, send_message

log = logging.getLogger(__name__)


def process_pending(session, config, db, pattern) -> int:
    campaigns = 0
    articles_available = True
    for row in database.pending(db, "pending"):
        publication = Publication(row["id"], row["title"], row["url"], row["published_at"], row["brief"])
        article = None
        if articles_available:
            try:
                article = fetch_article(session, config, publication)
            except (ParseError, RemoteError) as error:
                log.warning("Статья %s: %s. Классификация по заголовку и описанию.", publication.id, error)
                if isinstance(error, RemoteError) and (error.status in {0, 403, 429} or error.status >= 500):
                    articles_available = False

        if article and article.title:
            publication = replace(publication, title=article.title)
        kind = classify(publication, pattern, article)
        campaigns += kind != NEWS
        message = None
        if kind != NEWS or config.notify_all_p2p:
            details = extract_details(publication, article) if kind != NEWS else Details()
            message = format_message(publication, kind, details)
        database.save_classification(db, publication, kind, message)
    return campaigns


def deliver_pending(session, config, db, stats):
    rows = database.pending(db, "ready")
    if not rows:
        return
    retry_at = float(database.get_metadata(db, "telegram_retry_at") or 0)
    if retry_at > time.time():
        seconds = int(retry_at - time.time()) + 1
        raise RemoteError(f"Telegram: следующая попытка разрешена через {seconds} с")

    for row in rows:
        button = "Открыть публикацию" if row["is_campaign"] == 0 else "Открыть кампанию"
        try:
            send_message(
                session, config, row["message"], url=row["url"], button=button,
                on_attempt=lambda: database.record_attempt(db, row["id"]),
            )
        except RemoteError as error:
            if error.retry_after:
                database.set_metadata(db, "telegram_retry_at", str(time.time() + error.retry_after))
            raise
        database.mark_sent(db, row["id"])
        stats["sent"] += 1


def monitor(session, config, db, stats):
    pattern = keyword_pattern(config.campaign_keywords)
    listing_error = None
    try:
        publications = fetch_publications(session, config)
    except (ParseError, RemoteError) as error:
        listing_error = error
        log.error("%s", error)
    else:
        stats["fetched"] = len(publications)
        baseline, stats["new"] = database.save_scan(
            db, publications, notify_first=config.notify_on_first_run,
            classify_initial=lambda publication: classify(publication, pattern),
        )
        if baseline:
            log.info("Первый успешный обход. В базу добавлено %s исходных публикаций.", stats["new"])

    stats["campaigns"] = process_pending(session, config, db, pattern)
    deliver_pending(session, config, db, stats)
    return 1 if listing_error else 0


def dry_run(session, config, stats):
    publications = fetch_publications(session, config)
    stats["fetched"] = len(publications)
    pattern = keyword_pattern(config.campaign_keywords)
    log.info("Предварительная классификация по заголовкам и описаниям API. SQLite не открывается.")
    for publication in publications:
        kind = classify(publication, pattern)
        stats["campaigns"] += kind != NEWS
        label = HEADINGS[kind][2:]
        print(f"{publication.published_at} | {publication.id} | {label} | {publication.title} | {publication.url}")


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(description="Ежедневный мониторинг объявлений Gate P2P")
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="показать объявления без SQLite и Telegram")
    modes.add_argument("--test-telegram", action="store_true", help="отправить тестовое сообщение без SQLite")
    modes.add_argument("--check-config", action="store_true", help="проверить настройки без сетевых запросов")
    args = cli.parse_args(argv)
    configure_logging("INFO")
    try:
        config = load_config()
        configure_logging(config.log_level)
        if not args.dry_run:
            config.validate_telegram()
    except (ConfigError, ValueError, OSError) as error:
        # Only ConfigError text is controlled by this application.
        log.error("%s", error if isinstance(error, ConfigError) else "Не удалось прочитать конфигурацию")
        return 1

    if args.check_config:
        log.info("Конфигурация проверена.")
        return 0

    try:
        with requests.Session() as session:
            if args.test_telegram:
                send_message(session, config, "✅ Gate P2P Campaign Monitor. Тестовое уведомление.")
                log.info("Тестовое сообщение принято Telegram.")
                return 0

            stats = {"fetched": 0, "new": 0, "campaigns": 0, "sent": 0}
            log.info("Начало проверки Gate P2P.")
            try:
                if args.dry_run:
                    dry_run(session, config, stats)
                    return 0
                with database.run_lock(config.database_path):
                    with closing(database.open_database(config.database_path)) as db:
                        return monitor(session, config, db, stats)
            finally:
                log.info(
                    "Проверка завершена. Получено %s, новых %s, кампаний включая возможные %s, отправлено %s.",
                    stats["fetched"], "—" if args.dry_run else stats["new"], stats["campaigns"], stats["sent"],
                )
    except database.AlreadyRunning:
        log.warning("Проверка уже запущена для этой базы данных.")
        return 1
    except (ParseError, RemoteError) as error:
        log.error("%s", error)
        return 1
    except (sqlite3.Error, OSError):
        log.error("Ошибка работы с SQLite или файловой системой. Проверьте путь и права доступа к базе.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
