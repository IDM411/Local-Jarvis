from __future__ import annotations

from dataclasses import dataclass
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET

import requests


GOOGLE_NEWS_RSS_TOP = "https://news.google.com/rss"
GOOGLE_NEWS_RSS_SEARCH = "https://news.google.com/rss/search"
NEWS_REGION_PARAMS = {"hl": "en-US", "gl": "US", "ceid": "US:en"}
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass(slots=True)
class NewsHeadline:
    title: str
    source: str
    link: str


def _clean_title(raw_title: str) -> tuple[str, str]:
    title = html.unescape(raw_title).strip()
    title = re.sub(r"\s+", " ", title)
    if " - " in title:
        main_title, source = title.rsplit(" - ", 1)
        return main_title.strip(" -"), source.strip()
    return title.strip(" -"), ""


def _build_feed_url(query: str) -> str:
    cleaned = query.strip()
    if not cleaned or cleaned.lower() == "world":
        return f"{GOOGLE_NEWS_RSS_TOP}?{urllib.parse.urlencode(NEWS_REGION_PARAMS)}"
    params = {"q": cleaned, **NEWS_REGION_PARAMS}
    return f"{GOOGLE_NEWS_RSS_SEARCH}?{urllib.parse.urlencode(params)}"


def fetch_news_headlines(query: str, limit: int = 3) -> list[NewsHeadline]:
    response = requests.get(
        _build_feed_url(query),
        headers=REQUEST_HEADERS,
        timeout=10,
    )
    response.raise_for_status()
    root = ET.fromstring(response.text)

    headlines: list[NewsHeadline] = []
    for item in root.findall("./channel/item"):
        raw_title = item.findtext("title", default="").strip()
        link = item.findtext("link", default="").strip()
        if not raw_title or not link:
            continue
        title, source = _clean_title(raw_title)
        if not title:
            continue
        headlines.append(NewsHeadline(title=title, source=source, link=link))
        if len(headlines) >= max(1, limit):
            break
    return headlines


def build_news_brief(query: str, headlines: list[NewsHeadline]) -> str:
    if not headlines:
        if query and query.lower() != "world":
            return f"I couldn't find fresh headlines for {query} right now."
        return "I couldn't find fresh world headlines right now."

    intro = "Here are the latest world headlines." if not query or query.lower() == "world" else f"Here are the latest headlines about {query}."
    parts = [intro]
    for index, headline in enumerate(headlines, start=1):
        ordinal = ("First", "Next", "Then", "Also")[min(index - 1, 3)]
        source_suffix = f", from {headline.source}" if headline.source else ""
        parts.append(f"{ordinal}, {headline.title}{source_suffix}.")
    return " ".join(parts)
