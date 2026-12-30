"""Shared data layer. Every write to data/ goes through here (one lock, atomic files)."""
import contextlib, hashlib, json, os, re, sys, time, uuid
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

CODE = Path(__file__).resolve().parents[2]
POINTER = Path.home() / ".jobhunt"      # says where the project is, for a copy of the skill installed on its own


def is_project(p):
    return all((p / x).is_file() for x in ("AGENTS.md", "job-hunt/scripts/store.py", "max-resume/SKILL.md"))


def find_root():
    """The folder with everyone's data. None when only the skill folder was installed and there is no project yet."""
    if os.environ.get("JOBHUNT_HOME"):
        return Path(os.environ["JOBHUNT_HOME"]).resolve()
    here, places = Path.cwd(), [CODE]
    places += [x for p in (here, *here.parents) for x in (p, p / "JobHunt")]
    with contextlib.suppress(OSError, UnicodeError):
        places.append(Path(POINTER.read_text(encoding="utf-8").strip()))
    return next((p for p in places if is_project(p)), None)


ROOT = find_root()
READY = ROOT is not None
ROOT = ROOT or CODE
PART = ("only the job-hunt skill folder is installed, and it needs the whole JobHunt project. "
        f'Run: python "{Path(__file__).resolve().with_name("setup.py")}" install')
if not READY and Path(sys.argv[0]).name != "setup.py":
    sys.exit("REFUSED: " + PART)              # otherwise personal data would be saved inside the AI tool's skills folder
DATA, PRIVATE = ROOT / "data", ROOT / "private"
FOLLOWUP_DAYS = [3, 7]          # days after the first message
OPEN = ("draft", "approved", "sending", "manual", "unknown")   # not finished yet
STALE_DAYS = 7                 # a connection request with no answer
BANNED = ["i hope this email finds you", "i hope this message finds you", "i am writing to express",
          "passionate about", "esteemed", "leverage my", "perfect fit", "cutting-edge", "dear sir",
          "just checking in", "just following up", "bumping this", "game-changer", "synergy"]


class Refused(Exception):
    """A rule blocked the action; the text explains why."""


def now():
    return datetime.now().astimezone()


def stamp(t=None):
    return (t or now()).isoformat(timespec="seconds")


def parse(s):
    return datetime.fromisoformat(s)


def read_json(path, default):
    for attempt in range(20):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
        except PermissionError:      # Windows: file is being replaced right now
            time.sleep(0.05)
    raise PermissionError(path)


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex[:6] + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    for attempt in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)
    raise PermissionError(path)


@contextlib.contextmanager
def lock():
    path = DATA / ".lock"
    DATA.mkdir(parents=True, exist_ok=True)
    end = time.time() + 20
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - path.stat().st_mtime > 60:   # left by a crash
                    path.unlink()
                    continue
            except OSError:
                pass
            if time.time() > end:
                raise TimeoutError("data is locked by another job-hunt process")
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            path.unlink()


def people():
    return sorted(p.name for p in DATA.iterdir() if (p / "profile.json").exists()) if DATA.exists() else []


def check_person(person):
    if person not in people():
        raise Refused(f"Unknown person '{person}'. Known: {', '.join(people()) or 'none'}")
    return person


def load(person):
    d = read_json(DATA / check_person(person) / "pipeline.json", {})
    for key in ("companies", "contacts", "messages", "jobs", "experiments", "learnings"):
        d.setdefault(key, {})
    return d


def profile(person):
    return read_json(DATA / check_person(person) / "profile.json", {})


def config():
    return read_json(PRIVATE / "config.json", {})


@contextlib.contextmanager
def tx(person):
    """with tx('asha') as (d, log): change d, call log('event', key=value)."""
    with lock():
        d, events = load(person), []
        yield d, lambda event, **kw: events.append({"at": stamp(), "event": event, **kw})
        write_json(DATA / person / "pipeline.json", d)
        if events:
            path = DATA / person / "activity.json"
            write_json(path, read_json(path, []) + events)


# ---------- shared posts ----------
def inbox(person):
    return read_json(DATA / check_person(person) / "inbox.json", {})


def inbox_update(person, iid, **changes):
    with lock():
        rows = inbox(person)
        if iid not in rows:
            raise Refused("shared post not found")
        rows[iid].update(changes, updated=stamp())
        write_json(DATA / person / "inbox.json", rows)
        return dict(rows[iid])


def inbox_add(person, text, images, status="new", group=None, **extra):
    """images: [(suffix, bytes)]. Pictures of one Telegram album join the same post."""
    folder, names = DATA / check_person(person) / "inbox", []
    for suffix, blob in images:
        if suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            raise Refused("send a PNG, JPG or WEBP picture")
        folder.mkdir(parents=True, exist_ok=True)
        names.append(new_id("i") + suffix.lower())
        (folder / names[-1]).write_bytes(blob)
    with lock():
        rows = inbox(person)
        iid = next((i for i, r in rows.items() if group and r.get("group") == group and r["status"] == "new"), None) or new_id("x")
        old = rows.get(iid, {"at": stamp(), "status": status, "group": group, "images": [], "text": "", **extra})
        old["images"] += names
        old["text"] = (old["text"] + "\n" + text).strip()
        old["updated"] = stamp()
        rows[iid] = old
        write_json(DATA / person / "inbox.json", rows)
        return iid


def new_id(prefix):
    return prefix + uuid.uuid4().hex[:8]


# ---------- identity and guards ----------
def norm_link(u):
    p = urlparse((u or "").strip().lower())
    name = p.netloc.removeprefix("www.").split(":")[0]
    name = "linkedin.com" if name.endswith(".linkedin.com") else name      # in.linkedin.com is the same site
    return name + p.path.rstrip("/") if name else ""


def linkedin_url(u):
    """Clean personal-profile link. Anything else is refused, so nothing else can ever be opened."""
    m = re.fullmatch(r"https://(?:[a-z]{2,3}\.)?linkedin\.com/in/([\w%.-]+)/?(?:[?#]\S*)?", (u or "").strip(), re.I)
    if not m:
        raise Refused("linkedin must be a personal profile link: https://www.linkedin.com/in/<name>")
    return f"https://www.linkedin.com/in/{m[1]}"


def host(u):
    return norm_link(u).split("/")[0]


def plain(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def dnc():
    return read_json(DATA / "do_not_contact.json", [])


def blocked(company, contact=None):
    """Reason this company or contact must not be contacted, or None."""
    contact = contact or {}
    email = (contact.get("email") or "").lower()
    domains = [x for x in (host(company.get("website")), email.split("@")[-1] if email else "") if x]
    for e in dnc():
        v, kind = e["value"].lower(), e["kind"]
        hit = (kind == "domain" and any(x == v or x.endswith("." + v) for x in domains)
               or kind == "company" and plain(v) == plain(company.get("name"))
               or kind == "email" and v == email
               or kind == "linkedin" and norm_link(v) and norm_link(v) == norm_link(contact.get("linkedin")))
        if hit:
            return f"on the do-not-contact list ({e['value']}: {e.get('reason', 'no reason given')})"
    return None


def add_dnc(kind, value, reason):
    with lock():
        rows = dnc()
        if value and not any(r["kind"] == kind and r["value"].lower() == value.lower() for r in rows):
            write_json(DATA / "do_not_contact.json",
                       rows + [{"kind": kind, "value": value, "reason": reason, "at": stamp()}])


def same_contact(a, b):
    return bool(a.get("email") and a["email"].lower() == (b.get("email") or "").lower()
                or norm_link(a.get("linkedin")) and norm_link(a.get("linkedin")) == norm_link(b.get("linkedin")))


def claimed_by_other(person, contact):
    """Name of another person who has messaged this contact, or has a message under way."""
    for other in people():
        if other == person:
            continue
        d = load(other)
        for cid, c in d["contacts"].items():
            if same_contact(contact, c) and any(m["contact"] == cid and m["status"] in OPEN + ("sent", "waiting")
                                                for m in d["messages"].values()):
                return other
    return None


def attachment(m):
    """Resolved attachment path, limited to this person's data folder, or None."""
    if not m.get("attachment"):
        return None
    p = (ROOT / m["attachment"]).resolve()
    if not p.is_file() or not p.is_relative_to(DATA.resolve()) or p.suffix.lower() != ".pdf":
        raise Refused("attachment must be an existing PDF inside data/")
    return p


def digest(m, contact):
    """Fingerprint of exactly what would go out, and to whom. Approval is tied to this."""
    h = hashlib.sha256(json.dumps([m["channel"], m.get("subject") or "", m["body"],
                                   contact.get("email") or "", contact.get("linkedin") or ""]).encode())
    p = attachment(m)
    if p:
        h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()[:16]


def private_terms(person, text):
    """Words this person's profile says must never appear, such as a client's name."""
    return [x for x in profile(person).get("rules", {}).get("forbiddenTerms", [])
            if re.search(rf"(?<!\w){re.escape(x)}(?!\w)", text, re.I)]


def lint(m, person, allow_gap=False):
    """Problems that block a draft."""
    body, subject, out = m.get("body") or "", m.get("subject") or "", []
    limit = {"connect": 40, "first": 120, "followup": 80, "reply": 220}[m["kind"]] if not m.get("application") else 200
    if m["kind"] == "connect" and len(body) > 200:
        out.append(f"{len(body)} characters, a connection note is limited to 200")
    if not body.strip() and m["kind"] != "connect":
        out.append("body is empty")
    if len(body.split()) > limit:
        out.append(f"{len(body.split())} words, limit is {limit} for a {m['kind']}")
    if len(body) > 3000:
        out.append("body is longer than 3000 characters")
    check = re.sub(r"\[[^\[\]\n]+\]", "", body) if allow_gap and m["kind"] == "reply" else body
    if re.search(r"\[[^\]]*\]|\{\{|<name>|lorem ipsum", check + subject, re.I):
        out.append("contains a [placeholder]")
    out += [f'"{x}" must never be mentioned' for x in private_terms(person, f"{subject} {body}")]
    out += [f'stock phrase: "{b}"' for b in BANNED if b in (body + " " + subject).lower()]
    if m["channel"] == "email" and m["kind"] == "first" and not subject.strip():
        out.append("email needs a subject")
    if "\n" in subject or "\r" in subject or len(subject) > 90:
        out.append("subject must be one line, 90 characters at most")
    return out


def sent_to(d, cid, kinds=("first", "followup")):
    return sorted((m for m in d["messages"].values()
                   if m["contact"] == cid and m["status"] == "sent" and m["kind"] in kinds),
                  key=lambda m: parse(m["sent_at"]))


def may_message(person, d, m, waiting=False):
    """Raise Refused if this message must not go out now. Used at drafting, approval and sending."""
    c = d["contacts"][m["contact"]]
    why = blocked(d["companies"][c["company"]], c)
    if why:
        raise Refused(why)
    other = None if m.get("application") else claimed_by_other(person, c)     # both may apply for one job
    if other:
        raise Refused(f"{other} is already in touch with this contact")
    if m.get("application"):
        import apply
        job = d["jobs"].get(m.get("job") or "", {})
        mid = next((i for i, x in d["messages"].items() if x is m), None)
        why = job and apply.already(person, d, d["companies"][c["company"]]["name"], job.get("title"), job.get("url"), m["job"], mid)[0]
        if why:
            raise Refused(why)
    if m["kind"] == "reply":
        if c.get("stage") == "closed":
            raise Refused("this conversation is closed. Tap /next for other drafts")
        if not c.get("replied_at"):
            raise Refused("a 'reply' needs the contact to have replied first")
        return
    if c.get("replied_at"):
        raise Refused("this contact already replied; write a 'reply' instead")
    if c.get("stage") == "closed":
        raise Refused("this contact is closed")
    if m["kind"] == "connect":
        if c.get("accepted_at"):
            raise Refused("already connected")
        if any(x is not m and x["contact"] == m["contact"] and x["kind"] == "connect" and x["status"] == "sent"
               for x in d["messages"].values()):
            raise Refused("a connection request was already sent")
        return
    if m["channel"] == "linkedin" and not c.get("accepted_at") and not waiting:
        raise Refused("they have not accepted the connection request yet")
    sent = sent_to(d, m["contact"])
    if m["kind"] == "first" and sent:
        raise Refused("this contact already got a first message")
    if m["kind"] == "followup":
        if not sent:
            raise Refused("no first message has been sent yet")
        if len(sent) > len(FOLLOWUP_DAYS):
            raise Refused("both follow-ups were already sent")


# ---------- views ----------
def followups_due(d, at=None):
    at, rows = at or now(), []
    for cid, c in d["contacts"].items():
        if c.get("replied_at") or c.get("stage") == "closed":
            continue
        sent = sent_to(d, cid)
        if not sent or len(sent) > len(FOLLOWUP_DAYS):
            continue
        due = max(parse(sent[0]["sent_at"]) + timedelta(days=FOLLOWUP_DAYS[len(sent) - 1]),
                  parse(sent[-1]["sent_at"]) + timedelta(days=FOLLOWUP_DAYS[0]))
        rows.append({"contact": cid, "name": c["name"], "company": d["companies"][c["company"]]["name"],
                     "number": len(sent), "due": stamp(due), "is_due": due <= at,
                     "drafted": any(m["contact"] == cid and m["status"] in OPEN for m in d["messages"].values())})
    return sorted(rows, key=lambda r: parse(r["due"]))


def requests(d):
    """Connection requests that were sent: contact id -> time."""
    return {m["contact"]: parse(m["sent_at"]) for m in d["messages"].values()
            if m["kind"] == "connect" and m["status"] == "sent"}


def stale_requests(d):
    old = now() - timedelta(days=STALE_DAYS)
    return [i for i, t in requests(d).items() if t < old and not d["contacts"][i].get("accepted_at")
            and d["contacts"][i].get("stage") == "requested"]


def connects_left(d):
    limit = min(int(config().get("daily_connects", 10)), 15)       # 15 is a hard ceiling
    today = now().date()
    return limit - sum(m["kind"] == "connect" and m["status"] in ("manual", "sent")
                       and parse(m["approved_at"]).astimezone().date() == today for m in d["messages"].values())


def stats(d):
    asked = requests(d)
    accepted = sum(bool(d["contacts"][i].get("accepted_at")) for i in asked)
    contacted = {m["contact"] for m in d["messages"].values() if m["status"] == "sent" and m["kind"] == "first"}
    replied = {i for i in contacted if d["contacts"][i].get("replied_at")}
    week = now() - timedelta(days=7)
    ever = lambda x, stages: {x.get("stage"), x.get("status"), *x.get("stage_dates", {})} & set(stages)      # still counts after a later no
    n = lambda stages: sum(bool(ever(x, stages)) for x in [*d["contacts"].values(), *d["jobs"].values()])
    return {"requests": len(asked), "accepted": accepted,
            "acceptance_rate": round(100 * accepted / len(asked)) if asked else None, "companies": len(d["companies"]), "contacted": len(contacted), "replied": len(replied),
            "reply_rate": round(100 * len(replied) / len(contacted)) if contacted else None,
            "sent_this_week": sum(m["status"] == "sent" and parse(m["sent_at"]) > week for m in d["messages"].values()),
            "waiting_approval": sum(m["status"] == "draft" for m in d["messages"].values()),
            "applied": sum(j.get("status") in ("applied", "interview", "offer", "rejected") for j in d["jobs"].values()),
            "interviews": n(("interview", "offer")), "offers": n(("offer",)),
            "followups_due": sum(r["is_due"] and not r["drafted"] for r in followups_due(d))}


# ---------- actions shared by the CLI and the bot ----------
def _draft(d, mid):
    m = d["messages"].get(mid)
    if not m:
        raise Refused("message not found")
    return m


def approve(person, mid, shown, undo_seconds=60):
    with tx(person) as (d, log):
        m = _draft(d, mid)
        if m["status"] != "draft":
            raise Refused(f"already {m['status']}")
        fp = digest(m, d["contacts"][m["contact"]])
        if fp != shown:
            raise Refused("the text changed since this card was shown; open the new card with /next")
        problems = lint(m, person)
        if m["kind"] == "reply" and "contains a [placeholder]" in problems:
            raise Refused("tap Edit and fill in the part in brackets first")
        if problems:
            raise Refused("; ".join(problems))
        may_message(person, d, m)
        if m["kind"] == "connect" and connects_left(d) <= 0:
            raise Refused("today's limit for connection requests is reached; approve it tomorrow")
        m.update(status="approved" if m["channel"] == "email" else "manual", approved_hash=fp,
                 approved_at=stamp(), send_after=stamp(now() + timedelta(seconds=undo_seconds)))
        log("approved", message=mid)
        return dict(m)


def undo(person, mid):
    with tx(person) as (d, log):
        m = _draft(d, mid)
        if m["status"] not in ("approved", "manual"):
            raise Refused(f"too late, it is already {m['status']}")
        m.update(status="draft", approved_hash=None, card_sent=False)
        log("undone", message=mid)


def skip(person, mid):
    with tx(person) as (d, log):
        m = _draft(d, mid)
        if m["status"] not in ("draft", "approved", "manual", "tested", "failed"):
            raise Refused(f"it is already {m['status']}")
        m["status"] = "skipped"
        if m["kind"] == "connect":
            for x in d["messages"].values():
                if x["contact"] == m["contact"] and x["status"] == "waiting":
                    x["status"] = "skipped"
        log("skipped", message=mid)


def edit(person, mid, body):
    with tx(person) as (d, log):
        m = _draft(d, mid)
        if m["status"] != "draft":
            raise Refused(f"it is already {m['status']}")
        problems = lint({**m, "body": body}, person)
        if problems:
            raise Refused("; ".join(problems))
        m.update(body=body, card_sent=False, edited_by_person=True)
        log("edited", message=mid)


def mark_sent(person, mid, message_id=None):
    """The person sent it by hand, or the mailer delivered it."""
    with tx(person) as (d, log):
        m = _draft(d, mid)
        if m["status"] not in ("manual", "sending", "unknown"):
            raise Refused(f"it is {m['status']}, not waiting to be sent")
        m.update(status="sent", sent_at=stamp(), message_id=message_id)
        c = d["contacts"][m["contact"]]
        if m["kind"] == "connect" and c.get("stage", "new") == "new":
            c["stage"] = "requested"
        elif m["kind"] == "first" and c.get("stage", "new") in ("new", "requested", "accepted"):
            c["stage"] = "contacted"
        job = d["jobs"].get(m.get("job"))
        if job and job["status"] in ("found", "wanted"):
            job.update(status="applied", applied_at=stamp())
        log("sent", message=mid, contact=m["contact"], channel=m["channel"])


def record_sent(person, seen):
    """Emails found in the Sent folder that this system did not send: [(when, contact, message id, subject, body)]."""
    out = []
    with tx(person) as (d, log):
        for at, cid, message_id, subject, body in seen:
            c, mine = d["contacts"].get(cid), [m for m in d["messages"].values() if m["contact"] == cid and m["channel"] == "email"]
            if not c or any(m.get("message_id") == message_id or m["status"] == "sending" for m in mine):
                continue
            lost = next((m for m in mine if m["status"] == "unknown" and (m.get("subject") or "") == subject), None)
            if lost:                                      # our own email, when the connection dropped while sending
                lost.update(status="sent", sent_at=stamp(at), message_id=message_id, error=None)
            else:
                kind = "reply" if c.get("replied_at") else "followup" if sent_to(d, cid) else "first"
                if kind == "reply" and at >= parse(c["replied_at"]):
                    c.pop("last_reply", None)
                    c.pop("reply_on_card", None)
                for m in mine:
                    if m["status"] in ("draft", "approved") and m["kind"] == kind:
                        m.update(status="skipped", error="you emailed them yourself")
                d["messages"][new_id("m")] = {"kind": kind, "channel": "email", "subject": subject, "body": body, "contact": cid, "status": "sent",
                                              "created": stamp(at), "sent_at": stamp(at), "message_id": message_id, "by_hand": True}
            if c.get("stage", "new") in ("new", "requested", "accepted"):
                c["stage"] = "contacted"
            log("sent", contact=cid, channel="email", by_hand=not lost)
            out.append(cid)
    return list(dict.fromkeys(out))


def accept(person, cid):
    """They accepted the request. Releases the prepared message as a draft; it still needs approval."""
    with tx(person) as (d, log):
        c = d["contacts"].get(cid)
        if not c:
            raise Refused("contact not found")
        if c.get("accepted_at"):
            return []
        if cid not in requests(d):
            raise Refused("no connection request is recorded as sent; tap Sent first")
        if c.get("stage") == "closed":
            raise Refused("this contact is closed")
        c["accepted_at"] = stamp()
        if c.get("stage") == "requested":
            c["stage"] = "accepted"
        ready = [i for i, m in d["messages"].items() if m["contact"] == cid and m["status"] == "waiting"]
        for i in ready:
            d["messages"][i].update(status="draft", card_sent=False)
        log("accepted", contact=cid)
        return ready


def tell_ai(person, ident, text):
    """A request from the person to the AI about a contact or job. It is never part of a message."""
    text = " ".join(str(text).split())
    if not 3 <= len(text) <= 1000:
        raise Refused("write between 3 and 1000 characters")
    with tx(person) as (d, log):
        x = d["contacts"].get(ident) or d["jobs"].get(ident)
        if not x:
            raise Refused("contact or job not found")
        x.setdefault("asks", []).append({"at": stamp(), "text": text, "done": False})


def asks(d):
    """Requests the AI hasn't handled yet."""
    return [{"id": i, "about": x.get("name") or x["title"], "company": d["companies"][x["company"]]["name"], "request": a["text"]}
            for i, x in [*d["contacts"].items(), *d["jobs"].items()] for a in x.get("asks", []) if not a["done"]]


def asks_done(person, ident):
    with tx(person) as (d, log):
        for a in (d["contacts"].get(ident) or d["jobs"].get(ident) or {}).get("asks", []):
            a["done"] = True


def set_stage(person, cid, stage):
    with tx(person) as (d, log):
        record_stage(d, log, cid, stage)


def record_stage(d, log, cid, stage):
    if stage not in ("replied", "interview", "offer", "closed"):
        raise Refused("stage must be replied, interview, offer or closed")
    c = d["contacts"].get(cid)
    if not c:
        raise Refused("contact not found")
    c["stage"] = stage
    if stage != "replied":
        c.pop("last_reply", None)
        c.pop("reply_on_card", None)
    c.setdefault("stage_dates", {}).setdefault(stage, stamp())
    if stage != "closed" and not c.get("replied_at"):
        c["replied_at"] = stamp()
    for m in d["messages"].values():       # stop anything written before this news
        if m["contact"] == cid and m["status"] in ("draft", "approved", "manual", "waiting") and (m["kind"] != "reply" or stage == "closed"):
            m["status"] = "skipped"
    log("stage", contact=cid, stage=stage)


def never(person, mid):
    d = load(person)
    c = d["contacts"][_draft(d, mid)["contact"]]
    for kind in ("email", "linkedin"):
        if c.get(kind):
            add_dnc(kind, c[kind], f"chosen by {person}")
    set_stage(person, _draft(d, mid)["contact"], "closed")
