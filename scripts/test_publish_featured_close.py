import datetime as dt
import json
import unittest
from pathlib import Path
from publish_featured_close import KST, build, merge

DAY = dt.date(2026, 12, 22)
NOW = dt.datetime(2026, 12, 22, 16, 5, tzinfo=KST)
SRC = "https://example.com/a"
INPUT = {"date": "2026-12-22", "slot": "16:00", "asOf": "2026-12-22T15:45:00+09:00", "dataSource": "fixture",
         "sourceUrls": [SRC], "marketSummary": "s", "outlook": "o",
         "stocks": [{"code": "000001", "name": "A", "changeRate": 10.0, "tradeAmount": 300000000000},
                    {"code": "000002", "name": "B", "changeRate": 5.0, "tradeAmount": 100000000000},
                    {"code": "000003", "name": "C", "changeRate": 20.0, "tradeAmount": 50000000000}],
         "themes": [{"id": "t", "name": "T", "stockCodes": ["000001", "000002"], "reason": "r", "sources": [SRC]}],
         "individualStocks": [{"code": "000003", "reason": "r", "sources": [SRC]}]}


class FeaturedCloseTests(unittest.TestCase):
    def test_build(self):
        e = build(INPUT, DAY, NOW)
        self.assertEqual(e["themes"][0]["tradingValueEokKRW"], 4000)
        self.assertAlmostEqual(e["themes"][0]["weightedChangeRatePct"], 8.75)
        self.assertEqual(e["byTurnover"], ["000001", "000002", "000003"])
        self.assertEqual(e["byChangeRate"], ["000003", "000001", "000002"])
        self.assertEqual(e["unclassified"], [])
        self.assertEqual(e["analysis"]["individualStocks"][0]["tradingValueEokKRW"], 500)

    def test_rejects(self):
        for bad in (dict(INPUT, asOf="2026-12-22T15:20:00+09:00"), dict(INPUT, slot="15:55"),
                    dict(INPUT, themes=[dict(INPUT["themes"][0], stockCodes=["999999"])]),
                    dict(INPUT, sourceUrls=["http://example.com"]), dict(INPUT, themes=[], individualStocks=[])):
            with self.assertRaises(ValueError):
                build(bad, DAY, NOW)

    def test_merge_real_feed(self):
        feed = json.loads(Path(__file__).resolve().parent.parent.joinpath("featured-stocks-unified.json").read_text())
        out = merge(feed, DAY, NOW, build(INPUT, DAY, NOW))
        self.assertIn("16:00", out["days"]["2026-12-22"]["editions"])
        self.assertLessEqual(len(out["days"]), 10)
        self.assertEqual(out["navigation"]["today"][0]["state"], "published")
        self.assertEqual(out["navigation"]["today"][0]["reason"], "검색 기반·사용자 검토 필요")
        self.assertEqual(len(out["navigation"]["previous"]), 4)
        again = merge(out, DAY, NOW, build(dict(INPUT, marketSummary="x"), DAY, NOW))
        self.assertEqual(again["days"]["2026-12-22"]["editions"]["16:00"]["analysis"]["marketSummary"], "s")

    def test_holiday_and_missing(self):
        feed = {"days": {}, "navigation": {"previous": [], "today": [], "next": []}}
        self.assertEqual(merge(feed, dt.date(2026, 12, 25), NOW)["navigation"]["today"][0]["state"], "skipped")
        self.assertEqual(merge(feed, DAY, NOW, failure="f")["navigation"]["today"][0]["state"], "failed")


if __name__ == "__main__":
    unittest.main()
