"""Command line for the AI and for people. Examples:
  python jh.py today asha
  python jh.py add asha bundle.json      company + contacts + first messages + jobs
  python jh.py draft asha message.json   a follow-up or reply to an existing contact
  python jh.py show|due|stats asha
  python jh.py stage asha <contact> accepted|replied|interview|offer|closed
  python jh.py job asha <job> applied|interview|offer|rejected|skipped
  python jh.py resume asha <job> <pdf>    attach a tailored resume to a job; Fill the form uses it
python jh.py resume asha <job> <pdf> own   the person made this PDF themselves
  python jh.py cover asha <job> <text file>   make a cover letter PDF for forms that need one
  python jh.py requeue asha <message>    tested/failed message becomes a draft again
  python jh.py resolve asha <message> sent|notsent    after checking the Sent folder
  python jh.py side asha first|connect <linkedin or email>   how to write to them while an A/B test runs
  python jh.py done asha <contact or job>   you handled what the person asked about them
  python jh.py test asha list|start <name>|stop
  python jh.py learned asha "<one lesson, with its evidence>"
  python jh.py block company|domain|email|linkedin <value> <reason>
"""
import json, sys
from pathlib import Path
import learn, resume, run, store as s


def need(obj, keys, what):
    missing = [k for k in keys if obj.get(k) in (None, "", [])]
    if missing:
        raise s.Refused(f"{what} is missing: {', '.join(missing)}")


def is_url(u):
    return str(u).startswith(("https://", "http://"))


def is_source(person, u):
    """A web address, or a post the person shared (inbox:<id>)."""
    return is_url(u) or str(u).startswith("inbox:") and str(u)[6:] in s.inbox(person)


def proofs(person):
    p = s.profile(person)
    return {x["slug"] for x in p.get("projects", [])} | {x["company"] for x in p.get("experience", [])}


def make_message(person, d, cid, m, allow_gap=False):
    c = d["contacts"][cid]
    need(m, ["kind", "channel"] + (["body"] if m.get("kind") != "connect" else []), "message")
    m = {**m, "body": m.get("body") or ""}
    if m["kind"] not in ("connect", "first", "followup", "reply") or m["channel"] not in ("email", "linkedin"):
        raise s.Refused("kind is connect/first/followup/reply; channel is email/linkedin")
    if m["kind"] == "connect" and m["channel"] != "linkedin":
        raise s.Refused("a connection request is LinkedIn only")
    if not c.get(m["channel"]):
        raise s.Refused(f'{c["name"]} has no {m["channel"]}')
    if m["kind"] == "first":
        need(m, ["proof", "hook_source"], "first message")
        if not is_source(person, m["hook_source"]):
            raise s.Refused("hook_source must be the URL where the detail was seen")
    if m.get("proof") and m["proof"] not in proofs(person):
        raise s.Refused(f"proof must be one of: {', '.join(sorted(proofs(person)))}")
    mine = [x for x in d["messages"].values() if x["contact"] == cid]
    waiting = m["kind"] == "first" and m["channel"] == "linkedin" and not c.get("accepted_at")
    if waiting and not any(x["kind"] == "connect" and x["status"] in s.OPEN + ("sent",) for x in mine):
        raise s.Refused("not connected yet: add a 'connect' request with this message")
    if any(x["status"] in s.OPEN and not (waiting and x["kind"] == "connect") or waiting and x["status"] == "waiting"
           for x in mine):
        raise s.Refused(f'{c["name"]} already has an open message')
    row = {k: m.get(k) for k in ("kind", "channel", "subject", "body", "proof", "hook_source", "attachment", "application")}
    row.update(contact=cid, status="waiting" if waiting else "draft", created=s.stamp(), **learn.tag(d, c, m))
    if m["kind"] != "first" and m["channel"] == "email" and not row["subject"]:
        first = s.sent_to(d, cid)
        if first and first[0].get("subject"):
            row["subject"] = "Re: " + first[0]["subject"].removeprefix("Re: ")
    problems = s.lint(row, person, allow_gap)
    if problems:
        raise s.Refused("message: " + "; ".join(problems))
    s.attachment(row)
    s.may_message(person, d, row, waiting)
    if m["kind"] == "first" and m["channel"] == "email":      # email replaces a LinkedIn message still on hold
        for x in mine:
            if x["status"] == "waiting":
                x["status"] = "skipped"
    mid = s.new_id("m")
    d["messages"][mid] = row
    if row["kind"] == "reply":
        c.pop("last_reply", None)
        c.pop("reply_on_card", None)
    return mid


def add(person, b):
    co = b.get("company") or {}
    shared = any(str(x).startswith("inbox:") and is_source(person, x) for x in co.get("sources", []))
    need(co, ["name", *([] if shared else ["website"]), "summary", "why_now", "fit", "verdict", "checks", "sources"], "company")
    if co["verdict"] not in ("go", "careful", "skip"):
        raise s.Refused("verdict is go, careful or skip")
    if not isinstance(co["fit"], int) or not 0 <= co["fit"] <= 100:
        raise s.Refused("fit is a whole number from 0 to 100")
    if (co.get("website") and not is_url(co["website"])) or not all(is_source(person, x) for x in co["sources"]):
        raise s.Refused("website and sources must be URLs")
    for k in co["checks"]:
        need(k, ["name", "result"], "check")
    made = {"company": None, "contacts": [], "messages": [], "jobs": []}
    with s.tx(person) as (d, log):                 # an error anywhere saves nothing
        why = s.blocked(co)
        if why:
            raise s.Refused(why)
        old = next((i for i, x in d["companies"].items()
                    if (s.host(x["website"]) == s.host(co["website"]) if x.get("website") and co.get("website")
                        else s.plain(x["name"]) == s.plain(co["name"]))), None)
        co["website"] = co.get("website") or ""
        made["company"] = kid = old or s.new_id("c")
        d["companies"][kid] = {**co, "checked_at": s.stamp()}
        for raw in b.get("contacts", []):
            need(raw, ["name", "role", "source"], "contact")
            if raw.get("email"):
                need(raw, ["email_source"], "contact email")
                if not is_source(person, raw["email_source"]):
                    raise s.Refused("email_source must be the URL where the address is published; never guess one")
            c = {k: raw.get(k) for k in ("name", "role", "email", "email_source", "linkedin", "source")}
            if not c["email"] and not c["linkedin"]:
                raise s.Refused("contact needs an email or a linkedin link")
            c["linkedin"] = s.linkedin_url(c["linkedin"]) if c["linkedin"] else None
            cid = next((i for i, x in d["contacts"].items() if s.same_contact(c, x)), None)
            if not cid:
                cid = s.new_id("p")
                d["contacts"][cid] = {**c, "company": kid, "stage": "new", "added": s.stamp()}
                if raw.get("already_connected") is True:
                    d["contacts"][cid]["accepted_at"] = s.stamp()
            made["contacts"].append(cid)
            if co["verdict"] == "skip" and (raw.get("message") or raw.get("connect") is not None):
                raise s.Refused("verdict is skip, so no message can be drafted")
            if raw.get("connect") is not None:
                made["messages"].append(make_message(person, d, cid, {**raw["connect"], "kind": "connect", "channel": "linkedin"}))
            if raw.get("message"):
                made["messages"].append(make_message(person, d, cid, {"kind": "first", **raw["message"]}))
        for j in b.get("jobs", []):
            need(j, ["title", "url", "fit", "summary"], "job")
            if not is_source(person, j["url"]) or not isinstance(j["fit"], int):
                raise s.Refused("job url must be a URL and fit a whole number")
            jid = next((i for i, x in d["jobs"].items() if x["url"] == j["url"]), None)
            if jid and d["jobs"][jid]["status"] not in ("found", "wanted", "skipped"):
                continue                               # already applied: leave it alone
            jid = jid or s.new_id("j")
            d["jobs"][jid] = {**j, "company": kid, "status": "found", "added": s.stamp()}
            made["jobs"].append(jid)
        log("added", **made)
    return made


def draft(person, m):
    with s.tx(person) as (d, log):
        if m.get("contact") not in d["contacts"]:
            raise s.Refused("contact not found; see: jh.py show <person>")
        mid = make_message(person, d, m["contact"], m)
        log("drafted", message=mid)
    return {"message": mid}


def set_job(person, jid, status):
    if status not in ("wanted", "applied", "interview", "offer", "rejected", "skipped"):
        raise s.Refused("unknown job status")
    with s.tx(person) as (d, log):
        if jid not in d["jobs"]:
            raise s.Refused("job not found")
        d["jobs"][jid]["status"] = status
        d["jobs"][jid].setdefault("stage_dates", {}).setdefault(status, s.stamp())
        if status == "applied":
            d["jobs"][jid]["applied_at"] = s.stamp()
        log("job", job=jid, status=status)


def set_resume(person, jid, pdf, own=False):
    s.attachment({"attachment": pdf})                      # refuses anything but a PDF inside data/
    if not own and not (s.ROOT / pdf).with_suffix(".tex").is_file():
        raise s.Refused("there is no .tex file beside this PDF, so it was not made with the max-resume template. Build it with max-resume; "
                        "add 'own' at the end only if the person made this PDF themselves")
    with s.tx(person) as (d, log):
        if jid not in d["jobs"]:
            raise s.Refused("job not found")
        d["jobs"][jid]["resume"] = pdf
        log("resume", job=jid, resume=pdf)


def set_cover(person, jid, text):
    job = s.load(person)["jobs"].get(jid)
    if not job:
        raise s.Refused("job not found")
    problems = s.lint({"kind": "first", "channel": "email", "subject": "Cover letter", "body": text, "application": True}, person)
    if problems:
        raise s.Refused("cover letter: " + "; ".join(problems))
    p = s.profile(person)
    folder = (s.ROOT / job["resume"]).parent if job.get("resume") else s.DATA / person / "jobs" / jid
    pdf = folder / (p["name"].replace(" ", "-") + "-Cover-Letter.pdf")
    resume.letter(p, text, pdf)
    with s.tx(person) as (d, log):
        d["jobs"][jid]["cover"] = pdf.relative_to(s.ROOT).as_posix()
        log("cover", job=jid)


def reset(person, mid, allowed):
    with s.tx(person) as (d, log):
        m = d["messages"].get(mid)
        if not m or m["status"] not in allowed:
            raise s.Refused(f"message must be one of: {', '.join(allowed)}")
        m.update(status="draft", card_sent=False, approved_hash=None, sent_at=None, error=None)
        log("requeued", message=mid)


def today(person):
    d, p = s.load(person), s.profile(person)
    js = p.get("jobSearch", {})
    return {"requests_from_person": s.asks(d), "stats": s.stats(d), "ab_test": learn.result(d, learn.running(d)[0]) if learn.running(d)[0] else None,
            "lessons": [x["text"] for x in d["learnings"].values()],
            "followups_to_write": [r for r in s.followups_due(d) if r["is_due"] and not r["drafted"]],
            "replies_to_answer": [{"contact": i, "name": c["name"], "their_message": c.get("last_reply")}
                                  for i, c in d["contacts"].items() if c.get("stage") == "replied"
                                  and not any(m["contact"] == i and m["kind"] == "reply" and m["status"] != "skipped"
                                              for m in d["messages"].values())],
            "applications_to_prepare": [{"job": i, **j} for i, j in d["jobs"].items() if j["status"] == "wanted" and not j.get("resume")],
            "requests_without_answer": [{"contact": i, "name": d["contacts"][i]["name"], "email": d["contacts"][i].get("email"),
                                         "company": d["companies"][d["contacts"][i]["company"]]["name"]} for i in s.stale_requests(d)],
            "accepted_without_message": [{"contact": i, "name": c["name"]} for i, c in d["contacts"].items()
                                         if c.get("stage") == "accepted" and not any(m["contact"] == i and m["status"] in s.OPEN for m in d["messages"].values())],
            "connection_requests_left_today": s.connects_left(d),
            "drafts_waiting": sum(m["status"] == "draft" for m in d["messages"].values()),
            "check_sent_folder": [i for i, m in d["messages"].items() if m["status"] == "unknown"],
            "missing_from_profile": [k for k in ("locations", "minimumSalary", "noticePeriod", "startDate") if not js.get(k)],
            "known_companies": [c["name"] for c in d["companies"].values()]}


def main(a):
    cmd = a[0] if a else ""
    if cmd == "block" and len(a) >= 4 and a[1] in ("company", "domain", "email", "linkedin"):
        s.add_dnc(a[1], a[2], " ".join(a[3:]))
        return {"ok": True}
    if len(a) < 2:
        raise s.Refused(__doc__)
    who = s.check_person(a[1])
    if cmd in ("add", "draft") and len(a) == 3:
        return {"add": add, "draft": draft}[cmd](who, json.loads(Path(a[2]).read_text(encoding="utf-8-sig")))
    if cmd == "stage" and len(a) == 4:
        s.accept(who, a[2]) if a[3] == "accepted" else s.set_stage(who, a[2], a[3])
    elif cmd == "job" and len(a) == 4:
        set_job(who, a[2], a[3])
    elif cmd == "resume" and (len(a) == 4 or a[4:] == ["own"]):
        set_resume(who, a[2], a[3], own=len(a) == 5)
    elif cmd == "cover" and len(a) == 4:
        set_cover(who, a[2], Path(a[3]).read_text(encoding="utf-8-sig"))
    elif cmd == "requeue" and len(a) == 3:
        reset(who, a[2], ("tested", "failed"))
    elif cmd == "resolve" and len(a) == 4 and a[3] in ("sent", "notsent"):
        s.mark_sent(who, a[2]) if a[3] == "sent" else reset(who, a[2], ("unknown",))
    elif cmd == "done" and len(a) == 3:
        s.asks_done(who, a[2])
    elif cmd == "side" and len(a) == 4 and a[2] in ("first", "connect"):
        return learn.side(who, a[2], a[3])
    elif cmd == "test" and len(a) == 4 and a[2] == "start":
        return {"started": learn.start(who, a[3])}
    elif cmd == "test" and len(a) == 3 and a[2] == "stop":
        return {"result": learn.stop(who)}
    elif cmd == "test" and len(a) == 3 and a[2] == "list":
        return learn.view(s.load(who))
    elif cmd == "learned" and len(a) >= 3:
        learn.learned(who, " ".join(a[2:]), "AI")
    elif cmd in ("today", "show", "due", "stats"):
        d = s.load(who)
        return {"today": lambda: {"dashboard": run.where(), **today(who)}, "show": lambda: d, "due": lambda: s.followups_due(d),
                "stats": lambda: s.stats(d)}[cmd]()
    else:
        raise s.Refused(__doc__)
    return {"ok": True}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(sys.argv[1:]), indent=2, ensure_ascii=False))
    except (s.Refused, json.JSONDecodeError, FileNotFoundError) as e:
        sys.exit(f"REFUSED: {e}")
