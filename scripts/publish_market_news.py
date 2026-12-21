"""Publish dated Drive news files without changing the app contract."""
import argparse
import copy
import datetime as dt
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urljoin, urlencode
from urllib.request import Request, urlopen

KST = dt.timezone(dt.timedelta(hours=9))
FOLDER = "1YBXHGxCZut2F1qLAqF7ryebg8EDyoXrQ"
TEST_ID = "1lYqAij5KP1nxAvD5rJCXhgxwJsiFdKTE"
SLOTS = {"08:00": "07:20", "15:20": "15:10"}
MORNING_ONLY_FROM = dt.date(2026, 12, 5)
SOURCE_0730_FROM = dt.date(2026, 12, 7)
# From this date a 07:00 scheduled task researches and publishes the morning news itself.
NEWS_0700_FROM = dt.date(2026, 12, 22)

def active_slots(day):
    if day >= NEWS_0700_FROM:
        return ["07:00"]
    return ["08:00"] if day >= MORNING_ONLY_FROM else ["08:00", "15:20"]

def morning_slot(day):
    return active_slots(day)[0]

def source_slot(day, slot):
    if slot == "07:00":
        return "07:00"
    return '07:30' if day >= SOURCE_0730_FROM and slot == '08:00' else slot

def publication_day(day):
    return day.weekday() < 6

def release_at(day, slot):
    if slot == "07:00":
        return at(day, "07:00")
    return at(day, "07:50" if day >= MORNING_ONLY_FROM and slot == "08:00" else slot)

LIVE_FROM = dt.date(2026, 11, 28)
FEED = Path("market-news.json")
FAIL = Path(".market-news-input-failed")
LIMIT = 1024 * 1024

# Preserve source metadata in the app feed for auditability.
APP_NEWS_KEYS = ("id", "title", "summary", "publishedAt", "sourceName", "sourceUrl",
                 "relatedStocks", "impactRank", "category", "impactReason",
                 "corroboratingSourceUrl", "kind", "validUntil", "observedAt")

def app_news(item):
    return copy.deepcopy(item)

def stamp(value):
    if not isinstance(value, str):
        raise ValueError("Invalid timestamp")
    t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("Timezone required")
    return t.astimezone(KST)

def at(day, slot):
    return dt.datetime.fromisoformat(f"{day}T{slot}:00+09:00")

def filename(day, slot):
    return f"market-news-{day}-{slot.replace(':', '')}.json"

def validate(data, day, slot, now, test=False):
    if not isinstance(data, dict) or data.get("date") != str(day) or data.get("slot") != source_slot(day, slot):
        raise ValueError("Wrong date or slot")
    modern = day >= SOURCE_0730_FROM and not test
    if not test and (data.get("testOnly") is True or data.get("manualRun") is True or day < LIVE_FROM):
        raise ValueError("Test input excluded")
    if modern and (data.get("testOnly") is not False or data.get("manualRun") is not False):
        raise ValueError("Production flags required")
    if test and data.get("testOnly") is not True:
        raise ValueError("Expected test marker")
    observed = stamp(data.get("asOf"))
    if observed.date() != day or observed > now:
        raise ValueError("Invalid observation date")
    if not test and observed < at(day, "07:50" if day < MORNING_ONLY_FROM and slot == "08:00" else source_slot(day, slot) if modern else SLOTS[slot]):
        raise ValueError("Stale observation")
    ids = set()
    facts = set()
    ranks = set()
    for region in ("foreign", "domestic"):
        items = data.get(region + "News")
        if not isinstance(items, list):
            raise ValueError("Invalid news array")
        previous_rank = 0
        for i, item in enumerate(items, 1):
            if not isinstance(item, dict):
                raise ValueError("Invalid news item")
            for key in ("id", "title", "summary", "sourceName", "sourceUrl", "category", "eventKey", "factKey"):
                if not isinstance(item.get(key), str) or not item[key].strip():
                    raise ValueError("Missing news field: " + key)
            u = urlsplit(item["sourceUrl"])
            if u.scheme != "https" or not u.hostname or u.username or u.password:
                raise ValueError("Invalid source URL")
            checked = stamp(item.get("checkedAt"))
            raw_published = item.get("publishedAt")
            if isinstance(raw_published, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_published):
                # Preserve date precision; never invent a publication time.
                future_publication = dt.date.fromisoformat(raw_published) > checked.date()
            elif raw_published in (None, "", "확인 안 됨"):
                future_publication = False
            else:
                future_publication = stamp(raw_published) > checked
            if future_publication or checked > now:
                raise ValueError("Invalid source times")
            if item.get("region") != region or type(item.get("impactRank")) is not int or (not modern and item["impactRank"] != i):
                raise ValueError("Invalid region or impact rank")
            if modern:
                rank = item["impactRank"]
                if rank <= previous_rank or rank in ranks:
                    raise ValueError("Invalid global rank")
                ranks.add(rank)
                previous_rank = rank

            stocks = item.get("relatedStocks")
            if not isinstance(stocks, list) or not all(isinstance(s, str) for s in stocks):
                raise ValueError("Invalid related stocks")
            fact = (item["eventKey"], item["factKey"])
            if item["id"] in ids or fact in facts:
                raise ValueError("Duplicate news")
            ids.add(item["id"])
            facts.add(fact)
    if modern and ranks != set(range(1, len(ids) + 1)):
        raise ValueError("Non-contiguous global ranks")
    if modern and "itemCount" in data and data["itemCount"] != len(ids):
        raise ValueError("Incorrect item count")
    return {"slot": slot, "asOf": observed.isoformat(), "publishedAt": now.isoformat(timespec="seconds"),
            "foreignNews": [app_news(n) for n in data["foreignNews"]],
            "domesticNews": [app_news(n) for n in data["domesticNews"]]}

def session_for(feed, day, slot):
    return next((s for d in feed["days"] if d["date"] == str(day) for s in d["sessions"] if s["slot"] == slot), None)

def merge(feed, day, slot, now, edition=None, failure=None):
    out = copy.deepcopy(feed)
    yesterday = day - dt.timedelta(days=1)
    if day >= MORNING_ONLY_FROM and yesterday.weekday() == 6:
        yesterday -= dt.timedelta(days=1)
    out["days"] = [d for d in out["days"] if d["date"] in (str(yesterday), str(day))]
    if edition is not None and not session_for(out, day, slot):
        d = next((d for d in out["days"] if d["date"] == str(day)), None)
        if d is None:
            d = {"date": str(day), "displaySlots": active_slots(day), "sessions": []}
            out["days"].append(d)
        d["displaySlots"] = active_slots(day)
        d["sessions"].append(edition)
        d["sessions"].sort(key=lambda s: s["slot"])
    out["days"].sort(key=lambda d: d["date"])
    old_nav = {(n["date"], n["slot"]): n for group in feed["navigation"].values() for n in group}
    def nav(d):
        if d >= MORNING_ONLY_FROM and not publication_day(d):
            return []
        slots = active_slots(d) if d >= LIVE_FROM else sorted(s["slot"] for x in out["days"] if x["date"] == str(d) for s in x["sessions"])
        rows = []
        for sl in slots:
            row = {"date": str(d), "slot": sl}
            if session_for(out, d, sl):
                row["state"] = "published"
            elif release_at(d, sl) > now:
                row["state"] = "scheduled"
            elif d == day and sl == slot and failure:
                row.update(state="failed", reason=failure)
            else:
                prev = old_nav.get((str(d), sl), {})
                row.update(state="failed" if prev.get("state") == "failed" else "missing")
                if row["state"] == "failed" and prev.get("reason"):
                    row["reason"] = prev["reason"]
            rows.append(row)
        return rows
    out["navigation"] = {"previous": nav(yesterday), "today": nav(day), "next": []}
    if out != feed:
        out["updatedAt"] = now.isoformat(timespec="seconds")
    return out

def public_read(url, limit):
    req = Request(url, headers={"User-Agent": "MarketFlow/1.0", "Cache-Control": "no-cache"})
    with urlopen(req, timeout=30) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError("Public Drive response too large")
    return body

class FolderLinks(HTMLParser):
    """Read file links from the public Drive embedded folder view."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            url = urlsplit(urljoin("https://drive.google.com", attrs.get("href") or ""))
            match = re.search(r"/file/d/([A-Za-z0-9_-]+)(?:/|$)", url.path)
            fid = match.group(1) if match else parse_qs(url.query).get("id", [""])[0]
            self.current = [fid, [attrs.get("title") or "", attrs.get("aria-label") or ""]] if url.hostname == "drive.google.com" and re.fullmatch(r"[A-Za-z0-9_-]{10,}", fid) else None
        elif self.current:
            self.current[1].extend([attrs.get("title") or "", attrs.get("aria-label") or ""])

    def handle_data(self, data):
        if self.current:
            self.current[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.current:
            self.links.append((self.current[0], " ".join(self.current[1])))
            self.current = None

def matching_ids(html, name):
    parser = FolderLinks()
    parser.feed(html)
    pattern = re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])")
    return sorted({fid for fid, title in parser.links if pattern.search(title)})

def drive_api(params, file_id=None):
    key = os.environ.get("DRIVE_API_KEY", "").strip()
    if not key:
        raise RuntimeError("DRIVE_API_KEY not configured")
    endpoint = "https://www.googleapis.com/drive/v3/files"
    if file_id:
        endpoint += "/" + file_id
    params = dict(params, key=key)
    return public_read(endpoint + "?" + urlencode(params), LIMIT)

def folder_ids(name):
    if os.environ.get("DRIVE_API_KEY", "").strip():
        ids = []
        params = {"q": f"'{FOLDER}' in parents and trashed = false and name = '{name}'",
                  "fields": "nextPageToken,files(id,name)", "pageSize": 100}
        while True:
            page = json.loads(drive_api(params))
            ids.extend(f["id"] for f in page.get("files", []) if f["name"] == name)
            if not page.get("nextPageToken"):
                break
            params["pageToken"] = page["nextPageToken"]
        if not ids:
            raise FileNotFoundError("Current file not found by Drive API")
        return sorted(set(ids))
    print("Drive API key not configured; using public folder fallback", flush=True)
    html = public_read(f"https://drive.google.com/embeddedfolderview?id={FOLDER}#list", 8 * LIMIT).decode("utf-8")
    ids = matching_ids(html, name)
    if not ids:
        raise FileNotFoundError("Current file not found in public folder listing")
    return ids

def download(file_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,}", file_id):
        raise ValueError("Invalid Drive file ID")
    body = (drive_api({"alt": "media"}, file_id) if os.environ.get("DRIVE_API_KEY", "").strip()
            else public_read(f"https://drive.google.com/uc?export=download&id={file_id}", LIMIT))
    return json.loads(body.decode("utf-8-sig"), parse_constant=lambda x: (_ for _ in ()).throw(ValueError("Invalid JSON constant")))

def load_edition(day, slot, now):
    candidates = []
    name = filename(day, source_slot(day, slot))
    print(f"Looking up Drive input: {name}", flush=True)
    ids = folder_ids(name)
    print(f"Drive matching files: {len(ids)}", flush=True)
    for fid in ids:
        try:
            data = download(fid)
        except Exception as exc:
            print("Candidate download failed:", type(exc).__name__, flush=True)
            continue
        # Exclude explicit test inputs even when they use the production name.
        if isinstance(data, dict) and (data.get("testOnly") is True or data.get("manualRun") is True):
            continue
        try:
            edition = validate(data, day, slot, dt.datetime.now(KST))
        except ValueError as exc:
            print("Candidate validation failed:", str(exc), flush=True)
            continue
        candidates.append((stamp(edition["asOf"]), edition))
    if not candidates:
        raise ValueError("No eligible production file")
    candidates.sort(key=lambda x: x[0], reverse=True)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        raise ValueError("Ambiguous duplicate observation")
    return candidates[0][1]

def load_local(path, day, slot):
    raw = Path(path).read_bytes()
    if len(raw) > LIMIT:
        raise ValueError("Input too large")
    data = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda x: (_ for _ in ()).throw(ValueError("Invalid JSON constant")))
    return validate(data, day, slot, dt.datetime.now(KST))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot", choices=["07:00", "08:00"])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--input", help="local JSON file produced by the scheduled task (no Drive lookup)")
    parser.add_argument("--validate-only", action="store_true", help="with --input: validate and exit")
    args = parser.parse_args()
    now = dt.datetime.now(KST)
    day = now.date()
    args.slot = args.slot or morning_slot(day)
    if args.check:
        ids = folder_ids("market-news-test-2026-11-27.json")
        if TEST_ID not in ids:
            raise ValueError("Known test file not found in public listing")
        data = download(TEST_ID)
        validate(data, dt.date(2026, 11, 27), "15:20", now, test=True)
        print("Public folder filename lookup and anonymous JSON download verified; no publication")
        return
    if args.slot not in active_slots(day) or not publication_day(day):
        print("No eligible news edition")
        return
    if day < LIVE_FROM or now < release_at(day, args.slot):
        print("Outside eligible publication date/time")
        return
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    if session_for(feed, day, args.slot):
        print("Already published; no change")
        return
    edition = None
    failure = None
    if args.input and args.validate_only:
        e = load_local(args.input, day, args.slot)
        print(f"Input OK: {len(e['foreignNews'])} foreign, {len(e['domesticNews'])} domestic")
        return
    try:
        edition = (load_local(args.input, day, args.slot) if args.input
                   else load_edition(day, args.slot, dt.datetime.now(KST)))
        if not edition["foreignNews"] and not edition["domesticNews"]:
            raise ValueError("No news items; not publishing")
    except Exception as exc:
        # Do not log credentials, URLs with tokens, or private input.
        failure = ("뉴스 입력 검증 실패" if args.input else "Drive 뉴스 입력 조회 또는 검증 실패") + " (" + type(exc).__name__ + ")"
        print(failure, flush=True)
        # Validation errors are generated locally and contain field names, not input values.
        if isinstance(exc, (ValueError, FileNotFoundError)):
            print("Input diagnostic:", str(exc) if type(exc) in (ValueError, FileNotFoundError) else type(exc).__name__, flush=True)
        elif hasattr(exc, "code"):
            print("Drive HTTP status:", exc.code, flush=True)
        FAIL.touch()
    result = merge(feed, day, args.slot, dt.datetime.now(KST), edition, failure)
    if result != feed:
        FEED.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if edition is not None:
        print(f"Prepared {day} {args.slot}: {len(edition['foreignNews'])} foreign, {len(edition['domesticNews'])} domestic")

if __name__ == "__main__":
    main()
