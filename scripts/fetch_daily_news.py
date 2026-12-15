#!/usr/bin/env python3
"""Collect a compact, date-keyed news index from public RSS feeds.

Every headline is stored twice: `title` keeps the publisher's original wording
and `title_zh` holds a Simplified Chinese rendering so the two language
versions of the site can show the same story in their own language.

The long-term archive is authoritative: each run files the day it collected into
`assets/data/archive/daily-news/YYYY-MM.jsonl` and only then lets
`scripts/archive_data.py` regenerate the short `_data/daily_news.json` index
that Jekyll builds from. Nothing is trimmed out of history here.
"""

from __future__ import annotations

import argparse
import gzip
import html
import io
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_news
import archive_data
import model_client

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("NPR World", "https://feeds.npr.org/1004/rss.xml"),
    ("UN News", "https://news.un.org/feed/subscribe/en/news/all/rss.xml"),
)
MAX_PER_DAY = 9

# Dedicated aerospace outlets. These feed the standalone "Space & Aerospace"
# section on the daily news page, kept apart from the general world digest.
SPACE_SOURCES = (
    ("NASA", "https://www.nasa.gov/news-release/feed/"),
    ("Space.com", "https://www.space.com/feeds/all"),
    ("Spaceflight Now", "https://spaceflightnow.com/feed/"),
    ("SpaceNews", "https://spacenews.com/feed/"),
    ("Universe Today", "https://www.universetoday.com/feed/"),
)
MAX_SPACE_PER_DAY = 8

MAX_TRANSLATIONS_PER_RUN = 60
CJK_RE = re.compile(r"[\u3400-\u9fff]")


def clean_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", html.unescape(value or ""))
    return re.sub(r"\s+", " ", value).strip()


def link_of(item: ET.Element) -> str:
    """Best hyperlink for an RSS <item> or Atom <entry>."""
    text = clean_text(item.findtext("link", ""))
    if text:
        return text
    # Atom keeps the href on a <link> attribute and may carry several rel values.
    for rel in (None, "alternate"):
        for element in item.findall("link"):
            if element.get("rel") == rel and element.get("href"):
                return element.get("href")  # type: ignore[return-value]
    for element in item.findall("link"):
        if element.get("href"):
            return element.get("href")  # type: ignore[return-value]
    return ""


def read_feed(source: str, url: str, limit: int = 8, *, dated: bool = False) -> list[dict[str, str]]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "HaoxiangLuo.github.io daily-news collector/1.0",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        },
    )
    max_bytes = 8 * 1024 * 1024
    with urllib.request.urlopen(request, timeout=12 if dated else 20) as response:
        payload = response.read(max_bytes + 1)
    if payload.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as compressed:
            payload = compressed.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise ValueError("RSS feed exceeds size limit")
    root = ET.fromstring(payload)

    # Strip only feed namespaces. Other extensions (media:title, etc.) must
    # never override a publisher's headline or canonical link.
    for element in root.iter():
        if element.tag.startswith(("{http://www.w3.org/2005/Atom}", "{http://purl.org/rss/1.0/}")):
            element.tag = element.tag.split("}", 1)[1]
    results: list[dict[str, str]] = []
    nodes = root.findall(".//item")
    if not nodes:
        nodes = root.findall(".//entry")  # Atom
    for item in nodes[:limit]:
        title = clean_text(item.findtext("title", ""))
        link = link_of(item)
        parsed = urlparse(link)
        if title and parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username:
            row = {"title": title, "source": source, "url": link}
            if dated:
                row["published"] = (item.findtext("pubDate") or item.findtext("published")
                                    or item.findtext("updated") or "").strip()
            results.append(row)
    return results


def interleave(groups: list[list[dict[str, str]]], max_per_day: int = MAX_PER_DAY) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    seen: set[str] = set()
    for index in range(max((len(group) for group in groups), default=0)):
        for group in groups:
            if index >= len(group):
                continue
            item = group[index]
            key = re.sub(r"[^a-z0-9]+", "", item["title"].lower())
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
            if len(merged) == max_per_day:
                return merged
    return merged


def tidy_translation(value: str) -> str:
    """Normalise a raw model/engine reply into a single clean headline."""
    text = clean_text(value)
    text = text.strip().strip('"').strip("“”").strip()
    text = re.sub(r"^(翻译|译文|Chinese|简体中文)\s*[:：]\s*", "", text)
    if not text or not CJK_RE.search(text):
        return ""
    if len(text) > 220:
        return ""
    return text


def translate_via_models(text: str) -> str:
    return model_client.chat(
        [
            {
                "role": "system",
                "content": (
                    "You translate English news headlines into concise Simplified "
                    "Chinese as used in mainland China. Keep proper nouns, place "
                    "names and numbers accurate. Reply with the translation only: "
                    "no quotes, no pinyin, no explanation."
                ),
            },
            {"role": "user", "content": text},
        ],
    )


def build_translator():
    """Return a callable that maps an English headline to Chinese (or "")."""
    enabled = model_client.configured()

    def translate(text: str) -> str:
        if enabled:
            try:
                result = tidy_translation(translate_via_models(text))
                if result:
                    return result
            except Exception as exc:
                print(f"warning: configured translation failed: {exc}", file=sys.stderr)
        try:
            return tidy_translation(model_client.public_translate(text))
        except Exception as exc:
            print(f"warning: translate endpoint failed: {exc}", file=sys.stderr)
        return ""

    return translate


def _fill_list(items: list[dict], translate, cache: dict[str, str], counter: list[int]) -> None:
    for item in items:
        title = item.get("title")
        if not title or item.get("title_zh"):
            continue
        if counter[0] >= MAX_TRANSLATIONS_PER_RUN:
            return
        if title in cache:
            chinese = cache[title]
        else:
            chinese = translate(title)
            cache[title] = chinese
            time.sleep(0.15)
        if chinese:
            item["title_zh"] = chinese
            counter[0] += 1


def backfill_translations(days: list[dict], translate) -> int:
    """Fill in `title_zh` for every archived headline that still lacks one.

    All three sections share one cache and the same per-run budget.
    """
    cache: dict[str, str] = {}
    counter = [0]
    for day in days:
        for field in ("items", "space_items", "ai_items"):
            _fill_list(day.get(field) or [], translate, cache, counter)
    return counter[0]


def archived_days() -> list[dict]:
    """Every day the long-term archive holds, newest first."""
    records, invalid = archive_data.read_archive(ROOT, "daily_news")
    if invalid:
        print(f"warning: skipped {invalid} unreadable archive line(s)", file=sys.stderr)
    return sorted(records, key=lambda record: record.get("date", ""), reverse=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--translate-only",
        action="store_true",
        help="Skip feed collection and only fill in missing Chinese titles.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="collect and report without writing the archive or the index",
    )
    args = parser.parse_args()

    if args.translate_only:
        days = archived_days()
        filled = backfill_translations(days, build_translator())
        if args.dry_run:
            print(f"dry run: {filled} headlines would be translated")
            return 0
        stats = archive_data.upsert(ROOT, "daily_news", days)
        print(f"translated {filled} headlines; {stats.as_line()}")
        return 0

    groups: list[list[dict[str, str]]] = []
    for source, url in SOURCES:
        try:
            groups.append(read_feed(source, url))
        except Exception as exc:  # Keep the digest available if one publisher is down.
            print(f"warning: {source}: {exc}", file=sys.stderr)

    items = interleave(groups)

    # Aerospace news is collected from dedicated space feeds and kept separate so
    # it can power its own section on the page.
    space_groups: list[list[dict[str, str]]] = []
    for source, url in SPACE_SOURCES:
        try:
            space_groups.append(read_feed(source, url))
        except Exception as exc:
            print(f"warning: {source}: {exc}", file=sys.stderr)
    space_items = interleave(space_groups, MAX_SPACE_PER_DAY)

    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    today = now.date().isoformat()
    history = archived_days()
    changes = ai_news.collect(read_feed, history, now)
    if not (items or space_items or changes):
        print("error: no news items were collected", file=sys.stderr)
        return 1

    # World and space are daily snapshots. AI items use the publication day,
    # so a late feed update can also complete a previous day.
    incoming = {day["date"]: day for day in changes}
    if items or space_items:
        incoming.setdefault(today, {"date": today}).update(items=items, space_items=space_items)
    summary = f"{len(items)} world, {len(space_items)} space, {len(changes)} updated AI days"
    if args.dry_run:
        print(f"dry run: {summary} as of {today}; archive holds {len(history)} days")
        return 0

    stats = archive_data.upsert(ROOT, "daily_news", list(incoming.values()))

    translated = archived_days()
    filled = backfill_translations(translated, build_translator())
    if filled:
        # Translations are part of the record, so they go straight back in.
        stats = archive_data.upsert(ROOT, "daily_news", translated)
    print(f"saved {summary} as of {today}; translated {filled} headlines; {stats.as_line()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
