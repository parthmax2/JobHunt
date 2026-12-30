"""Finds new jobs for each person's own roles and places, on companies' public boards and the free Himalayas feed.
Run by the bot every hour, or: python boards.py   It says how many jobs it looked at and why the rest were left out.
Uses assets/boards.json plus your own data/boards.json: {"ats": "ashby|greenhouse|lever", "board": "name in the board's web address", "name": "Company"}
To stop checking a company, add it to data/boards.json with "off": true."""
import gzip, json, re, sys, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
import store as s

API = {"ashby": "https://api.ashbyhq.com/posting-api/job-board/{}", "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
       "lever": "https://api.lever.co/v0/postings/{}?mode=json"}
TITLE = re.compile(r"\b(ai|ml|llm|genai|voice|speech|agents?|machine learning|nlp|applied scientist)\b", re.I)
ROLE = re.compile(r"engineer|developer|scientist|intern", re.I)
SENIOR = re.compile(r"\b(senior|sr|staff|principal|lead|head|director|manager|vp)\b", re.I)
GRADE = re.compile(r"\b(III|IV|V|L[5-9]|(SDE|SWE|engineer|scientist|developer)[ -]?[3-6])\b", re.I)       # senior grades without the word
DAYS, OPEN_DAYS, DAILY = 30, 180, 8                  # oldest job from a feed, oldest one still open on a company's own board, and new ones per person per day
CORE = re.compile(r"\b(ai|ml|llm|genai|voice|machine learning|generative ai|speech)\b[^,|(]{0,14}\b(engineer|developer|scientist|intern)", re.I)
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


def companies():
    """The shared list and the person's own, together."""
    both = s.read_json(Path(__file__).resolve().parents[1] / "assets/boards.json", []) + s.read_json(s.DATA / "boards.json", [])
    merged = {}
    for b in both:
        key = (b.get("ats"), b.get("board"))
        merged[key] = {**merged.get(key, {}), **b}
    return [b for b in merged.values() if not b.get("off")]


def fetch(b):
    try:
        if not re.fullmatch(r"[\w.-]+", b["board"]):
            raise ValueError
        req = urllib.request.Request(API[b["ats"]].format(b["board"]), headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"})
        raw = urllib.request.urlopen(req, timeout=20).read()
        return b, rows(b["ats"], json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw))
    except Exception as e:
        return b, type(e).__name__


def himalayas(role, country):
    """A free public feed of remote jobs: https://himalayas.app/api. Links go to its own pages, as its terms ask."""
    try:
        q = urllib.parse.urlencode({"q": role, "sort": "recent", **({"country": country} if country else {"worldwide": "true"})})
        req = urllib.request.Request("https://himalayas.app/jobs/api/search?" + q, headers={"User-Agent": "Mozilla/5.0"})
        data = json.load(urllib.request.urlopen(req, timeout=20))
        return [(j["guid"], j["title"], "Remote, " + (", ".join(j.get("locationRestrictions") or []) or "worldwide"), datetime.fromtimestamp(j["pubDate"]).astimezone().isoformat(),
                 j["guid"], re.sub(r"<[^>]+>", " ", j.get("description") or ""), j["companyName"], " ".join(j.get("seniority") or [])) for j in data["jobs"]]
    except Exception as e:
        return type(e).__name__


def wants(person):
    """What this person is looking for, from their profile."""
    js = s.profile(person).get("jobSearch", {})
    roles = [re.sub(r"\(.*?\)|\b(junior|intern|convertible|fresher)\b", " ", r, flags=re.I).strip() for r in js.get("targetRoles") or []]
    skip = {"engineer", "developer", "scientist", "intern", "manager", "stack", "full", "and", "the", "applied", "junior", "senior", "lead", "associate"}
    words = {w for r in roles for w in re.findall(r"[a-z]{2,}", r.lower())} - skip
    places = [p.lower() for p in js.get("locations") or [] if not re.search(r"remote|anywhere|india|any\b", p, re.I)]
    return {"roles": list(dict.fromkeys(r for r in roles if r))[:3] or ["AI Engineer"], "words": words, "places": [] if js.get("relocate") or len(places) != len(js.get("locations") or []) else places,
            "intern": any(re.search("intern", r, re.I) for r in js.get("targetRoles") or []), "senior": any(SENIOR.search(r) for r in js.get("targetRoles") or [])}


def why_not(w, title, place, level=""):
    """The first reason this job doesn't fit, or None."""
    if not (TITLE.search(title) or any(re.search(rf"\b{re.escape(x)}\b", title, re.I) for x in w["words"])) or not ROLE.search(title):
        return "other kind of role"
    if not w["senior"] and (SENIOR.search(title) or GRADE.search(title) or level and not re.search(r"entry|mid|junior|intern", level, re.I)):
        return "too senior"
    far = re.search(r"remote", place, re.I) and re.search(r"worldwide|anywhere|global|apac|asia", place, re.I)
    if not (PLACE.search(place) or far):
        return "outside India"
    if w["places"] and not re.search(r"remote", place, re.I) and not any(p.split(",")[0] in place.lower() for p in w["places"]):
        return "another city"
    return None


def score(w, job):
    """How close the title is to what they want. The person still gets the full check when they tap Prepare."""
    title = re.sub(r"\(.*?\)", " ", job[1])
    hits = sum(bool(re.search(rf"\b{re.escape(x)}\b", title, re.I)) for x in w["words"])
    return 3 * bool(CORE.search(title)) + hits + 2 * (w["intern"] and bool(re.search(r"\bintern", title, re.I))) + (not job[0].startswith("himalayas"))


def scan(people=None):
    """New jobs per person, each shown once, closest first and at most DAILY a day. Returns ({person: jobs}, {person: counts}, boards that failed)."""
    seen, bad, all_jobs, new, counts = s.read_json(s.DATA / "boards_seen.json", {}), [], [], {}, {}
    people = {p: wants(p) for p in people or s.people()}
    with ThreadPoolExecutor(6) as pool:
        found = pool.map(fetch, companies())
        asks = sorted({(r, c) for w in people.values() for r in w["roles"] for c in ("IN", "")})
        feeds = list(pool.map(lambda q: himalayas(*q), asks))
        for b, got in found:
            if isinstance(got, str):
                bad.append(f'{b["board"]}: {got}')
            else:
                all_jobs += [(f'{b["ats"]}:{j[0]}', *j[1:6], b.get("name") or b["board"], "") for j in got]
        for q, got in zip(asks, feeds):
            if isinstance(got, str):
                bad.append(f"himalayas {q[0]}: {got}")
            else:
                all_jobs += [(f"himalayas:{j[0]}", *j[1:]) for j in got]
    all_jobs = sorted({j[0]: j for j in all_jobs}.values(), key=lambda j: s.parse(j[3].replace("Z", "+00:00")), reverse=True)
    for person, w in people.items():
        c, new[person], d = Counter({"looked at": len(all_jobs)}), [], s.load(person)
        key = lambda firm, title: re.sub(r"\W", "", firm + title).lower()
        have = {key(d["companies"][j["company"]]["name"], j["title"]) for j in d["jobs"].values() if j.get("company") in d["companies"]} | {key(r.get("company") or "", r.get("title") or "") for r in s.inbox(person).values()}
        room = DAILY - sum(r.get("url") is not None and r["at"][:10] == str(s.now().date()) for r in s.inbox(person).values())
        firms = Counter()
        for jid, title, place, at, url, text, firm, level in sorted(all_jobs, key=lambda j: -score(w, j)):       # newest first among equals
            if s.parse(at.replace("Z", "+00:00")) < s.now() - timedelta(days=DAYS if jid.startswith("himalayas") else OPEN_DAYS):
                c["too old"] += 1
                continue
            no = why_not(w, title, place, level) or ("blocked company" if s.blocked({"name": firm}) else None)
            if no or f"{person}|{jid}" in seen or jid in seen or key(firm, title) in have:
                c[no or "already shown"] += 1
                continue
            if len(new[person]) >= room or firms[firm] >= 2:
                c["kept for tomorrow"] += 1
                continue
            seen[f"{person}|{jid}"] = s.stamp()
            have.add(key(firm, title))
            firms[firm] += 1
            new[person].append({"title": title, "company": firm, "location": place.strip(), "url": url,
                                "text": f"{title}\nCompany: {firm}\nLocation: {place}\nPosted: {at}\nApply: {url}\n\n{text}"[:12000]})
        counts[person] = dict(c, new=len(new[person]))
    s.write_json(s.DATA / "boards_seen.json", seen)
    return new, counts, bad


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    new, counts, bad = scan()
    for person, jobs in new.items():
        for j in jobs:
            s.inbox_add(person, j["text"], [], status="found", title=j["title"], company=j["company"], url=j["url"], location=j["location"])
        print(f"{person}: " + ", ".join(f"{k} {v}" for k, v in counts[person].items()), *(f'  {j["title"]} | {j["company"]} | {j["location"]} | {j["url"]}' for j in jobs), sep="\n")
    print(*(["Could not read:"] + bad if bad else []), sep="\n")
