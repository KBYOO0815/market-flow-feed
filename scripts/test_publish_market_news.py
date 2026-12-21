import datetime as dt
import unittest
from copy import deepcopy
from publish_market_news import KST, validate, merge, filename, session_for, matching_ids

DAY = dt.date(2026, 11, 28)
NOW = dt.datetime(2026, 11, 28, 8, 1, tzinfo=KST)
BASE = {"date": str(DAY), "slot": "08:00", "asOf": "2026-11-28T07:50:00+09:00", "foreignNews": [], "domesticNews": []}
FEED = {"schemaVersion": 1, "days": [], "navigation": {"previous": [], "today": [], "next": []}}
ITEM = {"id": "fixture", "title": "Fixture", "summary": "Fixture", "sourceName": "Fixture", "sourceUrl": "https://example.com/fixture", "publishedAt": "2026-11-28T07:00:00+09:00", "checkedAt": "2026-11-28T07:51:00+09:00", "relatedStocks": [], "impactRank": 1, "category": "fixture", "region": "foreign", "eventKey": "fixture", "factKey": "fixture"}

class NewsTests(unittest.TestCase):
    def test_unlimited_news_count(self):
        groups = {}
        for region in ("foreign", "domestic"):
            groups[region + "News"] = [dict(ITEM, id=f"{region}-{i}", region=region,
                impactRank=i, eventKey=f"{region}-{i}", factKey=f"{region}-{i}")
                for i in range(1, 26)]
        result = validate(dict(BASE, **groups), DAY, "08:00", NOW)
        self.assertEqual(len(result["foreignNews"]), 25)
        self.assertEqual(len(result["domesticNews"]), 25)

    def test_filename(self):
        self.assertEqual(filename(DAY, "08:00"), "market-news-2026-11-28-0800.json")
    def test_public_folder_exact_name(self):
        html = '<a href="https://drive.google.com/file/d/abcdefghijk/view"><div>market-news-2026-11-28-0800.json</div></a><a href="https://drive.google.com/file/d/zzzzzzzzzzz/view">market-news-2026-11-28-0800.json.bak</a>'
        self.assertEqual(matching_ids(html, filename(DAY, "08:00")), ["abcdefghijk"])
    def test_public_folder_duplicates(self):
        html = '<a href="/file/d/abcdefghijk/view">market-news-2026-11-28-0800.json</a><a href="/file/d/zzzzzzzzzzz/view">market-news-2026-11-28-0800.json</a>'
        self.assertEqual(matching_ids(html, filename(DAY, "08:00")), ["abcdefghijk", "zzzzzzzzzzz"])
    def test_empty_valid(self):
        self.assertEqual(validate(BASE, DAY, "08:00", NOW)["foreignNews"], [])
    def test_test_marker(self):
        with self.assertRaises(ValueError):
            validate(dict(BASE, testOnly=True), DAY, "08:00", NOW)
    def test_stale(self):
        with self.assertRaises(ValueError):
            validate(dict(BASE, asOf="2026-11-28T07:49:00+09:00"), DAY, "08:00", NOW)
    def test_wrong_slot(self):
        with self.assertRaises(ValueError):
            validate(BASE, DAY, "15:20", NOW)
    def test_item(self):
        e = validate(dict(BASE, foreignNews=[ITEM]), DAY, "08:00", NOW)
        self.assertEqual(e["foreignNews"], [ITEM])
        self.assertNotIn("usThemes", e)
        self.assertNotIn("researchStatus", e)
    def test_invalid_item(self):
        with self.assertRaises(ValueError):
            validate(dict(BASE, foreignNews=[dict(ITEM, sourceUrl="http://example.com")]), DAY, "08:00", NOW)
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            validate(dict(BASE, foreignNews=[ITEM, dict(ITEM, impactRank=2)]), DAY, "08:00", NOW)
    def test_merge(self):
        e = validate(BASE, DAY, "08:00", NOW)
        f = merge(FEED, DAY, "08:00", NOW, e)
        self.assertEqual([n["state"] for n in f["navigation"]["today"]], ["published", "scheduled"])
        self.assertEqual(merge(f, DAY, "08:00", NOW, e), f)
        self.assertEqual(session_for(f, DAY, "08:00"), e)
    def test_failure_preserves_previous(self):
        f = deepcopy(FEED)
        f["days"] = [{"date": "2026-11-26", "sessions": [{"slot": "07:40"}]}, {"date": "2026-11-27", "sessions": [{"slot": "15:40"}]}]
        out = merge(f, DAY, "08:00", NOW, failure="missing")
        self.assertEqual([d["date"] for d in out["days"]], ["2026-11-27"])
        self.assertEqual(out["navigation"]["today"][0]["state"], "failed")
        self.assertEqual(out["navigation"]["previous"][0]["state"], "published")

    def test_modern_morning(self):
        day = dt.date(2026, 12, 8)
        now = dt.datetime(2026, 12, 8, 8, 10, tzinfo=KST)
        item = dict(ITEM, publishedAt="2026-12-07", checkedAt="2026-12-08T07:37:00+09:00", status="단일출처")
        data = dict(BASE, date=str(day), slot="07:30", asOf="2026-12-08T07:39:57+09:00", testOnly=False, manualRun=False, itemCount=1, foreignNews=[item])
        e = validate(data, day, "08:00", now)
        self.assertEqual(e["foreignNews"], [item])
        f = merge(FEED, day, "08:00", now, e)
        self.assertEqual(f["days"][0]["displaySlots"], ["08:00"])
        self.assertEqual(len(f["navigation"]["today"]), 1)
        self.assertEqual(f["navigation"]["today"][0]["state"], "published")
        with self.assertRaises(ValueError):
            validate(data, day, "15:55", now)


if __name__ == "__main__":
    unittest.main()


class News0700Tests(unittest.TestCase):
    def test_0700_slot(self):
        from publish_market_news import active_slots, release_at
        day = dt.date(2026, 12, 22)
        now = dt.datetime(2026, 12, 22, 7, 15, tzinfo=KST)
        self.assertEqual(active_slots(day), ["07:00"])
        self.assertEqual(active_slots(dt.date(2026, 12, 21)), ["08:00"])
        self.assertEqual(release_at(day, "07:00"), dt.datetime(2026, 12, 22, 7, 0, tzinfo=KST))
        item = dict(ITEM, checkedAt="2026-12-22T07:05:00+09:00", publishedAt="2026-12-22")
        data = {"date": str(day), "slot": "07:00", "asOf": "2026-12-22T07:10:00+09:00", "testOnly": False,
                "manualRun": False, "itemCount": 1, "foreignNews": [item], "domesticNews": []}
        e = validate(data, day, "07:00", now)
        feed = {"schemaVersion": 1, "navigation": {"previous": [], "today": [], "next": []},
                "days": [{"date": "2026-12-21", "displaySlots": ["08:00"], "sessions": [{"slot": "08:00"}]}]}
        out = merge(feed, day, "07:00", now, e)
        self.assertEqual(out["days"][-1]["displaySlots"], ["07:00"])
        self.assertEqual(out["navigation"]["today"], [{"date": "2026-12-22", "slot": "07:00", "state": "published"}])
        self.assertEqual(out["navigation"]["previous"][0]["state"], "published")
        with self.assertRaises(ValueError):
            validate(dict(data, asOf="2026-12-22T06:59:00+09:00"), day, "07:00", now)
