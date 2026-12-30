"""Local dashboard. Run: python dashboard.py  then open http://127.0.0.1:8765

Buttons open an ordinary Chrome window, copy LinkedIn text and record what the person did or heard back.
Emails can't be approved or sent from here."""
import copy, json, os, subprocess, sys, threading, time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import form_fill, jh, learn, linkedin_open, store as s

PORT = int(os.environ.get("JOBHUNT_PORT") or 8765)
PAGE = Path(__file__).resolve().parent.parent / "assets" / "dashboard.html"
ICON = PAGE.with_name("icon.webp")


def activity(person, d):
    """Recent events in plain words, newest first."""
    words = {"sent": "Message sent to", "tested": "Test email sent for", "failed": "Message failed for",
             "approved": "You approved a message to", "undone": "Approval undone for", "edited": "You edited a message to",
             "skipped": "You skipped a message to", "drafted": "New draft for", "requeued": "Back to draft for",
             "unknown": "Unsure if sent to", "accepted": "Connection accepted by",
             "takenback": "You took back the last change for", "note": "Note saved for"}
    out = []
    for e in reversed(s.read_json(s.DATA / person / "activity.json", [])[-200:]):
        kind, m = e["event"], d["messages"].get(e.get("message"), {})
        c = d["contacts"].get(e.get("contact") or m.get("contact"), {})
        co = d["companies"].get(e.get("company") or c.get("company"), {}).get("name", "")
        if kind == "added":
            text = f"Company added: {co}"
        elif kind == "stage":
            text = f'{c.get("name", "Contact")} moved to {e["stage"]}'
        elif kind in ("test_started", "test_stopped"):
            text = f'A/B test {kind[5:]}: {d["experiments"].get(e["test"], {}).get("name", "")}'
        elif kind == "learned":
            text = "Lesson saved: " + d["learnings"].get(e["learning"], {}).get("text", "")
        elif kind == "job":
            j = d["jobs"].get(e["job"], {})
            co, text = d["companies"].get(j.get("company"), {}).get("name", ""), f'{j.get("title", "Job")}: {e["status"]}'
        else:
            text = f'{words.get(kind, kind)} {c.get("name", "a contact")}'
        out.append({"at": e["at"], "text": text, "company": "" if kind == "added" else co, "error": e.get("error")})
    return out


def this_week(d):
    since = s.now() - timedelta(days=7)
    new = lambda t: bool(t) and s.parse(t) > since
    sent = [m for m in d["messages"].values() if m["status"] == "sent" and new(m["sent_at"])]
    return {"requests": sum(m["kind"] == "connect" for m in sent), "contacted": sum(m["kind"] == "first" for m in sent),
            "accepted": sum(new(c.get("accepted_at")) for i, c in d["contacts"].items() if i in s.requests(d)),
            "replied": sum(new(c.get("replied_at")) and bool(s.sent_to(d, i, ("first",))) for i, c in d["contacts"].items()),
            "applied": sum(new(j.get("applied_at")) for j in d["jobs"].values())}


def view(person):
    d = s.load(person)
    due = {r["contact"]: r for r in s.followups_due(d)}
    rows, stale = [], set(s.stale_requests(d))
    for cid, c in d["contacts"].items():
        co = d["companies"][c["company"]]
        msgs = [m for m in d["messages"].values() if m["contact"] == cid]
        sent = [m for m in msgs if m["status"] == "sent"]
        wrote = any(m["kind"] != "connect" for m in sent)
        open_ = next((m["status"] for m in msgs if m["status"] in s.OPEN + ("tested", "failed")), None)
        nxt = {"draft": "Review draft in Telegram", "approved": "Sending soon", "manual": "Paste on LinkedIn, tap Sent",
               "unknown": "Check Sent folder", "tested": "Tested, not really sent", "failed": "Failed, needs a fix",
               "sending": "Sending"}.get(open_, "")
        if not nxt and cid in due:
            nxt = ("Write follow-up now" if due[cid]["is_due"] else "Follow up " + due[cid]["due"][:10])
        if open_ == "manual" and any(m["kind"] == "connect" and m["status"] == "manual" for m in msgs):
            nxt = "Send request on LinkedIn, tap Sent"
        if not nxt and c.get("stage") == "requested":
            nxt = "No answer in 7 days, try someone else" if cid in stale else "Waiting for them to accept"
        if not nxt and c.get("stage") == "accepted":
            nxt = "Write first message"
        if not nxt and c.get("stage") == "replied":
            nxt = "Answer them"
        rows.append({"id": cid, "company_id": c["company"], "open": open_, "due": due.get(cid), "linkedin": c.get("linkedin"),
                     "email": c.get("email"), "last_reply": c.get("last_reply"), "notes": c.get("notes") or "", "closed_reason": c.get("closed_reason"), "asks": [a["text"] for a in c.get("asks", []) if not a["done"]], "company": co["name"], "website": co["website"], "fit": co["fit"], "verdict": co["verdict"],
                     "name": c["name"], "role": c["role"], "stage": c.get("stage", "new"), "contacted": wrote, "stale": cid in stale,
                     "last": max((m["sent_at"][:10] for m in sent), default=""), "next": nxt,
                     "messages": [{**{k: m.get(k) for k in ("kind", "channel", "status", "subject", "body", "sent_at", "created", "error", "side", "note_dropped")}, "id": i,
                                   "fp": s.digest(m, c) if m["channel"] == "linkedin" and m["status"] in ("draft", "manual") else None}
                                  for i, m in d["messages"].items() if m["contact"] == cid]})
    today = lambda t: bool(t) and s.parse(t).astimezone().date() == s.now().date()
    done = [m["kind"] for m in d["messages"].values() if m["status"] == "sent" and today(m["sent_at"])]
    jobs = [{"id": i, "asks": [a["text"] for a in j.get("asks", []) if not a["done"]], **{k: j.get(k) for k in ("title", "url", "fit", "status", "location", "summary", "gaps", "resume")}, "company_id": j["company"],
             "company": d["companies"][j["company"]]["name"]} for i, j in d["jobs"].items()]
    return {"learn": learn.view(d), "form": s.read_json(s.DATA / person / "form_last.json", None),
            "answers": [{"key": k, "question": a["question"], "answer": a["answer"]} for k, a in sorted(form_fill.saved(person).items())], "done": {"requests": done.count("connect"), "messages": len(done) - done.count("connect"),
                                               "applied": sum(today(j.get("applied_at")) for j in d["jobs"].values())},
            "name": s.profile(person).get("name", person), "stats": s.stats(d), "week": this_week(d), "left": s.connects_left(d), "contacts": rows, "jobs": jobs,
            "companies": [{"id": i, **{k: c.get(k) for k in ("name", "website", "summary", "why_now", "fit", "verdict",
                                                             "checks", "sources", "checked_at")}}
                          for i, c in d["companies"].items()],
            "activity": activity(person, d), "missing": jh.today(person)["missing_from_profile"]}


def system():
    """Bot status only. Nothing secret from private/ is ever sent to the page."""
    st = s.read_json(s.PRIVATE / "bot_state.json", {})
    seen = max([v for k, v in st.items() if k.startswith("inbox_")], default=0)
    return {"test_mode": s.config().get("test_mode", True) is not False, "bot_on": time.time() - seen < 480}


LAST, TURN = {}, threading.Lock()       # the last recorded change per person, so a wrong tap can be taken back
REASONS = ("They said no", "No answer", "Role filled", "Not a fit")


def group(d, key, ident):
    """A contact with its messages and their jobs, or one job: everything a tap can change."""
    if key == "jobs":
        return {"jobs": {ident: d["jobs"].get(ident)}}
    msgs = {i: m for i, m in d["messages"].items() if m["contact"] == ident}
    return {"contacts": {ident: d["contacts"].get(ident)}, "messages": msgs,
            "jobs": {m["job"]: d["jobs"][m["job"]] for m in msgs.values() if m.get("job") in d["jobs"]}}


def take_back(person):
    last = LAST.pop(person, None)
    if not last:
        raise s.Refused("there is nothing to take back")
    key, ident, before, after = last
    with s.tx(person) as (d, log):
        if group(d, key, ident) != after:
            raise s.Refused("something changed since then, so it can't be taken back")
        for table, rows in before.items():
            d[table].update(rows)
        for i in before.get("messages", {}):
            if d["messages"][i]["status"] in ("approved", "sending"):      # never restart an email by accident
                d["messages"][i].update(status="draft", approved_hash=None, card_sent=False)
        log("takenback", **({"contact": ident} if key == "contacts" else {}))


def set_contact(person, cid, event, **kw):
    with s.tx(person) as (d, log):
        if cid not in d["contacts"]:
            raise s.Refused("contact not found")
        d["contacts"][cid].update(kw)
        if event:
            log(event, contact=cid)


def on_contact(person, do, cid, text):
    if do == "accepted":
        return s.accept(person, cid)
    if do == "note":
        return set_contact(person, cid, "note", notes=text[:3000])
    if do == "closed":
        if text not in REASONS:
            raise s.Refused("choose a reason")
        if text == REASONS[0]:
            s.set_stage(person, cid, "replied")       # a no is still an answer
    s.set_stage(person, cid, do)
    if do == "closed" or text:
        set_contact(person, cid, None, **({"closed_reason": text} if do == "closed" else {"last_reply": text[:3000]}))


def on_message(person, do, mid, shown, text):
    m = s.load(person)["messages"].get(mid)
    if not m or m["channel"] != "linkedin":
        raise s.Refused("only LinkedIn messages can be handled here")
    if do in ("open", "sent", "sent_plain"):
        if do == "sent_plain" and m["kind"] != "connect":
            raise s.Refused("only a connection request can go without its note")
        if m["status"] == "draft":
            s.approve(person, mid, shown, 0)
        if do == "open":
            return linkedin_open.open_approved(person, mid)
        s.mark_sent(person, mid)
        if do == "sent_plain":
            with s.tx(person) as (d, log):
                d["messages"][mid]["note_dropped"] = True
        return
    if do == "edit":
        if m["status"] == "manual":
            s.undo(person, mid)
        return s.edit(person, mid, text)
    {"skip": s.skip, "undo": s.undo}[do](person, mid)


FORM = {}


def open_form(person, jid):
    """Starts the form helper in its own visible browser. The person checks and submits."""
    if FORM.get("run") and FORM["run"].poll() is None:
        raise s.Refused("a form is already open; finish it and close that browser first")
    job = s.load(person)["jobs"].get(jid)
    if not job:
        raise s.Refused("job not found")
    try:
        form_fill.pick(person, jid)
    except SystemExit as e:
        raise s.Refused(str(e.code).removeprefix("REFUSED: "))
    if job["status"] in ("found", "skipped"):
        jh.set_job(person, jid, "wanted")
    form_fill.tell(person, job=jid, status="opening")
    FORM["run"] = subprocess.Popen([sys.executable, str(Path(form_fill.__file__).resolve()), person, jid],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def act(person, do, ident=None, shown=None, text=""):
    """One button press. `shown` is the fingerprint of the text on screen, so only that exact text is approved."""
    s.check_person(person)
    text = str(text or "").strip()
    if do == "takeback":
        return take_back(person)
    if do == "test_start":
        return learn.start(person, ident)
    if do == "test_stop":
        return learn.stop(person)
    if do == "form":
        return open_form(person, ident)
    if do == "forget":
        return form_fill.forget(person, ident)
    if do == "learned":
        return learn.learned(person, text)
    d = s.load(person)
    if do == "tell":
        key, cid, run = "contacts" if ident in d["contacts"] else "jobs", ident, lambda: s.tell_ai(person, ident, text)
    elif do.startswith("job_"):
        key, cid, run = "jobs", ident, lambda: jh.set_job(person, ident, do[4:])
    elif do in ("accepted", "replied", "interview", "offer", "closed", "note"):
        key, cid, run = "contacts", ident, lambda: on_contact(person, do, ident, text)
    elif do in ("open", "sent", "sent_plain", "skip", "undo", "edit"):
        key, cid, run = "contacts", d["messages"].get(ident, {}).get("contact"), lambda: on_message(person, do, ident, shown, text)
    else:
        raise s.Refused("unknown action")
    before = copy.deepcopy(group(d, key, cid))
    run()
    LAST.pop(person, None)
    if do not in ("open", "undo", "edit", "note"):
        LAST[person] = (key, cid, before, group(s.load(person), key, cid))


def payload():
    return {"system": system(), "people": {p: view(p) for p in s.people()}}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        # Only this page may press buttons: another website can't send this Origin with a JSON body.
        ours = [f"127.0.0.1:{PORT}", f"localhost:{PORT}"]
        if self.headers.get("Host") not in ours or self.headers.get("Origin") != "http://" + self.headers["Host"] \
                or self.headers.get("Content-Type") != "application/json" or self.path != "/act":
            return self.send_error(403)
        try:
            q = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
            with TURN:
                act(q["person"], q["do"], q.get("id"), q.get("fp"), q.get("text"))
            code, out = 200, payload()          # the page redraws from this, with no second request
        except s.Refused as e:
            code, out = 409, {"error": str(e)}
        except (KeyError, ValueError, TypeError, AttributeError):
            code, out = 400, {"error": "that request was not understood"}
        body = json.dumps(out, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return self.send_error(403)
        if self.path == "/":
            body, kind = PAGE.read_bytes(), "text/html; charset=utf-8"
        elif self.path == "/icon.webp":
            body, kind = ICON.read_bytes(), "image/webp"
        elif self.path == "/data":
            body = json.dumps(payload(), ensure_ascii=False).encode()
            kind = "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    if len(sys.argv) > 1:
        PORT = int(sys.argv[1])
    print(f"Dashboard: http://127.0.0.1:{PORT}   Ctrl+C to stop", flush=True)
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
