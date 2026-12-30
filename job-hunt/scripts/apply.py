"""Applications on a company's own site: what was filled, what the person approved, and what was sent.
Off unless the person's profile.json has jobSearch.applyOnSite = true. The browser part is form_fill.py.
The form is sent only after the person taps Submit on exactly the answers they were shown, and never twice for one job."""
import hashlib, json, re
from urllib.parse import parse_qsl, urlencode, urlparse
import store as s

SENT = ("applied", "interview", "offer", "rejected")
CLICKED = ("submitting", "unknown", "applied")              # the button was pressed, so it may have arrived: never press it again by itself
TO_DO = ("queued", "approved")                              # needs the browser now
BUSY = ("filling", "submitting", "person")                  # the browser is working on it
OPEN = TO_DO + BUSY + ("asking", "review")
SLOW = 180                                                  # seconds without a sign of life


def enabled(person):
    return s.profile(person).get("jobSearch", {}).get("applyOnSite") is True


# ---------- is this the same job? ----------
def link(url):
    """The same job link without tracking words. '' when it isn't a web link."""
    p = urlparse((url or "").strip())
    if p.scheme not in ("http", "https"):
        return ""
    keep = sorted((k.lower(), v) for k, v in parse_qsl(p.query) if not re.match(r"utm_|ref$|refid|referr|source$|src$|gh_src|lever-|fbclid|gclid|trk|tracking|from$|mc_", k, re.I))
    path = re.sub(r"/(apply|application)(/new)?$", "", p.path.rstrip("/"), flags=re.I).lower()
    return p.netloc.lower().removeprefix("www.") + path + ("?" + urlencode(keep) if keep else "")


def firm(name):
    return s.plain(re.sub(r"\b(pvt|private|ltd|limited|inc|llp|llc|corp|gmbh|technologies|technology|labs?|ai|india)\b\.?", " ", name or "", flags=re.I)) or s.plain(name)


def role(title):
    words = re.findall(r"[a-z0-9+#]+", re.sub(r"\([^)]*\)", " ", title or "").lower())
    return frozenset(words) - {"remote", "hybrid", "onsite", "india", "full", "time", "fulltime", "job", "role", "opening", "the", "a", "an", "at", "for", "in", "and"}


def rows(person):
    return s.read_json(s.DATA / s.check_person(person) / "applications.json", {})


def already(person, d, company, title, url, jid=None, mid=None):
    """(why this job must not be applied to again or None, a warning about the same company or None)."""
    mine, sites, warn = d["companies"], rows(person), None
    ours = lambda cid: firm(mine.get(cid, {}).get("name")) == firm(company)
    urls = {link(url), link(d["jobs"].get(jid, {}).get("apply_url"))} - {""}
    same = lambda i, j: i == jid or urls.intersection((link(j.get("url")), link(j.get("apply_url")))) or ours(j.get("company")) and role(j.get("title")) == role(title)
    for i, j in d["jobs"].items():
        site = sites.get(i, {}).get("status")
        if not same(i, j):
            if ours(j.get("company")) and j.get("status") in SENT:
                warn = f'you applied to {company} before, for {j["title"]}'
            continue
        if j.get("status") in SENT:
            return f'you already applied for this job{" on " + j["applied_at"][:10] if j.get("applied_at") else ""}', None
        if site in CLICKED:
            return "this application was already sent from here, or may have been", None
    for i, m in d["messages"].items():                      # applications sent by email
        c = d["contacts"].get(m["contact"], {})
        if i == mid or c.get("closed_reason") == "email bounced" or not m.get("application") or m["status"] not in ("sent", "sending", "approved", "unknown"):
            continue
        job, about = d["jobs"].get(m.get("job") or ""), role(m.get("subject"))
        if job and same(m["job"], job) or not job and ours(c.get("company")) and role(title) <= about:
            return f'you already applied for this job by email{" on " + m["sent_at"][:10] if m.get("sent_at") else ""}', None
        if ours(c.get("company")):
            warn = f'you already emailed {company} an application: "{m.get("subject") or ""}"'
    for r in s.inbox(person).values():                       # they said they applied themselves
        if r["status"] == "applied" and (link(r.get("url")) in urls or firm(r.get("company")) == firm(company) and role(r.get("title")) == role(title)):
            return "you said you already applied for this job", None
    return None, warn


class AlreadyApplied(s.Refused):
    pass


def check(person, d, jid):
    j = d["jobs"].get(jid)
    if not j:
        raise s.Refused("job not found")
    co = d["companies"][j["company"]]
    why = s.blocked(co)
    if why:
        raise s.Refused(why)
    why, warn = already(person, d, co["name"], j["title"], j["url"], jid)
    if why:
        raise AlreadyApplied(why)
    return warn


# ---------- one application ----------
def _save(person, all_rows, jid, **kw):
    all_rows[jid] = {**all_rows.get(jid, {}), **kw, "updated": s.stamp()}
    s.write_json(s.DATA / person / "applications.json", all_rows)
    return dict(all_rows[jid])


def update(person, jid, only=None, **kw):
    """Change one record. only: the statuses it may be in, otherwise nothing happens and None comes back."""
    with s.lock():
        r = rows(person)
        if jid not in r or only and r[jid]["status"] not in only:
            return None
        return _save(person, r, jid, **kw)


def request(person, jid):
    """Put a job in line for filling. Nothing is sent by this."""
    if not enabled(person):
        raise s.Refused("applying on the site is not switched on for you")
    with s.tx(person) as (d, log):
        warn, j, r = check(person, d, jid), d["jobs"].get(jid), rows(person)
        if not j["url"].startswith("https://") or s.host(j["url"]) in ("linkedin.com", "lnkd.in"):
            raise s.Refused("this job has no form link I can open. Apply from the original post")
        if not j.get("resume"):
            raise s.Refused("no resume is prepared for this job yet")
        if r.get(jid, {}).get("status") in OPEN:
            raise s.Refused("this form is already being filled")
        old = r.pop(jid, {})
        log("form_queued", job=jid)
        return _save(person, r, jid, status="queued", at=s.stamp(), given=old.get("given", {}), ok={}, warn=warn)


def fingerprint(where, fields, *files):
    return hashlib.sha256(json.dumps([where, [[f["key"], f["value"]] for f in fields], [hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p]]).encode()).hexdigest()[:12]


def answer(person, jid, key, value, fp=None):
    """The person's own answer to one question. '-' leaves it empty. A changed form needs a new approval."""
    with s.lock():
        r = rows(person)
        a = r.get(jid, {})
        if a.get("status") not in ("asking", "review"):
            raise s.Refused("this form isn't waiting for an answer")
        f = next((f for f in a.get("fields", []) if f["key"] == key), None)
        if not f or fp and fp != a["fp"]:
            raise s.Refused("that question is no longer on the form")
        if f["type"] == "file":
            raise s.Refused("a file can't be changed from here")
        value = "" if value.strip() == "-" else value.strip()
        if f.get("options") and value and f["type"] != "checks":
            hit = [o for o in f["options"] if s.plain(o) == s.plain(value)]
            if not hit:
                raise s.Refused("choose one of these: " + ", ".join(f["options"][:30]))
            value = hit[0]
        _save(person, r, jid, status="queued", given={**a.get("given", {}), key: value}, error=None, ok={k: v for k, v in a.get("ok", {}).items() if v == "next"})
        return f


def approve(person, jid, shown):
    with s.tx(person) as (d, log):
        r = rows(person)
        a = r.get(jid, {})
        if a.get("status") != "review":
            raise s.Refused({"applied": "already applied; it was not sent again", "submitting": "it is being sent right now", "approved": "you already approved it"}.get(a.get("status"), "this form isn't ready to approve"))
        if a["fp"] != shown:
            raise s.Refused("the answers changed since that message. Check the newest one")
        check(person, d, jid)
        log("form_approved", job=jid, kind=a["kind"])
        approved = _save(person, r, jid, status="approved", approved_at=s.stamp(), ok={**a.get("ok", {}), shown: a["kind"]}, error=None)
    import form_fill
    form_fill.remember(person, {f["label"]: f["value"] for f in a["fields"] if f["type"] not in ("tick", "file", "checks")
                               and f["value"] and f["value"] == a.get("given", {}).get(f["key"])})
    return approved


def claim(person, jid, fp):
    """Called right before the button is pressed. Written down first, so a crash can never lead to a second press."""
    with s.tx(person) as (d, log):
        r = rows(person)
        a = r.get(jid, {})
        if a.get("status") not in ("filling", "approved") or fp not in a.get("ok", {}) or not enabled(person):
            raise s.Refused("not approved")
        check(person, d, jid)
        log("form_pressed", job=jid, kind=a["ok"][fp])
        return _save(person, r, jid, status="submitting", pressed_at=s.stamp())


def applied(person, jid, by_person=False):
    with s.tx(person) as (d, log):
        r = rows(person)
        if r.get(jid, {}).get("status") not in (("unknown",) if by_person else ("submitting",)):
            raise s.Refused("nothing was sent for this job")
        d["jobs"][jid].update(status="applied", applied_at=s.stamp())
        log("job", job=jid, status="applied", on_site=True)
        return _save(person, r, jid, status="applied", given={}, error=None)


def not_sent(person, jid):
    """The person looked and says it did not arrive."""
    if not update(person, jid, ("unknown",), status="cancelled", ok={}):
        raise s.Refused("this was already handled")
    return request(person, jid)


def cancel(person, jid):
    if not update(person, jid, ("queued", "asking", "review", "approved", "filling", "person", "failed"), status="cancelled", ok={}):
        raise s.Refused("too late to stop this one")


def alive(person, yes=True):
    """The browser process says it is still there."""
    path = s.DATA / person / "applying.json"
    if yes:
        s.write_json(path, {"at": s.stamp()})
    else:
        path.unlink(missing_ok=True)


def running(person):
    at = s.read_json(s.DATA / person / "applying.json", {}).get("at")
    return bool(at) and (s.now() - s.parse(at)).total_seconds() < SLOW


def tidy(person):
    """Called when no browser is running. After a crash or a restart: a pressed button becomes 'not sure', anything earlier can be tried again."""
    for jid, a in rows(person).items():
        if a["status"] in BUSY:
            sent = a["status"] == "submitting"
            update(person, jid, (a["status"],), status="unknown" if sent else "failed", error="the browser stopped" + (" right after pressing the button" if sent else ""))


def ready_jobs(person):
    """Prepared jobs with a form link that were not applied to: [(id, title, company)]."""
    d, out, r = s.load(person), [], rows(person)
    for jid, j in d["jobs"].items():
        name = d["companies"][j["company"]]["name"]
        if j.get("status") == "wanted" and j.get("resume") and j["url"].startswith("https://") and s.host(j["url"]) not in ("linkedin.com", "lnkd.in") \
                and r.get(jid, {}).get("status") not in OPEN and not already(person, d, name, j["title"], j["url"], jid)[0]:
            out.append((jid, j["title"], name))
    return out
