"""Checks companies' public job boards for new AI roles in India. Run by the bot every hour, or: python boards.py
Uses assets/boards.json until you make your own data/boards.json: {"ats": "ashby|greenhouse|lever", "board": "name in the board's web address"}"""
import json, re, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
import store as s

API = {"ashby": "https://api.ashbyhq.com/posting-api/job-board/{}", "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
       "lever": "https://api.lever.co/v0/postings/{}?mode=json"}
TITLE = re.compile(r"\b(ai|ml|llm|genai|voice|speech|agents?|machine learning|nlp|applied scientist)\b", re.I)
ROLE = re.compile(r"engineer|developer|scientist|intern", re.I)
SENIOR = re.compile(r"\b(senior|sr|staff|principal|lead|head|director|manager|vp)\b", re.I)
PLACE = re.compile(r"india|bengaluru|bangalore|hyderabad|mumbai|pune|delhi|gurgaon|gurugram|noida|chennai|lucknow", re.I)


def rows(ats, data):
    if ats == "ashby":
        return [(j["id"], j["title"], " ".join([j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []]),
                 j["publishedAt"], j["jobUrl"], j.get("descriptionPlain", "")) for j in data["jobs"]]
    if ats == "greenhouse":
        return [(str(j["id"]), j["title"], j["location"]["name"], j.get("first_published") or j["updated_at"], j["absolute_url"],
                 re.sub(r"&lt;.*?&gt;|<[^>]+>", " ", j.get("content", ""))) for j in data["jobs"]]
    return [(j["id"], j["text"], j.get("categories", {}).get("location") or "", datetime.fromtimestamp(j["createdAt"] / 1000).astimezone().isoformat(),
             j["hostedUrl"], j.get("descriptionPlain", "")) for j in data]


def fetch(b):
    try:
        if not re.fullmatch(r"[\w.-]+", b["board"]):
            raise ValueError
        req = urllib.request.Request(API[b["ats"]].format(b["board"]), headers={"User-Agent": "Mozilla/5.0"})
        return b, rows(b["ats"], json.load(urllib.request.urlopen(req, timeout=20)))
    except Exception as e:
        return b, type(e).__name__


def scan():
    """New matching jobs, each reported once. Only jobs posted in the last 7 days count."""
    seen, new, bad = s.read_json(s.DATA / "boards_seen.json", {}), [], []
    with ThreadPoolExecutor(5) as pool:
        for b, got in pool.map(fetch, s.read_json(s.DATA / "boards.json", None) or s.read_json(Path(__file__).resolve().parents[1] / "assets/boards.json", [])):
            if isinstance(got, str):
                bad.append(f'{b["board"]}: {got}')
                continue
            for jid, title, place, at, url, text in got:
                key = f'{b["ats"]}:{jid}'
                fresh = s.parse(at.replace("Z", "+00:00")) > s.now() - timedelta(days=7)
                if key in seen or not fresh or not (TITLE.search(title) and ROLE.search(title) and PLACE.search(place)) or SENIOR.search(title):
                    continue
                seen[key] = s.stamp()
                new.append({"title": title, "company": b["board"], "location": place.strip(), "url": url,
                            "text": f"{title}\nCompany: {b['board']}\nLocation: {place}\nPosted: {at}\nApply: {url}\n\n{text}"[:12000]})
    s.write_json(s.DATA / "boards_seen.json", seen)
    return new, bad


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    new, bad = scan()
    for j in new:
        for person in s.people():
            s.inbox_add(person, j["text"], [], status="found", title=j["title"], company=j["company"], url=j["url"], location=j["location"])
    print(f"{len(new)} new jobs", *(f'{j["title"]} | {j["company"]} | {j["url"]}' for j in new), *bad, sep="\n")
