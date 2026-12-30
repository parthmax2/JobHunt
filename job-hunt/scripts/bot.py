"""Telegram approval bot. Run: python bot.py   (stop with Ctrl+C)"""
import html, json, re, secrets, subprocess, sys, threading, time, urllib.error, urllib.request, uuid
from pathlib import Path
import apply, form_fill, interview, jh, linkedin_open, lists, mailer, replies, run, store as s, talk

ASKING = re.compile(r"\b(updates?|status|progress|(is|are) (it|they|that|this|my \w+) (done|ready)|(done|ready) ?(yet|\?)|how long|how much time|where is|what happened|kya hua|ho gaya|hua kya|kitna time)(\b|$|(?<=\?))", re.I)
SMALL_TALK = re.compile(r"^\W*(ok(ay)?|thanks?( you)?|thx|hi+|hello|hey|yes|no|cool|great|nice|fine|theek( hai)?|thik( hai)?|achha?|haan?|nahi)\W*$", re.I)
MOVING = re.compile(r"\b(relocat\w*|shift(ing)? to|mov(e|ing) to)\b", re.I)
NOT_MOVING = re.compile(r"\b(not|can'?t|cannot|don'?t|won'?t|never|nahi)\b", re.I)
NO_NOTE = "(No note: just click Connect)"
STATE = s.PRIVATE / "bot_state.json"
HELP = ("Send me a screenshot or the text of a job post and I'll prepare the application.\n\nOr just type, for example:\n• what did I miss?\n• prepare Bolna\n• skip Vertex\n• I applied to Rezifi\n• my notice period is 15 days\n\n"
        "/jobs  look through jobs and tick them\n/pending  everything waiting or missed\n/gaps  what to learn to get more matches\n/mail  mail that needed you\n/today  plan for today\n/next  show what is waiting for you\n/due  follow-ups\n/stats  your numbers\n"
        "/prep  prepare for an interview or practise again\n/pause  stop sending  /resume  start again\n/cancel  stop editing")


def api(method, **params):
    req = urllib.request.Request(f'https://api.telegram.org/bot{s.config()["telegram_token"]}/{method}',
                                 json.dumps(params).encode(), {"Content-Type": "application/json"})
    for left in (2, 1, 0):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            if e.code != 429 or not left:
                raise
            time.sleep(min(int(e.headers.get("Retry-After") or 3), 30))      # too many messages at once: wait as told


def x(text, limit=None):
    """Safe inside a formatted message; long text is shortened when a limit is given."""
    text = str(text or "").strip()
    return html.escape(text if not limit or len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…", quote=False)


def show(chat, text, buttons=None):
    """One formatted message. Everything that isn't ours must go through x() first."""
    extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
    try:
        api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", link_preview_options={"is_disabled": True}, **extra)
    except urllib.error.HTTPError as e:
        if e.code != 400:
            raise
        say(chat, html.unescape(re.sub(r"</?(b|i|a|code|blockquote)\b[^>]*>", "", text)), buttons)      # too long or badly formatted: plain text still arrives


def say(chat, text, buttons=None):
    chunks = [text[i:i + 3900] for i in range(0, len(text), 3900)] or [""]
    for i, chunk in enumerate(chunks):
        extra = {"reply_markup": {"inline_keyboard": buttons}} if buttons and i == len(chunks) - 1 else {}
        api("sendMessage", chat_id=chat, text=chunk, link_preview_options={"is_disabled": True}, **extra)


def send_file(chat, path, caption=""):
    mark, path = uuid.uuid4().hex, Path(path)
    if not path.is_file():
        return say(chat, f"⚠️ {caption or path.name}: the file is missing on the computer.")
    head = "".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in (("chat_id", chat), ("caption", caption)))
    mime = {".png": "image/png", ".txt": "text/plain; charset=utf-8"}.get(path.suffix, "application/pdf")
    body = (head + f'--{mark}\r\nContent-Disposition: form-data; name="document"; filename="{path.name}"\r\n'
            f'Content-Type: {mime}\r\n\r\n').encode() + path.read_bytes() + f"\r\n--{mark}--\r\n".encode()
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


def who(person, cid):
    """'Asha Rao, Acme': every message about someone says who."""
    d = s.load(person)
    c = d["contacts"][cid]
    return f'{c["name"]}, {d["companies"][c["company"]]["name"]}'


def about(person, mid):
    return who(person, s.load(person)["messages"][mid]["contact"])


def job_name(person, jid):
    d = s.load(person)
    return f'{d["jobs"][jid]["title"]}, {d["companies"][d["jobs"][jid]["company"]]["name"]}'


def person_for(chat):
    for name, p in s.config().get("people", {}).items():
        if p.get("telegram_id") and str(p["telegram_id"]) == str(chat):
            return name
    return None


STATE_LOCK = threading.Lock()                       # the mail check runs beside the chat


def state(**changes):
    with STATE_LOCK:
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
    if m["kind"] == "reply" and re.search(r"\[[^\]]*\]", m["body"]):
        lines.append("✏️ Tap Edit to fill in the part in brackets before approving.")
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
    post = next((r["text"] for r in s.inbox(person).values() if r.get("job") == jid and r.get("text")), j["summary"])
    facts = lists.facts("\n".join([post or ""] + gaps), lists.mine(person))
    show(chat, f'<b>💼 {x(j["title"])}</b>\n{x(", ".join(v for v in (co["name"], j.get("location")) if v))}\n{FIT[co["verdict"]]} · {j["fit"]}/100\n\n'
               f'{facts}\n{x(j["summary"], 300)}' + ("\n\n<b>Gaps</b>\n" + "\n".join("• " + x(g, 120) for g in gaps[:4]) if gaps else "") + f'\n\n{x(j["url"])}',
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
        show_found(person, chat, [(iid, item)])
    elif item["status"] == "rejected" and item.get("duplicate"):
        say(chat, f'🔂 Not again: {what}\n{item["reason"]}')
    elif item["status"] == "rejected":
        if item.get("title"):
            show_no_match(person, chat, iid, item)
            if pass_on:
                say(chat, "It may suit someone else here:", pass_on)
        else:
            say(chat, f'🙅 Not a job I can use: {item["reason"][:400]}', pass_on)
    elif item["status"] == "failed":
        say(chat, f'❌ Could not prepare {what}\n{item.get("error", "")}', [[btn("🔁 Try again", "w", iid)]])
    elif item["status"] == "ready":
        lines = [f"<b>📝 Ready: {x(what)}</b>", x(item.get("reason"), 300)]
        lines += ["\n<b>Gaps</b>"] + ["• " + x(g, 160) for g in item["gaps"]] if item.get("gaps") else []
        lines += ["\n<b>It would help to know</b>"] + ["❓ " + x(q, 200) for q in item["questions"]] if item.get("questions") else []
        show(chat, "\n".join(lines), ([[btn("💬 Answer here", "qa", iid)]] if item.get("questions") else []) + (pass_on or []) or None)
        if item.get("message"):
            if not s.load(person)["messages"][item["message"]].get("card_sent"):
                send_card(person, chat, item["message"])
        elif item.get("job") and fill_form(person, chat, item["job"], s.ROOT / item["resume"]):
            pass
        else:
            send_file(chat, s.ROOT / item["resume"], "No email in this post. Apply on the site with this resume.")
            url = s.load(person)["jobs"][item["job"]]["url"] if item.get("job") else ""
            say(chat, url if url.startswith("http") else "Open the original post to apply.", [[btn("✅ I applied", "ja", item["job"])]] if item.get("job") else None)


def show_found(person, chat, rows):
    """New jobs: one short note. The list itself opens when they want it."""
    have = lists.mine(person)
    best = "\n".join(f'• {x(r["title"], 70)}, {x(r["company"], 40)}\n{lists.facts(r.get("text"), have)}' for _, r in rows[:3])
    show(chat, f'<b>🆕 {len(rows)} new {"job" if len(rows) == 1 else "jobs"} for you</b>\n{best}' + (f"\nand {len(rows) - 3} more" if len(rows) > 3 else ""), [[btn("📋 Look through them", "jl", "open", "new")]])


def show_jobs(person, chat, v, mid=None):
    """The job list. With mid it changes the message that is already there."""
    text, keys = lists.view(person, v)
    state(**{f"jobs_{person}": v})
    if not mid:
        return show(chat, text, keys)
    try:
        api("editMessageText", chat_id=chat, message_id=mid, text=text, parse_mode="HTML", link_preview_options={"is_disabled": True}, reply_markup={"inline_keyboard": keys})
    except urllib.error.HTTPError as e:
        if e.code != 400:
            raise
        try:
            same = "not modified" in e.read().decode("utf-8", "ignore")
        except (AttributeError, OSError, ValueError):
            same = True
        if not same:                                         # that message can't be changed any more, so send a new one
            show(chat, text, keys)


def on_list(person, chat, what, arg, mid):
    v = state().get(f"jobs_{person}") or {}
    if what == "open":
        return show_jobs(person, chat, {"tab": arg})
    if what == "t":
        v = {"tab": arg}
    elif what == "p":
        v["page"] = int(arg)
    elif what == "s":
        sel = v.setdefault("sel", [])
        sel.remove(arg) if arg in sel else sel.append(arg)
    elif what == "i":
        return show_details(person, chat, arg)
    elif what == "a":
        chosen, v["sel"], done = v.get("sel", []), [], []
        state(**{f"jobs_{person}": v})
        for ident in chosen:                                 # one summary, not one message for each
            try:
                done.append(prepare(person, ident) if arg == "prepare" else None)
                if arg != "prepare":
                    act_on(person, chat, arg, ident)
            except s.Refused as e:
                done.append(f"⚠️ {e}")
        if any(done):
            say(chat, "\n".join(d for d in done if d))
    show_jobs(person, chat, v, mid)


def show_details(person, chat, ident):
    """All we know about one job from the list."""
    r = next(i for i in talk.items(person) if i["id"] == ident)
    post = s.inbox(person).get(ident) or next((p for p in s.inbox(person).values() if p.get("job") == ident), {})
    if post.get("status") == "rejected":
        return show_no_match(person, chat, next(i for i, p in s.inbox(person).items() if p is post or p == post), post)
    words = re.sub(r"\n{2,}", "\n", re.sub(r"<[^>]+>", " ", html.unescape(r.get("text") or "")))
    show(chat, f'<b>{x(r["title"])}</b>\n{x(r["company"])}\n{x(r["state"])}\n{lists.facts(r.get("text"), lists.mine(person))}\n\n{x(post.get("reason") or words, 1800)}\n\n{x(r["url"]) if r["url"].startswith("http") else ""}',
         [[btn("📄 Prepare", "do", "prepare", ident), btn("⏭ Skip", "do", "skip", ident)]] if lists.tab(r["state"]) == "new" else None)


def show_no_match(person, chat, iid, item):
    """Why it was held back, sorted by what the person can do about it."""
    g = lists.sort_gaps(item.get("gaps"))
    lines = [f'<b>🙅 Held back: {x(item.get("title"))}</b>', x(item.get("company")) + (f' · match {item["fit"]}/100' if item.get("fit") else ""), ""]
    if not item.get("gaps"):
        lines.append(x(item.get("reason"), 400))
    for head, rows in (("⏳ Years they ask for", g["years"]), ("🧩 Not in your profile: do you have it, or can you learn it?", g["skills"]), ("📋 They also want", g["terms"])):
        if rows:
            lines += [f"<b>{head}</b>"] + ["• " + x(r, 150) for r in rows[:4]] + ([f"and {len(rows) - 4} more"] if len(rows) > 4 else []) + [""]
    lines.append("Still want it? I can prepare it anyway; I'll never claim something you don't have.")
    show(chat, "\n".join(lines), [[btn("📄 Prepare anyway", "again", iid)]] + ([[btn("🙋 I do have some of this", "qh", iid)]] if g["years"] + g["skills"] + g["terms"] else [])
         + [([btn("📚 How to fix the gap", "gap", iid)] if g["skills"] else []) + [btn("⏭ Skip", "do", "skip", iid)]])


MAIL = {"offer": "🎉 Offer", "interview": "🎤 Interview or next step", "rejected": "🙅 They said no", "received": "📨 They received your application", "other": "❗ Marked important by Gmail"}


def show_mail(person, chat, mails):
    """One message about mail that needs them, most important first."""
    mails, d = sorted(mails, key=lambda m: list(MAIL).index(m["kind"])), s.load(person)
    lines, keys = ["<b>📬 Mail that needs you</b>"], []
    for m in mails[:10]:
        lines.append(f'\n<b>{MAIL[m["kind"]]}</b>\n{x(m["subject"], 150)}\nFrom {x(m["from"], 100)}' + (f'\n<blockquote>{x(m["text"], 350)}</blockquote>' if m.get("text") and m["kind"] != "received" else ""))
        if m.get("job") in d["jobs"]:
            firm = d["companies"][d["jobs"][m["job"]]["company"]]["name"][:25]
            if apply.rows(person).get(m["job"], {}).get("status") == "unknown" and m["kind"] == "received":
                keys.append([btn(f"✅ {firm}: it arrived", "fy", m["job"])])
            elif m["kind"] in ("offer", "interview", "rejected") and d["jobs"][m["job"]]["status"] != m["kind"]:
                keys.append([btn(f"Record for {firm}: {m['kind']}", "mj", m["job"], m["kind"])])
    if any(m["kind"] == "interview" and m.get("job") not in d["jobs"] for m in mails):
        keys.append([btn("🎓 Prepare me", "prep", "pick")])
    if len(mails) > 10:
        lines.append(f"\nand {len(mails) - 10} more in your inbox")
    show(chat, "\n".join(lines) + "\n\nCheck the sender before you open a link or share anything.", keys or None)


WORK = {}                                           # one post at a time per computer


def prep_jobs(person, chat, ids=None):
    d = s.load(person)
    if ids is None:
        ids = {jid for jid, j in d["jobs"].items() if j["status"] in ("interview", "applied")}
    keys = [[btn(f'{j["title"]}, {d["companies"][j["company"]]["name"]}'[:60], "prep", jid)] for jid, j in d["jobs"].items() if jid in ids]
    if not keys:
        return say(chat, "No jobs to choose yet. Tap /jobs to find your application.")
    for i in range(0, len(keys), 40):
        say(chat, "Which job is the interview for?", keys[i:i + 40])


def queue_prep(person, jid, again=False):
    with s.tx(person) as (d, log):
        j = d["jobs"].get(jid)
        if not j:
            raise s.Refused("that job is gone. Tap /prep to choose another")
        if again or not j.get("prep"):
            j["prep"] = "waiting"


def prep_work(person, chat):
    for jid, j in s.load(person)["jobs"].items():
        key = ("prep", person, jid)
        process = WORK.get(key)
        if process and process.poll() is None:
            continue
        WORK.pop(key, None)
        if j.get("prep") != "waiting":
            continue
        pack = s.read_json(interview.path(person, jid), {})
        if pack:
            pages = interview.pages(pack)
            for page in pages[:-1]:
                say(chat, page)
            say(chat, pages[-1], [[btn("🔁 Practise", "practice", jid), btn("📄 Send as file", "prepfile", jid)]])
        else:
            if not process or process.returncode == 0:
                try:
                    WORK[key] = start("interview.py", person, jid)
                    continue
                except OSError:
                    pass
            say(chat, f'I couldn’t finish the interview pack for {job_name(person, jid)}. Check that your profile has examples of your work, then try again.',
                [[btn("Try again", "prep", jid)]])
        with s.tx(person) as (d, log):
            d["jobs"][jid]["prep"] = "ready" if pack else "failed"


def practise(person, chat, jid, action, parts=()):
    st, key = state(), f"practice_{person}"
    if st.get(f"qa_{person}") or st.get(f"edit_{person}"):
        raise s.Refused("finish your answer or tap /cancel, then tap Practise")
    if apply.rows(person).get(st.get(f"form_{person}"), {}).get("status") in ("asking", "review"):
        raise s.Refused("finish the form first, then tap Practise")
    pack = s.read_json(interview.path(person, jid), {})
    if not pack:
        raise s.Refused("this pack isn't ready. Tap /prep to get it")
    session = st.get(key)
    if action == "start":
        if not session or session["job"] != jid:
            session = dict(job=jid, n=0, got=0, token=secrets.token_hex(4))
    else:
        if not session or session["job"] != jid or action == "skip" and list(parts) != [session["token"], str(session["n"])]:
            raise s.Refused("that question is finished. Use the latest Skip button or tap /prep")
        q = pack["questions"][session["n"]]
        say(chat, q["hint"] + "\n\n" + interview.story(pack["stories"]["abc".index(q["story"])]))
        session["n"] += 1
        session["got"] += action == "answer"
    n = session["n"]
    state(**{key: session if n < 8 else None})
    if n == 8:
        return say(chat, f'You practised {session["got"]} of 8. Tap Practise to go again.')
    say(chat, f'{n + 1} of 8 · {pack["questions"][n]["question"]}\n\nType your answer, skip or /cancel.',
        [[btn("Skip", "prepskip", jid, session["token"], str(n))]])


def start(script, *args):
    return subprocess.Popen([sys.executable, str(Path(__file__).with_name(script)), *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def posts(person, chat):
    running = "post" in WORK and WORK["post"].poll() is None
    fresh = [(i, r) for i, r in s.inbox(person).items() if r["status"] == "found" and r.get("told") != "found"]
    if fresh:
        for iid, _ in fresh:
            s.inbox_update(person, iid, told="found")
        try:
            show_found(person, chat, fresh)
        except OSError:                                      # Telegram is away: tell them later
            for iid, _ in fresh:
                s.inbox_update(person, iid, told=None)
            raise
    for iid, item in s.inbox(person).items():
        if item["status"] in ("ready", "rejected", "failed") and item.get("told") != item["status"]:
            s.inbox_update(person, iid, told=item["status"])
            try:
                show_post(person, chat, iid, item)
            except OSError:
                s.inbox_update(person, iid, told=None)
                raise
        elif item["status"] == "working" and not running:
            s.inbox_update(person, iid, status="new" if item.get("tries", 0) < 2 else "failed", error="it stopped twice")
        elif item["status"] == "new" and not running and (s.now() - s.parse(item["updated"])).total_seconds() > 4:
            WORK["post"] = start("worker.py", "run", person, iid)
            running = True


# ---------- applying on the site (only for people who switched it on) ----------
def fill_form(person, chat, jid, pdf=None):
    """Put the form in line. False when it can't be done here, so the person gets the link instead."""
    if not apply.enabled(person):
        return False
    try:
        apply.request(person, jid)
    except s.Refused as e:
        say(chat, f"⚠️ {job_name(person, jid)}: {e}.")
        return False
    if pdf:
        send_file(chat, pdf, "No email in this post, so I'll fill the form on the site with this resume.")
    say(chat, f"📝 Filling the form for {job_name(person, jid)}. I'll show you every answer. Nothing is submitted until you tap Submit.")
    return True


def show_form(person, chat, jid, a):
    """One message about where this application is."""
    name, status, note = job_name(person, jid), a["status"], a.get("error")
    by_key = {f["key"]: f for f in a.get("fields", [])}
    stop, again, mine = btn("❌ Don't apply", "fx", jid), btn("🔁 Try again", "fr", jid), btn("✅ I applied myself", "ja", jid)
    if status == "asking":
        f = by_key[a["ask"][0]]
        options = f.get("options") or []
        rows = [[btn(o[:60], "fq", jid, a["fp"], str(i))] for i, o in enumerate(options)] if len(options) <= 12 else []
        how = "Tap one." if rows else "Reply with one of these: " + ", ".join(options[:60]) if options else "Reply with your answer."
        show(chat, f'<b>❓ {x(name)}</b>\n' + (f"⚠️ {x(note, 400)}\n" if note else "") + f'The form asks:\n<blockquote>{x(f["label"])}</blockquote>\n{x(how, 2500)}'
             + (f'\n{len(a["ask"]) - 1} more after this.' if len(a["ask"]) > 1 else ""), rows + [[stop]])
    elif status == "review":
        last = a["kind"] == "submit"
        lines = [f'<b>📋 {"Check before I submit" if last else "Page " + str(a["page"]) + ": check before I go on"}: {x(name)}</b>', f'On {x(a["site"])}']
        lines += [f"⚠️ {x(note[0].upper() + note[1:], 400)}"] if note else []
        lines += [f'⚠️ Note: {x(a["warn"], 200)}'] if a.get("warn") else []
        lines.append("")
        for n, f in enumerate(a["fields"], 1):
            v = f["value"]
            lines.append(f'{n}. {x(f["label"], 120)}\n    ' + (f"<b>{x(v, 700)}</b>" + (f" ({len(v)} characters)" if len(v) > 700 else "") if v else "<i>left empty</i>"))
            if f.get("earlier"):
                lines[-1] += " (from your earlier answer)"
        lines += ["", "To change one, reply like this: <code>3 = new answer</code>", "The picture shows the whole page." if Path(a["shot"]).is_file() else ""]
        parts = [""]
        for line in lines:
            if len(parts[-1]) + len(line) > 3500:
                parts.append("")
            parts[-1] += line + "\n"
        if Path(a["shot"]).is_file():
            send_file(chat, a["shot"], f"The filled form: {name}")
        if a.get("cover") and Path(a["cover"]).is_file():
            send_file(chat, a["cover"], "The cover letter that goes with it. Read it first.")
        for p in parts[:-1]:
            show(chat, p)
        show(chat, parts[-1], [[btn("✅ Submit application" if last else "➡️ Correct, next page", "fs", jid, a["fp"])], [stop]])
    elif status == "person":
        show(chat, f"<b>🖥 Your turn: {x(name)}</b>\n{x(note[0].upper() + note[1:])}.", [[stop]])
    elif status == "submitting" and note:
        show(chat, f"<b>🖥 {x(name)}</b>\n{x(note[0].upper() + note[1:])}.")
    elif status == "applied":
        if Path(a.get("shot", "")).is_file():
            send_file(chat, a["shot"], "What the site showed after submitting")
        say(chat, f"🎉 Applied: {name}. The site confirmed it, and I won't apply there again.")
    elif status == "unknown":
        if Path(a.get("shot", "")).is_file():
            send_file(chat, a["shot"], "What the site showed after submitting")
        say(chat, f"❓ I pressed Submit for {name}, but I'm not sure it arrived: {note}. Check your email or the site. I won't press it again by myself.",
            [[btn("✅ It arrived", "fy", jid), btn("❌ It didn't", "fz", jid)]])
    elif status == "duplicate":
        say(chat, f"🔂 {name}: {note}. Nothing was sent.", [[btn("✅ Mark as applied", "ja", jid)]])
    elif status == "failed":
        job = s.load(person)["jobs"][jid]
        say(chat, f'❌ {name}: {note}. Nothing was submitted.\n{job.get("apply_url") or job["url"]}\n\nYou can finish it yourself: I open it on your computer and fill what I can.',
            [[btn("🖥 Open it on my computer", "fo", jid)], [again, mine], [btn("⏭ Skip this job", "do", "skip", jid)]])


def forms(person, chat):
    """Start the next form and tell the person about anything new."""
    run = WORK.get(f"form_{person}")
    if run and run.poll() is not None:
        WORK.pop(f"form_{person}")
        apply.alive(person, False)
        run = None
    if not run and not apply.running(person):
        apply.tidy(person)
        todo = sorted((a["status"] != "approved", a["updated"], j) for j, a in apply.rows(person).items() if a["status"] in apply.TO_DO)
        if todo and not state().get(f"paused_{person}"):
            jid = todo[0][2]
            tries = apply.rows(person)[jid].get("starts", 0)
            if tries >= 3:
                apply.update(person, jid, apply.TO_DO, status="failed", starts=0, error="the browser didn't start. On the computer, run: python job-hunt/scripts/setup.py install")
            else:
                apply.update(person, jid, starts=tries + 1)
                WORK[f"form_{person}"] = start("form_fill.py", "apply", person, jid)
    for jid, a in apply.rows(person).items():
        if a["status"] in ("asking", "review") and (state().get(f"qa_{person}") or state().get(f"practice_{person}")):
            continue                                         # one conversation at a time
        news = [a["status"], a.get("fp"), a.get("error"), (a.get("ask") or [None])[0]]
        if a["status"] in ("asking", "review", "person", "submitting", "applied", "unknown", "duplicate", "failed") and a.get("told") != news and (a["status"] != "submitting" or a.get("error")):
            apply.update(person, jid, told=news)
            if a["status"] in ("asking", "review"):
                state(**{f"form_{person}": jid})             # a typed answer belongs to the form shown last
            try:
                show_form(person, chat, jid, a)
            except OSError:
                apply.update(person, jid, told=None)
                raise


def form_text(person, chat, text):
    """A typed answer to the form shown last. False when the text is about something else."""
    jid = state().get(f"form_{person}")
    a = apply.rows(person).get(jid or "", {})
    if not apply.enabled(person) or a.get("status") not in ("asking", "review") or len(text) > 1500:
        return False
    if a["status"] == "asking":
        if ASKING.search(text) and text.strip().endswith("?"):
            return False
        key = a["ask"][0]
    else:
        m = re.match(r"\s*(\d{1,3})\s*[=:]\s*(.+)", text, re.S)
        if not m:
            return False
        if not 1 <= int(m[1]) <= len(a["fields"]):
            raise s.Refused(f'there is no number {m[1]} on the form for {job_name(person, jid)}')
        key, text = a["fields"][int(m[1]) - 1]["key"], m[2]
    save_answer(person, chat, jid, key, text)
    return True


def save_answer(person, chat, jid, key, value, fp=None):
    f = apply.answer(person, jid, key, value, fp)
    label = f["label"]
    say(chat, f"👍 {job_name(person, jid)}\n{label}: {value.strip()}\nPutting it in now.")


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


def prepare(person, ident, note=""):
    """Put any job or post in line to be prepared. Returns what to tell the person."""
    d, item = s.load(person), s.inbox(person).get(ident)
    if item:
        if item["status"] in ("new", "working"):
            raise s.Refused(f'{item.get("title") or "that post"} is already being prepared')
        withdraw(person, item)
        old = item.get("note") or ""
        s.inbox_update(person, ident, status="new", tries=0, told=None, anyway=item.get("anyway") or item["status"] in ("rejected", "skipped"), note="\n".join(v for v in (old, note) if v))
        name = f'{item.get("title") or "the post"} at {item.get("company") or "unknown company"}'
    else:
        j = d["jobs"][ident]
        firm = d["companies"][j["company"]]["name"]
        why = apply.already(person, d, firm, j["title"], j["url"], ident)[0]
        if why:
            raise s.Refused(why)
        post = next((i for i, r in s.inbox(person).items() if r.get("job") == ident), None)
        if post:
            return prepare(person, post, note)
        if any(r["status"] in ("new", "working") and r.get("url") == j["url"] for r in s.inbox(person).values()):
            raise s.Refused(f'{j["title"]} at {firm} is already being prepared')
        s.inbox_add(person, f'{j["title"]}\nCompany: {firm}\nLocation: {j.get("location") or ""}\nApply: {j["url"]}\n\n{j.get("summary") or ""}', [], title=j["title"], company=firm, url=j["url"], note=note)
        with s.tx(person) as (d, log):
            d["jobs"][ident].update(status="wanted", card_sent=True)
        name = f'{j["title"]} at {firm}'
    ahead = sum(r["status"] in ("new", "working") for r in s.inbox(person).values()) - 1
    return f"👍 Preparing {name}. " + (f"{ahead} before it, so about {ahead * 4 + 4} minutes." if ahead > 0 else "It takes 2 to 7 minutes.")


def withdraw(person, item):
    """Take back what was prepared before it is prepared again. Refused when it already went out."""
    d = s.load(person)
    m, form = d["messages"].get(item.get("message") or "", {}), apply.rows(person).get(item.get("job") or "", {})
    if m.get("status") in ("approved", "sending", "sent", "unknown") or form.get("status") in ("approved", *apply.CLICKED) or d["jobs"].get(item.get("job") or "", {}).get("status") in apply.SENT:
        raise s.Refused("that application was already sent")
    if m.get("status") in ("draft", "failed", "tested"):
        s.skip(person, item["message"])
    if form.get("status") in apply.OPEN:
        apply.cancel(person, item["job"])


def act_on(person, chat, action, ident, value=""):
    """One change the person asked for by typing or from the waiting list. Never sends or submits."""
    if action == "remember":
        talk.remember(person, "", value)
        return say(chat, f"🧠 I'll remember: {value}")
    d, post = s.load(person), s.inbox(person).get(ident)
    name = job_name(person, ident) if ident in d["jobs"] else f'{post["title"]}, {post.get("company") or "unknown company"}'
    if action == "prepare":
        say(chat, prepare(person, ident, value))
    elif action == "fill":
        if ident not in d["jobs"] or not d["jobs"][ident].get("resume"):
            say(chat, prepare(person, ident) + " The form comes after that.")
        elif not fill_form(person, chat, ident):
            url = d["jobs"][ident]["url"]
            say(chat, f"{name}\n{url if url.startswith('http') else 'Open the original post to apply.'}", [[btn("✅ I applied", "ja", ident)]])
    elif action == "skip":
        if ident in d["jobs"]:
            if d["jobs"][ident]["status"] in apply.SENT:
                raise s.Refused(f"you already applied: {name}")
            if apply.rows(person).get(ident, {}).get("status") in apply.OPEN:
                apply.cancel(person, ident)
            with s.tx(person) as (d, log):
                d["jobs"][ident]["status"] = "skipped"
                log("job", job=ident, status="skipped")
        else:
            s.inbox_update(person, ident, status="skipped")
        say(chat, f"⏭ Skipped {name}.")
    elif action == "applied":
        if ident in d["jobs"]:
            on_button(chat, f"ja:{ident}")
        else:
            s.inbox_update(person, ident, status="applied")
            say(chat, f"Recorded as applied: {name}. Good luck!")


def confirm(person, chat, acts, reply=""):
    """Show what will change; nothing happens until they tap Yes."""
    names = {i["id"]: f'{i["title"]}, {i["company"]}' for i in talk.items(person)}
    token = secrets.token_hex(3)
    state(**{f"plan_{person}": {"token": token, "acts": acts}})
    lines = [f'{talk.ACTIONS[a["action"]]} {names.get(a["id"]) or a.get("value")}' for a in acts]
    say(chat, (reply + "\n\n" if reply else "") + "\n".join(lines), [[btn("👍 Yes, do it" if len(acts) == 1 else f"👍 Yes, all {len(acts)}", "yes", token), btn("✖️ No", "no", token)]])


def listen(person, chat):
    """Codex finished reading what they typed."""
    job, run = s.read_json(talk.path(person), {}), WORK.get(f"said_{person}")
    if job.get("status") == "done":
        s.write_json(talk.path(person), {})
        if job.get("gaps"):
            steps = "\n\n".join(f'<b>{n}. {x(t["skill"], 80)}</b> · about {t["hours"]} hours\n{x(t["why"], 200)}\n👉 {x(t["do"], 400)}' for n, t in enumerate(job.get("steps", []), 1))
            return show(chat, f'<b>📚 Closing the gap</b>\n{x(job["reply"])}\n\n{steps}' + ("\n\nWhen you have done one, tell me here, for example: I built a small app with PostgreSQL." if steps else ""))
        confirm(person, chat, job["actions"], job["reply"]) if job["actions"] else say(chat, job["reply"] or "I didn't understand that. " + HELP)
    elif job.get("status") == "new" and not (run and run.poll() is None):
        if job.get("tries"):
            s.write_json(talk.path(person), {})
            return say(chat, "I couldn't work that out. " + HELP)
        s.write_json(talk.path(person), {**job, "tries": 1})
        WORK[f"said_{person}"] = start("talk.py", person)


def pending(person, chat):
    """Everything waiting or missed, in one message with buttons."""
    groups = talk.missed(person)
    if not groups:
        return say(chat, "🎉 Nothing is waiting and nothing was missed.")
    lines, keys, n = ["<b>🗂 Waiting for you</b>"], [], 0
    for head, rows in groups:
        lines.append(f"\n<b>{head}</b>")
        for line, buttons in rows[:8]:
            n += bool(buttons)
            lines.append((f"{n}. " if buttons else "• ") + x(line, 110))
            if buttons and len(keys) < 30:
                keys.append([btn(f"{n}. {text}", act, *ident.split(":")) for text, act, ident in buttons])
        if len(rows) > 8:
            lines.append(f"and {len(rows) - 8} more")
    flat = []
    for row in keys:                                         # short buttons share a line
        if flat and len(flat[-1]) + len(row) <= 3:
            flat[-1] += row
        else:
            flat.append(row)
    show(chat, "\n".join(lines), flat or None)


def next_question(person, chat):
    """The open questions about one post, one at a time."""
    q = state().get(f"qa_{person}")
    item = s.inbox(person).get((q or {}).get("post", ""), {})
    asks = (q or {}).get("asks") or item.get("questions", [])
    if not q or q["n"] >= len(asks):
        state(**{f"qa_{person}": None})
        if q and q.get("got"):
            say(chat, f'Thanks, I\'ll remember that. Update the application for {item["title"]} at {item.get("company") or "unknown company"} with your answers?', [[btn("🔁 Yes, update it", "qu", q["post"]), btn("Leave it", "no", "x")]])
        else:
            say(chat, "Okay, no more questions." if item else "⚠️ That post no longer exists.")
        return
    say(chat, f'❓ {q["n"] + 1} of {len(asks)} · {item["title"]}, {item.get("company") or ""}\n{asks[q["n"]]}\n\n{"Do you have this? Say where and for how long, or skip it." if q.get("asks") else "Reply here, only with what is true."}', [[btn("Skip this one", "qs", q["post"], str(q["n"])), btn("Stop", "qx", q["post"])]])


def plan(person):
    d = s.load(person)
    st, due = s.stats(d), [r for r in s.followups_due(d) if r["is_due"] and not r["drafted"]]
    prep = [j["title"] for j in d["jobs"].values() if j["status"] == "wanted" and not j.get("resume")]
    stale = s.stale_requests(d)
    many = lambda n, one, more: f"{n} {one if n == 1 else more}"
    busy = sum(r["status"] in ("new", "working") for r in s.inbox(person).values())
    rows = [f'💬 {x(c["name"])} replied. Tap the draft button under their email.' for c in d["contacts"].values() if c.get("reply_on_card")]
    rows += [f'💬 Answer {x(c["name"])} in your chat.' for c in d["contacts"].values()
             if c.get("stage") == "replied" and not c.get("email") and not c.get("last_reply")]
    rows += [f'✅ {many(st["waiting_approval"], "message", "messages")} to review. Tap /next'] if st["waiting_approval"] else []
    rows += [f'📬 Any news about {x(j["title"])} at {x(d["companies"][j["company"]]["name"])}? Use the buttons under the reminder.'
             for j in d["jobs"].values() if j["status"] == "applied" and j.get("reminder_step") in ("ask", "heard") and not j.get("application_news")]
    for r in due:
        if any(m.get("auto_followup") == r["number"] and m["contact"] == r["contact"] and m["status"] == "skipped" for m in d["messages"].values()):
            continue
        note = ("Sending is paused. Tap /resume to prepare it." if state().get(f"paused_{person}") else
                "Ask Claude or Codex to write it." if replies.tries(d["contacts"][r["contact"]], r["number"]) >= 2 else "I'll prepare a draft.")
        rows.append(f'🔁 Follow up with {x(r["name"])}, {x(r["company"])}. {note}')
    rows += [f"📄 Prepare: {x(t, 80)}" for t in prep]
    ready = [i for i in talk.items(person) if i["state"] == "prepared, not applied yet"]
    rows += [f'📝 {many(len(ready), "prepared application", "prepared applications")} you have not sent. Tap /pending'] if ready else []
    rows += [f'⏳ {many(len(stale), "request", "requests")} unanswered for {s.STALE_DAYS} days'] if stale else []
    rows += [f"⏳ {many(busy, 'post is', 'posts are')} being prepared"] if busy else []
    text = "<b>☀️ Your plan today</b>\n" + ("\n".join(rows) or "Nothing is waiting.")
    return text


def numbers(person):
    st = s.stats(s.load(person))
    pc = lambda rate, n: f" ({rate}%)" if n >= 10 else ""
    return (f'<b>📊 Your results so far</b>\n🤝 {st["requests"]} requests → {st["accepted"]} accepted{pc(st["acceptance_rate"], st["requests"])}\n'
            f'✉️ {st["contacted"]} messages → {st["replied"]} replied{pc(st["reply_rate"], st["contacted"])}\n'
            f'📄 {st["applied"]} applied → {st["interviews"]} interviews → {st["offers"]} offers\n\n'
            f'Last 7 days: {st["sent_this_week"]} sent\nFollow-ups due: {st["followups_due"]}')


# ---------- incoming ----------
def ask_gaps(person, chat, iid=None):
    if s.read_json(talk.path(person), {}).get("status") == "new":
        raise s.Refused("I'm still working on your last question")
    s.write_json(talk.path(person), {"gaps": True, "post": iid, "text": "", "status": "new", "at": s.stamp()})
    say(chat, "📚 Looking at what would help most. About a minute…")


def on_button(chat, data, mid=None, shown_text=""):
    person = person_for(chat)
    if not person:
        return
    act, ident, *rest = data.split(":")
    if act == "prep":
        if ident == "pick":
            return prep_jobs(person, chat)
        queue_prep(person, ident, again=True)
        say(chat, f"I’ll bring your interview pack for {job_name(person, ident)} here.")
    elif act in ("practice", "prepskip"):
        practise(person, chat, ident, "start" if act == "practice" else "skip", rest)
    elif act == "prepfile":
        path = interview.path(person, ident).with_suffix(".txt")
        if not path.is_file():
            pack = s.read_json(path.with_suffix(".json"), {})
            if not pack:
                raise s.Refused("the file is missing. Tap /prep to get your pack")
            path.write_text("\n\n".join(interview.pages(pack)), encoding="utf-8")
        send_file(chat, path, job_name(person, ident))
    elif act == "answer":
        with s.tx(person) as (d, log):
            c = d["contacts"].get(ident, {})
            if c.get("reply_on_card") and rest == [c["reply_key"]] and c.get("stage") != "closed":
                if " replied\n" in shown_text:
                    c["last_reply"] = shown_text.split(" replied\n", 1)[1][:1500]
                    c.pop("reply_on_card")
            if not c.get("last_reply") or c.get("stage") == "closed" or rest != [c.get("reply_key")]:
                raise s.Refused("that reply is no longer waiting. Tap /next for drafts, or answer from your inbox")
            if c.get("answer_requested") or c.get("writing"):
                raise s.Refused("I'm already preparing a draft. Check /next in a minute")
            c["answer_requested"] = True
        say(chat, "I'll draft your answer and bring it here to check.")
    elif act == "news":
        application_answer(person, chat, ident, rest)
    elif act == "a":
        old = s.load(person)["messages"].get(ident, {})
        if old.get("channel") == "email" and old["status"] == "draft" and rest[1:] != ["test" if mailer.test_mode() else "live"]:
            say(chat, "⚠️ Nothing was sent. This card is from before test mode changed, so here is a new one. Check where it goes, then approve.")
            return send_card(person, chat, ident)
        m = s.approve(person, ident, rest[0], int(s.config().get("undo_seconds", 60)))
        if m["channel"] == "email":
            note = "" if mailer.account(person) else "\n⚠️ No email account is set up yet, so it will wait."
            secs = int(s.config().get("undo_seconds", 60))
            say(chat, f"✅ Approved: email to {about(person, ident)}. It goes {'to your own inbox ' if mailer.test_mode() else ''}in about {secs} seconds." + note, [[btn("↩️ Undo", "u", ident)]])
            next_card(person, chat)
        else:
            link, first = s.load(person)["contacts"][m["contact"]].get("linkedin"), about(person, ident).split(",")[0]
            step = "Click Connect and add this note" if m["kind"] == "connect" and m["body"] else \
                "Click Connect" if m["kind"] == "connect" else "Open the chat and paste this message"
            show(chat, f"<b>Now on LinkedIn: {x(about(person, ident))}</b>\n1. Open {x(link)}\n2. {step}\n3. Come back and tap <b>Sent to {x(first)}</b>")
            say(chat, m["body"] or f"No note needed for {first}. Just click Connect.", [[btn("🖥 Open on computer & copy", "o", ident)],
                                             [btn(f"📨 Sent to {first}", "x", ident), btn("↩️ Undo", "u", ident)]])
    elif act == "o":
        linkedin_open.open_approved(person, ident)
        say(chat, f"Opened {about(person, ident)} in your saved Chrome profile, and the text is copied. Paste, check and send it yourself.")
    elif act == "k":
        ready = s.accept(person, ident)
        say(chat, f"🤝 Connected with {who(person, ident)}. " + ("Here is the message you prepared:" if ready else "Ask Codex or Claude to write the first message."))
        for mid in ready:
            send_card(person, chat, mid)
    elif act == "u":
        s.undo(person, ident)
        say(chat, f"Undone. Nothing was sent to {about(person, ident)}.")
        send_card(person, chat, ident)
    elif act == "s":
        s.skip(person, ident)
        say(chat, f"⏭ Skipped {about(person, ident)}.")
        next_card(person, chat)
    elif act == "info":
        send_details(person, chat, ident)
    elif act == "n":
        s.never(person, ident)
        say(chat, f"🚫 {about(person, ident)} won't be contacted again.")
        next_card(person, chat)
    elif act == "e":
        if s.load(person)["messages"][ident]["status"] != "draft":
            raise s.Refused("only a draft can be edited")
        state(**{f"edit_{person}": ident, f"practice_{person}": None})
        say(chat, f"Send me the full new message text for {about(person, ident)}. /cancel to stop.")
    elif act == "x":
        s.mark_sent(person, ident)
        m = s.load(person)["messages"][ident]
        if m["kind"] == "connect":
            say(chat, f"📨 Request to {about(person, ident)} recorded. When they accept, tap the button.", [[btn(f"🤝 {about(person, ident).split(',')[0]} accepted", "k", m["contact"])]])
            next_card(person, chat)
            return
        say(chat, f"📨 Message to {about(person, ident)} recorded. I'll remind you to follow up.",
            [[btn(f"💬 {about(person, ident).split(',')[0]} replied", "r", s.load(person)["messages"][ident]["contact"])]])
        next_card(person, chat)
    elif act == "r":
        s.set_stage(person, ident, "replied")
        say(chat, f"{who(person, ident)} replied, so follow-ups stopped. Paste their reply into Codex or Claude to draft an answer.",
            [[btn("🎤 Interview", "i", ident), btn("Close", "c", ident)]])
    elif act == "jl":
        on_list(person, chat, ident, rest[0], mid)
    elif act == "qh":
        g = lists.sort_gaps(s.inbox(person)[ident].get("gaps"))
        state(**{f"qa_{person}": {"post": ident, "n": 0, "got": 0, "asks": g["years"] + g["skills"] + g["terms"]}, f"practice_{person}": None})
        next_question(person, chat)
    elif act == "gap":
        ask_gaps(person, chat, ident)
    elif act == "mj":
        jh.set_job(person, ident, rest[0])
        if rest[0] == "interview":
            queue_prep(person, ident)
        say(chat, f"Recorded for {job_name(person, ident)}: {rest[0]}.")
    elif act == "do":
        act_on(person, chat, ident, rest[0])
    elif act == "yes":
        todo = state().get(f"plan_{person}") or {}
        if todo.get("token") != ident:
            raise s.Refused("that was replaced by something newer")
        state(**{f"plan_{person}": None})
        for a in todo["acts"]:
            try:
                act_on(person, chat, a["action"], a["id"], a.get("value", ""))
            except s.Refused as e:
                say(chat, f"⚠️ {e}")
    elif act == "no":
        state(**{f"plan_{person}": None})
        say(chat, "Okay, nothing changed.")
    elif act == "qa":
        state(**{f"qa_{person}": {"post": ident, "n": 0, "got": 0}, f"practice_{person}": None})
        next_question(person, chat)
    elif act in ("qs", "qx"):
        q = state().get(f"qa_{person}")
        if not q or q["post"] != ident or act == "qs" and str(q["n"]) != rest[0]:
            raise s.Refused("that question was already handled")
        state(**{f"qa_{person}": {**q, "n": q["n"] + 1 if act == "qs" else 999}})
        next_question(person, chat)
    elif act == "qu":
        say(chat, prepare(person, ident))
    elif act == "fv":
        show_form(person, chat, ident, apply.rows(person)[ident])
        state(**{f"form_{person}": ident})
    elif act in ("w", "d"):
        item = s.inbox(person).get(ident)
        if not item or item["status"] not in ("found", "failed"):
            raise s.Refused("this post was already handled")
        s.inbox_update(person, ident, status="new" if act == "w" else "skipped", tries=0)
        post = f'{item.get("title") or "the post"} at {item.get("company") or "unknown company"}'
        say(chat, f"Preparing {post}. This takes a few minutes." if act == "w" else f"Skipped {post}.")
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
        say(chat, f"👍 Preparing {item['title']} at {item.get('company') or 'unknown company'} again. This takes a few minutes." + (" I'll remember you can relocate." if MOVING.search(note) and not NOT_MOVING.search(note) else ""))
    elif act == "g":
        item = s.inbox(person)[ident]
        other = next(o for o in s.people() if o != person)
        if item.get("passed_on"):
            raise s.Refused("already passed on")
        folder = s.DATA / person / "inbox"
        s.inbox_add(other, item.get("text", ""), [(Path(x).suffix, (folder / x).read_bytes()) for x in item.get("images", [])])
        s.inbox_update(person, ident, passed_on=other)
        say(chat, f"Passed to {s.profile(other)['name'].split()[0]}. They approve their own email.")
    elif act == "fs":
        if mailer.test_mode():
            raise s.Refused("test mode is on, so nothing was submitted")
        if state().get(f"paused_{person}"):
            raise s.Refused("sending is paused, so nothing was submitted. /resume first")
        last = apply.approve(person, ident, rest[0])["kind"] == "submit"
        say(chat, f"{'📤 Submitting' if last else '➡️ Going to the next page of'} {job_name(person, ident)} now." + (" I'll tell you what the site says." if last else ""))
    elif act == "fq":
        a = apply.rows(person)[ident]
        if a["status"] != "asking" or a["fp"] != rest[0]:
            raise s.Refused("that question was already answered")
        f = next(f for f in a["fields"] if f["key"] == a["ask"][0])
        save_answer(person, chat, ident, f["key"], f["options"][int(rest[1])], rest[0])
    elif act == "fx":
        apply.cancel(person, ident)
        say(chat, f"Stopped. Nothing was submitted to {job_name(person, ident)}.")
    elif act == "fr":
        if not apply.enabled(person):
            raise s.Refused("filling forms from here is switched off for you")
        fill_form(person, chat, ident)
    elif act == "fo":
        if WORK.get(f"form_{person}") and WORK[f"form_{person}"].poll() is None or apply.running(person):
            raise s.Refused("another form is open right now. Try again when it is done")
        if apply.rows(person).get(ident, {}).get("status") in apply.CLICKED:
            raise s.Refused("this one was already submitted")
        WORK[f"form_{person}"] = start("form_fill.py", person, ident)
        say(chat, f"🖥 Opening {job_name(person, ident)} on your computer. I fill what I know; you do the rest and press Submit there. Then tap this.", [[btn("✅ I applied", "ja", ident)]])
    elif act == "fy":
        apply.applied(person, ident, by_person=True)
        say(chat, f"🎉 Recorded as applied: {job_name(person, ident)}.")
    elif act == "fz":
        apply.not_sent(person, ident)
        say(chat, f"Okay, I'll fill {job_name(person, ident)} again and show it to you first.")
    elif act == "ja":
        if apply.rows(person).get(ident, {}).get("status") in apply.OPEN:
            if apply.rows(person)[ident]["status"] in ("submitting", "approved"):
                raise s.Refused("it is being submitted right now")
            apply.cancel(person, ident)
        with s.tx(person) as (d, log):
            d["jobs"][ident].update(status="applied", applied_at=s.stamp())
            log("job", job=ident, status="applied")
        say(chat, f"Recorded as applied: {job_name(person, ident)}. Good luck!")
    elif act in "ic":
        s.set_stage(person, ident, {"i": "interview", "c": "closed"}[act])
        say(chat, f"{who(person, ident)}: marked as {'interview' if act == 'i' else 'closed'}.")
        if act == "i":
            d = s.load(person)
            jobs = {m["job"] for m in d["messages"].values() if m["contact"] == ident and m.get("job") in d["jobs"]}
            jobs = jobs or {i for i, j in d["jobs"].items() if j["company"] == d["contacts"][ident]["company"] and j["status"] not in ("skipped", "rejected", "offer")}
            if len(jobs) == 1:
                queue_prep(person, jobs.pop())
            else:
                prep_jobs(person, chat, jobs or None)
    elif act in ("jw", "js"):
        with s.tx(person) as (d, log):
            if d["jobs"][ident]["status"] != "found":
                raise s.Refused(f'this job is already {d["jobs"][ident]["status"]}')
            d["jobs"][ident]["status"] = "wanted" if act == "jw" else "skipped"
            log("job", job=ident, status=d["jobs"][ident]["status"])
        say(chat, prepare(person, ident) if act == "jw" else f"Skipped {job_name(person, ident)}.")
    else:
        say(chat, "⚠️ That button is from an older version. Tap /pending to see what is waiting.")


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
            joined = connect(chat, text[6:].strip())
            if joined:
                welcome(joined, chat)
            else:
                say(chat, "This chat isn't connected yet. On the computer, run: python job-hunt/scripts/setup.py person <name> telegram\nThen open the link it shows.")
        return
    editing = state().get(f"edit_{person}")
    if text.split()[:1] == ["/start"]:
        welcome(person, chat)
    elif text == "/cancel":
        state(**{f"edit_{person}": None, f"practice_{person}": None, f"qa_{person}": None})
        say(chat, "Okay.")
    elif editing and not text.startswith("/"):
        s.edit(person, editing, text)
        state(**{f"edit_{person}": None})
        send_card(person, chat, editing)
    elif not text.startswith("/") and state().get(f"qa_{person}") and len(text) <= 600 and not (ASKING.search(text) and text.endswith("?")):
        q = state()[f"qa_{person}"]
        questions = q.get("asks") or s.inbox(person).get(q["post"], {}).get("questions", [])
        if q["n"] < len(questions):
            talk.remember(person, questions[q["n"]], text)
        state(**{f"qa_{person}": {**q, "n": q["n"] + 1, "got": q["got"] + 1}})
        next_question(person, chat)
    elif text == "/prep":
        prep_jobs(person, chat)
    elif not text.startswith("/") and state().get(f"practice_{person}"):
        practise(person, chat, state()[f"practice_{person}"]["job"], "answer")
    elif text == "/jobs":
        show_jobs(person, chat, {"tab": "new"})
    elif text == "/gaps":
        ask_gaps(person, chat)
    elif text == "/mail":
        mails = s.read_json(s.DATA / person / "mail_seen.json", {}).get("mail", [])
        show_mail(person, chat, mails) if mails else say(chat, "No mail needed you in the last 14 days." if s.profile(person).get("jobSearch", {}).get("mailAlerts") is True else "Mail alerts are off for you.")
    elif text in ("/pending", "/missed") or not text.startswith("/") and talk.MISSED.search(text):
        pending(person, chat)
    elif not text.startswith("/") and form_text(person, chat, text):
        pass
    elif text == "/apply" and apply.enabled(person):
        jobs = apply.ready_jobs(person)
        say(chat, "Which form should I fill? I'll show you everything before it is submitted." if jobs else "No prepared job is waiting for a form.",
            [[btn(f"📝 {name}: {title}"[:60], "fr", jid)] for jid, title, name in jobs[:20]] or None)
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
    elif not text.startswith("/") and talk.quick(person, text):
        confirm(person, chat, [{"action": a, "id": i} for a, i in talk.quick(person, text)])
    elif not text.startswith("/") and (len(text) > 220 or len(text) > 60 and talk.looks_like_post(text) or re.search(r"https?://", text)):
        take(person, chat, text, [])
    elif text.startswith("/") or SMALL_TALK.search(text):
        say(chat, HELP + ("\n/apply  fill a form on a job site" if apply.enabled(person) else ""))
    elif ASKING.search(text) and not MOVING.search(text):
        say(chat, progress(person))
    else:
        iid = latest(person)
        item = s.inbox(person).get(iid or "", {})
        if item.get("status") == "rejected" and item.get("title") and not text.endswith("?") and not talk.named(person, text) and (s.now() - s.parse(item["updated"])).total_seconds() < 86400:
            s.inbox_update(person, iid, asked=text[:300])
            say(chat, f'Should I prepare {item["title"]} at {item.get("company") or "unknown company"} again, knowing this?\n\n"{text[:300]}"', [[btn("✅ Yes, prepare it", "again", iid)]])
        else:
            s.write_json(talk.path(person), {"text": text[:600], "status": "new", "at": s.stamp()})
            say(chat, "🤔 One moment…")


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
            on_button(chat["id"], q["data"], q["message"].get("message_id"), q["message"].get("text", ""))
            if q["data"].split(":")[0] not in ("e", "o", "info", "i", "r", "jl", "do", "fv", "qa", "qh", "gap", "mj", "fo", "prep", "practice", "prepfile") and q["message"].get("message_id"):
                try:                               # this card is dealt with, so its buttons go away
                    api("editMessageReplyMarkup", chat_id=chat["id"], message_id=q["message"]["message_id"], reply_markup={"inline_keyboard": []})
                except urllib.error.HTTPError:
                    pass
        elif msg.get("photo") or (msg.get("document") or {}).get("mime_type", "").startswith("image/"):
            person = person_for(chat["id"])
            if person:
                pic = msg["photo"][-1] if msg.get("photo") else msg["document"]
                take(person, chat["id"], msg.get("caption", ""), [download(pic["file_id"])], msg.get("media_group_id"))
        elif person_for(chat["id"]) and (msg.get("voice") or msg.get("audio") or msg.get("video_note")):
            say(chat["id"], "I can't listen to voice messages. Tap the microphone on your phone's keyboard and it will type what you say.")
        elif msg.get("document") and person_for(chat["id"]):
            say(chat["id"], "I can read a screenshot or pasted text, not this kind of file.")
        elif msg.get("text"):
            on_text(chat["id"], msg["text"].strip())
        elif person_for(chat["id"]):
            say(chat["id"], "I can only read text and screenshots. " + HELP)
    except s.Refused as e:
        say(chat["id"], f"⚠️ {e}")
    except (KeyError, ValueError):
        say(chat["id"], "⚠️ That item no longer exists.")
    except Exception as e:                                   # never leave them without an answer
        trouble("message", e)
        if person_for(chat["id"]):
            say(chat["id"], "⚠️ Something went wrong with that, so it may not be done. Nothing was sent or submitted by it. Try once more, or tap /pending to see where things are.")


# ---------- timed work ----------
def welcome(person, chat):
    import setup
    prof = s.profile(person)
    first = "Open /today for your plan." if prof.get("projects") or prof.get("experience") else "Give Claude or Codex your resume and say: " + setup.PROFILE.format(person)
    say(chat, f"Welcome to JobHunt!\n1. {first}\n2. Send a job post here or open /jobs.\n3. Open /pending to review what’s ready.\n/help lists all commands.")


def check_version():
    if time.time() - state().get("version_at", 0) >= 86400:
        state(version_at=time.time())
        threading.Thread(target=update_notices, daemon=True).start()


def update_notices():
    import setup
    path = s.PRIVATE / "update-notices.json"
    notices = s.read_json(path, {})
    version = setup.newer()
    for person, me in s.config().get("people", {}).items():
        chat = me.get("telegram_id")
        if version and chat and notices.get(person) != version:
            try:
                say(chat, "A new version of JobHunt is ready. On the computer, run: python job-hunt/scripts/setup.py update")
                notices[person] = version
                s.write_json(path, notices)
            except (OSError, ValueError):
                pass


def trouble(where, e):
    """Kept on this computer for fixing later. Only the kind of problem and the line, never messages, names or the token."""
    import traceback
    last = traceback.extract_tb(e.__traceback__)[-1:] or [None]
    run.note(f'bot, {where}: {type(e).__name__}' + (f' in {Path(last[0].filename).name}:{last[0].lineno}' if last[0] else ""))
    print(f"{where}:", type(e).__name__, flush=True)


READING = {}                                        # person: the mail check that is running


def mail_check(person, chat):
    """Reading a mailbox can take a minute. Beside the chat, so taps are answered meanwhile."""
    if time.time() - state().get(f"inbox_{person}", 0) <= 300:
        return
    def work():
        try:
            incoming(person, chat)
            down = state().get(f"maildown_{person}", {})
            if down.get("count"):                          # it works again, so old failures don't add up to a false alarm
                state(**{f"maildown_{person}": {**down, "count": 0}})
        except Exception as e:
            trouble("mail", e)
            try:
                mail_down(person, chat, e)
            except Exception as e:
                trouble("mail", e)
    READING[person] = threading.Thread(target=work, daemon=True)
    READING[person].start()


def tick(person, chat, beside=False):
    """Each part on its own, so one that fails never stops the others."""
    reading = person in READING and READING[person].is_alive()
    for name, part in (("sending", outgoing), ("plan", daily), ("posts", posts), ("typing", listen), ("forms", lambda p, c: apply.enabled(p) and forms(p, c)), ("mail", incoming), ("drafts", conversations), ("interview prep", prep_work), ("applications", lambda p, c: 9 <= s.now().hour < 21 and application_reminders(p, c))):
        if reading and name in ("sending", "mail"):         # an email sent now could look like one they sent themselves
            continue
        if beside and name == "mail":
            part = mail_check
        try:
            part(person, chat)
        except Exception as e:
            trouble(name, e)
            if name == "mail":
                mail_down(person, chat, e)


def mail_down(person, chat, e):
    """Say it once a day when the mailbox can't be read, otherwise replies would be missed without anyone knowing."""
    n, today = state().get(f"maildown_{person}", {}), str(s.now().date())
    n = {"day": n.get("day"), "count": n.get("count", 0) + 1}
    if n["count"] >= 3 and n["day"] != today:
        n = {"day": today, "count": 0}
        locked = isinstance(e, mailer.imaplib.IMAP4.error)
        say(chat, "⚠️ I can't read your mailbox, so I may miss replies. " + (f"Gmail refuses the app password. On the computer, run: python job-hunt/scripts/setup.py person {person} email" if locked else "It looks like a connection problem. I'll keep trying."))
    state(**{f"maildown_{person}": n})


def awake():
    """Called each time Telegram answers. After a real break (off, asleep or no internet) each person hears that it's back."""
    last = state().get("awake_at")
    state(awake_at=time.time())
    gone = int((time.time() - (last or time.time())) // 3600)
    if gone < 1:
        return
    long = f"{gone} hour{'s' * (gone > 1)}" if gone < 48 else f"{gone // 24} days"
    for person in s.people():
        chat = s.config().get("people", {}).get(person, {}).get("telegram_id")
        if chat:
            try:
                say(chat, f"🟢 I'm back on. I was off for about {long} (computer off, asleep or no internet). I'm catching up now."
                          + (" Telegram drops messages after 24 hours, so please send older ones again." if gone >= 24 else "") + "\n\n/pending shows what is waiting.")
            except (OSError, ValueError) as e:
                trouble("back on", e)


def outgoing(person, chat):
    st = state()
    if not st.get(f"paused_{person}"):
        got = mailer.send_one(person)
        if got:
            mid, result, detail = got
            name = about(person, mid)
            text = {"sent": f"📤 Sent to {name} ({detail})", "tested": f"🧪 Test email for {name} sent to {detail}",
                    "failed": f"❌ Not sent to {name}: {detail}",
                    "unknown": f"❓ Not sure the email to {name} was sent. Check your Sent folder. I will not resend it."}[result]
            say(chat, text)


def daily(person, chat):
    st, t = state(), s.now()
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
        if (m["kind"] == "reply" or m.get("auto_followup")) and m["status"] == "draft" and not m.get("card_sent"):
            send_card(person, chat, mid)


def incoming(person, chat):
    st, d = state(), s.load(person)
    if time.time() - st.get(f"inbox_{person}", 0) > 300:
        state(**{f"inbox_{person}": time.time()})
        for cid in mailer.check_accepts(person):
            say(chat, f'🤝 {who(person, cid)} accepted your request.')
            for mid, m in s.load(person)["messages"].items():
                if m["contact"] == cid and m["status"] == "draft":
                    send_card(person, chat, mid)
        for cid in mailer.check_sent(person):
            say(chat, f'📨 Noted: you emailed {s.load(person)["contacts"][cid]["name"]} yourself. I won\'t send them the same thing.')
        try:
            mails = [m for m in mailer.check_important(person) if m["kind"] != "received" or apply.rows(person).get(m["job"] or "", {}).get("status") == "unknown"]
        except OSError:
            mails = []
        if mails:
            for jid in {m.get("job") for m in mails if m["kind"] == "interview"} & d["jobs"].keys():
                queue_prep(person, jid)
            show_mail(person, chat, mails)
        for cid, kind, text in mailer.check_replies(person):
            name = who(person, cid)
            if kind == "bounce":
                jobs = [j for m in d["messages"].values() for j in [m.get("job")] if m["contact"] == cid and j in d["jobs"]]
                say(chat, f"📭 Email to {name} bounced: that address doesn't work, so it did not arrive. I won't write there again."
                          + (" You can still apply on their site." if jobs and d["jobs"][jobs[0]]["url"].startswith("http") else " If you find another address or a form, send it to me."),
                    [[btn("📝 Apply on the site", "do", "fill", jobs[0])]] if jobs and d["jobs"][jobs[0]]["url"].startswith("http") else None)
            else:
                show_reply(person, chat, cid, s.load(person)["contacts"][cid])


def show_reply(person, chat, cid, c, retry=False):
    token = c.get("reply_key") or secrets.token_hex(4)
    with s.tx(person) as (fresh, log):
        fresh["contacts"][cid]["reply_key"] = token
    note = "I couldn’t draft your answer. Tap Try again.\n" if retry else ""
    show(chat, note + f'<b>💬 {x(who(person, cid))} replied</b>\n<blockquote>{x(c.get("last_reply") or "Open your inbox to read their message.", 2500)}</blockquote>',
         [[btn("Try again" if retry else "✍️ Draft my answer", "answer", cid, token)], [btn("🎤 Interview", "i", cid), btn("Close", "c", cid)]])
    with s.tx(person) as (fresh, log):
        contact = fresh["contacts"][cid]
        if contact.get("reply_key") == token:
            contact.pop("last_reply", None)     # Telegram gives us the card text back only if the person taps it
            contact.update(reply_shown=True, reply_on_card=True)


def conversations(person, chat):
    key = f"draft_{person}"
    proc = WORK.get(key)
    running = proc and proc.poll() is None
    d = s.load(person)
    for cid, c in d["contacts"].items():
        if c.get("last_reply") and not c.get("reply_shown"):
            show_reply(person, chat, cid, c)
        if c.get("writing") and not running:
            if c.get("last_reply") and c.get("answer_requested"):
                show_reply(person, chat, cid, c, retry=True)
            elif any(r["contact"] == cid and replies.tries(c, r["number"]) >= 2 for r in replies.due(d)):
                say(chat, f'I couldn’t draft the follow-up. Ask Claude or Codex: Write my follow-up to {who(person, cid)} for {person}.')
            with s.tx(person) as (fresh, log):
                fresh["contacts"][cid].pop("writing", None)
                fresh["contacts"][cid].pop("answer_requested", None)
            return
    if running:
        return
    candidates = [(cid, "reply", 0) for cid, c in d["contacts"].items() if c.get("answer_requested") and c.get("last_reply")]
    if not state().get(f"paused_{person}") and replies.used_today(d) < 3:
        candidates += [(r["contact"], "followup", r["number"]) for r in replies.due(d)
                       if replies.tries(d["contacts"][r["contact"]], r["number"]) < 2]
    if candidates:
        cid, kind, number = candidates[0]
        token = secrets.token_hex(8)
        with s.tx(person) as (fresh, log):
            c = fresh["contacts"][cid]
            c["writing"] = token
            if kind == "followup":
                c.setdefault("followup_tries", {})[str(number)] = replies.tries(c, number) + 1
        WORK[key] = start("replies.py", person, cid, kind, str(number), token)


def application_reminders(person, chat):
    d, today = s.load(person), str(s.now().date())
    sent = sum(t[:10] == today for j in d["jobs"].values() for t in j.get("reminders", []))
    mail = s.read_json(s.DATA / person / "mail_seen.json", {}).get("mail", [])
    for jid, j in d["jobs"].items():
        dates = j.get("reminders", [])
        if sent >= 2:
            break
        if j["status"] != "applied" or not j.get("applied_at") or j.get("application_news") or j.get("reminder_done"):
            continue
        since = j.get("remind_after") if dates else j["applied_at"]
        if len(dates) >= 2 or not since or (s.now() - s.parse(since)).days < 7:
            continue
        if any(m.get("job") == jid and m["status"] == "sent" and m["channel"] == "email" for m in d["messages"].values()):
            continue
        if any(m.get("job") == jid and m["kind"] in ("interview", "offer", "rejected") and m["at"] >= j["applied_at"] for m in mail):
            continue
        if any(m.get("job") == jid and (d["contacts"].get(m["contact"], {}).get("replied_at") or "") >= j["applied_at"] for m in d["messages"].values()):
            continue
        round_no = str(len(dates) + 1)
        say(chat, f'Have you heard back about {job_name(person, jid)}?',
            [[btn("✅ I heard back", "news", jid, round_no, "heard"), btn("🙅 No answer yet", "news", jid, round_no, "wait")],
             [btn("🗄 Stop reminding", "news", jid, round_no, "stop")]])
        with s.tx(person) as (fresh, log):
            job = fresh["jobs"][jid]
            job.setdefault("reminders", []).append(s.stamp())
            job["reminder_step"] = "ask"
            job.pop("remind_after", None)
        sent += 1


def application_answer(person, chat, jid, parts):
    with s.tx(person) as (d, log):
        j = d["jobs"].get(jid, {})
        count = len(j.get("reminders", []))
        if (len(parts) != 2 or not count or parts[0] != str(count) or j.get("status") != "applied" or
                j.get("application_news") or j.get("reminder_step") not in ("ask", "heard")):
            raise s.Refused("that reminder was already handled. Tap /today for your plan")
        action = parts[1]
        choices = ("heard", "interview", "rejected", "other") if j["reminder_step"] == "heard" else ("heard", "wait", "stop")
        if action not in choices:
            raise s.Refused("use the buttons on the latest reminder")
        company = d["companies"][j["company"]]["name"]
        name = f'{j["title"]}, {company}'
        buttons = None
        j["reminder_step"] = "done"
        if action == "heard":
            j["reminder_step"] = "heard"
            text = f'What did you hear about {name}?'
            buttons = [[btn(label, "news", jid, parts[0], a) for label, a in zip(("Interview", "Rejected", "Something else"), ("interview", "rejected", "other"))]]
        elif action == "wait":
            known = [c["name"] for c in d["contacts"].values() if c["company"] == j["company"]]
            text = (f'You already know at {company}: {", ".join(known)}.' if known else
                    f'Give Claude or Codex this sentence:\nFind a contact at {company} for the {j["title"]} role for {person}.')
            j["remind_after"] = s.stamp()
            text += "\nI'll ask once more in a week." if count == 1 else "\nThat was the last reminder."
        else:
            j["reminder_done"] = True
            if action in ("interview", "rejected"):
                j["status"] = action
                if action == "interview":
                    j.setdefault("prep", "waiting")
                j.setdefault("stage_dates", {}).setdefault(action, s.stamp())
            if action != "stop":
                j["application_news"] = s.stamp()
            log("job", job=jid, status=j["status"], update=action)
            text = f'Recorded for {name}. No more reminders for this job.'
    say(chat, text, buttons)


def main():
    if not re.fullmatch(r"\d+:[\w-]{30,}", s.config().get("telegram_token", "")):
        sys.exit("Add your BotFather token to private/config.json first (see job-hunt/SETUP.md).")
    print(f'Bot @{api("getMe")["username"]} is running. Test mode: {mailer.test_mode()}. Ctrl+C to stop.', flush=True)
    try:                                                     # the menu beside the message box
        api("setMyCommands", commands=[{"command": c, "description": t} for c, t in (("jobs", "Look through jobs and tick them"), ("gaps", "What to learn next"), ("prep", "Prepare for an interview"), ("mail", "Mail that needed you"), ("pending", "Everything waiting or missed"), ("next", "Show what needs a decision"), ("today", "Plan for today"),
                                       ("stats", "Your numbers"), ("due", "Follow-ups"), ("pause", "Stop sending"), ("resume", "Start sending again"))])
    except (OSError, ValueError):
        pass
    for person in s.people():
        for mid in mailer.recover(person):
            print(f"{person}: {mid} was interrupted while sending; check the Sent folder.")
    while True:
        try:
            news = api("getUpdates", offset=state().get("offset", 0), timeout=20, allowed_updates=["message", "callback_query"])
            awake()
            for u in news:
                state(offset=u["update_id"] + 1)
                handle(u)
        except KeyboardInterrupt:
            return
        except Exception as e:                      # never print the token-bearing URL
            trouble("Telegram", e) if not isinstance(e, OSError) else print("Telegram problem:", type(e).__name__, flush=True)
            time.sleep(5)
        if time.time() - state().get("boards_at", 0) > 3600:
            state(boards_at=time.time())
            start("boards.py")
        check_version()
        for person in s.people():
            chat = s.config().get("people", {}).get(person, {}).get("telegram_id")
            if chat:
                try:
                    tick(person, chat, beside=True)
                except Exception as e:
                    print(f"{person}:", type(e).__name__, flush=True)


if __name__ == "__main__":
    main()
