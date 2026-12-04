import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
GATE_URL = "https://www.gate.com/announcements/p2p"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    gate_url: str
    database_path: Path
    notify_on_first_run: bool
    notify_all_p2p: bool
    request_timeout: int
    max_retries: int
    max_pages: int
    log_level: str
    campaign_keywords: tuple[str, ...]
    telegram_chat_id: str = field(repr=False)
    telegram_bot_token: str = field(repr=False)

    def validate_telegram(self) -> None:
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", self.telegram_bot_token):
            raise ConfigError("Укажите действительный TELEGRAM_BOT_TOKEN в .env")
        if not re.fullmatch(r"-?[1-9][0-9]*|@[A-Za-z0-9_]{5,}", self.telegram_chat_id):
            raise ConfigError("Укажите числовой TELEGRAM_CHAT_ID или @username канала")


def load_config() -> Config:
    values = {**dotenv_values(ROOT / ".env"), **os.environ}

    def value(key: str, default: str = "") -> str:
        return (values.get(key, default) or "").strip()

    def integer(key: str, default: int, minimum: int, maximum: int) -> int:
        try:
            number = int(value(key, str(default)))
        except ValueError:
            number = minimum - 1
        if not minimum <= number <= maximum:
            raise ConfigError(f"{key} должен быть целым числом от {minimum} до {maximum}")
        return number

    def boolean(key: str) -> bool:
        raw = value(key, "false").lower()
        if raw not in {"true", "false"}:
            raise ConfigError(f"{key} должен иметь значение true или false")
        return raw == "true"

    gate_url = urlsplit(value("GATE_URL", GATE_URL))
    if (
        gate_url.scheme != "https"
        or gate_url.netloc not in {"www.gate.com", "gate.com"}
        or gate_url.path.rstrip("/") != "/announcements/p2p"
        or gate_url.query
        or gate_url.fragment
    ):
        raise ConfigError("GATE_URL должен указывать на раздел /announcements/p2p сайта Gate")

    database_path = value("DATABASE_PATH", "data/campaigns.db")
    if not database_path:
        raise ConfigError("DATABASE_PATH не может быть пустым")
    log_level = value("LOG_LEVEL", "INFO").upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ConfigError("Некорректный LOG_LEVEL")
    keywords = tuple(word.strip() for word in value("CAMPAIGN_KEYWORDS").split(",") if word.strip())

    return Config(
        gate_url.geturl(), ROOT / database_path, boolean("NOTIFY_ON_FIRST_RUN"),
        boolean("NOTIFY_ALL_P2P"), integer("REQUEST_TIMEOUT", 30, 1, 120),
        integer("MAX_RETRIES", 3, 0, 10), integer("MAX_PAGES", 20, 1, 1000),
        log_level, keywords, value("TELEGRAM_CHAT_ID"), value("TELEGRAM_BOT_TOKEN"),
    )


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        force=True,
    )
    # urllib3 may log the request path, which contains the Bot API token.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
