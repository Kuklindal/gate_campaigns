from dataclasses import replace

import pytest

from classifier import CAMPAIGN, NEWS, POSSIBLE, classify, extract_details, keyword_pattern
from parser import Article, parse_article


@pytest.mark.parametrize("title, expected", [
    ("Trade and Earn P2P Bonuses", CAMPAIGN),
    ("P2P Cash-back for New Merchants", CAMPAIGN),
    ("Win Prizes during P2P Trading Competitions", CAMPAIGN),
    ("Gate P2P Now Supports AOA and CRC", NEWS),
    ("Gate P2P to Terminate RUB Trading Services", NEWS),
    ("Year-End P2P Event", POSSIBLE),
    ("Gate P2P shares its research", POSSIBLE),
    ("Gate P2P merchant program", POSSIBLE),
])
def test_classification(publication, title, expected):
    assert classify(replace(publication, title=title), keyword_pattern(())) == expected


def test_body_can_change_technical_classification(publication):
    item = replace(publication, title="Gate P2P Now Supports New Currencies")
    article = Article(("Receive a bonus when you trade the newly added currency.",))
    assert classify(item, keyword_pattern(()), article) == CAMPAIGN


def test_keywords_configurable(publication):
    item = replace(publication, title="Launch of the merchant carnival")
    assert classify(item, keyword_pattern(("merchant carnival",))) == CAMPAIGN


def test_reliable_details(publication, article_html):
    details = extract_details(publication, parse_article(article_html, publication))
    assert details.prize == "$20,000"
    assert details.period == "October 29, 2026, 08:00:00 – November 29, 2026, 15:59:59 (UTC)"
    assert "Users must finish the quiz." in details.conditions
    assert "restricted regions" in details.regions
    assert details.registration.endswith("/campaigns/test")


def test_individual_reward_is_not_prize_pool(publication):
    item = replace(publication, title="Earn up to 200 USDT")
    details = extract_details(item, Article(("Event Period: Coming soon", "Earn 20 USDT per user")))
    assert not details.prize
    assert not details.period
    assert not details.conditions
