"""Finds new jobs for each person's own roles and places, on companies' public boards and the free Himalayas feed.
Run by the bot every hour, or: python boards.py   It says how many jobs it looked at and why the rest were left out.
Uses assets/boards.json plus your own data/boards.json: {"ats": "workable", "board": "name in the board's web address", "name": "Company"}
To stop checking a company, add it to data/boards.json with "off": true."""
import gzip, html, json, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
import lists, store as s

API = {"ashby": "https://api.ashbyhq.com/posting-api/job-board/{}", "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
       "lever": "https://api.lever.co/v0/postings/{}?mode=json", "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings",
       "workable": "https://apply.workable.com/api/v1/widget/accounts/{}?details=true", "workday": "https://{}.{}.myworkdayjobs.com/wday/cxs/{}/{}"}
SLUG = r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*"
WD = r"([a-z0-9]+(?:-[a-z0-9]+)*)/(wd[0-9]+)/(" + SLUG + ")"
TITLE = re.compile(r"\b(ai|ml|llm|genai|voice|speech|agents?|machine learning|nlp|applied scientist)\b", re.I)
ROLE = re.compile(r"engineer|developer|scientist|intern", re.I)
SENIOR = re.compile(r"\b(senior|sr|staff|principal|lead|head|director|manager|vp)\b", re.I)
GRADE = re.compile(r"\b(III|IV|V|L[5-9]|(SDE|SWE|engineer|scientist|developer)[ -]?[3-6])\b", re.I)       # senior grades without the word
DAYS, OPEN_DAYS, DAILY = 30, 60, 8                  # oldest feed and board jobs, and new ones per person per day
CORE = re.compile(r"\b(ai|ml|llm|genai|voice|machine learning|generative ai|speech)\b[^,|(]{0,14}\b(engineer|developer|scientist|intern)", re.I)
PLACE = re.compile(r"india|bengaluru|bangalore|hyderabad|mumbai|pune|delhi|gurgaon|gurugram|noida|chennai|lucknow", re.I)


def endpoint(ats, board):
    if ats == "workday":
        m = re.fullmatch(WD, board)
        if m:
            return API[ats].format(m[1], m[2], m[1], m[3])
    elif ats in API and re.fullmatch(SLUG if ats in ("workable", "smartrecruiters") else r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*", board):
        return API[ats].format(board)
    raise ValueError("Check the board name")


def plain(text):
    return html.unescape(re.sub(r"<[^>]+>", " ", text or ""))


def rows(ats, data, board=""):
    if ats == "smartrecruiters":
        out = []
        for j in data["content"]:
            loc, ident = j.get("location") or {}, str(j["id"])
            if re.fullmatch(SLUG, ident):
                place = loc.get("fullLocation") or loc.get("city") or ""
                if (loc.get("country") or "").lower() == "in" and "india" not in place.lower():
                    place += ", India"
                out.append((ident, j["name"], ("Remote, " if loc.get("remote") else "") + place, j["releasedDate"],
                            f"https://jobs.smartrecruiters.com/{board}/{ident}", ""))
        return out
    if ats == "workable":
        return [(j["shortcode"], j["title"], ", ".join(filter(None, ["Remote" if j.get("telecommuting") else "", j.get("city"), j.get("state"), j.get("country")])),
                 j["published_on"], j["url"], plain(j.get("description"))) for j in data["jobs"]]
    if ats == "workday":
        tenant, wd, site = board.split("/")
        out = []
        for j in data["jobPostings"]:
            path, when = j["externalPath"], j["postedOn"]
            m = re.fullmatch(r"Posted (\d+)(\+?) Days? Ago", when, re.I)
            days = int(m[1]) if m else {"Posted Today": 0, "Posted Yesterday": 1}.get(when)
            if days is not None and path.startswith("/job/") and not any(p in (".", "..") for p in urllib.parse.unquote(path).split("/")) and not re.search(r"[?#\\]", path):
                at = str(s.now().date() - timedelta(days=days)) + (" or earlier" if m and m[2] else "")
                out.append((path, j["title"], j["locationsText"], at, f"https://{tenant}.{wd}.myworkdayjobs.com/{site}{path}", ""))
        return out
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


class BoardRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None       # one call means one request, always to the board we asked for


def request(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip", "Content-Type": "application/json"})
    with urllib.request.build_opener(BoardRedirect).open(req, timeout=20) as response:
        raw = response.read()
    return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)


def fetch(b):
    try:
        ats, board = b["ats"], b["board"]
        url = endpoint(ats, board)
        if ats == "smartrecruiters":
            out = []
            for offset in range(0, 600, 100):
                data = request(f"{url}?country=in&limit=100&offset={offset}")
                out.extend(rows(ats, data, board))
                if not data["content"] or offset + 100 >= data["totalFound"]:
                    break
            return b, out
        return b, rows(ats, request(url), board)
    except Exception as e:
        return b, type(e).__name__


class Paced:
    """One worker for each limited service. Workday details share its search timer."""
    def __init__(self, ats):
        self.ats, self.last, self.stopped = ats, None, False
        self.cooldown = s.DATA / (ats + "_after.json")

    def get(self, url, body=None):
        if self.stopped:
            raise ValueError("Board is resting")
        if self.last is not None:
            time.sleep(max(0, self.last + (3 if self.ats == "workday" else 1) - time.monotonic()))
        try:
            return request(url, body)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                self.stopped = True
                if self.ats == "workday":
                    s.write_json(self.cooldown, time.time() + 6 * 3600)
            raise
        finally:
            self.last = time.monotonic()

    def find(self, boards, roles):
        if not boards:
            return []
        with s.lock():
            if time.time() < s.read_json(self.cooldown, 0):
                return []
            # A manual check can overlap the hourly one. Reserve this round before the first request.
            seconds = 6 * 3600 if self.ats == "workday" else 1 + 30 * len(boards)
            s.write_json(self.cooldown, time.time() + seconds)
        found, searches = [], Counter()
        for b in boards:
            try:
                board = b["board"]
                url = endpoint(self.ats, board)
                if self.ats == "workable":
                    found.append((b, rows(self.ats, self.get(url), board)))
                else:
                    tenant = board.split("/")[0]
                    for role in roles[:2 - searches[tenant]]:
                        searches[tenant] += 1
                        data = self.get(url + "/jobs", {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": role + " India"})
                        found.append((b, rows(self.ats, data, board)))
            except Exception as e:
                found.append((b, type(e).__name__))
                if self.stopped:
                    break
        if self.ats == "workable":
            s.write_json(self.cooldown, time.time() + 1)
        return found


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


def rank(w, job, asks, have, date):
    age = (s.now().date() - date.date()).days if date else OPEN_DAYS + 1
    # Put clear experience gaps last. Freshness adds two points within 3 days or one within 14, so a strong week-old match can still win.
    return (asks >= have + 2, -(score(w, job) + (age <= 3) + (age <= 14)), -date.timestamp() if date else 0)


def scan(people=None):
    """New jobs per person, each shown once, closest first and at most DAILY a day. Returns ({person: jobs}, {person: counts}, boards that failed)."""
    seen, bad, all_jobs, new, counts = s.read_json(s.DATA / "boards_seen.json", {}), [], [], {}, {}
    people = {p: wants(p) for p in people or s.people()}
    boards, sources, details = companies(), {}, {}
    paced = {ats: Paced(ats) for ats in ("workday", "workable")}
    with ThreadPoolExecutor(6) as pool:
        roles = list(dict.fromkeys(w["roles"][n] for n in range(3) for w in people.values() if n < len(w["roles"])))
        slow = [pool.submit(lane.find, [b for b in boards if b["ats"] == ats], roles) for ats, lane in paced.items()]
        asks = sorted({(r, c) for w in people.values() for r in w["roles"] for c in ("IN", "")})
        feeds = pool.map(lambda q: himalayas(*q), asks)
        found = list(pool.map(fetch, [b for b in boards if b["ats"] not in paced]))
        for task in slow:
            try:
                found.extend(task.result())
            except Exception as e:
                bad.append(type(e).__name__)
        for b, got in found:
            if isinstance(got, str):
                bad.append(f'{b.get("board") or "Board"}: {got}')
            else:
                for j in got:
                    if not all(isinstance(value, str) for value in j[1:3]) or not isinstance(j[4], str):
                        bad.append(f'{b["board"]}: missing job details')
                        continue
                    jid = f'{b["ats"]}:{j[0]}'
                    if b["ats"] in ("workday", "smartrecruiters", "workable"):
                        jid = f'{b["ats"]}:{b["board"]}:{j[0]}'
                        sources[jid] = b, j[0]
                    all_jobs.append((jid, *j[1:6], b.get("name") or b["board"], ""))
        for q, got in zip(asks, feeds):
            if isinstance(got, str):
                bad.append(f"himalayas {q[0]}: {got}")
            else:
                all_jobs += [(f"himalayas:{j[0]}", *j[1:]) for j in got]
    all_jobs = {j[0]: j for j in all_jobs}
    dates = {jid: lists.posted(f"Posted: {j[3]}") for jid, j in all_jobs.items()}
    asks = {jid: lists.years_asked(j[5]) for jid, j in all_jobs.items()}
    for person, w in people.items():
        c, new[person], d = Counter({"looked at": len(all_jobs)}), [], s.load(person)
        key = lambda firm, title: re.sub(r"\W", "", firm + title).lower()
        have = {key(d["companies"][j["company"]]["name"], j["title"]) for j in d["jobs"].values() if j.get("company") in d["companies"]} | {key(r.get("company") or "", r.get("title") or "") for r in s.inbox(person).values()}
        room = DAILY - sum(r.get("url") is not None and r["at"][:10] == str(s.now().date()) for r in s.inbox(person).values())
        firms, have_years, chosen, late = Counter(), lists.mine(person), [], []
        for job in sorted(all_jobs.values(), key=lambda j: rank(w, j, asks[j[0]], have_years, dates[j[0]])):
            jid, title, place, at, url, text, firm, level = job
            if dates[jid] and (s.now().date() - dates[jid].date()).days > (DAYS if jid.startswith("himalayas") else OPEN_DAYS):
                c["too old"] += 1
                continue
            no = why_not(w, title, place, level) or ("blocked company" if s.blocked({"name": firm}) else None)
            if no or f"{person}|{jid}" in seen or jid in seen or key(firm, title) in have:
                c[no or "already shown"] += 1
                continue
            if len(chosen) >= room or firms[firm] >= 2 or len(late) >= 8:
                c["kept for tomorrow"] += 1
                continue
            seen[f"{person}|{jid}"] = s.stamp()
            have.add(key(firm, title))
            firms[firm] += 1
            if jid.startswith(("smartrecruiters:", "workday:")) and jid not in details:
                b, ident = sources[jid]
                details[jid] = ""
                try:
                    base = endpoint(b["ats"], b["board"])
                    if b["ats"] == "smartrecruiters":
                        sections = request(base + "/" + ident)["jobAd"]["sections"]
                        details[jid] = "\n".join(plain(sections.get(k, {}).get("text")) for k in ("jobDescription", "qualifications"))
                    elif not paced["workday"].stopped:
                        details[jid] = plain(paced["workday"].get(base + ident)["jobPostingInfo"]["jobDescription"])
                except Exception as e:
                    bad.append(f'{b["board"]}: {type(e).__name__}')
                asks[jid] = lists.years_asked(details[jid])
            if jid in details and asks[jid] >= have_years + 2:    # known only now: it waits until better ones had their place
                late.append(job)
                continue
            chosen.append(job)
        for job in late[max(0, room - len(chosen)):]:
            seen.pop(f"{person}|{job[0]}", None)
            c["asks much more experience"] += 1
        chosen += late[:max(0, room - len(chosen))]
        for job in sorted(chosen, key=lambda j: rank(w, j, asks[j[0]], have_years, dates[j[0]])):
            jid, title, place, at, url, text, firm, level = job
            text = details.get(jid, text) or ""
            if len(text) > 11000 and asks[jid]:
                text = f"Experience required: {asks[jid]}+ years\n" + text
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
    print(*(["Could not read these boards. The bot will check again later:"] + bad if bad else []), sep="\n")
