import copy
import unittest
from datetime import date, datetime
from publish_market_status import KST, SLOTS, DRIVE_IDS, edition, eligible, market_day, process, session, validate, filename, load_current


def payload(day="2026-11-28", market="2026-11-27"):
    return {"date": day, "slot": "07:11", "marketDate": market,
            "asOf": day + "T07:05:00+09:00",
            "content": [{"type":"text","value":"fixture"},
                        {"type":"metric","label":"fixture","value":1,"changePct":0},
                        {"type":"list","items":["fixture"]},
                        {"type":"table","columns":["A"],"rows":[[1]]},
                        {"type":"link","label":"fixture","url":"https://example.com/"}]}


def feed():
    return {"days": [], "navigation":{"previous":[],"today":[],"next":[]},
            "schedule":{"effectiveFrom":"2026-11-27","slots":list(SLOTS.values())}}


class TestPublisher(unittest.TestCase):
    def test_holiday_and_early_close(self):
        self.assertIsNone(market_day(date(2026,11,27),"us"))
        self.assertIsNone(session(date(2026,11,29),"us"))
        self.assertIsNone(market_day(date(2026,11,30),"us"))
        self.assertEqual(session(date(2026,11,28),"us").hour,3)
        self.assertIsNotNone(session(date(2026,11,27),"kr"))
        self.assertIsNone(session(date(2026,11,28),"kr"))

    def test_stale_rejected(self):
        now = datetime(2026,11,27,7,11,tzinfo=KST)
        with self.assertRaises(ValueError):
            eligible(payload("2026-11-27","2026-11-25"),"us",now)
        f = feed()
        process(f,"us",datetime(2026,11,29,7,11,tzinfo=KST),"fixture",
                lambda _: self.fail("Sunday must not download"))
        self.assertEqual(f["navigation"]["today"][0]["state"],"skipped")
        self.assertEqual(f["days"],[])

    def test_publish_and_duplicate(self):
        now = datetime(2026,11,28,7,11,tzinfo=KST)
        f, p = feed(), payload()
        process(f,"us",now,"fixture",lambda _: p)
        e = f["days"][0]["editions"]["07:11"]
        self.assertEqual(e["content"],p["content"])
        self.assertEqual(e["display"]["sections"][3]["kind"],"bullets")
        self.assertEqual(e["sources"], [{"name":"fixture","url":"https://example.com/"}])
        self.assertEqual(f["navigation"]["today"][0]["state"],"published")
        saved = copy.deepcopy(f)
        process(f,"us",now,"fixture",lambda _: self.fail("duplicate must not download"))
        self.assertEqual(f,saved)

    def test_missing_kr_and_bad_payload(self):
        f = feed()
        now = datetime(2026,11,27,15,41,tzinfo=KST)
        process(f,"kr",now,"")
        self.assertEqual(f["navigation"]["today"][1]["state"],"missing")
        p = payload()
        p["content"][0]["value"] = ""
        with self.assertRaises(ValueError):
            validate(p)

    def test_test_marker_and_future_observation(self):
        now = datetime(2026,11,28,7,11,tzinfo=KST)
        p = payload()
        p["content"][0]["title"] = "테스트: 시황"
        with self.assertRaises(ValueError):
            eligible(p,"us",now)
        p = payload()
        p["asOf"] = "2026-11-28T07:12:00+09:00"
        with self.assertRaises(ValueError):
            eligible(p,"us",now)

    def test_kr_drive_and_live_merge(self):
        self.assertEqual(DRIVE_IDS["kr"], "kr")
        self.assertNotEqual(DRIVE_IDS["us"], DRIVE_IDS["kr"])
        day = "2026-12-01"
        p = payload(day, day)
        p["slot"] = "15:41"
        p["asOf"] = day + "T15:35:00+09:00"
        now = datetime(2026,12,1,15,41,tzinfo=KST)
        f = feed()
        us = payload(day, "2026-11-30")
        process(f,"us",datetime(2026,12,1,7,11,tzinfo=KST),DRIVE_IDS["us"],lambda _: us)
        process(f,"kr",now,DRIVE_IDS["kr"],lambda _: p)
        self.assertEqual(set(f["days"][0]["editions"]), {"07:11", "15:41"})
        e = f["days"][0]["editions"]["15:41"]
        self.assertEqual(e["content"],p["content"])
        self.assertEqual(e["display"]["headline"],"한국 시황")
        self.assertEqual(f["navigation"]["today"][1]["state"],"published")
        saved = copy.deepcopy(f)
        process(f,"kr",now,DRIVE_IDS["kr"],lambda _: self.fail("duplicate must not download"))
        self.assertEqual(f,saved)

    def test_kr_test_date_and_stale(self):
        p = payload("2026-11-27","2026-11-27")
        p["slot"] = "15:41"
        p["asOf"] = "2026-11-27T15:30:00+09:00"
        with self.assertRaisesRegex(ValueError,"integration test date"):
            eligible(p,"kr",datetime(2026,11,27,15,51,tzinfo=KST))
        with self.assertRaisesRegex(ValueError,"stale"):
            eligible(p,"kr",datetime(2026,11,30,15,41,tzinfo=KST))

    def test_us_monday_and_holiday_skip(self):
        for day in ("2026-11-30", "2026-12-26", "2026-12-07"):
            f = feed()
            process(f,"us",datetime.fromisoformat(day+"T07:11:00+09:00"),"fixture",
                    lambda _: self.fail("No new US session must not download"))
            self.assertEqual(f["navigation"]["today"][0]["state"],"skipped")
            self.assertEqual(f["days"],[])

    def test_us_wrong_market_date_and_stale_report(self):
        now = datetime(2026,12,1,7,11,tzinfo=KST)
        with self.assertRaisesRegex(ValueError,"marketDate"):
            eligible(payload("2026-12-01","2026-11-29"),"us",now)
        with self.assertRaisesRegex(ValueError,"stale"):
            eligible(payload(),"us",now)

    def test_new_kr_slot(self):
        day = "2026-12-09"
        p = payload(day, day)
        p["slot"] = "16:10"
        p["asOf"] = day + "T15:55:00+09:00"
        f = feed()
        process(f,"kr",datetime.fromisoformat(day+"T16:09:00+09:00"),"kr",lambda _: self.fail("too early"))
        self.assertEqual(f["navigation"]["today"][1]["state"],"scheduled")
        process(f,"kr",datetime.fromisoformat(day+"T16:10:00+09:00"),"kr",lambda _: p)
        self.assertIn("16:10",f["days"][0]["editions"])
        self.assertEqual(filename(date.fromisoformat(day),"kr"),"market-status-2026-12-09-1610.json")

    def test_kr_slot_from_dec14(self):
        day = "2026-12-14"
        p = payload(day, day)
        p["slot"] = "16:00"
        p["asOf"] = day + "T16:00:00+09:00"
        f = feed()
        process(f,"kr",datetime.fromisoformat(day+"T16:00:00+09:00"),"kr",lambda _: p)
        self.assertIn("16:00",f["days"][0]["editions"])
        self.assertEqual(filename(date.fromisoformat(day),"kr"),"market-status-2026-12-14-1600.json")

    def test_dated_lookup(self):
        now = datetime(2026,11,28,7,11,tzinfo=KST)
        name = filename(now.date(), "us")
        self.assertEqual(name, "market-status-2026-11-28-0711.json")
        html = '<a href="https://drive.google.com/file/d/abcdefghijk/view">' + name + '</a>'
        self.assertEqual(load_current("us", now, lambda: html, lambda _: payload()), payload())
        with self.assertRaisesRegex(ValueError, "not found"):
            load_current("us", now, lambda: "", lambda _: payload())
        with self.assertRaisesRegex(ValueError, "No eligible"):
            load_current("us", now, lambda: html, lambda _: dict(payload(), testOnly=True))


if __name__ == "__main__":
    unittest.main()


class TestUs0700(unittest.TestCase):
    def test_slot_change(self):
        from publish_market_status import slot_for
        self.assertEqual(slot_for(date(2026,12,19),"us"),"07:11")
        self.assertEqual(slot_for(date(2026,12,22),"us"),"07:00")

    def test_publish_0700_keeps_previous_0711(self):
        f = feed()
        f["days"] = [{"date":"2026-12-21","editions":{"16:00":{"slot":"16:00"}}}]
        p = payload("2026-12-22","2026-12-21")
        p["slot"], p["asOf"] = "07:00", "2026-12-22T07:04:00+09:00"
        process(f,"us",datetime(2026,12,22,7,10,tzinfo=KST),"local",lambda _: p)
        e = f["days"][-1]["editions"]["07:00"]
        self.assertEqual(e["display"]["headline"],"미국 시황")
        self.assertEqual(f["navigation"]["today"][0],{"date":"2026-12-22","slot":"07:00","state":"published"})
        old = payload("2026-12-22","2026-12-21")
        with self.assertRaises(ValueError):
            eligible(old,"us",datetime(2026,12,22,7,20,tzinfo=KST))
