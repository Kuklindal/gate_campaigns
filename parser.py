import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from http_client import gate_request

API_URL = "https://api.gateio.ws/api/v4/ann/list_article"
PAGE_SIZE = 50
ARTICLE_PATH = re.compile(r"/announcements/article/([1-9][0-9]*)/?")
PUBLICATION_TIME = re.compile(r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?\s*\(UTC\)")
VIEW_COUNT = re.compile(r"[\d,.KM]+\s*views?", re.I)


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Publication:
    id: int
    title: str
    url: str
    published_at: str
    brief: str = ""


@dataclass(frozen=True)
class Article:
    blocks: tuple[str, ...]
    registration_url: str = ""
    title: str = ""

    @property
    def text(self) -> str:
        return "\n".join(self.blocks)


def publication_id(url: str) -> int:
    match = ARTICLE_PATH.fullmatch(urlsplit(url).path)
    if not match:
        raise ParseError("Gate: некорректная ссылка на объявление")
    return int(match[1])


def parse_api_page(payload, gate_url) -> tuple[list[Publication], int]:
    try:
        if type(payload["code"]) is not int or payload["code"] != 0:
            raise ValueError
        data = payload["data"]
        total = data["total"]
        rows = data["list"]
        if type(total) is not int or total < 1 or not isinstance(rows, list) or not rows:
            raise ValueError

        publications = []
        for row in rows:
            path = row["url"].replace(r"\/", "/")
            identifier = publication_id(path)
            if not ARTICLE_PATH.fullmatch(path) or type(row["id"]) is not int or row["id"] != identifier:
                raise ValueError
            title = " ".join(row["title"].split())
            published_at = row["release_time"]
            if not title or date.fromisoformat(published_at).isoformat() != published_at:
                raise ValueError
            brief = row.get("brief") or ""
            if not isinstance(brief, str):
                raise ValueError
            brief = BeautifulSoup(brief, "html.parser").get_text(" ", strip=True) if "<" in brief else brief
            publications.append(Publication(identifier, title, urljoin(gate_url, path), published_at, brief))
        return publications, total
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise ParseError("Gate: пустой список или неожиданная структура ответа API") from None


def fetch_publications(session, config) -> list[Publication]:
    publications: dict[int, Publication] = {}
    expected_total = None
    for page in range(1, config.max_pages + 1):
        response = gate_request(
            session, "POST", API_URL, timeout=config.request_timeout, max_retries=config.max_retries,
            json={"cate_name": "p2p", "cate_level": "1", "lang": "en", "page": str(page),
                  "size": str(PAGE_SIZE), "pinned": 1},
        )
        try:
            payload = response.json()
        except ValueError:
            raise ParseError(f"Gate: страница {page}: API вернул ответ без JSON") from None
        try:
            rows, total = parse_api_page(payload, config.gate_url)
        except ParseError as error:
            raise ParseError(f"Gate: страница {page}: {error}") from None
        if expected_total is None:
            expected_total = total
            if (total + PAGE_SIZE - 1) // PAGE_SIZE > config.max_pages:
                raise ParseError("Gate: для полного списка увеличьте MAX_PAGES")
        if total != expected_total or len(rows) != min(PAGE_SIZE, total - len(publications)):
            raise ParseError("Gate: список изменился во время обхода страниц")
        for publication in rows:
            if publication.id in publications:
                raise ParseError("Gate: повтор публикации при обходе страниц")
            publications[publication.id] = publication
        if len(publications) == total:
            return list(publications.values())
    raise ParseError("Gate: достигнут MAX_PAGES до конца списка")


ARTICLE_BLOCKS = {"p", "li", "h2", "h3", "h4", "h5", "blockquote", "tr"}
END_OF_ARTICLE = {"gate team", "gate p2p team", "gateway to crypto", "share posts", "related articles"}
REGISTER_LABEL = re.compile(r"(?:join|register|sign up)(?: now| here)?|join (?:the )?campaign", re.I)


def parse_article(html: str, publication: Publication) -> Article:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "aside"]):
        tag.decompose()
    heading = soup.find("h1")
    title = " ".join(heading.get_text(" ", strip=True).split()) if heading else ""
    expected_title = publication.title.casefold()
    if title.casefold() != expected_title and not (
        expected_title.endswith("...") and title.casefold().startswith(expected_title[:-3])
    ):
        raise ParseError("Gate: заголовок статьи не совпадает с объявлением")
    blocks: list[str] = []
    registration = ""
    after_date = False
    for tag in heading.next_elements:
        if not getattr(tag, "name", None):
            continue
        if not after_date:
            if tag.name in {"time", "span", "div", "p"}:
                after_date = bool(PUBLICATION_TIME.fullmatch(tag.get_text(" ", strip=True)))
            continue
        if tag.name not in ARTICLE_BLOCKS | {"a", "div"}:
            continue
        raw = " ".join(tag.get_text(" ", strip=True).split())
        if raw.rstrip(":.").casefold() in END_OF_ARTICLE:
            break
        if tag.name == "a":
            href = urljoin(publication.url, tag.get("href") or "")
            target = urlsplit(href)
            if (
                REGISTER_LABEL.fullmatch(raw.strip("[] "))
                and target.scheme == "https"
                and target.netloc in {"www.gate.com", "gate.com"}
                and re.fullmatch(r"/campaigns/[^/]+/?", target.path)
            ):
                registration = registration or href
            continue
        if tag.name not in ARTICLE_BLOCKS or tag.find(list(ARTICLE_BLOCKS)):
            continue
        if raw and not VIEW_COUNT.fullmatch(raw) and not PUBLICATION_TIME.fullmatch(raw):
            blocks.append(raw)

    if not blocks:
        raise ParseError("Gate: не удалось выделить содержимое статьи")
    return Article(tuple(blocks), registration, title)


def fetch_article(session, config, publication: Publication) -> Article:
    response = gate_request(
        session, "GET", publication.url, timeout=config.request_timeout, max_retries=config.max_retries,
    )
    if urlsplit(response.url).netloc not in {"www.gate.com", "gate.com"} or publication_id(response.url) != publication.id:
        raise ParseError("Gate: запрос статьи перенаправлен")
    return parse_article(response.text, publication)
