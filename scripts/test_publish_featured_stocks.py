import unittest
import datetime as dt
from publish_featured_stocks import edition, merge, normalize, KST, TEST_DAY, SLOTS

DAY = dt.date(2026, 11, 30)
NOW = dt.datetime(2026, 11, 30, 15, 55, tzinfo=KST)
BASE = {"date":str(DAY), "slot":"15:41", "asOf":"2026-11-30T15:42:00+09:00",
        "marketSummary":"fixture", "themes":[{"name":"테마","catalyst":"재료",
        "stocks":[{"name":"A","change":"+25.00%"},{"name":"B","change":"+26.00%"}],
        "sources":["https://example.com/source"]}], "individualStocks":[], "outlook":"fixture"}

class Tests(unittest.TestCase):
    def test_only_afternoon(self):
        self.assertEqual(list(SLOTS), ["15:55"])
    def test_edition(self):
        e = edition(BASE, DAY, "15:55", NOW)
        self.assertEqual(e["slot"], "15:55")
        self.assertEqual(e["analysis"]["themes"][0]["stocks"][0]["changeRate"], "+25.00%")
    def test_test_flag(self):
        with self.assertRaises(ValueError):
            normalize(dict(BASE, testOnly=True), DAY, "15:55", NOW)
        self.assertTrue(edition(BASE, DAY, "15:55", NOW, test=True)["testOnly"])
    def test_wrong_date(self):
        with self.assertRaises(ValueError):
            normalize(BASE, TEST_DAY, "15:55", NOW)
    def test_time_window(self):
        for observed in ("15:29", "15:56"):
            with self.assertRaises(ValueError):
                normalize(dict(BASE, asOf=f"2026-11-30T{observed}:00+09:00"), DAY, "15:55", NOW)
    def test_source(self):
        import copy
        d = copy.deepcopy(BASE)
        d["themes"][0]["sources"] = []
        with self.assertRaises(ValueError):
            normalize(d, DAY, "15:55", NOW)
    def test_merge(self):
        f = {"schemaVersion":3,"days":{},"navigation":{"previous":[],"today":[],"next":[]}}
        e = edition(BASE, DAY, "15:55", NOW)
        out = merge(f, DAY, "15:55", NOW, e)
        self.assertEqual(out["days"][str(DAY)]["editions"]["15:55"], e)
        self.assertEqual([r["slot"] for r in out["navigation"]["today"]], ["15:55"])
        self.assertEqual(merge(out, DAY, "15:55", NOW, e), out)
