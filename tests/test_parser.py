from dataclasses import replace
from unittest.mock import Mock

import pytest
import requests

from http_client import RemoteError, retry_seconds
from parser import API_URL, ParseError, fetch_publications, parse_api_page, parse_article, publication_id


def page(ids, total):
    return {"code": 0, "data": {"total": total, "list": [
        {"id": identifier, "title": f"Publication {identifier}", "release_time": "2026-10-29",
         "url": rf"\/announcements\/article\/{identifier}", "brief": "Trade and earn"}
        for identifier in ids
    ]}}


def test_publication_id(publication):
    assert publication_id(publication.url + "?from=p2p") == 102504
    with pytest.raises(ParseError):
        publication_id("https://www.gate.com/announcements/article/unknown/102504")


def test_paginated_api(config, response):
    session = Mock()
    session.request.side_effect = [
        response(payload=page(range(1, 51), 52)),
        response(payload=page([51, 52], 52)),
    ]
    publications = fetch_publications(session, config)
    assert [publication.id for publication in publications] == list(range(1, 53))
    assert publications[-1].url == "https://www.gate.com/announcements/article/52"
    assert publications[0].published_at == "2026-10-29"
    assert [call.kwargs["json"]["page"] for call in session.request.call_args_list] == ["1", "2"]
    assert session.request.call_args.args == ("POST", API_URL)
    assert session.request.call_args.kwargs["json"]["cate_name"] == "p2p"


@pytest.mark.parametrize("payload", [{}, [], page([], 0), page([], 1), {"code": 1}, page([0], 1)])
def test_bad_lists(config, payload):
    with pytest.raises(ParseError):
        parse_api_page(payload, config.gate_url)


def test_api_wrong_date_and_url(config):
    for field, value in [("release_time", "2026-02-31"), ("url", "/announcements/article/55")]:
        payload = page([1], 1)
        payload["data"]["list"][0][field] = value
        with pytest.raises(ParseError):
            parse_api_page(payload, config.gate_url)


def test_captcha_or_non_json(config, response):
    session = Mock()
    session.request.return_value = response(html="<html>Verify you are human</html>")
    with pytest.raises(ParseError, match="JSON"):
        fetch_publications(session, config)


@pytest.mark.parametrize("last_page", [page([1], 51), page([51], 52), page([], 51)])
def test_partial_scan_is_rejected(config, response, last_page):
    session = Mock()
    session.request.side_effect = [
        response(payload=page(range(1, 51), 51)), response(payload=last_page),
    ]
    with pytest.raises(ParseError):
        fetch_publications(session, config)


def test_page_limit_fails_instead_of_skipping(config, response):
    session = Mock()
    session.request.return_value = response(payload=page(range(1, 51), 51))
    with pytest.raises(ParseError, match="MAX_PAGES"):
        fetch_publications(session, replace(config, max_pages=1))


def test_forbidden_without_retry(config, response):
    session = Mock()
    session.request.return_value = response(status=403)
    with pytest.raises(RemoteError, match="403"):
        fetch_publications(session, replace(config, max_retries=3))
    session.request.assert_called_once()


def test_retry_for_network_5xx_and_rate_limit(config, response, monkeypatch):
    sleep = Mock()
    monkeypatch.setattr("http_client.time.sleep", sleep)
    session = Mock()
    session.request.side_effect = [
        requests.Timeout(),
        response(status=503),
        response(status=429, headers={"Retry-After": "9"}),
        response(payload=page([1], 1)),
    ]
    assert len(fetch_publications(session, replace(config, max_retries=3))) == 1
    assert [call.args[0] for call in sleep.call_args_list] == [1, 2, 9]


def test_retry_after_accepts_http_date():
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    date = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=20), usegmt=True)
    assert 19 <= retry_seconds(date) <= 20


def test_article_html(publication, article_html):
    article = parse_article(article_html, replace(publication, title="Gate P2P Holiday Gala: Share..."))
    assert article.title == publication.title
    assert article.registration_url == "https://www.gate.com/campaigns/test"
    assert "quiz" in article.text
    assert "$999,999" not in article.text
    assert "views" not in article.text


def test_article_requires_expected_heading_and_body(publication):
    with pytest.raises(ParseError):
        parse_article("<h1>CAPTCHA</h1>", publication)
    with pytest.raises(ParseError):
        parse_article(f"<h1>{publication.title}</h1>", publication)
