"""What works: one A/B test at a time, clues from past messages, weekly numbers and a list of lessons.

A test compares two ways of writing one kind of message. Each new contact is given a side at random before
the message is written, so the comparison is fair. Only messages old enough to have had an answer count."""
import math, random, re
from datetime import timedelta
import store as s

WINDOW = {"connect": 7, "first": 10}      # days to wait before a message counts as unanswered
TARGET = 30                               # finished messages per side before a result is given
SURE = 0.975
TESTS = {
    "ask": {"kind": "first", "name": "How to end the first message", "a": "An easy question about their problem",
            "b": "Ask for a 15-minute call"},
    "opening": {"kind": "first", "name": "How to open the first message", "a": "Start with a detail about their product",
                "b": "Start with your closest proof"},
    "length": {"kind": "first", "name": "Length of the first message", "a": "Short: 45 words at most", "b": "Fuller: 60 to 100 words"},
    "note": {"kind": "connect", "name": "Note on the connection request", "a": "Send a personal note", "b": "Send no note",
             "warn": "Free LinkedIn accounts only get a few notes a month, so this test suits Premium."},
}


def running(d, kind=None):
    return next(((i, e) for i, e in d["experiments"].items() if e["status"] == "running" and kind in (None, e["kind"])), (None, None))


def keys(contact):
    return [k for k in (s.norm_link(contact.get("linkedin")), (contact.get("email") or "").lower()) if k]


def start(person, key):
    if key not in TESTS:
        raise s.Refused(f"tests are: {', '.join(TESTS)}")
    with s.tx(person) as (d, log):
        if running(d)[0]:
            raise s.Refused("one test at a time: stop the running one first")
        eid = s.new_id("t")
        d["experiments"][eid] = {**TESTS[key], "key": key, "status": "running", "started": s.stamp(), "target": TARGET, "sides": {}}
        log("test_started", test=eid)
        return eid


def side(person, kind, address):
    """Which way to write to this contact. The same contact always gets the same side."""
    with s.tx(person) as (d, log):
        eid, e = running(d, kind)
        if not e:
            return {"test": None, "write": "no test is running for this kind of message; write normally"}
        ks = keys({"email": address} if "@" in address and "/" not in address else {"linkedin": s.linkedin_url(address)})
        known = next((c for c in d["contacts"].values() if set(keys(c)) & set(ks)), None)
        ks = sorted(set(ks) | set(keys(known or {})))
        got = next((e["sides"][k] for k in ks if k in e["sides"]), None)
        if not got:
            if not e.get("block"):                          # shuffled groups of four keep the sides even
                e["block"] = random.sample("aabb", 4)
            got = e["block"].pop()
        for k in ks:
            e["sides"][k] = got
        return {"test": e["name"], "side": got, "write": e[got], "keep_the_same": "everything else"}


def tag(d, contact, m):
    """Called for every new draft: fields to store on the message, or Refused if it ignores the running test."""
    eid, e = running(d, m["kind"])
    if not e or m.get("application"):
        return {}
    got = next((e["sides"][k] for k in keys(contact) if k in e["sides"]), None)
    if not got:
        raise s.Refused(f'an A/B test is running ({e["name"]}). First run: jh.py side <person> {m["kind"]} <their linkedin or email>')
    n = len(m["body"].split())
    if e["key"] == "note" and bool(n) != (got == "a") or e["key"] == "length" and not (n <= 45 if got == "a" else 60 <= n <= 100):
        raise s.Refused(f'this contact is on side {got.upper()} of the test: "{e[got]}"')
    return {"test": eid, "side": got}


def chance_b(ha, na, hb, nb):
    """Chance that B's true rate is higher than A's, given hits and totals (even starting odds)."""
    a1, b1, a2, b2 = ha + 1, na - ha + 1, hb + 1, nb - hb + 1
    beta = lambda x, y: math.lgamma(x) + math.lgamma(y) - math.lgamma(x + y)
    return sum(math.exp(beta(a1 + i, b1 + b2) - math.log(b2 + i) - beta(1 + i, b2) - beta(a1, b1)) for i in range(a2))


def outcome(d, m, at=None):
    """True: they answered in time. False: time ran out. None: too early to say."""
    c, sent = d["contacts"][m["contact"]], s.parse(m["sent_at"])
    end = sent + timedelta(days=WINDOW[m["kind"]])
    if (at or s.now()) < end:
        return None                                         # early yeses wait too, or fast answers would look better
    got = c.get("accepted_at" if m["kind"] == "connect" else "replied_at")
    return bool(got) and sent <= s.parse(got) <= end


def result(d, eid):
    e, out = d["experiments"][eid], {}
    for x in "ab":
        rows = [m for m in d["messages"].values() if m.get("test") == eid and m.get("side") == x and m["status"] == "sent"]
        rows.sort(key=lambda m: s.parse(m["sent_at"]))
        done = [r for r in (outcome(d, m) for m in rows if not m.get("note_dropped")) if r is not None][:e["target"]]     # first 30 only, so a result never flips
        out[x] = {"label": e[x], "sent": len(rows), "done": len(done), "yes": sum(done), "off_plan": sum(bool(m.get("note_dropped")) for m in rows)}
    a, b = out["a"], out["b"]
    verdict = "early"
    if min(a["done"], b["done"]) >= e["target"]:            # no peeking: silent until both sides are full
        p = chance_b(a["yes"], a["done"], b["yes"], b["done"])
        verdict = "b" if p >= SURE else "a" if p <= 1 - SURE else "same"
    return {"id": eid, **{k: e.get(k) for k in ("key", "kind", "name", "status", "started", "stopped", "target", "warn")}, "a": a, "b": b,
            "verdict": e.get("verdict") or verdict}


def words(r):
    n = lambda x: f'{r[x]["yes"]} of {r[x]["done"]}'
    score = f'"{r["a"]["label"]}" {n("a")}, "{r["b"]["label"]}" {n("b")}'
    if r["verdict"] in ("a", "b"):
        return f'{r["name"]}: "{r[r["verdict"]]["label"]}" worked better ({score}). Use it from now on.'
    return f'{r["name"]}: {"no clear difference" if r["verdict"] == "same" else "stopped before there was enough data"} ({score}).'


def stop(person):
    with s.tx(person) as (d, log):
        eid, e = running(d)
        if not e:
            raise s.Refused("no test is running")
        r = result(d, eid)
        e.update(status="stopped", stopped=s.stamp(), verdict=r["verdict"], final=[r["a"], r["b"]])
        d["learnings"][s.new_id("l")] = {"at": s.stamp(), "text": words(r), "source": "A/B test"}
        log("test_stopped", test=eid)
        return words(r)


def learned(person, text, source="you"):
    text = " ".join(str(text).split())
    if not 3 <= len(text) <= 500:
        raise s.Refused("write between 3 and 500 characters")
    with s.tx(person) as (d, log):
        lid = s.new_id("l")
        d["learnings"][lid] = {"at": s.stamp(), "text": text, "source": source}
        log("learned", learning=lid)
        return lid


def who(role):
    r = (role or "").lower()
    if re.search(r"founder|\bce?o\b|\bcto\b|chief|president", r):
        return "Founder or executive"
    return "Recruiter or HR" if re.search(r"recruit|talent|\bhr\b|people|hiring team", r) else "Engineer, manager or team"


def clues(d):
    """Answer counts by group. Not a fair test: the groups differ in other ways too."""
    out = []
    for kind, title in (("first", "First messages answered"), ("connect", "Requests accepted")):
        rows = [(m, outcome(d, m)) for m in d["messages"].values() if m["kind"] == kind and m["status"] == "sent"]
        rows = [(m, r) for m, r in rows if r is not None]
        co = lambda m: d["contacts"][m["contact"]]
        fit = lambda m: d["companies"][co(m)["company"]]["fit"]
        cuts = [("Who", lambda m: who(co(m)["role"])), ("Company fit", lambda m: "80 or more" if fit(m) >= 80 else "60 to 79" if fit(m) >= 60 else "Under 60")]
        cuts += [("Channel", lambda m: {"email": "Email", "linkedin": "LinkedIn"}[m["channel"]]), ("Proof used", lambda m: m.get("proof") or "None")] if kind == "first" \
            else [("Note", lambda m: "With a note" if m["body"] and not m.get("note_dropped") else "No note")]
        for name, f in cuts:
            groups = {}
            for m, r in rows:
                g = groups.setdefault(f(m), [0, 0]); g[0] += r; g[1] += 1
            out += [{"about": title, "cut": name, "group": g, "yes": y, "n": n} for g, (y, n) in sorted(groups.items(), key=lambda x: -x[1][1])]
    return out


def weeks(d, count=6):
    monday = (s.now() - timedelta(days=s.now().weekday())).date()
    out = []
    for i in range(count):
        a = monday - timedelta(days=7 * i)
        hit = lambda t: bool(t) and a <= s.parse(t).astimezone().date() < a + timedelta(days=7)
        sent = lambda kind: sum(m["kind"] == kind and m["status"] == "sent" and hit(m["sent_at"]) for m in d["messages"].values())
        c = d["contacts"].values()
        out.append({"from": a.isoformat(), "requests": sent("connect"), "accepted": sum(hit(x.get("accepted_at")) for x in c), "messages": sent("first"),
                    "replies": sum(hit(x.get("replied_at")) for x in c), "applied": sum(hit(j.get("applied_at")) for j in d["jobs"].values()),
                    "interviews": sum(hit((x.get("stage_dates") or {}).get("interview")) for x in [*c, *d["jobs"].values()])})
    return out


def focus(st):
    """The one thing to work on now. The cut-offs are rules of thumb, not measured facts."""
    if st["offers"]:
        return "You have an offer", "Compare it with what you want before you answer."
    if st["requests"] >= 30 and st["acceptance_rate"] < 25:
        return "Few people accept your requests", "Improve your LinkedIn headline and photo, or choose people closer to your work."
    if st["contacted"] < 30:
        return "Send more before changing anything", f'{st["contacted"]} of 30 first messages sent. Below 30, a good or bad week is mostly luck.'
    if st["reply_rate"] < 10:
        return "Few people answer your messages", "Run a test on the opening or the ending, one change at a time."
    if not st["interviews"]:
        return "Chats aren't turning into interviews", "Make a clearer ask, or pick roles closer to your experience."
    return "Interviews are happening", "Write down every question you were asked and practise the round that goes worst."


def view(d):
    st = s.stats(d)
    head, text = focus(st)
    tests = sorted((result(d, i) for i in d["experiments"]), key=lambda r: r["started"], reverse=True)
    return {"focus": {"head": head, "text": text}, "tests": tests, "choices": [{"key": k, **t} for k, t in TESTS.items()], "clues": clues(d),
            "weeks": weeks(d), "lessons": sorted(d["learnings"].values(), key=lambda x: x["at"], reverse=True)}
