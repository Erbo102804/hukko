"""Regional search trends and editorial prompts for short videos."""
import html
import re
import time
from email.utils import parsedate_to_datetime
from threading import Lock
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree as ET

import httpx

REGIONS = {"US", "GB", "DE", "JP"}
TTL = 15 * 60
DAY = 24 * 3600
NS = {"ht": "https://trends.google.com/trending/rss"}


def idea(title, headline):
    context = f"{title} {headline}".lower()
    if re.search(r'\b(match|league|score|championship|nba|bundesliga|football)\b|試合', context):
        return f"«{title}» за 30 секунд. Покажи итог на табло и разбери один момент, который на него повлиял."
    if re.search(r'\b(trailer|movie|album|premiere|cinema|film|series)\b|映画', context):
        return f"Начни с вопроса «Стоит ли ждать {title}?». Дай зрителю два факта о релизе и своё впечатление."
    if re.search(r'\b(release|device|software|smartphone|update|feature)\b', context):
        return f"Объясни «{title}» на одном примере. Покажи, как это работает и кому может пригодиться."
    return f"Почему сейчас ищут «{title}»? Открой материал по теме, выбери один проверенный факт и объясни его зрителю за 20 секунд."


def parse_feed(raw, region, now):
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("Missing RSS channel")
    items, seen = [], set()
    for node in channel.findall("item"):
        title = (node.findtext("title") or "").strip()
        try:
            started = parsedate_to_datetime(node.findtext("pubDate", "")).timestamp()
        except (ValueError, TypeError, OverflowError):
            continue
        if not title or title.casefold() in seen or not 0 <= now - started <= DAY:
            continue
        seen.add(title.casefold())
        traffic = node.findtext("ht:approx_traffic", "", NS)
        match = re.fullmatch(r"([\d,.]+)([KM]?)\+?", traffic.strip(), re.I)
        volume = 0
        if match:
            try:
                volume = int(float(match[1].replace(",", "")) * {"": 1, "K": 1000, "M": 1000000}[match[2].upper()])
            except (ValueError, OverflowError):
                pass
        news = node.find("ht:news_item", NS)
        headline = html.unescape(news.findtext("ht:news_item_title", "", NS)) if news is not None else ""
        url = news.findtext("ht:news_item_url", "", NS) if news is not None else ""
        article = url if urlsplit(url).scheme == "https" and urlsplit(url).hostname else None
        items.append({"title": title, "volume": volume, "started": started, "headline": headline,
                      "article": article, "idea": idea(title, headline),
                      "source": "https://trends.google.com/trends/explore?" +
                                urlencode({"geo": region, "q": title, "date": "now 1-d"})})
    return sorted(items, key=lambda item: item["started"], reverse=True)


class Trends:
    def __init__(self):
        self.cache = {}
        self.locks = {region: Lock() for region in REGIONS}

    def get(self, region):
        with self.locks[region]:
            now = time.time()
            saved = self.cache.get(region)
            if saved and now - saved["updated"] < TTL:
                return saved
            try:
                response = httpx.get("https://trends.google.com/trending/rss", params={"geo": region},
                                     timeout=8, follow_redirects=True)
                response.raise_for_status()
                rows = parse_feed(response.content, region, now)
            except (httpx.HTTPError, ValueError, ET.ParseError) as exc:
                if saved and now - saved["updated"] < DAY:
                    return {**saved, "stale": True,
                            "items": [r for r in saved["items"] if now - r["started"] <= DAY]}
                raise RuntimeError("Google Trends сейчас недоступен. Попробуйте позже.") from exc
            self.cache[region] = {"region": region, "updated": now, "items": rows, "stale": False}
            return self.cache[region]
