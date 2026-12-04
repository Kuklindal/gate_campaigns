import re
from dataclasses import dataclass

from parser import Article, Publication

CAMPAIGN = "campaign"
POSSIBLE = "possible"
NEWS = "news"

DEFAULT_KEYWORDS = (
    r"campaigns?|rewards?|rewarding|bonus(?:es)?|earn(?:s|ed|ing)?|win(?:s|ning)?|won|"
    r"shar(?:e[sd]?|ing)|prizes?|promot(?:ion(?:al|s)?|e[sd]?|ing)|events?|"
    r"giveaways?|cash[\s-]?backs?|air[\s-]?drops?|competitions?|challenges?|"
    r"lucky[\s-]+draws?|galas?|perks?|incentives?|referrals?|"
    r"refer\s+(?:a friend|and earn)|discounts?|sales?|"
    r"(?:claim|receive|get)\s+(?:up to\s+)?\d"
)
TECHNICAL = re.compile(
    r"\b(?:now supports?|add(?:s|ed|ing)? support|new fiat currenc(?:y|ies)|"
    r"maintenance|system upgrades?|service (?:updates?|adjustments?|suspension)|"
    r"suspend(?:s|ed|ing)?|discontinu(?:e[sd]?|ing)|terminat(?:e[sd]?|ion|ing)|"
    r"delist(?:s|ed|ing)?|risk (?:alerts?|warnings?)|security (?:alerts?|notices?))\b", re.I,
)
ONLY_WEAK = re.compile(r"\b(?:sha(?:re[sd]?|ring)|events?|challenges?|promot(?:e[sd]?|ing))\b", re.I)


def keyword_pattern(custom: tuple[str, ...]) -> re.Pattern:
    alternatives = "|".join(re.escape(word) for word in custom) if custom else DEFAULT_KEYWORDS
    return re.compile(rf"\b(?:{alternatives})\b", re.I)


def classify(publication: Publication, pattern: re.Pattern, article: Article | None = None) -> str:
    text = "\n".join((publication.title, publication.brief, article.text if article else ""))
    matches = [match[0] for match in pattern.finditer(text)]
    if matches and any(not ONLY_WEAK.fullmatch(word) for word in matches):
        return CAMPAIGN
    if TECHNICAL.search(publication.title) and not matches:
        return NEWS
    return POSSIBLE


AMOUNT = r"(?:[$€£]\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?\s+(?:USDT|USDC|USD|GT|BTC|ETH|EUR)\b)"
POOL = re.compile(
    rf"\b(?:total\s+)?(?:prize pool|reward pool|total rewards)\s*[:：–-]?\s*"
    rf"(?:(?:of|is|up to)\s+)?({AMOUNT})\b|"
    rf"({AMOUNT})\s+(?:total\s+)?(?:prize pool|reward pool)\b",
    re.I,
)
TITLE_POOL = re.compile(rf"\b(?:share|split)\s+({AMOUNT})\s+(?:in\s+)?(?:total\s+)?rewards?\b", re.I)
PERIOD = re.compile(r"(?:event|campaign|promotion|activity) period\s*[:：]\s*(.+)", re.I)
DATE_RANGE = re.compile(r"\d.*(?:\s(?:to|until|[-–—~])\s|\s*[–—~]\s*).*\d", re.I)
DATE_LABEL = re.compile(r"(?:(?:event|campaign) )?(start|end) (?:date|time)\s*[:：]\s*(.+)", re.I)
CONDITION = re.compile(
    r"^(?:to participate\b|(?:eligible |new |existing )?(?:users|participants|merchants) must\b|"
    r"only .{1,100} (?:count(?:s|ed)?|qualif(?:y|ies))\b)", re.I,
)
REGION = re.compile(
    r"\b(?:unavailable in|not available (?:in|to users in)|restricted (?:countries|regions)|"
    r"only (?:open|available) to users (?:in|from)|users (?:in|from) .+ not eligible)\b", re.I,
)


@dataclass(frozen=True)
class Details:
    prize: str = ""
    period: str = ""
    conditions: str = ""
    regions: str = ""
    registration: str = ""


def extract_details(publication: Publication, article: Article | None) -> Details:
    blocks = article.blocks if article else ()
    prize = ""
    amounts = {
        match[1] or match[2]
        for block in (publication.title, *blocks)
        for match in POOL.finditer(block)
    }
    if len(amounts) == 1:
        prize = amounts.pop()
    elif not amounts:
        match = TITLE_POOL.search(publication.title)
        if match:
            prize = match[1]

    period = ""
    dates = {}
    conditions = []
    regions = []
    for block in blocks:
        match = PERIOD.fullmatch(block)
        if match and len(match[1]) <= 200 and DATE_RANGE.search(match[1]):
            period = period or match[1]
        match = DATE_LABEL.fullmatch(block)
        if match and len(match[2]) <= 80 and re.search(r"\b\d{4}\b", match[2]):
            dates.setdefault(match[1].lower(), match[2])
        if len(block) <= 350:
            if REGION.search(block) and block not in regions:
                regions.append(block)
            elif CONDITION.search(block) and block not in conditions:
                conditions.append(block)
    if not period and {"start", "end"} <= dates.keys():
        period = f"{dates['start']} — {dates['end']}"
    return Details(prize, period, "\n".join(conditions[:2]), "\n".join(regions[:2]),
                   article.registration_url if article else "")
