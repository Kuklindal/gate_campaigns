from dataclasses import replace
from unittest.mock import Mock

import pytest
import requests

from classifier import CAMPAIGN, Details
from http_client import RemoteError
from telegram_client import format_message, send_message


def test_message_payload(config, publication, response):
    session = Mock()
    session.post.return_value = response(payload={"ok": True, "result": {"message_id": 1}})
    text = format_message(publication, CAMPAIGN, Details(prize="$20,000"))
    send_message(session, config, text, url=publication.url)
    assert session.post.call_args.args[0].endswith("/sendMessage")
    payload = session.post.call_args.kwargs["json"]
    assert payload["chat_id"] == -10012345
    assert payload["link_preview_options"]["is_disabled"]
    assert payload["reply_markup"]["inline_keyboard"][0][0] == {
        "text": "Открыть кампанию", "url": publication.url,
    }
    assert "29.10.2026" in text
    assert "$20,000" in text
    assert "Региональные ограничения" not in text


def test_rate_limit_retry_after(config, response, monkeypatch):
    session = Mock()
    session.post.side_effect = [
        response(status=429, headers={"Retry-After": "3"},
                 payload={"ok": False, "parameters": {"retry_after": 5}}),
        response(payload={"ok": True, "result": {"message_id": 1}}),
    ]
    sleep = Mock()
    attempt = Mock()
    monkeypatch.setattr("http_client.time.sleep", sleep)
    send_message(session, replace(config, max_retries=1), "hello", on_attempt=attempt)
    sleep.assert_called_once_with(5)
    assert attempt.call_count == 2


@pytest.mark.parametrize("status, payload", [(200, {"ok": True}), (200, {"ok": False}), (500, {})])
def test_failed_response(config, response, status, payload):
    session = Mock()
    session.post.return_value = response(status=status, payload=payload)
    with pytest.raises(RemoteError):
        send_message(session, replace(config, max_retries=3), "hello")
    session.post.assert_called_once()


def test_lost_response_does_not_log_token_or_retry_immediately(config):
    session = Mock()
    session.post.side_effect = requests.ReadTimeout(f"Very sensitive: {config.telegram_bot_token}")
    with pytest.raises(RemoteError) as error:
        send_message(session, replace(config, max_retries=3), "hello")
    assert config.telegram_bot_token not in str(error.value)
    assert error.value.__suppress_context__
    session.post.assert_called_once()
