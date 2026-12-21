"""Merge a scheduled task's KRX close featured-stocks input into featured-stocks-unified.json (schema v3, 16:00).

The task writes a compact input file; this script derives the app edition (stocks, themes,
individualStocks, analysis, rankings) so the layout matches the editions already in the feed.
"""
import argparse
import copy
import datetime as dt
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

import exchange_calendars as xc

KST = dt.timezone(dt.timedelta(hours=9))
SLOT = "16:00"
CLOSE = "15:30"
FEED = Path("featured-stocks-unified.json")
FAIL = Path(".featured-input-failed")
LIMIT = 1024 * 1024
KEEP_DAYS = 10          # dated editions kept in the feed
PREVIOUS_NAV = 4        # earlier editions listed in navigation.previous
REVIEW_REASON = "검색 기반·사용자 검토 필요"


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def text(v, name):
    require(isinstance(v, str) and v.strip(), "missing " + name)
    return v


def number(v, name):
    require(type(v) in (int, float) and math.isfinite(v), "invalid " + name)
    return v


def https(v):
    require(isinstance(v, str), "invalid URL")
    u = urlsplit(v)
    require(u.scheme == "https" and u.hostname and not u.username and not u.password, "invalid URL")
    return v


def urls(v, name):
    require(isinstance(v, list) and v, "missing " + name)
    return [https(x) for x in v]


def stamp(v):
    t = dt.datetime.fromisoformat(text(v, "timestamp").replace("Z", "+00:00"))
    require(t.tzinfo is not None, "timestamp needs timezone")
    return t.astimezone(KST)


def at(day, hm):
    return dt.datetime.fromisoformat(f"{day}T{hm}:00+09:00")


def trading(day):
    return xc.get_calendar("XKRX").is_session(day.isoformat())


def build(data, day, now):
    """Validate the task input and return the app edition."""
    require(isinstance(data, dict), "input must be object")
    require(data.get("date") == str(day) and data.get("slot") == SLOT, "wrong date or slot")
    require(data.get("testOnly") in (None, False), "test input")
    observed = stamp(data.get("asOf"))
    require(at(day, CLOSE) <= observed <= now, "asOf must be after the 15:30 close and not in the future")
    source_urls = urls(data.get("sourceUrls"), "sourceUrls")
    stocks = {}
    for s in data.get("stocks") or []:
        code = text(s.get("code"), "stock code")
        require(code not in stocks, "duplicate stock " + code)
        amount = number(s.get("tradeAmount"), "tradeAmount")
        require(amount > 0, "tradeAmount must be positive")
        stocks[code] = {"code": code, "name": text(s.get("name"), "stock name"),
                        "changeRate": number(s.get("changeRate"), "changeRate"),
                        "tradeAmount": amount, "krxTradeAmount": amount,
                        "rateMarket": "KRX", "priceMarket": "KRX", "priceObservedAt": None,
                        "priceSourceUrl": https(s.get("priceSourceUrl") or source_urls[0])}
    require(stocks, "no stocks")
    checked = observed.isoformat()

    def reason(summary, src, causality):
        require(causality in ("source_attributed", "related_fact_only"), "invalid causality")
        return {"summary": text(summary, "reason"), "sourceUrl": src[0], "checkedAt": checked, "causality": causality}

    def eok(code):
        return round(stocks[code]["tradeAmount"] / 1e8)

    themes, a_themes, grouped = [], [], set()
    for i, t in enumerate(data.get("themes") or [], 1):
        codes = t.get("stockCodes")
        require(isinstance(codes, list) and codes and len(set(codes)) == len(codes), "invalid theme stockCodes")
        require(all(c in stocks for c in codes), "theme stock not in stocks")
        src = urls(t.get("sources"), "theme sources")
        total = sum(stocks[c]["tradeAmount"] for c in codes)
        weighted = sum(stocks[c]["changeRate"] * stocks[c]["tradeAmount"] for c in codes) / total
        tid = t.get("id") or f"theme-{i}"
        causality = t.get("causality", "related_fact_only")
        themes.append({"id": tid, "name": text(t.get("name"), "theme name"), "stockCodes": codes,
                       "reason": reason(t.get("reason"), src, causality),
                       "tradingValueEokKRW": round(total / 1e8), "weightedChangeRatePct": weighted})
        a_themes.append({"id": tid, "name": t["name"], "stockCodes": codes, "reason": t["reason"],
                         "tradingValueEokKRW": round(total / 1e8), "weightedChangeRatePct": weighted,
                         "stocks": [{"code": c, "name": stocks[c]["name"], "changeRate": stocks[c]["changeRate"],
                                     "tradingValueEokKRW": eok(c)} for c in codes],
                         "sources": src})
        grouped.update(codes)
    require(len({t["id"] for t in themes}) == len(themes), "duplicate theme id")

    individuals, a_individuals = [], []
    for s in data.get("individualStocks") or []:
        code = text(s.get("code"), "individual code")
        require(code in stocks, "individual stock not in stocks")
        src = urls(s.get("sources"), "individual sources")
        individuals.append({"code": code, "reason": reason(s.get("reason"), src, s.get("causality", "related_fact_only"))})
        a_individuals.append({"code": code, "name": stocks[code]["name"], "changeRate": stocks[code]["changeRate"],
                              "tradingValueEokKRW": eok(code), "reason": s["reason"], "sources": src})
    require(themes or individuals, "no themes or individual stocks")
    covered = grouped | {s["code"] for s in individuals}
    by_turnover = sorted(stocks, key=lambda c: -stocks[c]["tradeAmount"])
    by_rate = sorted(stocks, key=lambda c: -stocks[c]["changeRate"])
    return {"schemaVersion": 3, "date": str(day), "slot": SLOT, "asOf": checked,
            "publishedAt": now.isoformat(timespec="seconds"), "releaseAt": now.isoformat(timespec="seconds"),
            "turnoverBasis": "KRX", "priceSession": "SOURCE_SNAPSHOT_UNVERIFIED",
            "verificationStatus": "web_search_unverified_user_review",
            "publicationMethod": "scheduled_web_search_unverified",
            "dataSource": text(data.get("dataSource"), "dataSource"), "sourceUrls": source_urls,
            "stocks": list(stocks.values()), "themes": themes, "individualStocks": individuals,
            "analysis": {"marketSummary": text(data.get("marketSummary"), "marketSummary"),
                         "outlook": text(data.get("outlook"), "outlook"),
                         "themes": a_themes, "individualStocks": a_individuals},
            "universeSize": len(stocks), "selectedStockCodes": list(stocks),
            "byTurnover": by_turnover, "byChangeRate": by_rate,
            "unclassified": [c for c in by_turnover if c not in covered]}


def merge(feed, day, now, edition=None, failure=None):
    out = copy.deepcopy(feed)
    days = out["days"]
    if edition is not None and SLOT not in days.get(str(day), {}).get("editions", {}):
        days.setdefault(str(day), {"date": str(day), "editions": {}})["editions"][SLOT] = edition
    for k in sorted(days)[:-KEEP_DAYS]:
        del days[k]
    out["days"] = dict(sorted(days.items()))
    old = {(n["date"], n["slot"]): n for g in feed["navigation"].values() for n in g}

    def row(date, slot, e):
        r = {"date": date, "slot": slot, "state": "published"}
        prior = old.get((date, slot))
        if prior is not None:
            if prior.get("reason") and prior.get("state") == "published":
                r["reason"] = prior["reason"]
        elif e.get("publicationMethod") == "scheduled_web_search_unverified":
            r["reason"] = REVIEW_REASON
        return r

    previous = [row(d, s, e) for d in sorted(days) if d < str(day) for s, e in sorted(days[d]["editions"].items())]
    today = []
    e = days.get(str(day), {}).get("editions", {}).get(SLOT)
    if e:
        today.append(row(str(day), SLOT, e))
    elif not trading(day):
        today.append({"date": str(day), "slot": SLOT, "state": "skipped", "reason": "KRX 휴장일"})
    elif now < at(day, SLOT):
        today.append({"date": str(day), "slot": SLOT, "state": "scheduled"})
    else:
        today.append({"date": str(day), "slot": SLOT, "state": "failed" if failure else "missing",
                      **({"reason": failure} if failure else {})})
    out["navigation"] = {"previous": previous[-PREVIOUS_NAV:], "today": today, "next": []}
    if out != feed:
        out["updatedAt"] = now.isoformat(timespec="seconds")
    return out


def load(path, day, now):
    raw = Path(path).read_bytes()
    require(len(raw) <= LIMIT, "input too large")
    data = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    return build(data, day, now)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="JSON written by the 16:00 scheduled task")
    p.add_argument("--validate-only", action="store_true")
    args = p.parse_args()
    now = dt.datetime.now(KST)
    day = now.date()
    if not trading(day):
        print("KRX holiday; no featured edition")
        return
    if args.validate_only:
        e = load(args.input, day, now)
        print(f"Input OK: {e['universeSize']} stocks, {len(e['themes'])} themes, {len(e['individualStocks'])} individual")
        return
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    if SLOT in feed["days"].get(str(day), {}).get("editions", {}):
        print("Already published; no change")
        return
    edition = failure = None
    try:
        edition = load(args.input, day, now)
    except Exception as exc:
        failure = "특징주 입력 검증 실패 (" + type(exc).__name__ + ")"
        print(failure, str(exc)[:300])
        FAIL.touch()
    out = merge(feed, day, dt.datetime.now(KST), edition, failure)
    if out != feed:
        FEED.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if edition:
        print(f"Prepared {day} {SLOT}: {edition['universeSize']} stocks, {len(edition['themes'])} themes")


if __name__ == "__main__":
    main()
