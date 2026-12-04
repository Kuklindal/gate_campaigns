from datetime import date

import requests

from classifier import CAMPAIGN, NEWS, POSSIBLE, Details
from http_client import RemoteError, retry, retry_seconds
from parser import Publication

HEADINGS = {
    CAMPAIGN: "🎁 Новая P2P-кампания Gate!",
    POSSIBLE: "🎁 Возможная P2P-кампания Gate",
    NEWS: "📣 Новая публикация Gate P2P",
}


def format_message(publication: Publication, kind: str, details: Details) -> str:
    published = date.fromisoformat(publication.published_at).strftime("%d.%m.%Y")
    title = publication.title
    if len(title) > 500:
        title = f"{title[:499]}…"
    lines = [HEADINGS[kind], f"\n📌 {title}", f"\n📅 Дата публикации: {published}"]
    for label, content in (
        ("💰 Награды", details.prize),
        ("🗓 Период кампании", details.period),
        ("📋 Условия участия", details.conditions),
        ("🌍 Региональные ограничения", details.regions),
    ):
        if content:
            lines.append(f"{label}: {content}")
    if details.registration and len(details.registration) <= 500:
        lines.append(f"📝 Регистрация: {details.registration}")
    lines.append(f"\n🔗 Подробнее:\n{publication.url}")
    return "\n".join(lines)


def send_message(session, config, text: str, *, url="", button="Открыть кампанию", on_attempt=None):
    endpoint = f"https://api.telegram.org/bot{config.telegram_bot_token}/sendMessage"
    chat_id = config.telegram_chat_id
    payload = {
        "chat_id": chat_id if chat_id.startswith("@") else int(chat_id),
        "text": text,
        "link_preview_options": {"is_disabled": True},
    }
    if url:
        payload["reply_markup"] = {"inline_keyboard": [[{"text": button, "url": url}]]}

    def send():
        if on_attempt:
            on_attempt()
        try:
            response = session.post(endpoint, json=payload, timeout=config.request_timeout, allow_redirects=False)
        except requests.ConnectTimeout:
            raise RemoteError("Telegram: таймаут подключения", status=0) from None
        except requests.RequestException:
            raise RemoteError("Telegram: ошибка сети или потерян ответ на отправку") from None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        status = response.status_code
        result = body.get("result")
        if status == 200 and body.get("ok") is True and isinstance(result, dict):
            if type(result.get("message_id")) is int:
                return
        if status == 200 and type(body.get("error_code")) is int:
            error_code = body["error_code"]
            if 400 <= error_code <= 599:
                status = error_code
        delay = retry_seconds(response.headers.get("Retry-After"))
        parameters = body.get("parameters")
        if isinstance(parameters, dict) and type(parameters.get("retry_after")) is int:
            delay = max(delay, parameters["retry_after"])
        explanation = (
            "Telegram: некорректный ответ sendMessage" if status == 200
            else f"Telegram: ошибка sendMessage ({status})"
        )
        raise RemoteError(explanation, status=status, retry_after=delay)

    # After an ambiguous response, leave the message queued for the next run.
    retry(config.max_retries, send, transient_statuses={0, 429})
