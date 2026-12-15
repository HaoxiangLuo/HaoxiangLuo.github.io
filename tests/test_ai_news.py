"""Offline coverage for AI news selection and integration with the daily digest."""
from datetime import datetime
import gzip
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ai_news
import fetch_daily_news as news

NOW = datetime(2026, 12, 15, 11, tzinfo=ZoneInfo("Asia/Shanghai"))


def story(title, index, source="Press", stamp="Mon, 14 Dec 2026 20:00:00 +0000"):
    return {"title": title, "published": stamp, "url": f"https://example.com/{index}", "source": source}


class TestAiNews(unittest.TestCase):
    def test_event_and_topic_both_required(self):
        for headline in ["New AI model outperforms prior systems", "EU court rules on AI copyright",
                         "DeepSeek reveals new model", "AI chip firm raises $2 billion"]:
            self.assertGreater(ai_news.event_rank(headline), 0, headline)
        for headline in ["New smartphone launches", "Apple posts Q2 revenue", "My favorite AI apps",
                         "How to use the new AI model", "Podcast: AI breakthrough", "AI takeover?"]:
            self.assertEqual(ai_news.event_rank(headline), 0, headline)

    def test_shanghai_publication_day_and_late_arrivals(self):
        rows = [story("New AI model launches", 1),
                story("DeepMind announces discovery", 2, stamp="2026-12-14T13:00:00Z"),
                story("Future AI launch", 3, stamp="2026-12-16T09:00:00Z"),
                story("Stale AI launch", 4, stamp="2026-12-12T04:00:00Z"),
                story("Undated AI launch", 5, stamp="not a date")]
        result = ai_news.select_days([rows], [], NOW)
        self.assertEqual([r["date"] for r in result], ["2026-12-15", "2026-12-14"])
        self.assertEqual([len(r["ai_items"]) for r in result], [1, 1])
        self.assertEqual(ai_news.select_days([rows], result, NOW), [])

    def test_new_story_keeps_existing_translation_and_skips_duplicates(self):
        item = story("University announces AI research breakthrough", 1)
        item["title_zh"] = "大学宣布人工智能研究取得突破"
        previous = [{"date": "2026-12-15", "ai_items": [item]}]
        rows = [dict(item, url=item["url"] + "?utm_source=feed", title="New AI launch"),
                dict(item, url="https://example.com/2", title="University announces AI research breakthrough today"),
                story("EU court rules on copyright in AI", 3, "Other")]
        selection = ai_news.select_days([rows], previous, NOW)[0]["ai_items"]
        self.assertEqual([x["url"] for x in selection], [item["url"], rows[-1]["url"]])
        self.assertEqual(selection[0]["title_zh"], item["title_zh"])
        self.assertEqual(ai_news.select_days([[]], previous, NOW), [])

    def test_limit_and_source_balance(self):
        topics = ["Biology", "Botany", "Archaeology", "Music", "Sport", "Space", "Economics", "Robotics", "Culture"]
        rows = [story(f"{topic} AI breakthrough", i, f"Source {i // 3}") for i, topic in enumerate(topics)]
        result = ai_news.select_days([rows], [], NOW)[0]["ai_items"]
        self.assertEqual(len(result), ai_news.MAX_PER_DAY)
        self.assertEqual(len({i["source"] for i in result[:3]}), 3)
        for src in {i["source"] for i in result}:
            self.assertLessEqual(sum(i["source"] == src for i in result), ai_news.MAX_PER_SOURCE)

    def test_atom_gzip_and_unsafe_link(self):
        content = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>New AI chip</title><published>2026-12-14T20:00:00Z</published>
            <link rel="self" href="https://example.com/feed"/>
            <link rel="alternate" href="https://example.com/article"/></entry>
          <entry><title>Blocked</title><link href="javascript:alert(1)"/></entry>
        </feed>"""
        with patch.object(news.urllib.request, "urlopen", return_value=io.BytesIO(gzip.compress(content))):
            rows = news.read_feed("Demo", "https://example.com/feed", dated=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["url"], "https://example.com/article")
        self.assertEqual(rows[0]["published"], "2026-12-14T20:00:00Z")

    def test_translation_cache_is_shared(self):
        item = story("New AI model launches", 1)
        copied = dict(item)
        with patch.object(news.time, "sleep"), patch.object(news, "translate_via_models", return_value="新模型发布") as translate:
            news.backfill_translations([{"items": [item], "ai_items": [copied]}], translate)
            translate.assert_called_once()
        self.assertEqual(copied["title_zh"], item["title_zh"])
