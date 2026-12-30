"""Run: python job-hunt/tests/test_flow.py    Uses a temporary folder, fake Telegram and fake email."""
import json, os, sys, tempfile, threading, unittest, urllib.request
from datetime import timedelta
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp()
os.environ["JOBHUNT_HOME"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bot, dashboard, form_fill, jh, learn, linkedin_open, mailer, resume, store as s, worker

REAL_CHECK, REAL_ACCEPTS, REAL_SENT = mailer.check_replies, mailer.check_accepts, mailer.check_sent
OUT, SAID, FILES = [], [], []


class FakeSMTP:
    fail = None
    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def login(self, *a): pass
    def send_message(self, m):
        if FakeSMTP.fail: raise FakeSMTP.fail
        OUT.append(m)


def fake_api(method, **p):
    if method == "sendMessage": SAID.append(p)
    return {}


def bundle(email="asha@acme.example", **msg):
    return {"company": {"name": "Acme", "website": "https://acme.example", "summary": "x", "why_now": "y", "fit": 80,
                        "verdict": "go", "checks": [{"name": "website", "result": "ok"}], "sources": ["https://acme.example/jobs"]},
            "contacts": [{"name": "Asha", "role": "CTO", "email": email, "email_source": "https://acme.example/team",
                          "linkedin": "https://linkedin.com/in/asha", "source": "https://acme.example/team",
                          "message": {"channel": "email", "subject": "Your demo line", "body": "Hi Asha, a real detail.",
                                      "proof": "proj", "hook_source": "https://acme.example/demo", **msg}}],
            "jobs": [{"title": "AI Engineer", "url": "https://acme.example/jobs/1", "fit": 80, "summary": "z"}]}


class Flow(unittest.TestCase):
    def setUp(self):
        import shutil
        for x in ("data", "private"): shutil.rmtree(Path(TMP) / x, ignore_errors=True)
        OUT.clear(); SAID.clear(); FILES.clear(); bot.WORK.clear(); FakeSMTP.fail = None
        for i, p in enumerate(("one", "two"), 1):
            s.write_json(s.DATA / p / "profile.json", {"name": p.title() + " Test", "contact": {"email": p + "@me.example",
                         "phone": "123"}, "projects": [{"slug": "proj"}], "experience": []})
        self.cfg(test_mode=False)
        for t in (mock.patch.object(mailer.smtplib, "SMTP_SSL", FakeSMTP), mock.patch.object(bot, "api", fake_api), mock.patch.object(bot, "send_file", lambda c, p, t="": FILES.append(str(p))),
                  mock.patch.object(mailer, "check_replies", lambda p: []),
                  mock.patch.object(mailer, "check_sent", lambda p: []), mock.patch.object(mailer, "check_accepts", lambda p: [])):
            t.start(); self.addCleanup(t.stop)

    def cfg(self, **kw):
        s.write_json(s.PRIVATE / "config.json", {"undo_seconds": 0, "morning_hour": 25, "evening_hour": 25, "people": {
            p: {"telegram_id": i, "email": {"address": p + "@me.example", "app_password": "x"}}
            for i, p in enumerate(("one", "two"), 1)}, **kw})

    def buttons(self):
        return {b["text"]: b["callback_data"] for m in SAID if "reply_markup" in m
                for r in m["reply_markup"]["inline_keyboard"] for b in r}

    def press(self, data, chat=1):
        bot.handle({"callback_query": {"id": "1", "data": data, "message": {"chat": {"id": chat, "type": "private"}}}})

    def write(self, text, chat=1):
        bot.handle({"message": {"text": text, "chat": {"id": chat, "type": "private"}}})

    def status(self, mid, p="one"): return s.load(p)["messages"][mid]["status"]

    def start(self, **msg):
        made = jh.add("one", bundle(**msg)); bot.push("one", 1)
        return made["messages"][0], made["contacts"][0]

    def test_nothing_sends_without_approval(self):
        self.start(); bot.tick("one", 1); self.assertEqual(OUT, [])

    def test_approve_sends_once_with_exact_text(self):
        mid, _ = self.start(); b = self.buttons()["✅ Approve & send"]
        self.assertLessEqual(len(b.encode()), 64)
        self.press(b); self.press(b); bot.tick("one", 1); bot.tick("one", 1)
        self.assertEqual(len(OUT), 1); self.assertEqual(OUT[0]["To"], "asha@acme.example")
        self.assertEqual(OUT[0].get_content().strip(), "Hi Asha, a real detail."); self.assertEqual(self.status(mid), "sent")

    def test_test_mode_goes_to_self_and_is_default(self):
        self.cfg(); mid, _ = self.start(); self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1)
        self.assertEqual(OUT[0]["To"], "one@me.example"); self.assertEqual(self.status(mid), "tested")
        self.assertEqual(s.stats(s.load("one"))["contacted"], 0)

    def test_undo_window(self):
        self.cfg(test_mode=False, undo_seconds=60); mid, _ = self.start()
        self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1); self.assertEqual(OUT, [])
        self.press(self.buttons()["↩️ Undo"]); self.assertEqual(self.status(mid), "draft")

    def test_edit_voids_old_approval(self):
        mid, _ = self.start(); old = self.buttons()["✅ Approve & send"]
        self.press(self.buttons()["✏️ Edit"]); self.write("Hi Asha, new text."); self.press(old)
        self.assertEqual(self.status(mid), "draft"); self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1)
        self.assertIn("new text", OUT[0].get_content())

    def test_tampering_after_approval_blocks(self):
        mid, _ = self.start(); self.press(self.buttons()["✅ Approve & send"])
        with s.tx("one") as (d, log): d["messages"][mid]["body"] = "other"
        bot.tick("one", 1); self.assertEqual((OUT, self.status(mid)), ([], "failed"))

    def test_other_people_cannot_act(self):
        mid, _ = self.start(); b = self.buttons()["✅ Approve & send"]
        self.press(b, chat=2); self.press(b, chat=99); self.write("/next", chat=99); self.assertEqual(self.status(mid), "draft")

    def test_duplicate_guard_and_block_list(self):
        self.start()
        with self.assertRaises(s.Refused): jh.add("two", bundle())
        self.assertEqual(s.load("two")["companies"], {})
        s.add_dnc("domain", "acme.example", "x")
        with self.assertRaises(s.Refused): jh.add("two", bundle("new@acme.example"))

    def test_block_after_approval_stops_send(self):
        self.start(); self.press(self.buttons()["✅ Approve & send"]); s.add_dnc("company", "acme", "x")
        bot.tick("one", 1); self.assertEqual(OUT, [])

    def test_uncertain_send_is_not_repeated(self):
        FakeSMTP.fail = TimeoutError(); mid, _ = self.start(); self.press(self.buttons()["✅ Approve & send"])
        bot.tick("one", 1); FakeSMTP.fail = None; bot.tick("one", 1); self.assertEqual((OUT, self.status(mid)), ([], "unknown"))

    def test_daily_limit(self):
        self.cfg(test_mode=False, daily_new_emails=0); self.start(); self.press(self.buttons()["✅ Approve & send"])
        bot.tick("one", 1); self.assertEqual(OUT, [])

    def test_followups_then_reply_stops_them(self):
        mid, cid = self.start(); self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1)
        def age(days):
            with s.tx("one") as (d, log):
                for m in d["messages"].values():
                    if m.get("sent_at"): m["sent_at"] = s.stamp(s.parse(m["sent_at"]) - timedelta(days=days))
        self.assertFalse(s.followups_due(s.load("one"))[0]["is_due"]); age(3)
        self.assertTrue(s.followups_due(s.load("one"))[0]["is_due"])
        f = jh.draft("one", {"contact": cid, "kind": "followup", "channel": "email", "body": "One new thing."})["message"]
        bot.push("one", 1); self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1)
        self.assertEqual(OUT[1]["Subject"], "Re: Your demo line"); self.assertTrue(OUT[1]["In-Reply-To"])
        g = jh.draft("one", {"contact": cid, "kind": "followup", "channel": "email", "body": "Last thing."})["message"]
        s.set_stage("one", cid, "replied"); self.assertEqual(self.status(g), "skipped")
        self.assertEqual(s.followups_due(s.load("one")), []); self.assertEqual(s.stats(s.load("one"))["reply_rate"], 100)

    def test_inbox_reader(self):
        def run(sender, extra=""):
            self.setUp(); _, cid = self.start(); self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1)
            raw = f"From: {sender}\r\n{extra}Subject: Re\r\n\r\nSure, call me.".encode()
            box = mock.Mock(); box.fetch.return_value = ("OK", [(b"1", raw)])
            box.search.side_effect = lambda _, q: ("OK", [b"1" if ("daemon" in q) == ("daemon" in sender) else b""])
            with mock.patch.object(mailer.imaplib, "IMAP4_SSL", return_value=box): got = REAL_CHECK("one")
            box.select.assert_called_with("INBOX", readonly=True)
            return got, s.load("one")["contacts"][cid]
        got, c = run("Asha <asha@acme.example>"); self.assertEqual((got[0][1], c["stage"], c["last_reply"]), ("reply", "replied", "Sure, call me."))
        got, c = run("asha@acme.example", "Auto-Submitted: auto-replied\r\n"); self.assertEqual((got, c["stage"]), ([], "contacted"))
        got, c = run("mailer-daemon@g.example"); self.assertEqual((got[0][1], c["stage"]), ("bounce", "closed"))

    def test_reply_from_another_address_in_the_same_conversation(self):
        def run(sender):
            self.setUp(); mid, cid = self.start(); self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1)
            ref = s.load("one")["messages"][mid]["message_id"]
            box = mock.Mock(); box.fetch.return_value = ("OK", [(b"1", f"From: {sender}\r\nSubject: Re\r\n\r\nLet's talk.".encode())])
            box.search.side_effect = lambda _, q: ("OK", [b"1" if ref in q else b""])
            with mock.patch.object(mailer.imaplib, "IMAP4_SSL", return_value=box): REAL_CHECK("one")
            return s.load("one")["contacts"][cid]
        c = run("Boss <boss@acme.example>"); self.assertEqual((c["stage"], c["email"], c["first_email"]), ("replied", "boss@acme.example", "asha@acme.example"))
        self.assertEqual(run("Me <one@me.example>")["stage"], "contacted")
        self.assertEqual(run("no-reply@acme.example")["stage"], "contacted")

    def test_email_sent_by_hand_is_tracked_once(self):
        mid, cid = self.start()
        raw = f"From: one@me.example\r\nTo: Asha <asha@acme.example>\r\nSubject: Hello\r\nMessage-ID: <h1@me>\r\nDate: {mailer.email.utils.format_datetime(s.now())}\r\n\r\nMy own words.".encode()
        box = mock.Mock(); box.list.return_value = ("OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"'])
        box.search.return_value = ("OK", [b"1"]); box.fetch.return_value = ("OK", [(b"1", raw)])
        with mock.patch.object(mailer.imaplib, "IMAP4_SSL", return_value=box):
            self.assertEqual((REAL_SENT("one"), REAL_SENT("one")), ([cid], []))
        box.select.assert_called_with('"[Gmail]/Sent Mail"', readonly=True)
        d = s.load("one"); got = [m for m in d["messages"].values() if m.get("by_hand")]
        self.assertEqual((self.status(mid), d["contacts"][cid]["stage"], len(got), got[0]["kind"], got[0]["body"]), ("skipped", "contacted", 1, "first", "My own words."))
        with self.assertRaises(s.Refused): s.may_message("one", d, d["messages"][mid])        # never emailed twice
        self.assertEqual(len(s.followups_due(d)), 1); dashboard.payload(); s.stats(d); learn.view(d)

    def test_linkedin_is_manual(self):
        b = bundle(channel="linkedin"); b["contacts"][0]["already_connected"] = True
        mid = jh.add("one", b)["messages"][0]; bot.push("one", 1); self.press(self.buttons()["✅ Approve"]); bot.tick("one", 1)
        self.assertEqual((OUT, self.status(mid)), ([], "manual")); self.press(self.buttons()["📨 Sent"])
        self.assertEqual(self.status(mid), "sent")

    def ask(self, note="Saw your demo line; I work on voice agents too.", name="Asha Rao", who="one"):
        b = bundle(channel="linkedin"); b["contacts"][0].update(name=name, connect={"body": note})
        made = jh.add(who, b); bot.push(who, 1); return made["messages"], made["contacts"][0]

    def test_connect_then_accept_then_message(self):
        (req, msg), cid = self.ask()
        self.assertEqual((self.status(req), self.status(msg)), ("draft", "waiting"))
        with self.assertRaises(s.Refused): s.accept("one", cid)
        self.press(self.buttons()["✅ Approve"]); self.press(self.buttons()["📨 Sent"])
        self.assertEqual(s.load("one")["contacts"][cid]["stage"], "requested")
        self.assertEqual((s.stats(s.load("one"))["requests"], s.stats(s.load("one"))["contacted"]), (1, 0))
        with self.assertRaises(s.Refused): s.approve("one", msg, "x")
        self.press(self.buttons()["🤝 Accepted"]); self.press(self.buttons()["🤝 Accepted"])
        self.assertEqual(self.status(msg), "draft")          # still needs its own approval
        self.press(self.buttons()["✅ Approve"]); self.press(self.buttons()["📨 Sent"])
        st = s.stats(s.load("one")); self.assertEqual((st["acceptance_rate"], st["contacted"]), (100, 1)); self.assertEqual(OUT, [])

    def test_message_without_connection_refused(self):
        with self.assertRaises(s.Refused): jh.add("one", bundle(channel="linkedin"))
        with self.assertRaises(s.Refused): self.ask("x" * 201)

    def test_skip_request_drops_held_message(self):
        (req, msg), _ = self.ask(""); self.press("s:" + req); self.assertEqual(self.status(msg), "skipped")

    def test_connect_limits(self):
        self.cfg(daily_connects=0); (req, _), _ = self.ask(); self.press(self.buttons()["✅ Approve"]); self.assertEqual(self.status(req), "draft")
        self.cfg(daily_connects=500); self.assertEqual(s.connects_left(s.load("one")), 15)

    def test_stale_request_and_email_fallback(self):
        (req, msg), cid = self.ask(); self.press(self.buttons()["✅ Approve"]); self.press(self.buttons()["📨 Sent"])
        with s.tx("one") as (d, log): d["messages"][req]["sent_at"] = s.stamp(s.now() - timedelta(days=8))
        self.assertEqual(jh.today("one")["requests_without_answer"][0]["contact"], cid)
        jh.draft("one", {"contact": cid, "kind": "first", "channel": "email", "subject": "Your demo", "body": "Hi Asha.",
                         "proof": "proj", "hook_source": "https://acme.example"})
        self.assertEqual(self.status(msg), "skipped")

    def test_open_only_approved_profiles(self):
        (req, _), _ = self.ask(); opened, copied = [], []
        with mock.patch.object(linkedin_open, "launch", lambda p, u: opened.append((p, u))), \
             mock.patch.object(linkedin_open, "copy", copied.append):
            self.press("o:" + req); self.assertEqual(opened, [])
            self.press(self.buttons()["✅ Approve"]); self.assertEqual(opened, [])     # approving alone opens nothing
            self.press("o:" + req, chat=2); self.assertEqual(opened, [])
            self.press("o:" + req); self.press("o:" + req)                             # second tap is too soon
            self.assertEqual(opened, [("one", "https://www.linkedin.com/in/asha")]); self.assertIn("Saw your demo", copied[0])
            self.assertEqual(self.status(req), "manual")                               # opening is not sending
            s.write_json(s.PRIVATE / "linkedin_opened.json", {})
            with s.tx("one") as (d, log): d["messages"][req]["body"] = "changed"
            self.press("o:" + req); self.assertEqual(len(opened), 1)

    def test_only_profile_links(self):
        self.assertEqual(s.linkedin_url("https://in.linkedin.com/in/a-b?x=1"), "https://www.linkedin.com/in/a-b")
        for bad in ("https://linkedin.com.evil.example/in/a", "https://www.linkedin.com/feed", "javascript:1", "--flag", "http://linkedin.com/in/a"):
            with self.assertRaises(s.Refused, msg=bad): s.linkedin_url(bad)

    def test_linkedin_is_never_automated(self):
        folder = Path(linkedin_open.__file__).parent
        for f in folder.glob("*.py"):
            code = f.read_text(encoding="utf-8").lower()
            for word in ("remote-debugging", "selenium", "pyautogui", "sendkeys", "load-extension"):
                self.assertNotIn(word, code, f.name)
            if f.name != "form_fill.py": self.assertNotIn("playwright", code, f.name)
        for u in ("https://www.linkedin.com/jobs/1", "https://in.linkedin.com/in/x", "https://lnkd.in/x"):
            with self.assertRaises(SystemExit): form_fill.main("one", u)
        with mock.patch.object(linkedin_open.subprocess, "Popen") as run, mock.patch.object(linkedin_open, "chrome", return_value="chrome.exe"):
            linkedin_open.launch("one", "https://www.linkedin.com/in/a"); linkedin_open.launch("two", "https://www.linkedin.com/in/a")
        a, b = (c.args[0] for c in run.call_args_list)
        self.assertEqual(len(a), 5); self.assertNotEqual(a[1], b[1])                   # separate saved profiles

    def test_acceptance_email(self):
        def run(sender, subject):
            self.setUp(); _, cid = self.ask(); self.press(self.buttons()["✅ Approve"]); self.press(self.buttons()["📨 Sent"])
            box = mock.Mock(); box.search.return_value = ("OK", [b"1"])
            box.fetch.return_value = ("OK", [(b"1", f"From: {sender}\r\nSubject: {subject}\r\n\r\n".encode())])
            with mock.patch.object(mailer.imaplib, "IMAP4_SSL", return_value=box): return len(REAL_ACCEPTS("one"))
        self.assertEqual(run("LinkedIn <invitations@linkedin.com>", "Asha Rao accepted your invitation"), 1)
        self.assertEqual(run("LinkedIn <invitations@linkedin.com>", "Asha Raobert accepted your invitation"), 0)
        self.assertEqual(run("LinkedIn <news@linkedin.com>", "Asha Rao posted an update"), 0)
        self.assertEqual(run("Fake <a@linkedin.com.evil.example>", "Asha Rao accepted your invitation"), 0)

    def answer(self, **kw):
        a = {"is_job": True, "post_text": "AI Engineer 2 years jobs@co.example", "reason": "Good match", "better_for_other": False,
             "company": {"name": "Co", "website": "", "summary": "Makes things"}, "role": {"title": "AI Engineer", "location": "Pune", "experience": "2 years", "pay": ""},
             "contact": {"name": "", "role": "", "email": "jobs@co.example"}, "apply_url": "", "fit": 75, "verdict": "go",
             "checks": [{"name": "Real", "result": "yes", "source": "https://co.example"}], "gaps": ["Go"], "questions": [],
             "message": {"subject": "AI Engineer", "body": "Hi, I built a tool with 204 tests. Resume attached.", "proof": "proj"},
             "resume": {"headline": "AI Engineer", "facts": ["p0.0", "p0.1", "p0.2"], "skills": ["Python"]}}
        a.update(kw); return a

    def post(self, *answers, text="AI Engineer, 2 years. Send your CV to jobs@co.example please, thank you all.", who="one"):
        for p in ("one", "two"):
            q = s.profile(p); q.update(contact={"email": p + "@me.example"}, education=[], rules={"notes": []}, skills={"a": {"items": ["Python"], "evidence": ["proj"]}},
                jobSearch={"targetRoles": ["AI Engineer"], "pitch": "I build things.", "minimumSalary": "10 LPA"},
                projects=[{"slug": "proj", "name": "Proj", "links": {}, "highlights": [{"text": f"Fact {i} with 204 tests", "status": "stated"} for i in range(3)] + [{"text": "secret", "status": "pending"}]}])
            s.write_json(s.DATA / p / "profile.json", q)
        self.write(text, 1 if who == "one" else 2); iid = list(s.inbox(who))[-1]
        with mock.patch.object(worker, "ask", side_effect=list(answers)): worker.run(who, iid)
        with mock.patch.object(bot, "start") as st: bot.posts(who, 1 if who == "one" else 2)
        return iid, s.inbox(who)[iid]

    def test_shared_post_to_sent_email(self):
        iid, item = self.post(self.answer()); self.assertEqual(item["status"], "ready", item)
        self.assertEqual(OUT, []); self.assertTrue(FILES[0].endswith("One-Test-Resume.pdf"))
        from pypdf import PdfReader
        text = PdfReader(FILES[0]).pages[0].extract_text(); self.assertIn("Fact 0", text); self.assertNotIn("secret", text)
        self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1)
        self.assertEqual(OUT[0]["To"], "jobs@co.example"); self.assertEqual([x.get_filename() for x in OUT[0].iter_attachments()], ["One-Test-Resume.pdf"])
        self.assertEqual(s.stats(s.load("one"))["applied"], 1)
        iid, item = self.post(self.answer(), who="two"); self.assertEqual(item["status"], "ready", item)     # both may apply

    def test_redraft_reopens_job(self):
        iid, item = self.post(self.answer()); s.skip("one", item["message"]); jh.set_job("one", item["job"], "skipped")
        with mock.patch.object(worker, "ask", return_value=self.answer()): again = worker.run("one", iid)
        self.assertEqual((again["status"], again["job"]), ("ready", item["job"])); self.assertEqual(s.load("one")["jobs"][item["job"]]["status"], "wanted")

    def test_resume_text_cannot_run_latex(self):
        nasty = r"100% of A&B_C #1 $x$ {y} ~2 ^ \\input{secret} \\write18{dir}"
        out = resume.tex(nasty); self.assertNotIn(r"\\input", out); self.assertIn(r"100\%", out)
        self.assertEqual(resume.strong({"text": "Cut 35% off", "bold": ["35%"]}), r"Cut \textbf{35\%} off")

    def test_project_links_are_short_and_clickable(self):
        p = {"name": "A", "contact": {}, "jobSearch": {"pitch": "x"}, "skills": {}, "projects": [
            {"name": "P", "highlights": [{"text": "Built it"}], "links": {"repo": "https://github.com/a/b_c", "live": "https://x.vercel.app/"}}]}
        out = resume.source(p, {"headline": "H", "skills": []}, ["p0.0"])
        self.assertIn(r"\href{https://github.com/a/b\_c}{\underline{\smash{GitHub}}}", out); self.assertIn("Live demo", out)

    def test_private_words_never_go_out(self):
        f = s.DATA / "one" / "profile.json"; p = s.read_json(f, {}); p["rules"] = {"forbiddenTerms": ["Hush Corp", "2+ years"]}; s.write_json(f, p)
        m = {"kind": "first", "channel": "email", "subject": "Hello", "body": "I worked with HUSH corp for 2+ years."}
        self.assertEqual(sum("never be mentioned" in x for x in s.lint(m, "one")), 2)
        self.assertFalse([x for x in s.lint(m, "two") if "never be mentioned" in x])
        pick = {"headline": "H", "facts": ["p0.0"], "skills": []}
        q = {"name": "A", "headline": "H", "contact": {}, "jobSearch": {"pitch": "x"}, "rules": p["rules"], "projects": [{"name": "P", "highlights": [
            {"text": t, "status": "stated"} for t in ("For Hush Corp", "b", "c")]}]}
        with self.assertRaises(s.Refused): resume.write(q, {**pick, "facts": ["p0.0", "p0.1", "p0.2"]}, Path(TMP) / "x" / "x.pdf")

    def test_swapped_resume_blocks_send(self):
        self.post(self.answer()); self.press(self.buttons()["✅ Approve & send"]); Path(FILES[0]).write_bytes(b"other")
        bot.tick("one", 1); self.assertEqual(OUT, [])

    def test_missing_package_is_explained_before_codex_is_used(self):
        with mock.patch.object(resume, "pdf_reader", lambda: False):
            _, item = self.post()                                # no answers ready, so calling Codex would give a different error
        self.assertEqual(item["status"], "failed"); self.assertIn("pip install pypdf", item["error"])

    def test_signed_out_codex_is_not_ready(self):
        for code in (0, 1):
            with mock.patch.object(worker, "codex", lambda: "codex"), mock.patch.object(worker.subprocess, "run", return_value=mock.Mock(returncode=code)):
                self.assertEqual(worker.signed_in(), code == 0)

    def test_made_up_content_refused(self):
        a = self.answer
        for bad in (a(message={"subject": "x", "body": "I have 9 years.", "proof": "proj"}), a(contact={"name": "", "role": "", "email": "evil@x.example"}),
                    a(message={"subject": "x", "body": "I want 10 LPA.", "proof": "proj"}), a(resume={"headline": "CTO", "facts": ["p0.0", "p0.1", "p0.2"], "skills": []}),
                    a(resume={"headline": "AI Engineer", "facts": ["p0.0", "p0.1", "p0.3"], "skills": []}), a(resume={"headline": "AI Engineer", "facts": ["p0.0", "p0.1", "p0.2"], "skills": ["Rust"]})):
            _, item = self.post(bad, bad); self.assertEqual(item["status"], "failed", bad)
        self.assertEqual(s.load("one")["messages"], {})
        _, item = self.post(bad, a()); self.assertEqual(item["status"], "ready")                              # second try fixes it

    def test_rewording_keeps_the_facts(self):
        fact = "Co-built Echo, a voice platform on FastAPI and Redis serving 5,000+ users (about 100 concurrent) in a pilot; raised throughput by 35%."
        for good in ("5,000+ users rely on Echo in its pilot, a voice platform co-built on FastAPI.", "Raised throughput by 35% on the pilot of Echo, co-built with two engineers."):
            self.assertIsNone(resume.drift(good, fact), good)
        for bad, why in (("Built Echo, a pilot voice platform for 5,000+ users.", "co-built"), ("Co-built Echo for 5,000+ users.", "pilot"), ("Co-built the Echo pilot for 6,000+ users.", "6,000"),
                         ("Co-built the Echo pilot for 5,000 users.", "5,000"), ("Co-built the Echo pilot on Kubernetes.", "Kubernetes"), ("Led and co-built the Echo pilot.", "led"),
                         ("Co-built the Echo pilot, which cut costs.", "cut"), ("Co-built the Echo pilot " + "very " * 40, "words")):
            self.assertIn(why, resume.drift(bad, fact) or "", bad)
        self.assertIsNone(resume.drift("Acts in CRMs.", "Agents for CRM actions."))
        self.assertIsNone(resume.drift("Runs STT and VAD locally.", "Ran speech-to-text and voice activity detection locally."))

    def test_tailored_wording_in_shared_post(self):
        from pypdf import PdfReader
        r = lambda text, summary="": self.answer(resume={"headline": "AI Engineer", "summary": summary, "facts": ["p0.0", "p0.1", "p0.2"], "skills": ["Python"], "wording": [{"id": "p0.0", "text": text}]})
        _, item = self.post(r("Checked by 204 tests, fact 0 stays true.", "Builds tested tools.")); self.assertEqual(item["status"], "ready", item)
        text = PdfReader(FILES[-1]).pages[0].extract_text(); self.assertIn("Checked by 204 tests", text); self.assertIn("Builds tested tools", text); self.assertNotIn("Fact 0 with", text)
        bad = r("Fact 0 with 900 tests on Kafka.", "Runs 900 servers."); _, item = self.post(bad, bad, who="two"); self.assertEqual(item["status"], "ready", item)       # falls back to the profile's words
        text = PdfReader(FILES[-1]).pages[0].extract_text(); self.assertIn("Fact 0 with 204 tests", text); self.assertNotIn("900", text)

    def test_checker_spots_an_untailored_resume(self):
        import subprocess
        d = Path(TMP) / "check"; d.mkdir(exist_ok=True)
        tex = lambda *b: "\\begin{document}\\begin{itemize}" + "".join("\\item " + x + "\n" for x in b) + "\\end{itemize}\\end{document}"
        (d / "m.tex").write_text(tex("Built A (x, y, z).", "Built B.", "Built C.")); (d / "same.tex").write_text(tex("Built C.", "Built \\textbf{B}.", "Built A (x, y, z).")); (d / "new.tex").write_text(tex("Shipped A to 96\\% of users on Kafka.", "Cut B.", "Built C."))
        run = lambda f: subprocess.run([sys.executable, str(Path(resume.BASE) / "max-resume/scripts/check_resume.py"), str(d / f), "--master", str(d / "m.tex")], capture_output=True, text=True)
        a = run("same.tex"); self.assertEqual(a.returncode, 1); [self.assertIn(w, a.stdout) for w in ("NOT TAILORED", "dense bullets", "built x3")]
        (d / "k.txt").write_text("Kafka"); k = subprocess.run([sys.executable, str(Path(resume.BASE) / "max-resume/scripts/check_resume.py"), str(d / "new.tex"), "--keywords", str(d / "k.txt")], capture_output=True, text=True); self.assertIn("coverage: 100%", k.stdout)     # words after a % sign count
        b = run("new.tex"); self.assertEqual(b.returncode, 0, b.stdout); self.assertNotIn("NOT TAILORED", b.stdout)

    def test_skip_and_pass_on(self):
        iid, item = self.post(self.answer(verdict="skip", better_for_other=True)); self.assertEqual(item["status"], "rejected")
        self.press(self.buttons()["➡️ Try for Two"]); self.assertEqual(len(s.inbox("two")), 1); self.assertEqual(s.load("one")["messages"], {})

    def test_post_without_email(self):
        _, item = self.post(self.answer(contact={"name": "", "role": "", "email": ""}, apply_url="https://co.example/apply"))
        self.assertIsNone(item["message"]); self.press(self.buttons()["✅ I applied"]); self.assertEqual(s.stats(s.load("one"))["applied"], 1)

    def test_pictures_and_strangers(self):
        pic = lambda chat, g=None: bot.handle({"message": {"photo": [{"file_id": "f"}], "chat": {"id": chat, "type": "private"}, **({"media_group_id": g} if g else {})}})
        with mock.patch.object(bot, "download", return_value=(".jpg", b"x")):
            pic(99); self.assertEqual(s.inbox("one"), {}); pic(1, "g"); pic(1, "g"); pic(1)
        self.assertEqual([len(x["images"]) for x in s.inbox("one").values()], [2, 1])
        self.write("https://www.linkedin.com/posts/abc-123"); self.assertEqual(len(s.inbox("one")), 2)

    def test_codex_is_locked_down(self):
        with mock.patch.object(worker, "codex", return_value="codex"), mock.patch.object(worker.subprocess, "run") as r, mock.patch.dict(os.environ, {"MY_API_KEY": "x"}):
            r.return_value.returncode = 1
            with self.assertRaises(s.Refused): worker.ask("x", [])
        cmd, kw = r.call_args.args[0], r.call_args.kwargs; off = {cmd[i + 1] for i, x in enumerate(cmd) if x == "--disable"}
        self.assertEqual(cmd[cmd.index("-s") + 1], "read-only"); self.assertLessEqual({"shell_tool", "unified_exec", "apps", "plugins"}, off)
        self.assertNotIn("MY_API_KEY", kw["env"]); self.assertNotIn(TMP, cmd[cmd.index("-C") + 1])

    def test_bad_drafts_refused(self):
        for bad in ({"body": "Hi [name]"}, {"body": "I hope this email finds you well"}, {"body": "w " * 121},
                    {"proof": "invented"}, {"hook_source": "trust me"}, {"subject": "a\nBcc: x@y.z"}):
            with self.assertRaises(s.Refused, msg=bad): jh.add("one", bundle(**bad))
        b = bundle(); b["contacts"][0]["email_source"] = ""
        with self.assertRaises(s.Refused): jh.add("one", b)

    def test_parallel_writes_keep_everything(self):
        def work():
            for _ in range(10):
                with s.tx("one") as (d, log): d["jobs"][s.new_id("j")] = {"status": "found"}
        ts = [threading.Thread(target=work) for _ in range(5)]
        [t.start() for t in ts]; [t.join() for t in ts]; self.assertEqual(len(s.load("one")["jobs"]), 50)

    def test_dashboard(self):
        self.start()
        srv = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler); dashboard.PORT = srv.server_port
        threading.Thread(target=srv.serve_forever, daemon=True).start(); url = f"http://127.0.0.1:{srv.server_port}"
        self.assertEqual(json.load(urllib.request.urlopen(url + "/data"))["people"]["one"]["contacts"][0]["next"], "Review draft in Telegram")
        self.assertNotIn(b"app_password", urllib.request.urlopen(url + "/data").read())
        self.assertEqual(urllib.request.urlopen(url + "/icon.webp").headers["Content-Type"], "image/webp")
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(urllib.request.Request(url + "/data", headers={"Host": "evil.example"}))
        srv.shutdown(); srv.server_close()

    def test_dashboard_connect_buttons(self):
        cid = "c1"
        with s.tx("one") as (d, log):
            d["companies"]["co"] = {"name": "Acme", "website": "https://acme.example", "summary": "x", "why_now": "hiring", "fit": 80, "verdict": "go", "checks": [], "sources": []}
            d["contacts"][cid] = {"name": "Ann Lee", "role": "CTO", "company": "co", "linkedin": "https://www.linkedin.com/in/ann", "email": "ann@acme.example", "stage": "new"}
            for i, k, ch, st in (("m1", "connect", "linkedin", "draft"), ("m2", "first", "linkedin", "waiting"), ("m3", "first", "email", "draft")):
                d["messages"][i] = {"kind": k, "channel": ch, "status": st, "subject": "Hi", "body": "Hello Ann", "contact": cid, "attachment": None, "created": s.stamp()}
        srv = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler); dashboard.PORT = srv.server_port
        threading.Thread(target=srv.serve_forever, daemon=True).start(); url = f"http://127.0.0.1:{srv.server_port}"
        def press(do, i, fp=None, origin=url):
            rq = urllib.request.Request(url + "/act", json.dumps({"person": "one", "do": do, "id": i, "fp": fp}).encode(), {"Content-Type": "application/json", "Origin": origin})
            try: return urllib.request.urlopen(rq).status
            except urllib.error.HTTPError as e: return e.code
        fp = next(m["fp"] for c in json.load(urllib.request.urlopen(url + "/data"))["people"]["one"]["contacts"] for m in c["messages"] if m["id"] == "m1")
        opened = []
        with mock.patch.object(linkedin_open, "launch", lambda p, u: opened.append(u)), mock.patch.object(linkedin_open, "copy", opened.append):
            self.assertEqual(press("open", "m1", fp, "https://evil.example"), 403)      # another website
            self.assertEqual(press("open", "m1", "wrong"), 409); self.assertEqual(self.status("m1"), "draft"); self.assertEqual(opened, [])
            self.assertEqual(press("open", "m3", None), 409); self.assertEqual(press("sent", "m3", None), 409)      # never email
            self.assertEqual(self.status("m3"), "draft")
            self.assertEqual(press("open", "m1", fp), 200); self.assertEqual(opened, ["Hello Ann", "https://www.linkedin.com/in/ann"])
        self.assertEqual(self.status("m1"), "manual")
        self.assertEqual(press("sent", "m1", fp), 200); self.assertEqual(self.status("m1"), "sent")
        self.assertEqual(press("accepted", cid), 200); self.assertEqual(self.status("m2"), "draft")
        srv.shutdown(); srv.server_close()

    def test_dashboard_records_and_takes_back(self):
        (req, msg), cid = self.ask(); act = lambda do, i=None, text="", fp=None: dashboard.act("one", do, i, fp, text)
        with self.assertRaises(s.Refused): act("sent_plain", msg)
        act("edit", req, "A shorter note"); self.assertEqual(s.load("one")["messages"][req]["body"], "A shorter note")
        d = s.load("one"); fp = s.digest(d["messages"][req], d["contacts"][cid]); start = d
        act("sent_plain", req, fp=fp); self.assertTrue(s.load("one")["messages"][req]["note_dropped"])
        act("takeback"); self.assertEqual({k: v for k, v in s.load("one").items()}, start)
        with self.assertRaises(s.Refused): act("takeback")                               # only once
        act("sent", req, fp=fp); act("accepted", cid); s.edit("one", msg, "Changed elsewhere")
        with self.assertRaises(s.Refused): act("takeback")                               # never overwrites newer changes
        with self.assertRaises(s.Refused): act("closed", cid, "whatever")
        act("replied", cid, "Send your resume"); c = s.load("one")["contacts"][cid]
        self.assertEqual((c["stage"], c["last_reply"], self.status(msg)), ("replied", "Send your resume", "skipped"))
        act("interview", cid); act("closed", cid, "Role filled"); self.assertEqual(s.stats(s.load("one"))["interviews"], 1)
        jid = next(iter(s.load("one")["jobs"])); act("job_applied", jid); self.assertEqual(dashboard.view("one")["done"]["applied"], 1)
        act("takeback"); self.assertEqual(s.load("one")["jobs"][jid]["status"], "found"); act("note", cid, "Likes evals")
        self.assertEqual((s.load("one")["contacts"][cid]["notes"], OUT), ("Likes evals", []))

    def test_take_back_never_restarts_an_email(self):
        mid, cid = self.start(); d = s.load("one"); s.approve("one", mid, s.digest(d["messages"][mid], d["contacts"][cid]), 0)
        dashboard.act("one", "replied", cid); dashboard.act("one", "takeback"); self.assertEqual(self.status(mid), "draft")

    def test_ab_test(self):
        with self.assertRaises(s.Refused): learn.start("one", "nope")
        learn.start("one", "length")
        with self.assertRaises(s.Refused): learn.start("one", "ask")                     # one at a time
        with self.assertRaises(s.Refused): jh.add("one", bundle())                       # side not asked for
        sides = [learn.side("one", "first", f"p{i}@x.example")["side"] for i in range(40)]
        self.assertEqual((sides.count("a"), sides[0]), (20, learn.side("one", "first", "P0@x.example")["side"]))
        got = learn.side("one", "first", "https://in.linkedin.com/in/asha/")["side"]
        good, bad = ("Hi Asha. " + "word " * n for n in ((20, 70) if got == "a" else (70, 20)))
        with self.assertRaises(s.Refused): jh.add("one", bundle(body=bad))
        mid = jh.add("one", bundle(body=good))["messages"][0]; self.assertEqual(s.load("one")["messages"][mid]["side"], got)

    def test_ab_result_waits_then_is_fixed(self):
        eid, sent = learn.start("one", "ask"), s.now() - timedelta(days=20)
        with s.tx("one") as (d, log): d["companies"]["c"] = {"name": "Acme", "fit": 80}
        def fill(side, n, yes, when=sent):
            with s.tx("one") as (d, log):
                for i in range(n):
                    k = s.new_id("p"); d["contacts"][k] = {"name": "x", "role": "CTO", "company": "c", "stage": "contacted", "replied_at": s.stamp(when + timedelta(days=2)) if i < yes else None}
                    d["messages"][s.new_id("m")] = {"kind": "first", "channel": "email", "status": "sent", "sent_at": s.stamp(when), "contact": k, "test": eid, "side": side, "body": "x"}
        r = lambda: learn.result(s.load("one"), eid)
        fill("a", 30, 3); fill("b", 29, 20); fill("b", 5, 5, s.now() - timedelta(days=3))     # recent yeses don't count yet
        self.assertEqual((r()["verdict"], r()["b"]["done"], r()["b"]["sent"]), ("early", 29, 34))
        fill("b", 1, 0, sent + timedelta(days=1)); self.assertEqual(r()["verdict"], "b"); fill("b", 40, 0, sent + timedelta(days=2)); self.assertEqual(r()["b"]["yes"], 20)
        self.assertIn("worked better", learn.stop("one")); self.assertEqual(len(jh.today("one")["lessons"]), 1)
        self.assertAlmostEqual(learn.chance_b(5, 20, 5, 20), .5); self.assertAlmostEqual(learn.chance_b(0, 0, 1, 1), 2 / 3)

    def test_cards_are_short_and_one_at_a_time(self):
        jh.add("one", bundle(body="Hi Asha, is 3 < 5 & true?")); b = bundle("bo@beta.example")
        b["company"].update(name="Beta", website="https://beta.example", fit=70); b["contacts"][0].update(name="Bo", linkedin=None)
        b["jobs"] = []; jh.add("one", b); bot.push("one", 1, limit=1)
        card = SAID[-1]; self.assertEqual((len(SAID), card["parse_mode"]), (1, "HTML"))
        for bit in ("Asha", "Your demo line", "3 &lt; 5 &amp; true?", "asha@acme.example"): self.assertIn(bit, card["text"])
        self.assertNotIn("Sources", card["text"]); mid = self.buttons()["ℹ️ Details"].split(":")[1]
        self.press("info:" + mid); self.assertIn("https://acme.example/jobs", SAID[-1]["text"])
        self.press("s:" + mid); self.assertIn("Bo", SAID[-1]["text"])                    # the next one arrives by itself
        self.cfg(test_mode=True); bot.send_card("one", 1, self.buttons()["⏭ Skip"].split(":")[1]); self.assertIn("your own inbox", SAID[-1]["text"])
        self.assertIn("to approve", bot.plan("one")); self.assertIn("0 requests", bot.numbers("one"))

    def test_card_made_in_test_mode_cannot_send_for_real(self):
        self.cfg(test_mode=True); mid, _ = self.start(); old = self.buttons()["✅ Approve & send"]; self.cfg(test_mode=False)
        for stale in (old, ":".join(old.split(":")[:3])):
            self.press(stale); bot.tick("one", 1); self.assertEqual((self.status(mid), OUT), ("draft", []))
        self.assertIn("Approve sends it to asha@acme.example", SAID[-1]["text"]); self.assertLessEqual(len(self.buttons()["✅ Approve & send"].encode()), 64)
        self.press(self.buttons()["✅ Approve & send"]); bot.tick("one", 1); self.assertEqual(OUT[0]["To"], "asha@acme.example")

    def test_form_remembers_answers(self):
        from playwright.sync_api import sync_playwright
        html = """<form onsubmit="window.sent=1;return false"><label>Full name<input></label><label>Expected salary<input></label><label>Why us?<textarea></textarea></label>
          <label>Work mode<select><option>Pick</option><option>Remote</option><option>Office</option></select></label><label>Gender<select><option>-</option><option>X</option></select></label>
          <fieldset><legend>Can you relocate?</legend><label><input type=radio name=r>Yes</label><label><input type=radio name=r>No</label></fieldset>
          <label>I agree<input type=checkbox></label><div>Resume/CV<input type=file></div><div>Cover letter<input type=file></div><button>Submit</button></form>"""
        pdf = Path(TMP) / "r.pdf"; pdf.write_bytes(b"%PDF-1.4")
        with sync_playwright() as pw:
            br = pw.chromium.launch(); page, ours = br.new_page(), {}; page.set_content(html)
            filled, left, typed = form_fill.step(page, "one", pdf, ours); self.assertEqual((len(filled), typed), (2, {}))
            self.assertEqual(page.evaluate("[...document.querySelectorAll('[type=file]')].map(e=>e.files.length)"), [1, 0])
            page.get_by_label("Expected salary").fill("20 LPA"); page.get_by_label("Why us?").fill("Only true here"); page.get_by_label("Work mode").select_option("Remote")
            page.get_by_label("Gender").select_option("X"); page.get_by_label("Yes").check(); page.get_by_label("Full name").fill("")
            filled, _, typed = form_fill.step(page, "one", pdf, ours); self.assertEqual(filled, [])          # a cleared field stays clear
            self.assertEqual(form_fill.remember("one", typed), 3); self.assertEqual(form_fill.remember("one", typed), 0)
            self.assertEqual(set(form_fill.saved("one")), {"expected salary", "work mode", "can you relocate"}); self.assertEqual(form_fill.saved("two"), {})
            page.set_content('<div><div>First Name</div><div><input name="f_177572000001"></div></div><div>Email<br><input id=e1></div><div>Phone<br><input id=p1></div>'); ours = {}
            self.assertEqual(len(form_fill.step(page, "one", None, ours)[0]), 3); page.evaluate("document.querySelectorAll('input').forEach(e => e.value = '')")
            self.assertEqual(len(form_fill.step(page, "one", None, ours)[0]), 3)                                # the site wiped its form: fill again
            page.set_content(html); filled, left = form_fill.fill(page, "one", pdf)
            self.assertEqual((page.get_by_label("Expected salary").input_value(), page.get_by_label("Yes").is_checked(), page.get_by_label("Work mode").input_value()), ("20 LPA", True, "Remote"))
            self.assertIn("Why us?", left); self.assertIn("Gender", left); self.assertFalse(page.get_by_label("I agree").is_checked()); self.assertIsNone(page.evaluate("window.sent || null")); br.close()
        form_fill.forget("one", "work mode"); self.assertEqual(len(form_fill.saved("one")), 2)

    def test_bot_understands_the_person(self):
        iid, item = self.post(self.answer(verdict="skip", reason="They want people in Mumbai."), text="AI Engineer Intern at Co, Mumbai only. Apply: jobs@co.example, thank you all."); self.assertEqual(item["status"], "rejected")
        self.assertIn("📄 Prepare it anyway", self.buttons()); self.write("any update?"); self.assertIn("was not a match", SAID[-1]["text"])
        self.write("thanks"); self.assertIn("/today", SAID[-1]["text"]); SAID.clear()
        self.write("No worries ready to relocating Mumbai"); self.assertIn("again, knowing this", SAID[-1]["text"]); self.assertNotIn("relocate", s.profile("one")["jobSearch"])   # nothing is saved until they confirm
        self.press(self.buttons()["✅ Yes, prepare it"]); self.assertIn("relocating Mumbai", s.profile("one")["jobSearch"]["relocate"])
        self.write("Whats the update"); self.assertIn("next in line", SAID[-1]["text"]); self.write("/today"); self.assertIn("1 post is being prepared", SAID[-1]["text"]); self.assertIn("Claude or Codex", SAID[-1]["text"])
        asked = []
        with mock.patch.object(worker, "ask", side_effect=lambda q, i: asked.append(q) or self.answer(verdict="skip")): worker.run("one", iid)
        self.assertEqual(s.inbox("one")[iid]["status"], "ready"); self.assertIn("PERSON SAYS\nApply anyway. No worries", asked[0])                 # their decision wins
        self.write("I am not able to relocate"); self.assertIn("didn't understand", SAID[-1]["text"])
        self.assertIsNone(bot.connect(9, "guess")); self.write("/start", 9); self.assertIn("isn't connected yet", SAID[-1]["text"])
        s.write_json(s.PRIVATE / "config.json", {**s.config(), "link": {"code": "abc", "person": "two", "until": s.stamp(s.now() - timedelta(minutes=1))}}); self.assertIsNone(bot.connect(9, "abc"))      # too late

    def test_job_scan_fits_each_person(self):
        import boards
        at = lambda d: s.stamp(s.now() - timedelta(days=d)); p = s.profile("one"); p["jobSearch"] = {"targetRoles": ["AI Engineer Intern"], "locations": ["Pune"]}; s.write_json(s.DATA / "one" / "profile.json", p)
        p = s.profile("two"); p["jobSearch"] = {"targetRoles": ["Data Analyst Engineer"], "locations": ["Pune"], "relocate": "yes"}; s.write_json(s.DATA / "two" / "profile.json", p); s.add_dnc("company", "Badco", "x")
        board = [("1", "AI Engineer", "Pune", at(90), "https://x/1", ""), ("2", "AI Engineer", "Mumbai", at(1), "https://x/2", ""), ("3", "Senior AI Engineer", "Pune", at(1), "https://x/3", ""), ("4", "AI Engineer", "Berlin", at(1), "https://x/4", ""),
                 ("5", "Data Engineer", "Pune", at(1), "https://x/5", ""), ("6", "AI Engineer", "Pune", at(400), "https://x/6", "")]
        feed = [("a", "AI Intern", "Remote, India", at(2), "https://h/a", "", "Farco", ""), ("b", "AI Engineer", "Remote, India", at(2), "https://h/b", "", "Badco", ""), ("c", "ML Engineer", "Remote, India", at(60), "https://h/c", "", "Oldco", "")]
        with mock.patch.object(boards, "fetch", lambda b: (b, board)), mock.patch.object(boards, "himalayas", lambda q, c: feed if c else "HTTPError"):
            s.write_json(s.DATA / "boards.json", [{"ats": "lever", "board": "co"}]); new, counts, bad = boards.scan()
            self.assertEqual([j["url"] for j in new["one"]], ["https://h/a", "https://x/1"]); self.assertEqual((counts["one"]["another city"], counts["one"]["too senior"], counts["one"]["outside India"], counts["one"]["blocked company"], counts["one"]["too old"]), (1, 1, 1, 1, 2))
            self.assertIn("https://x/5", [j["url"] for j in new["two"]]); self.assertTrue(bad); self.assertEqual(boards.scan()[0]["one"], [])        # each job once

    def test_every_kind_of_form_control(self):
        from playwright.sync_api import sync_playwright
        p = s.profile("one"); p.update(location="Pune, India", contact={"email": "one@me.example", "phone": "+91 9000000000", "github": "https://github.com/one-x"}, jobSearch={"currentCity": "Pune"}); s.write_json(s.DATA / "one" / "profile.json", p)
        form_fill.remember("one", {"Can you relocate?": "Yes", "Do you need a visa?": "No", "Notice?": "Now"}); pdf = Path(TMP) / "k.pdf"; pdf.write_bytes(b"%PDF-1.4")
        opts = "<div id=o hidden><div role=option onclick=\"c.value=this.innerText;o.hidden=1;c.setAttribute('aria-expanded','false')\">India +91</div><div role=option>Indonesia +62</div></div>"
        cases = [  # html, filled, left, what the page must hold
            ("<label>Legal Name<input id=x></label>", 1, [], "One Test"), ("<label>First<input id=x></label>", 1, [], "One"), ("<label>Github profile<textarea id=x></textarea></label>", 1, [], "https://github.com/one-x"),
            ("<label>How do you pronounce your name?<input id=x></label>", 0, ["How do you pronounce your name?"], ""), ("<label>Home City<input id=x></label>", 0, ["Home City"], ""), ("<label>Do you have a GitHub account?<input id=x></label>", 0, ["Do you have a GitHub account?"], ""),
            ("<label>City<input id=x></label>", 1, [], "Pune"), ("<label>Current location<input id=x></label>", 1, [], "Pune, India"), ("<label>Country<select id=x><option>Pick<option>India (+91)</select></label>", 1, [], "India (+91)"),
            ("<div><p>Can you relocate?</p><label><input type=radio name=r value=y id=x>Yes</label><label><input type=radio name=r>No</label></div>", 1, [], "true"),
            ("<div><p>Can you start?</p><label><input type=radio name=r id=x>Yes</label><label><input type=radio name=r>No</label></div>", 0, ["Can you start?"], "false"),
            ("<div><label>Do you need a visa?</label><div><button type=button>Yes</button><button type=button id=x onclick=\"this.innerText='No!'\">No</button></div></div>", 1, [], "No!"),
            ("<div><label>Do you need a visa?</label><div><button>Yes</button><button id=x>No</button></div></div>", 0, ["Do you need a visa?"], "No"),                    # would submit the form
            ("<div><p>Which languages?</p><label><input type=checkbox name=l id=x>Hindi</label><label><input type=checkbox name=l>Tamil</label></div>", 0, ["Which languages?"], "false"),
            ("<label>I agree *<input type=checkbox id=x required></label>", 0, ["Tick yourself: I agree"], "false"), ("<label>News<input type=checkbox id=x></label>", 0, [], "false"),
            ("<label for=c>Country</label><input id=c role=combobox aria-haspopup=listbox oninput='o.hidden=0'>" + opts, 1, [], "India +91"), ("<label for=c>City</label><input id=c role=combobox oninput='o.hidden=0'>" + opts, 0, ["City"], ""),
            ("<span id=l>Visa type</span><div id=x role=combobox tabindex=0 aria-labelledby=l>Select</div>", 0, ["Visa type"], "Select"), ("<p>About you</p><div id=x contenteditable=true style='min-height:20px'></div>", 0, ["About you"], ""),
            ("<div style='position:absolute;left:-999px'><label>Email<input id=x></label></div>", 0, [], ""), ("<label>Email (leave blank)<input id=x></label>", 0, [], ""),
            ("<div id=h></div><script>h.attachShadow({mode:'open'}).innerHTML='<label>Email<input id=x></label>'</script>", 1, [], "one@me.example"),
            ("<label>R\u00e9sum\u00e9<input id=x type=file></label>", 1, [], "k.pdf"), ("<div><label>Photo<input id=x type=file></label><label>Resume<input type=file></label></div>", 1, ["Photo  x Photo"], "")]
        value = "() => { const r = document.getElementById('h')?.shadowRoot || document, e = r.querySelector('#x,#c'); return e.type === 'file' ? e.files[0]?.name || '' : ['radio', 'checkbox'].includes(e.type) ? String(e.checked) : e.tagName === 'BUTTON' ? e.innerText : e.value ?? e.innerText }"
        with sync_playwright() as pw:
            br = pw.chromium.launch(); page = br.new_page()
            for html, n, left, want in cases:
                page.set_content(f"<form onsubmit='window.sent=1;return false'><input aria-label=Zz value=z>{html}<button>Submit</button></form>"); ours = {}
                got = form_fill.step(page, "one", pdf, ours); self.assertEqual((len(got[0]), got[1], page.evaluate(value), page.evaluate("window.sent || 0")), (n, left, want, 0), html)
                self.assertEqual(form_fill.step(page, "one", pdf, ours)[0], [], html)                      # nothing is done twice
            br.close()

    def test_tell_claude_is_never_part_of_a_message(self):
        (req, _), cid = self.ask(); before = s.load("one")["messages"]
        dashboard.act("one", "tell", cid, None, "LinkedIn profile not found"); self.assertEqual(s.load("one")["messages"], before)
        self.assertEqual(jh.today("one")["requests_from_person"][0]["request"], "LinkedIn profile not found")
        dashboard.act("one", "takeback"); self.assertEqual(s.asks(s.load("one")), [])
        jid = next(iter(s.load("one")["jobs"])); dashboard.act("one", "tell", jid, None, "Is this remote?"); jh.main(["done", "one", jid])
        self.assertEqual(jh.today("one")["requests_from_person"], [])
        with self.assertRaises(s.Refused): dashboard.act("one", "tell", "nope", None, "hello")

    def test_tailored_resume_is_used_by_the_form(self):
        with s.tx("one") as (d, log):
            d["jobs"]["jtail"] = {"title": "AI", "url": "https://x.example/job", "company": "c", "status": "wanted"}
        f = s.DATA / "one" / "jobs" / "tail.pdf"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"%PDF-1.4")
        with self.assertRaises(s.Refused):
            jh.main(["resume", "one", "jtail", "resumes/other.pdf"])
        with self.assertRaisesRegex(s.Refused, "max-resume template"):                    # drawn by some other tool
            jh.main(["resume", "one", "jtail", "data/one/jobs/tail.pdf"])
        jh.main(["resume", "one", "jtail", "data/one/jobs/tail.pdf", "own"])
        f.with_suffix(".tex").write_text("x")
        jh.main(["resume", "one", "jtail", "data/one/jobs/tail.pdf"])
        self.assertEqual(form_fill.pick("one", "jtail")[1].name, "tail.pdf")

    def test_zoho_style_form(self):
        from playwright.sync_api import sync_playwright
        p = s.profile("one"); p.update(location="Pune, India", contact={"email": "one@me.example", "phone": "+91-9000000000"}, skills={"a": {"items": ["Python", "RAG"], "evidence": ["x"]}},
            experience=[{"title": "AI", "company": "Co", "employmentType": "full-time", "startDate": "2020-01", "endDate": "2021-06"}, {"title": "B", "company": "C2", "employmentType": "contract", "startDate": "2010-01", "endDate": "2019-01"}])
        s.write_json(s.DATA / "one" / "profile.json", p)
        row = lambda name, inner: f"<div class=row><div>{name} *</div>" + "<div>" * 8 + inner + "</div>" * 8 + "</div>"
        html = "<div>" + row("First Name", "<span>-None-</span><input name=rec-1>") + row("Mobile", "<span>(+91)</span><input name=rec-2>") + row("City", "<input id=inputId>") + row("Country", "<input name=rec-3>") \
            + row("Skill Set", "<input id=sk placeholder='Search and add skills' onkeydown=\"if(event.key==='Enter'){window.got=(window.got||[]).concat(this.value);this.value=''}\">") \
            + row("Experience in Years", "<input id=ex>") + row("Current Salary", "<span>x</span><input id=sal>") + "<div>Cover Letter<input type=file id=cl></div></div>"
        pdf = Path(TMP) / "c.pdf"; pdf.write_bytes(b"%PDF-1.4")
        with sync_playwright() as pw:
            br = pw.chromium.launch(); page, ours = br.new_page(), {}; page.set_content(html)
            _, left, _ = form_fill.step(page, "one", pdf, ours, pdf)
            self.assertEqual(page.evaluate("[...document.querySelectorAll('input:not([type=file])')].map(e => e.value)"), ["One", "9000000000", "Pune", "India", "", "1.5", ""])
            self.assertEqual((page.evaluate("window.got"), page.evaluate("document.querySelector('#cl').files.length"), left), (["Python", "RAG"], 1, ["Current Salary"]))
            form_fill.step(page, "one", pdf, ours, pdf); self.assertEqual(page.evaluate("window.got.length"), 2)        # added once
            page.set_content("<form onsubmit='window.sent=1;return false'><label>Skills<input placeholder='Add skills'></label><button>Go</button></form>"); self.assertEqual(form_fill.step(page, "one", None, {})[0], [])
            self.assertEqual(page.evaluate("[window.sent || 0, document.querySelector('input').value]"), [0, ""])
            page.locator("input").press("Enter"); self.assertEqual(page.evaluate("window.sent"), 1); br.close()          # the person can still submit
        self.assertFalse(form_fill.worth_saving("inputId", "Pune")); self.assertIsNone(form_fill.phone_for({"code": "1"}, "+91-9000000000"))

    def test_cover_letter(self):
        jid = jh.add("one", bundle())["jobs"][0]; f = Path(TMP) / "letter.txt"; f.write_text("Hello team,\n\nI build 100% real things & test them.\n\nOne Test", encoding="utf-8")
        jh.main(["cover", "one", jid, str(f)]); self.assertTrue(form_fill.cover_for("one", jid).is_file())
        f.write_text("Dear [company]", encoding="utf-8")
        with self.assertRaises(s.Refused): jh.main(["cover", "one", jid, str(f)])

    def test_form_opens_only_from_a_real_link(self):
        jid = jh.add("one", bundle())["jobs"][0]; runs = []
        with mock.patch.object(dashboard.subprocess, "Popen", lambda a, **k: runs.append(a) or mock.Mock(poll=lambda: None)):
            for bad in ("https://www.linkedin.com/jobs/1", "inbox:x1", "http://acme.example"):
                with s.tx("one") as (d, log): d["jobs"][jid]["url"] = bad
                with self.assertRaises(s.Refused): dashboard.act("one", "form", jid)
            with s.tx("one") as (d, log): d["jobs"][jid]["url"] = "https://acme.example/jobs/1"
            dashboard.act("one", "form", jid); self.assertEqual((len(runs), runs[0][-2:]), (1, ["one", jid]))
            with self.assertRaises(s.Refused): dashboard.act("one", "form", jid)                              # one at a time
        dashboard.FORM.clear(); self.assertEqual(s.load("one")["jobs"][jid]["status"], "wanted")

    def test_form_fill_never_submits(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            br = pw.chromium.launch(); page = br.new_page()
            page.set_content("""<form onsubmit="window.sent=1;return false"><label>First name<input></label><label>Email<input type=email></label>
              <label>Expected salary<input></label><label>Current company name<input></label><label>I agree<input type=checkbox></label><button>Submit</button></form>""")
            filled, left = form_fill.fill(page, "one")
            self.assertEqual(filled, ["First name", "Email"]); self.assertIn("Expected salary", left)
            self.assertIn("Current company name", left); self.assertIsNone(page.evaluate("window.sent || null")); br.close()


    # ---------- setup, always on, sharing ----------
    def test_runner_restarts_a_part_and_allows_one_copy(self):
        import socket, time, run
        with socket.socket() as x:
            x.bind(("127.0.0.1", 0))
            port = x.getsockname()[1]
        folder = Path(tempfile.mkdtemp())
        (folder / "part.py").write_text("import pathlib, time\nf = pathlib.Path(__file__).with_name('starts')\n"
                                        "n = len(f.read_text()) if f.exists() else 0\nf.write_text('x' * (n + 1))\ntime.sleep(60 if n else 0)\n")
        done = []
        real = time.time
        with mock.patch.object(run, "PORT", port), mock.patch.object(run.time, "time", lambda: real() * 20):
            t = threading.Thread(target=lambda: done.append(run.main(("part.py",), folder)))
            t.start()
            end = real() + 25
            while real() < end and not ((folder / "starts").exists() and len((folder / "starts").read_text()) == 2):
                time.sleep(0.2)
            self.assertEqual(run.main(("part.py",), folder), "already running")
            self.assertEqual(run.ask("status"), {"part.py": True})
            self.assertIsNone(run.elsewhere())
            with mock.patch.object(s, "ROOT", folder):
                there = run.ask("where")["root"]                 # the running copy answers with its own folder
            self.assertEqual(there, str(folder))
            with mock.patch.object(run, "ask", lambda w: {"root": str(folder)}):
                self.assertEqual(run.elsewhere(), str(folder))
            with mock.patch.object(run, "ask", lambda w: {"part.py": True}):
                self.assertIsNone(run.elsewhere())               # an older copy that doesn't know the question
            self.assertEqual(run.ask("stop"), {"part.py": False})
            t.join(10)
            self.assertIsNone(run.ask("status"))
        self.assertEqual(done, ["stopped"])
        self.assertIn("part.py stopped with code 0", (s.PRIVATE / "run.log").read_text())

    def test_setup_adds_a_person_and_never_prints_the_password(self):
        import contextlib, io, setup
        before = s.read_json(s.PRIVATE / "config.json", {})
        typed = iter(["Nila Rao", "nila@example.com", "", "", "", "Pune", "AI Engineer, Voice AI", "Pune, Remote", "15 days", "9 LPA", "Oldco", "send@example.com"])
        out = io.StringIO()
        try:
            with mock.patch("builtins.input", lambda q: next(typed)), mock.patch.object(setup.getpass, "getpass", lambda q: "1:" + "a" * 35 if "token" in q else "abcd efgh abcd efgh"), \
                 mock.patch.object(setup.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b'{"result": {"username": "my_bot"}}')), mock.patch.object(setup.run, "background", lambda: "Dashboard: x"), \
                 mock.patch.object(setup.time, "sleep", lambda n: bot.on_text(77, "/start " + s.config()["link"]["code"]) if s.config().get("link") else None), \
                 mock.patch.object(setup.smtplib, "SMTP_SSL"), contextlib.redirect_stdout(out):
                setup.person("nila")
            p, me = s.profile("nila"), s.config()["people"]["nila"]
            self.assertEqual((p["name"], p["jobSearch"]["targetRoles"], p["experience"]), ("Nila Rao", ["AI Engineer", "Voice AI"], []))
            self.assertEqual((me["telegram_id"], me["email"]["app_password"], me["email"]["address"]), ("77", "abcdefghabcdefgh", "send@example.com"))
            self.assertIn("https://t.me/my_bot?start=", out.getvalue()); self.assertNotIn("link", s.config())         # the code works once
            self.assertEqual({k: v for k, v in s.config()["people"].items() if k != "nila"}, before.get("people", {}))
            self.assertTrue(any(e["value"] == "Oldco" for e in s.dnc()))
            self.assertNotIn("abcd", out.getvalue())
            self.assertIn("[todo] nila: profile", out.getvalue())
            worker.brief("nila")                                 # an empty profile doesn't break anything
            dashboard.payload()
        finally:
            import shutil
            shutil.rmtree(s.DATA / "nila")
            s.write_json(s.PRIVATE / "config.json", before)

    def test_shared_copy_has_no_private_files_and_refuses_names(self):
        import setup, zipfile
        root = Path(tempfile.mkdtemp())
        for f, text in {"job-hunt/SKILL.md": "clean", "max-resume/SKILL.md": "clean", "private/chrome/x": "login", "resumes/a.pdf": "cv"}.items():
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(text)
        with mock.patch.object(s, "ROOT", root), mock.patch.object(setup, "private_words", lambda: {"nila rao"}):
            names = zipfile.ZipFile(setup.share()).namelist()
            self.assertFalse([n for n in names if "chrome" in n or "resumes" in n or "profile" in n])
            self.assertIn("JobHunt/private/config.json", names)
            (root / "job-hunt/SKILL.md").write_text("made by Nila Rao")
            with self.assertRaises(s.Refused):
                setup.share()

    def test_commit_check_stops_private_details(self):
        import setup, subprocess
        root = Path(tempfile.mkdtemp()); git = lambda *a: subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)
        git("init"); (root / ".gitignore").write_text("data/\n"); (root / "data").mkdir(); (root / "data/x").write_text("nila rao"); (root / "a.md").write_text("clean")
        with mock.patch.object(s, "ROOT", root), mock.patch.object(setup, "private_words", lambda: {"nila rao"}):
            self.assertEqual(setup.check(), 2)
            (root / "a.md").write_text("by Nila Rao"); git("add", "a.md"); (root / "a.md").write_text("clean again")      # what is staged counts
            with self.assertRaises(s.Refused): setup.check()
            (root / "README.md").write_text("git clone https://github.com/nila/x.git"); git("remote", "add", "origin", "https://github.com/nila/x.git")
            with mock.patch.object(setup, "private_words", lambda: {"nila", "nila rao"}):
                git("add", "a.md"); setup.check(); (root / "README.md").write_text("by nila rao")
                with self.assertRaises(s.Refused): setup.check()
            (root / "README.md").unlink()
            git("add", "a.md"); setup.check(); git("add", "-f", "data/x")
            with self.assertRaises(s.Refused): setup.check()

    def test_only_the_exact_credit_may_name_the_author(self):
        import setup
        with mock.patch.object(setup, "private_words", lambda: {"nila", "nila rao"}), mock.patch.object(setup, "CREDITS", ("author: Nila Rao",)):
            self.assertEqual(setup.find_private({"a.md": b"author: Nila Rao"}), [])
            self.assertTrue(setup.find_private({"a.md": b"author: Nila Rao. Call Nila"}))
            self.assertTrue(setup.find_private({"a.md": b"Nila Rao"}))

    def test_unknown_ownership_stays_off_resumes(self):
        import subprocess
        fact = lambda scope: {"text": f"Built {scope}", "status": "stated", "source": "resume", "scope": scope}
        p = {"name": "A", "contact": {}, "skills": {}, "education": [], "projects": [{"slug": "g", "name": "Gargi", "highlights": [fact("unknown"), fact("team")]}],
             "experience": [{"title": "Intern", "company": "CRO", "startDate": "2025-09", "highlights": [fact("individual")]}]}
        self.assertEqual(sorted(resume.facts(p).values()), ["Built individual", "Built team"])
        f = Path(TMP) / "p.json"; f.write_text(json.dumps(p), encoding="utf-8")
        tool = Path(__file__).resolve().parents[2] / "max-resume/scripts/validate_profile.py"
        out = subprocess.run([sys.executable, str(tool), str(f)], capture_output=True, text=True, encoding="utf-8").stdout
        for word in ("NOT COMPLETE", "Gargi: did they build it", "CRO: which month did it end"): self.assertIn(word, out)

    def test_resume_looks_the_same_without_latex(self):
        from pypdf import PdfReader
        fact = lambda t, **k: {"text": t, "status": "stated", **k}
        p = {"name": "Nila Rao", "headline": "AI Engineer", "location": "Pune", "summary": "Builds R&D tools_for 100% real users. " * 3, "contact": {"email": "n@me.example", "phone": "+91 90000 00000", "github": "https://github.com/n_r"},
             "experience": [{"title": "Engineer", "company": "Acme & Co", "startDate": "2025-01", "endDate": "Present", "highlights": [fact(f"Cut the wait from 9 to {i} minutes for people who \u201cneeded\u201d it, measured across 1,200 tickets and three teams", bold=[f"{i} minutes"]) for i in range(4)]}],
             "projects": [{"slug": "g", "name": "Gargi", "tagline": "tutor", "links": {"repo": "https://github.com/n/g"}, "highlights": [fact("Built a tutor")]}],
             "skills": {"a": {"items": ["Python", "C#"], "evidence": ["g"]}}, "education": [{"degree": "B.Sc.", "field": "Maths", "institution": "X", "year": "2024"}]}
        got = {}
        for name, exe in (("latex", resume.compiler()), ("own", None)):
            pdf = Path(TMP) / name / "r.pdf"
            with mock.patch.object(resume, "compiler", lambda: exe): resume.write(p, resume.master(p), pdf)
            r = PdfReader(str(pdf)); page = r.pages[0]
            got[name] = (sorted("".join(page.extract_text().split()).replace("\u00a0", "")), sorted(a.get_object()["/A"]["/URI"] for a in page["/Annots"]), {f.get_object()["/BaseFont"].split("+")[-1] for f in page["/Resources"]["/Font"].values()})
        self.assertEqual(got["own"][:2], got["latex"][:2]); self.assertEqual(got["own"][2], {"/XCharter-Roman", "/XCharter-Bold"})
        with mock.patch.object(resume, "compiler", lambda: None):
            resume.letter(p, "Hello team,\n\nI build things.", Path(TMP) / "own/l.pdf")
            p["summary"] = "\u0928\u092e\u0938\u094d\u0924\u0947"
            with self.assertRaisesRegex(s.Refused, "not in the font"): resume.write(p, resume.master(p), Path(TMP) / "own/x.pdf")

    def test_backup_refuses_what_it_does_not_know(self):
        with mock.patch.object(resume, "compiler", lambda: None):
            for body in (r"\includegraphics{a.png}", r"\begin{tabular}{l}x\end{tabular}", "$x$", r"\input{secret}"):
                f = Path(TMP) / "bad.tex"; f.write_text(r"\newcommand{\resumeHeading}[3]{}" + r"\begin{document}" + body + r"\end{document}", encoding="utf-8")
                with self.assertRaises(s.Refused, msg=body): resume.compile_tex(f)
                self.assertFalse(f.with_suffix(".pdf").exists())

    def test_compiler_download_is_checked(self):
        import importlib.util, io
        spec = importlib.util.spec_from_file_location("build_pdf", Path(__file__).resolve().parents[2] / "max-resume/scripts/build_pdf.py")
        build = importlib.util.module_from_spec(spec); spec.loader.exec_module(build)
        folder = Path(tempfile.mkdtemp()) / "t"
        with mock.patch.object(build.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"not tectonic")), self.assertRaisesRegex(SystemExit, "checksum"):
            build.install_engine(folder)
        self.assertFalse(folder.exists())

    def test_new_person_without_questions(self):
        import setup
        setup.new("nila", "Nila Rao"); self.assertEqual(s.profile("nila")["name"], "Nila Rao"); worker.brief("nila")
        with self.assertRaises(s.Refused): setup.new("nila", "Someone Else")

    def test_skill_folder_alone_gets_the_whole_project(self):
        """What happens after "install this skill": only job-hunt/ is copied into the AI tool's skills folder."""
        import shutil, subprocess
        code, box = Path(__file__).resolve().parents[2], Path(tempfile.mkdtemp())
        run = lambda *a, **k: subprocess.run([str(x) for x in a], capture_output=True, text=True, encoding="utf-8", errors="replace", **k)
        for name in run("git", "ls-files", "-co", "--exclude-standard", cwd=code).stdout.splitlines():
            if name.split("/")[0] in ("job-hunt", "max-resume", "AGENTS.md", ".gitignore") and (code / name).is_file():
                (box / "origin" / name).parent.mkdir(parents=True, exist_ok=True); shutil.copy(code / name, box / "origin" / name)
        run("git", "init", "-q", "-b", "main", cwd=box / "origin"); run("git", "add", "-A", cwd=box / "origin")
        run("git", "-c", "user.name=t", "-c", "user.email=t@t.example", "commit", "-qm", "x", cwd=box / "origin")
        skills, work, home = box / "skills", box / "work", box / "home"
        shutil.copytree(code / "job-hunt", skills / "job-hunt"); (home / "AppData/Local").mkdir(parents=True); (home / "AppData/Roaming").mkdir(); s.write_json(work / "data/asha/profile.json", {"name": "Asha"})
        env = {**{k: v for k, v in os.environ.items() if k != "JOBHUNT_HOME"}, "USERPROFILE": str(home), "HOME": str(home), "TECTONIC_CACHE_DIR": os.environ.get("TECTONIC_CACHE_DIR") or str(Path(os.environ.get("LOCALAPPDATA", Path.home() / ".cache")) / "TectonicProject/Tectonic"),
               "PATH": str(code / "tools/tectonic") + os.pathsep + os.environ["PATH"],
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{(box / 'origin').as_uri()}.insteadOf", "GIT_CONFIG_VALUE_0": "https://github.com/parthmax2/JobHunt.git"}
        tool = lambda name, *a, at=work: run(sys.executable, skills / "job-hunt/scripts" / name, *a, cwd=at, env=env)
        for name, a in (("jh.py", ["today", "asha"]), ("setup.py", []), ("setup.py", ["new", "nila", "Nila"])):
            got = tool(name, *a); self.assertEqual(got.returncode, 1, name); self.assertIn("only the job-hunt skill folder", got.stderr)
        self.assertFalse((skills / "data").exists())                                        # nothing personal lands in the skills folder
        got = tool("setup.py", "install"); self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
        self.assertTrue((work / "JobHunt/data/asha/profile.json").is_file()); self.assertTrue((work / "data/asha/profile.json").is_file())
        self.assertIn("JobHunt/AGENTS.md", (work / "AGENTS.md").read_text(encoding="utf-8"))               # a chat opened here still finds the rules
        elsewhere = box / "other"; elsewhere.mkdir()
        self.assertEqual(tool("setup.py", "new", "nila", "Nila Rao", at=elsewhere).returncode, 0)          # finds the project from any folder
        self.assertTrue((work / "JobHunt/data/nila/profile.json").is_file())
        self.assertEqual(tool("setup.py", "install").returncode, 0)                                         # safe to repeat

    def test_cloning_beside_an_older_setup_brings_the_people(self):
        import setup
        box = Path(tempfile.mkdtemp()); new = box / "JobHunt"; new.mkdir()
        s.write_json(box / "data/asha/profile.json", {"name": "Asha"}); s.write_json(box / "data/asha/pipeline.json", {"jobs": {"j1": {}}}); (box / "jh.py").write_text("old")
        setup.bring(box, new); setup.signpost(box, new)
        self.assertEqual(s.read_json(new / "data/asha/pipeline.json", {}), {"jobs": {"j1": {}}}); self.assertTrue((box / "data/asha/profile.json").is_file())
        self.assertIn("jh.py", (box / "AGENTS.md").read_text(encoding="utf-8"))
        s.write_json(new / "data/asha/profile.json", {"name": "Newer"}); setup.bring(box, new)
        self.assertEqual(s.read_json(new / "data/asha/profile.json", {})["name"], "Newer")                    # never overwritten
        (box / "AGENTS.md").write_text("mine"); setup.signpost(box, new); self.assertEqual((box / "AGENTS.md").read_text(), "mine")

    def test_background_start_opens_the_dashboard(self):
        import socket, subprocess, time
        with socket.socket() as x:
            x.bind(("127.0.0.1", 0)); port = x.getsockname()[1]
        env = {**os.environ, "JOBHUNT_PORT": str(port)}; tool = Path(jh.__file__).with_name("run.py")
        go = lambda word: subprocess.run([sys.executable, str(tool), word], env=env, stdout=subprocess.PIPE, text=True, timeout=60).stdout
        self.cfg(test_mode=True)                                                              # no Telegram token
        try:
            self.assertIn(f"Dashboard: http://127.0.0.1:{port}", go("start")); self.assertIn(str(port), go("start"))
            self.assertIn("'bot.py': False", go("status")); self.assertIn("'dashboard.py': True", go("status"))
        finally:
            self.assertIn("stopped", go("stop"))
        self.assertIn("not running", go("status"))

    def test_autostart_can_be_undone(self):
        import setup
        if os.name != "nt":
            self.skipTest("Windows only")
        f = Path(tempfile.mkdtemp()) / "job-hunt.vbs"
        with mock.patch.object(setup, "shortcut", lambda: f):
            setup.autostart(True)
            self.assertIn("run.py", f.read_text(encoding="utf-16"))
            self.assertTrue(setup.starts_here())
            f.write_text('Run "C:\\other\\run.py"', encoding="utf-16")
            self.assertFalse(setup.starts_here())
            setup.autostart(False)
            self.assertFalse(f.exists())


if __name__ == "__main__":
    unittest.main()
