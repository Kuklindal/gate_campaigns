import sqlite3
from dataclasses import replace
from unittest.mock import Mock

import pytest

from http_client import RemoteError
from main import main
from parser import ParseError, Publication


def sample(identifier, title="Gate P2P Cashback Campaign"):
    return Publication(identifier, title, f"https://www.gate.com/announcements/article/{identifier}", "2026-10-30")


def rows(config):
    with sqlite3.connect(config.database_path) as db:
        return db.execute("SELECT id, status, attempts, sent_at FROM publications ORDER BY id").fetchall()


@pytest.fixture
def monitor_mocks(config, monkeypatch):
    get_list = Mock()
    get_article = Mock(return_value=None)
    send = Mock(side_effect=lambda *args, **kwargs: kwargs.get("on_attempt", lambda: None)())
    monkeypatch.setattr("main.load_config", lambda: config)
    monkeypatch.setattr("main.fetch_publications", get_list)
    monkeypatch.setattr("main.fetch_article", get_article)
    monkeypatch.setattr("main.send_message", send)
    return get_list, get_article, send


def test_first_run_and_multiple_new_notifications(config, monitor_mocks):
    listing, get_article, send = monitor_mocks
    listing.side_effect = [[sample(1)], [sample(2), sample(3), sample(1)], [sample(2), sample(3), sample(1)]]
    assert main([]) == 0
    send.assert_not_called()
    get_article.assert_not_called()
    assert rows(config) == [(1, "baseline", 0, None)]
    assert main([]) == 0
    assert main([]) == 0
    assert send.call_count == 2
    assert [(identifier, status, attempts) for identifier, status, attempts, _ in rows(config)] == [
        (1, "baseline", 0), (2, "sent", 1), (3, "sent", 1),
    ]
    assert rows(config)[1][3]


def test_notify_first_and_notify_all(config, monitor_mocks, monkeypatch):
    listing, _, send = monitor_mocks
    monkeypatch.setattr("main.load_config", lambda: replace(config, notify_on_first_run=True, notify_all_p2p=True))
    listing.return_value = [sample(7, "Gate P2P Now Supports AOA"), sample(8)]
    assert main([]) == 0
    assert send.call_count == 2
    assert send.call_args_list[0].kwargs["button"] == "Открыть публикацию"


def test_filters_new_technical_news(config, monitor_mocks, monkeypatch):
    listing, get_article, send = monitor_mocks
    monkeypatch.setattr("main.load_config", lambda: replace(config, notify_on_first_run=True))
    listing.return_value = [sample(7, "Gate P2P Now Supports AOA")]
    assert main([]) == 0
    get_article.assert_called_once()
    send.assert_not_called()
    assert rows(config) == [(7, "ignored", 0, None)]


def test_retry_after_failure_even_when_next_gate_scan_fails(config, monitor_mocks, monkeypatch):
    listing, _, send = monitor_mocks
    monkeypatch.setattr("main.load_config", lambda: replace(config, notify_on_first_run=True))
    listing.side_effect = [[sample(3)], ParseError("Empty"), [sample(3)]]

    def first_failure(*args, **kwargs):
        kwargs["on_attempt"]()
        raise RemoteError("Telegram unavailable")

    send.side_effect = first_failure
    assert main([]) == 1
    assert rows(config) == [(3, "ready", 1, None)]
    send.side_effect = lambda *args, **kwargs: kwargs["on_attempt"]()
    assert main([]) == 1
    assert rows(config)[0][1:3] == ("sent", 2)
    assert main([]) == 0
    assert send.call_count == 2


def test_long_telegram_cooldown_is_saved(config, monitor_mocks, monkeypatch):
    listing, _, send = monitor_mocks
    monkeypatch.setattr("main.load_config", lambda: replace(config, notify_on_first_run=True))
    listing.return_value = [sample(3)]
    send.side_effect = RemoteError("Telegram rate limit", status=429, retry_after=600)
    assert main([]) == 1
    assert main([]) == 1
    send.assert_called_once()
    assert rows(config) == [(3, "ready", 0, None)]


def test_first_failed_scan_does_not_consume_baseline(config, monitor_mocks):
    listing, _, send = monitor_mocks
    listing.side_effect = [ParseError("CAPTCHA"), [sample(1)]]
    assert main([]) == 1
    assert rows(config) == []
    assert main([]) == 0
    assert rows(config) == [(1, "baseline", 0, None)]
    send.assert_not_called()


def test_dry_run_does_not_create_database(config, monitor_mocks, capsys, monkeypatch):
    listing, _, send = monitor_mocks
    monkeypatch.setattr("main.load_config", lambda: replace(config, telegram_bot_token="", telegram_chat_id=""))
    listing.return_value = [sample(100)]
    assert main(["--dry-run"]) == 0
    assert not config.database_path.parent.exists()
    assert "100 |" in capsys.readouterr().out
    send.assert_not_called()


def test_dry_run_preserves_existing_database(config, monitor_mocks):
    listing, _, send = monitor_mocks
    listing.side_effect = [[sample(1)], [sample(2), sample(1)]]
    assert main([]) == 0
    before = config.database_path.read_bytes()
    assert main(["--dry-run"]) == 0
    assert config.database_path.read_bytes() == before
    send.assert_not_called()


def test_telegram_check_does_not_touch_database(config, monitor_mocks):
    listing, _, send = monitor_mocks
    assert main(["--test-telegram"]) == 0
    assert not config.database_path.parent.exists()
    send.assert_called_once()
    listing.assert_not_called()
