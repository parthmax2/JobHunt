"""Telegram approval bot. Run: python bot.py   (stop with Ctrl+C)"""
import html, json, re, secrets, subprocess, sys, time, urllib.error, urllib.request, uuid
from pathlib import Path
import linkedin_open, mailer, store as s

ASKING = re.compile(r"\b(updates?|status|progress|(is|are) (it|they|that|this|my \w+) (done|ready)|(done|ready) ?(yet|\?)|how long|how much time|where is|what happened|kya hua|ho gaya|hua kya|kitna time)(\b|$|(?<=\?))", re.I)
SMALL_TALK = re.compile(r"^\W*(ok(ay)?|thanks?( you)?|thx|hi+|hello|hey|yes|no|cool|great|nice|fine|theek( hai)?|thik( hai)?|achha?|haan?|nahi)\W*$", re.I)
MOVING = re.compile(r"\b(relocat\w*|shift(ing)? to|mov(e|ing) to)\b", re.I)
NOT_MOVING = re.compile(r"\b(not|can'?t|cannot|don'?t|won'?t|never|nahi)\b", re.I)
NO_NOTE = "(No note: just click Connect)"
STATE = s.PRIVATE / "bot_state.json"
HELP = ("Send me a screenshot or the text of a job post and I'll prepare the application. Ask \"any update?\" while you wait.\n\n/today  plan for today\n/next  show what is waiting for you\n/due  follow-ups\n/stats  your numbers\n"
        "/pause  stop sending  /resume  start again\n/cancel  stop editing")


def api(method, **params):
    req = urllib.request.Request(f'https://api.telegram.org/bot{s.config()["telegram_token"]}/{method}',
                                 json.dumps(params).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)["result"]


def x(text, limit=None):
    """Safe inside a formatted message; long text is shortened when a limit is given."""
    text = str(text or "").strip()
    return html.escape(text if not limit or len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…", quote=False)


def show(chat, text, buttons=None):
    """One formatted message. Everything that isn't ours must go through x() first."""
    extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
    api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", link_preview_options={"is_disabled": True}, **extra)


def say(chat, text, buttons=None):
    chunks = [text[i:i + 3900] for i in range(0, len(text), 3900)] or [""]
    for i, chunk in enumerate(chunks):
        extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons and i == len(chunks) - 1 else {}
        api("sendMessage", chat_id=chat, text=chunk, link_preview_options={"is_disabled": True}, **extra)


def send_file(chat, path, caption=""):
    mark, path = uuid.uuid4().hex, Path(path)
    head = "".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in (("chat_id", chat), ("caption", caption)))
    body = (head + f'--{mark}\r\nContent-Disposition: form-data; name="document"; filename="{path.name}"\r\n'
            'Content-Type: application/pdf\r\n\r\n').encode() + path.read_bytes() + f"\r\n--{mark}--\r\n".encode()
    req = urllib.request.Request(f'https://api.telegram.org/bot{s.config()["telegram_token"]}/sendDocument', body,
                                 {"Content-Type": f"multipart/form-data; boundary={mark}"})
    urllib.request.urlopen(req, timeout=60).read()


def download(file_id):
    info = api("getFile", file_id=file_id)
    if info.get("file_size", 0) > 10_000_000:
        raise s.Refused("that picture is over 10 MB")
    with urllib.request.urlopen(f'https://api.telegram.org/file/bot{s.config()["telegram_token"]}/{info["file_path"]}', timeout=60) as r:
        return Path(info["file_path"]).suffix or ".jpg", r.read(10_000_001)


def btn(text, *parts):
    return {"text": text, "callback_data": ":".join(parts)}


def person_for(chat):
    for name, p in s.config().get("people", {}).items():
        if p.get("telegram_id") and str(p["telegram_id"]) == str(chat):
            return name
    return None


def state(**changes):
    st = s.read_json(STATE, {})
    if changes:
        st.update(changes)
        s.write_json(STATE, st)
    return st


# ---------- cards ----------
FIT = {"go": "🟢 Good match", "careful": "🟡 Be careful", "skip": "🔴 Poor match"}


def send_card(person, chat, mid):
    """Everything needed to decide, in one message: who, why now, the exact text, and what Approve does."""
    d = s.load(person)
    m = d["messages"][mid]
    c = d["contacts"][m["contact"]]
    co = d["companies"][c["company"]]
    email, fp = m["channel"] == "email", s.digest(m, c)
    title = {"connect": "🤝 Connect with", "first": "✉️ Email" if email else "💬 Message", "followup": "🔁 Follow up with", "reply": "↩️ Reply to"}[m["kind"]]
    lines = [f'<b>{title} {x(c["name"])}</b>', x(f'{c["role"]}, {co["name"]}'), f'{FIT[co["verdict"]]} · {co["fit"]}/100', f'💡 {x(co["why_now"], 220)}', ""]
    if m.get("subject"):
        lines.append(f'<b>{x(m["subject"])}</b>')
    lines.append(f'<blockquote>{x(m["body"] or NO_NOTE)}</blockquote>')
    if m.get("attachment"):
        send_file(chat, s.attachment(m), f'Resume for {c["name"]}, {co["name"]}')
        lines.append("📎 With the resume above")
    lines.append(("🧪 <b>Test:</b> Approve sends it to <b>your own inbox</b>, not to " + x(c.get("email")) if mailer.test_mode()
                  else f'📤 Approve sends it to {x(c.get("email"))}') if email else "👉 Approve, then you send it on LinkedIn")
    show(chat, "\n".join(lines), [[btn("✅ Approve & send" if email else "✅ Approve", "a", mid, fp, "test" if mailer.test_mode() else "live"), btn("✏️ Edit", "e", mid)],
                                  [btn("⏭ Skip", "s", mid), btn("ℹ️ Details", "info", mid)]])
    with s.tx(person) as (d, log):
        d["messages"][mid]["card_sent"] = True


def send_details(person, chat, mid):
    d = s.load(person)
    m = d["messages"][mid]
    c = d["contacts"][m["contact"]]
    co = d["companies"][c["company"]]
    lines = [co["name"], co["summary"], "", "Checked:"] + [f'• {k["name"]}: {k["result"]}' for k in co.get("checks", [])]
    lines += ["", f'Contact: {c.get("email") if m["channel"] == "email" else c.get("linkedin")}', f'Your proof: {m.get("proof") or "none named"}']
    links = [u for u in dict.fromkeys([*co.get("sources", []), m.get("hook_source") or ""]) if u.startswith("http")]
    say(chat, "\n".join(lines + (["", "Sources:"] + links if links else [])),
        [[btn("🚫 Never contact", "n", mid)]] if m["status"] == "draft" else None)


def send_job(person, chat, jid):
    d = s.load(person)
    j = d["jobs"][jid]
    co = d["companies"][j["company"]]
    gaps = [g for g in j.get("gaps", []) if g]
    show(chat, f'<b>💼 {x(j["title"])}</b>\n{x(", ".join(v for v in (co["name"], j.get("location")) if v))}\n{FIT[co["verdict"]]} · {j["fit"]}/100\n\n'
               f'{x(j["summary"], 300)}' + ("\n\n<b>Gaps</b>\n" + "\n".join("• " + x(g, 120) for g in gaps[:4]) if gaps else "") + f'\n\n{x(j["url"])}',
         [[btn("📄 Prepare application", "jw", jid), btn("⏭ Skip", "js", jid)]])
    with s.tx(person) as (d, log):
        d["jobs"][jid]["card_sent"] = True


def push(person, chat, limit=5, again=False):
    d, n = s.load(person), 0
    order = {"reply": 0, "followup": 1, "first": 2, "connect": 3}
    drafts = [(order[m["kind"]], -d["companies"][d["contacts"][m["contact"]]["company"]]["fit"], i)
              for i, m in d["messages"].items() if m["status"] == "draft" and (again or not m.get("card_sent"))]
    for _, _, mid in sorted(drafts)[:limit]:
        send_card(person, chat, mid)
        n += 1
    for jid, j in list(d["jobs"].items()):
        if n < limit and j["status"] == "found" and (again or not j.get("card_sent")):
            send_job(person, chat, jid)
            n += 1
    return n


def next_card(person, chat):
    """After each decision, bring the next one. Nothing piles up in the chat."""
    if not push(person, chat, limit=1):
        left = sum(m["status"] == "draft" for m in s.load(person)["messages"].values())
        say(chat, f"{left} still waiting for a decision. Tap /next to see them." if left else "🎉 All done. Nothing else is waiting.")


def show_post(person, chat, iid, item):
    """Tell the person what happened to a post they shared."""
    what = f'{item.get("title") or "Post"} at {item.get("company") or "unknown company"}'
    other = next((o for o in s.people() if o != person), None)
    pass_on = [[btn(f"➡️ Try for {s.profile(other)['name'].split()[0]}", "g", iid)]] if other and item.get("better_for_other") else None
    if item["status"] == "found":
        say(chat, f'🆕 {what}\n{item.get("location", "")}\n{item["url"]}', [[btn("📄 Prepare", "w", iid), btn("⏭ Skip", "d", iid)]])
    elif item["status"] == "rejected":
        say(chat, f'🙅 Not for you: {what}\n{item["reason"]}' + ("\n\nDid I get something wrong? Tell me, for example: I can relocate." if item.get("title") else ""),
            ([[btn("📄 Prepare it anyway", "again", iid)]] if item.get("title") else []) + (pass_on or []) or None)
    elif item["status"] == "failed":
        say(chat, f'❌ Could not prepare {what}\n{item.get("error", "")}', [[btn("🔁 Try again", "w", iid)]])
    elif item["status"] == "ready":
        lines = [f"<b>📝 Ready: {x(what)}</b>", x(item.get("reason"), 300)]
        lines += ["\n<b>Gaps</b>"] + ["• " + x(g, 160) for g in item["gaps"]] if item.get("gaps") else []
        lines += ["\n<b>Tell Claude or Codex</b>"] + ["❓ " + x(q, 200) for q in item["questions"]] if item.get("questions") else []
        show(chat, "\n".join(lines), pass_on)
        if item.get("message"):
            if not s.load(person)["messages"][item["message"]].get("card_sent"):
                send_card(person, chat, item["message"])
        else:
            send_file(chat, s.ROOT / item["resume"], "No email in this post. Apply on the site with this resume.")
            url = s.load(person)["jobs"][item["job"]]["url"] if item.get("job") else ""
            say(chat, url if url.startswith("http") else "Open the original post to apply.", [[btn("✅ I applied", "ja", item["job"])]] if item.get("job") else None)


WORK = {}                                           # one post at a time per computer


def start(script, *args):
    return subprocess.Popen([sys.executable, str(Path(__file__).with_name(script)), *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def posts(person, chat):
    running = "post" in WORK and WORK["post"].poll() is None
    for iid, item in s.inbox(person).items():
        if item["status"] in ("found", "ready", "rejected", "failed") and item.get("told") != item["status"]:
            s.inbox_update(person, iid, told=item["status"])
            show_post(person, chat, iid, item)
        elif item["status"] == "working" and not running:
            s.inbox_update(person, iid, status="new" if item.get("tries", 0) < 2 else "failed", error="it stopped twice")
        elif item["status"] == "new" and not running and (s.now() - s.parse(item["updated"])).total_seconds() > 4:
            WORK["post"] = start("worker.py", "run", person, iid)
            running = True


def latest(person):
    """The post shared last, or None."""
    rows = [(r["at"], i) for i, r in s.inbox(person).items() if r["status"] != "found" and not r.get("url")]
    return max(rows)[1] if rows else None


def progress(person):
    """What is happening with the posts they shared."""
    rows = s.inbox(person)
    busy = [r for r in rows.values() if r["status"] in ("new", "working")]
    if busy:
        now = next((r for r in busy if r["status"] == "working"), None)
        mins = int((s.now() - s.parse((now or busy[0])["updated"])).total_seconds() // 60)
        text = f"⏳ I'm checking the company and writing the email and resume. Started {mins or 'less than 1'} min ago; it usually takes 2 to 7." if now else "⏳ Your post is next in line."
        return text + (f"\n{len(busy) - 1} more waiting." if len(busy) > 1 else "")
    r = rows.get(latest(person) or "")
    if not r:
        return "Nothing is being prepared. Send me a job post to start."
    what = f'{r.get("title") or "your post"} at {r.get("company") or "unknown company"}'
    end = {"ready": "is ready. Tap /next to see it.", "rejected": f'was not a match: {r.get("reason", "")}', "failed": f'could not be prepared: {r.get("error", "")}'}
    return f'Last one: {what} {end.get(r["status"], "was skipped.")}'


def plan(person):
    d = s.load(person)
    st, due = s.stats(d), [r for r in s.followups_due(d) if r["is_due"] and not r["drafted"]]
    prep = [j["title"] for j in d["jobs"].values() if j["status"] == "wanted" and not j.get("resume")]
    stale, answer = s.stale_requests(d), [c["name"] for c in d["contacts"].values() if c.get("stage") == "replied"]
    many = lambda n, one, more: f"{n} {one if n == 1 else more}"
    busy = sum(r["status"] in ("new", "working") for r in s.inbox(person).values())
    rows = [f"💬 <b>Answer {x(n)}</b>" for n in answer]
    rows += [f'✅ {many(st["waiting_approval"], "message", "messages")} to approve'] if st["waiting_approval"] else []
    rows += [f'🔁 Follow up with {x(r["name"])}, {x(r["company"])}' for r in due]
    rows += [f"📄 Apply: {x(t, 80)}" for t in prep]
    rows += [f'⏳ {many(len(stale), "request", "requests")} unanswered for {s.STALE_DAYS} days'] if stale else []
    rows += [f"⏳ {many(busy, 'post is', 'posts are')} being prepared"] if busy else []
    text = "<b>☀️ Your plan today</b>\n" + ("\n".join(rows) or "Nothing is waiting.")
    if answer or due or prep or stale or st["waiting_approval"] < 5:
        text += f"\n\nTell Claude or Codex:\n<code>run the daily job hunt for {x(person)}</code>"
    return text


def numbers(person):
    st = s.stats(s.load(person))
    pc = lambda rate, n: f" ({rate}%)" if n >= 10 else ""
    return (f'<b>📊 Your results so far</b>\n🤝 {st["requests"]} requests → {st["accepted"]} accepted{pc(st["acceptance_rate"], st["requests"])}\n'
            f'✉️ {st["contacted"]} messages → {st["replied"]} replied{pc(st["reply_rate"], st["contacted"])}\n'
            f'📄 {st["applied"]} applied → {st["interviews"]} interviews → {st["offers"]} offers\n\n'
            f'Last 7 days: {st["sent_this_week"]} sent\nFollow-ups due: {st["followups_due"]}')


# ---------- incoming ----------
def on_button(chat, data):
    person = person_for(chat)
    if not person:
        return
    act, ident, *rest = data.split(":")
    if act == "a":
        old = s.load(person)["messages"].get(ident, {})
        if old.get("channel") == "email" and old["status"] == "draft" and rest[1:] != ["test" if mailer.test_mode() else "live"]:
            say(chat, "⚠️ Nothing was sent. This card is from before test mode changed, so here is a new one. Check where it goes, then approve.")
            return send_card(person, chat, ident)
        m = s.approve(person, ident, rest[0], int(s.config().get("undo_seconds", 60)))
        if m["channel"] == "email":
            note = "" if mailer.account(person) else "\n⚠️ No email account is set up yet, so it will wait."
            secs = int(s.config().get("undo_seconds", 60))
            say(chat, f"✅ Approved. It goes {'to your own inbox ' if mailer.test_mode() else ''}in about {secs} seconds." + note, [[btn("↩️ Undo", "u", ident)]])
            next_card(person, chat)
        else:
            link = s.load(person)["contacts"][m["contact"]].get("linkedin")
            step = "Click Connect and add this note" if m["kind"] == "connect" and m["body"] else \
                "Click Connect" if m["kind"] == "connect" else "Open the chat and paste this message"
            show(chat, f"<b>Now on LinkedIn</b>\n1. Open {x(link)}\n2. {step}\n3. Come back and tap <b>Sent</b>")
            say(chat, m["body"] or NO_NOTE, [[btn("🖥 Open on computer & copy", "o", ident)],
                                             [btn("📨 Sent", "x", ident), btn("↩️ Undo", "u", ident)]])
    elif act == "o":
        linkedin_open.open_approved(person, ident)
        say(chat, "Opened in your saved Chrome profile, and the text is copied. Paste, check and send it yourself.")
    elif act == "k":
        ready = s.accept(person, ident)
        say(chat, "🤝 Connected. " + ("Here is the message you prepared:" if ready else "Ask Codex or Claude to write the first message."))
        for mid in ready:
            send_card(person, chat, mid)
    elif act == "u":
        s.undo(person, ident)
        say(chat, "Undone. Nothing was sent.")
        send_card(person, chat, ident)
    elif act == "s":
        s.skip(person, ident)
        say(chat, "⏭ Skipped.")
        next_card(person, chat)
    elif act == "info":
        send_details(person, chat, ident)
    elif act == "n":
        s.never(person, ident)
        say(chat, "🚫 They won't be contacted again.")
        next_card(person, chat)
    elif act == "e":
        if s.load(person)["messages"][ident]["status"] != "draft":
            raise s.Refused("only a draft can be edited")
        state(**{f"edit_{person}": ident})
        say(chat, "Send me the full new message text. /cancel to stop.")
    elif act == "x":
        s.mark_sent(person, ident)
        m = s.load(person)["messages"][ident]
        if m["kind"] == "connect":
            say(chat, "📨 Request recorded. When they accept, tap Accepted.", [[btn("🤝 Accepted", "k", m["contact"])]])
            next_card(person, chat)
            return
        say(chat, "📨 Recorded. I'll remind you to follow up.",
            [[btn("💬 They replied", "r", s.load(person)["messages"][ident]["contact"])]])
        next_card(person, chat)
    elif act == "r":
        s.set_stage(person, ident, "replied")
        say(chat, "Follow-ups stopped. Paste their reply into Codex or Claude to draft an answer.",
            [[btn("🎤 Interview", "i", ident), btn("Close", "c", ident)]])
    elif act in ("w", "d"):
        item = s.inbox(person).get(ident)
        if not item or item["status"] not in ("found", "failed"):
            raise s.Refused("this post was already handled")
        s.inbox_update(person, ident, status="new" if act == "w" else "skipped", tries=0)
        say(chat, "Preparing it. This takes a few minutes." if act == "w" else "Skipped.")
    elif act == "again":
        item = s.inbox(person).get(ident)
        if not item or item["status"] != "rejected":
            raise s.Refused("this post was already handled")
        note, known = item.pop("asked", "") or "", item.get("note", "")
        s.inbox_update(person, ident, status="new", tries=0, anyway=True, told=None, asked=None, note="\n".join(x for x in (known, note) if x))
        if MOVING.search(note) and not NOT_MOVING.search(note):
            with s.lock():
                p = s.profile(person)
                p.setdefault("jobSearch", {})["relocate"] = f"{note} (said on Telegram, {s.now():%Y-%m-%d})"
                s.write_json(s.DATA / person / "profile.json", p)
        say(chat, "👍 Preparing it again. This takes a few minutes." + (" I'll remember you can relocate." if MOVING.search(note) and not NOT_MOVING.search(note) else ""))
    elif act == "g":
        item = s.inbox(person)[ident]
        other = next(o for o in s.people() if o != person)
        if item.get("passed_on"):
            raise s.Refused("already passed on")
        folder = s.DATA / person / "inbox"
        s.inbox_add(other, item.get("text", ""), [(Path(x).suffix, (folder / x).read_bytes()) for x in item.get("images", [])])
        s.inbox_update(person, ident, passed_on=other)
        say(chat, f"Passed to {s.profile(other)['name'].split()[0]}. They approve their own email.")
    elif act == "ja":
        with s.tx(person) as (d, log):
            d["jobs"][ident].update(status="applied", applied_at=s.stamp())
            log("job", job=ident, status="applied")
        say(chat, "Recorded as applied. Good luck!")
    elif act in "ic":
        s.set_stage(person, ident, {"i": "interview", "c": "closed"}[act])
        say(chat, "Updated.")
    elif act in ("jw", "js"):
        with s.tx(person) as (d, log):
            if d["jobs"][ident]["status"] != "found":
                raise s.Refused(f'this job is already {d["jobs"][ident]["status"]}')
            d["jobs"][ident]["status"] = "wanted" if act == "jw" else "skipped"
            log("job", job=ident, status=d["jobs"][ident]["status"])
        say(chat, "On the list to prepare." if act == "jw" else "Skipped.")


def connect(chat, code):
    """Link this chat to a person when the code from setup.py matches. The code works once, for 15 minutes."""
    with s.lock():
        c = s.config()
        want = c.get("link") or {}
        if not code or not want or not secrets.compare_digest(code.encode(), want["code"].encode()) or s.now() > s.parse(want["until"]):
            return None
        c.pop("link")
        c.setdefault("people", {}).setdefault(want["person"], {})["telegram_id"] = str(chat)
        s.write_json(s.PRIVATE / "config.json", c)
        return want["person"]


def on_text(chat, text):
    person = person_for(chat)
    if not person:
        if text.startswith("/start"):
            who = connect(chat, text[6:].strip())
            say(chat, f"✅ Connected. Hi {s.profile(who).get('name', who).split()[0]}!\n\n{HELP}" if who else
                f"This chat isn't connected yet. On the computer, run: python job-hunt/scripts/setup.py person <name>\nThen open the link it shows. (Your Telegram ID is {chat}.)")
        return
    editing = state().get(f"edit_{person}")
    if text == "/cancel":
        state(**{f"edit_{person}": None})
        say(chat, "Okay.")
    elif editing and not text.startswith("/"):
        s.edit(person, editing, text)
        state(**{f"edit_{person}": None})
        send_card(person, chat, editing)
    elif text == "/today":
        show(chat, plan(person))
    elif text == "/next":
        if not push(person, chat) and not push(person, chat, again=True):
            say(chat, "🎉 Nothing is waiting for you.")
    elif text == "/due":
        rows = s.followups_due(s.load(person))
        say(chat, "\n".join(f'{r["due"][:10]}  {r["name"]}, {r["company"]}' + ("  (drafted)" if r["drafted"] else "")
                            for r in rows) or "No follow-ups scheduled.")
    elif text == "/stats":
        show(chat, numbers(person))
    elif text in ("/pause", "/resume"):
        state(**{f"paused_{person}": text == "/pause"})
        say(chat, "Sending paused." if text == "/pause" else "Sending is on.")
    elif not text.startswith("/") and (len(text) > 60 or re.search(r"https?://", text)):
        take(person, chat, text, [])
    elif text.startswith("/") or SMALL_TALK.search(text):
        say(chat, HELP)
    elif ASKING.search(text) and not MOVING.search(text):
        say(chat, progress(person))
    else:
        iid = latest(person)
        item = s.inbox(person).get(iid or "", {})
        if item.get("status") == "rejected" and item.get("title") and (s.now() - s.parse(item["updated"])).total_seconds() < 86400:
            s.inbox_update(person, iid, asked=text[:300])
            say(chat, f'Should I prepare {item["title"]} at {item.get("company") or "unknown company"} again, knowing this?\n\n"{text[:300]}"', [[btn("✅ Yes, prepare it", "again", iid)]])
        else:
            say(chat, "I didn't understand that. " + HELP)


def take(person, chat, text, files, group=None):
    if sum(r["status"] == "new" for r in s.inbox(person).values()) >= 15:
        raise s.Refused("15 posts are already waiting; send more later")
    if re.fullmatch(r"https?://(\S+\.)?(linkedin\.com|lnkd\.in)/\S*", text.strip(), re.I) and not files:
        raise s.Refused("I don't open LinkedIn. Send a screenshot, or copy the post's text here.")
    first = not group or not any(r.get("group") == group for r in s.inbox(person).values())
    s.inbox_add(person, text, files, group=group)
    if first:
        say(chat, "📥 Got it. I'll check the company and prepare an email and resume. This takes a few minutes.")


def handle(update):
    q, msg = update.get("callback_query"), update.get("message")
    chat = (q.get("message") or {}).get("chat", {}) if q else (msg or {}).get("chat", {})
    if chat.get("type") != "private":
        return
    if q:
        try:
            api("answerCallbackQuery", callback_query_id=q["id"])
        except urllib.error.HTTPError:
            pass                                   # old button press; still handle it
    try:
        if q:
            on_button(chat["id"], q["data"])
            if q["data"].split(":")[0] not in ("e", "o", "info", "i", "r") and q["message"].get("message_id"):
                try:                               # this card is dealt with, so its buttons go away
                    api("editMessageReplyMarkup", chat_id=chat["id"], message_id=q["message"]["message_id"], reply_markup={"inline_keyboard": []})
                except urllib.error.HTTPError:
                    pass
        elif msg.get("photo") or (msg.get("document") or {}).get("mime_type", "").startswith("image/"):
            person = person_for(chat["id"])
            if person:
                pic = msg["photo"][-1] if msg.get("photo") else msg["document"]
                take(person, chat["id"], msg.get("caption", ""), [download(pic["file_id"])], msg.get("media_group_id"))
        elif msg.get("text"):
            on_text(chat["id"], msg["text"].strip())
    except s.Refused as e:
        say(chat["id"], f"⚠️ {e}")
    except (KeyError, ValueError):
        say(chat["id"], "⚠️ That item no longer exists.")


# ---------- timed work ----------
def tick(person, chat):
    st, t = state(), s.now()
    if not st.get(f"paused_{person}"):
        got = mailer.send_one(person)
        if got:
            mid, result, detail = got
            text = {"sent": f"📤 Sent to {detail}", "tested": f"🧪 Test email sent to {detail}",
                    "failed": f"❌ Not sent: {detail}",
                    "unknown": "❓ Not sure it was sent. Check your Sent folder. I will not resend it."}[result]
            say(chat, text)
    today, cfg = str(t.date()), s.config()
    if t.hour >= cfg.get("morning_hour", 9) and st.get(f"morning_{person}") != today:
        state(**{f"morning_{person}": today})
        show(chat, plan(person))
        push(person, chat, limit=1)
    if t.hour >= cfg.get("evening_hour", 20) and st.get(f"evening_{person}") != today:
        state(**{f"evening_{person}": today})
        show(chat, numbers(person))
    d = s.load(person)
    for mid, m in d["messages"].items():           # answers to real people should not wait
        if m["kind"] == "reply" and m["status"] == "draft" and not m.get("card_sent"):
            send_card(person, chat, mid)
    posts(person, chat)
    if time.time() - st.get(f"inbox_{person}", 0) > 300:
        state(**{f"inbox_{person}": time.time()})
        for cid in mailer.check_accepts(person):
            say(chat, f'🤝 {d["contacts"][cid]["name"]} accepted your request.')
            for mid, m in s.load(person)["messages"].items():
                if m["contact"] == cid and m["status"] == "draft":
                    send_card(person, chat, mid)
        for cid in mailer.check_sent(person):
            say(chat, f'📨 Noted: you emailed {s.load(person)["contacts"][cid]["name"]} yourself. I won\'t send them the same thing.')
        for cid, kind, text in mailer.check_replies(person):
            who = f'{d["contacts"][cid]["name"]}, {d["companies"][d["contacts"][cid]["company"]]["name"]}'
            if kind == "bounce":
                say(chat, f"📭 Email to {who} bounced. Closed.")
            else:
                show(chat, f"<b>💬 {x(who)} replied</b>\n<blockquote>{x(text, 2500)}</blockquote>\nAnswer today. Tell Claude or Codex:\n<code>draft my answer to {x(d['contacts'][cid]['name'])}, for {x(person)}</code>",
                    [[btn("🎤 Interview", "i", cid), btn("Close", "c", cid)]])


def main():
    if not re.fullmatch(r"\d+:[\w-]{30,}", s.config().get("telegram_token", "")):
        sys.exit("Add your BotFather token to private/config.json first (see job-hunt/SETUP.md).")
    print(f'Bot @{api("getMe")["username"]} is running. Test mode: {mailer.test_mode()}. Ctrl+C to stop.', flush=True)
    for person in s.people():
        for mid in mailer.recover(person):
            print(f"{person}: {mid} was interrupted while sending; check the Sent folder.")
    while True:
        try:
            for u in api("getUpdates", offset=state().get("offset", 0), timeout=20,
                         allowed_updates=["message", "callback_query"]):
                state(offset=u["update_id"] + 1)
                handle(u)
        except KeyboardInterrupt:
            return
        except Exception as e:                      # never print the token-bearing URL
            print("Telegram problem:", type(e).__name__, flush=True)
            time.sleep(5)
        if time.time() - state().get("boards_at", 0) > 3600:
            state(boards_at=time.time())
            start("boards.py")
        for person in s.people():
            chat = s.config().get("people", {}).get(person, {}).get("telegram_id")
            if chat:
                try:
                    tick(person, chat)
                except Exception as e:
                    print(f"{person}:", type(e).__name__, flush=True)


if __name__ == "__main__":
    main()
