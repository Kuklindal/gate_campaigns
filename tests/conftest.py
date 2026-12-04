from unittest.mock import Mock

import pytest
import requests

from config import Config, GATE_URL
from parser import Publication


@pytest.fixture
def config(tmp_path):
    return Config(GATE_URL, tmp_path / "data" / "campaigns.db", False, False, 2, 0, 20,
                  "INFO", (), "-10012345", "12345:fake_test_token")


@pytest.fixture
def publication():
    return Publication(102504, "Gate P2P Holiday Gala: Share $20,000 Rewards",
                       "https://www.gate.com/announcements/article/102504", "2026-10-29")


@pytest.fixture
def article_html():
    return """<html><body>
      <nav>Unrelated $999,999 reward pool</nav>
      <h1>Gate P2P Holiday Gala: Share $20,000 Rewards</h1>
      <div><time>2026-10-29 10:01 (UTC)</time><span>4,347 views</span></div>
      <div>
        <p>Trade P2P for rewards.</p>
        <p><a href="/campaigns/test">Join Now</a></p>
        <h4>Event Period: October 29, 2026, 08:00:00 – November 29, 2026, 15:59:59 (UTC)</h4>
        <h3>Terms and Conditions</h3>
        <ol>
          <li>Users must finish the quiz.</li>
          <li>Only purchases after registration count.</li>
          <li>This event is not available to users in restricted regions.</li>
        </ol>
        <p>Gate Team</p>
        <p>Unrelated $999,999 reward pool</p>
        <a href="/campaigns/unrelated">Register Now</a>
      </div>
    </body></html>"""


@pytest.fixture
def response():
    sentinel = object()

    def create(*, status=200, payload=sentinel, headers=None, url="", html=""):
        result = Mock(spec=requests.Response)
        result.status_code = status
        result.headers = headers or {}
        result.url = url
        result.text = html
        if payload is sentinel:
            result.json.side_effect = ValueError
        else:
            result.json.return_value = payload
        return result

    return create
