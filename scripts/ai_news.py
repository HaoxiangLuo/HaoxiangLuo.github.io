"""Pick significant AI stories from dated, public English-language headlines."""
from __future__ import annotations

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

SOURCES = (
    ("SCMP", "https://www.scmp.com/rss/36/feed/"),
    ("The Guardian", "https://www.theguardian.com/technology/artificialintelligenceai/rss"),
    ("TechCrunch", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("Ars Technica", "https://arstechnica.com/ai/feed/"),
    ("The Verge", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("BBC Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ("MIT Technology Review", "https://www.technologyreview.com/topic/artificial-intelligence/feed/"),
    ("IEEE Spectrum", "https://spectrum.ieee.org/feeds/topic/artificial-intelligence.rss"),
    ("OpenAI", "https://openai.com/news/rss.xml"),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
)
MAX_PER_DAY = 6
MAX_PER_SOURCE = 2

# A company name alone (e.g. a phone launch or a stock tip) is insufficient.
SUBJECT = re.compile(
    r"\b(?:AI|artificial intelligence|machine learning|large language models?|foundation models?|"
    r"LLMs?|deepfakes?|OpenAI|ChatGPT|GPT[- ]?\d[\w.]*|Anthropic|Claude|DeepMind|Gemini|"
    r"DeepSeek|Qwen|Mistral AI|Grok|Llama [0-9]|Copilot)\b", re.I)
SKIP = re.compile(
    r"\b(?:podcast|newsletter|roundup|weekly recap|sponsored|coupon|discount|gift guide|"
    r"rumou?rs?|hands-on|review|how to|opinion|stock price|webinar|best deals)\b|"
    r"^(?:why|how|what|can|will|should|is|are)\b|\s\|\s|\?$", re.I)
# At least one event signal is required. Higher-impact items lead within a source.
SIGNALS = [
    re.compile(pattern, re.I) for pattern in (
        r"\b(?:regulat\w+|legislat\w+|law|bans?|banned|ruling|antitrust|lawsuits?|"
        r"sanctions?|export controls?|G7|G20|treaty|safety summit|public services|"
        r"data breach|copyright|crackdown|investigat\w+|AI incident|court|fines?)\b",
        r"\b(?:breakthrough|world[’']s first|outperforms?|surpass\w*|discovers?|solves?|"
        r"record[- ]breaking|clinical trial|state.of.the.art|scientific discovery)\b",
        r"\b(?:launch\w*|introduc\w*|unveil\w*|release[ds]?|debut\w*|roll(?:s|ing)? out|"
        r"open[- ]sources?|reveals?|new (?:[\w.-]+ ){0,2}(?:chips?|models?|agents?)|"
        r"announc\w*|computer[- ]use|autonomous agents?|trained on|train AI on)\b",
        r"\b(?:acqui(?:res?|red|sition)|merger|IPO|bankrupt\w*|layoffs?|"
        r"(?:raises?|invest\w*|funding|valuation|deal)\b.{0,45}\b\d+(?:\.\d+)?\s?(?:bn?|billion|trillion)|"
        r"\d+(?:\.\d+)?\s?(?:bn?|billion|trillion)\b.{0,35}(?:investment|funding|deal|valuation))\b",
    )
]


def event_rank(title: str) -> int:
    if SKIP.search(title) or not SUBJECT.search(title):
        return 0
    return next((len(SIGNALS) - i for i, pattern in enumerate(SIGNALS) if pattern.search(title)), 0)


def published(raw: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        try:
            value = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
    return value if value and value.tzinfo else None


def keys(item: dict) -> tuple[str, set[str]]:
    url = urlsplit(item["url"])
    terms = set(re.findall(r"[a-z0-9]+(?:\.\d+)?", item["title"].lower()))
    terms -= {"the", "a", "to", "and", "of", "on", "in", "with", "for", "it", "is", "ai", "its", "s"}
    return url.netloc.lower().removeprefix("www.") + url.path.rstrip("/"), terms


def duplicate(key, seen) -> bool:
    url, words = key
    for other, terms in seen:
        if url == other or words == terms:
            return True
        shared = words & terms
        # Syndicated launch stories often retain just the model + feature name.
        if shared & {"gemini", "claude", "grok", "chatgpt", "deepseek", "qwen"} and "agent" in shared:
            return True
        if len(shared) >= 4 and len(shared) >= .7 * min(len(words), len(terms)):
            return True
    return False


def select_days(groups: list[list[dict]], history: list[dict], now: datetime) -> list[dict]:
    """Bucket by publication date, not poll time. Keep previous picks across retries."""
    recent = (now - timedelta(days=2)).date().isoformat()
    saved = {d["date"]: d for d in history if d["date"] >= recent}
    seen = [keys(x) for d in saved.values() for x in d.get("ai_items", [])]
    candidates = {}
    for group in groups:
        for item in group:
            rank = event_rank(item["title"])
            stamp = published(item.get("published") or "") if rank else None
            if not stamp or stamp > now:
                continue
            day = stamp.astimezone(now.tzinfo).date().isoformat()
            if day < recent:
                continue
            candidates.setdefault(day, []).append((rank, stamp, item))

    changes = []
    for day in sorted(candidates, reverse=True):
        existing = saved.get(day, {}).get("ai_items", [])
        chosen = list(existing)
        # Give each publisher a first pick before considering a second.
        ranked = sorted(candidates[day], key=lambda row: row[:2], reverse=True)
        for limit in range(1, MAX_PER_SOURCE + 1):
            for _, _, item in ranked:
                if len(chosen) >= MAX_PER_DAY:
                    break
                if sum(other["source"] == item["source"] for other in chosen) >= limit:
                    continue
                key = keys(item)
                if not duplicate(key, seen):
                    seen.append(key)
                    chosen.append({k: item[k] for k in ("title", "url", "source")})
        if len(chosen) > len(existing):
            changes.append({"date": day, "ai_items": chosen})
    return changes


def collect(read_feed, history, now):
    def fetch(pair):
        source, url = pair
        try:
            return read_feed(source, url, limit=30, dated=True)
        except Exception as exc:
            print(f"warning: {source}: {exc}", file=sys.stderr)
            return []

    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = list(pool.map(fetch, SOURCES))
    return select_days(groups, history, now)
