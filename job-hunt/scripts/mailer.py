"""Sends approved emails and spots replies. Test mode sends only to the person's own inbox."""
import email, email.policy, imaplib, re, smtplib, ssl
from datetime import timedelta
from email.message import EmailMessage
from email.utils import getaddresses, make_msgid, parseaddr, parsedate_to_datetime
import store as s


def account(person):
    a = s.config().get("people", {}).get(person, {}).get("email", {})
    return a if a.get("address") and a.get("app_password") else None


def test_mode():
    return s.config().get("test_mode", True) is not False      # anything unclear means test


def _claim(person):
    """Pick one message that may go out now and mark it 'sending' so it can never go twice."""
    limit = int(s.config().get("daily_new_emails", 10))
    with s.tx(person) as (d, log):
        today = s.now().date()
        used = sum(m["kind"] == "first" and m["channel"] == "email" and m["status"] in ("sent", "tested", "unknown")
                   and s.parse(m.get("sent_at") or m["approved_at"]).astimezone().date() == today
                   for m in d["messages"].values())
        for mid, m in d["messages"].items():
            if m["status"] != "approved" or s.parse(m["send_after"]) > s.now():
                continue
            if m["kind"] == "first" and used >= limit:
                continue
            c = d["contacts"][m["contact"]]
            try:
                if s.digest(m, c) != m["approved_hash"]:
                    raise s.Refused("content changed after approval")
                s.may_message(person, d, m)
            except s.Refused as e:
                m.update(status="failed", error=str(e))
                log("failed", message=mid, error=str(e))
                return mid, dict(m), None, str(e)
            m["status"] = "sending"
            thread = [x["message_id"] for x in s.sent_to(d, m["contact"], ("first", "followup", "reply"))
                      if x.get("message_id")]
            return mid, {**m, "thread": thread}, dict(c), None
    return None


def build(person, m, c, acc, test):
    msg = EmailMessage()
    msg["From"] = f'{s.profile(person).get("name", "")} <{acc["address"]}>'
    msg["To"] = acc["address"] if test else c["email"]
    msg["Subject"] = ("[TEST] " if test else "") + (m.get("subject") or "Re: our conversation")
    msg["Message-ID"] = make_msgid(domain=acc["address"].split("@")[-1])
    if m["thread"] and not test:
        msg["In-Reply-To"], msg["References"] = m["thread"][-1], " ".join(m["thread"])
    msg.set_content((f'[Test mode. Real recipient would be {c["email"]}]\n\n' if test else "") + m["body"])
    p = s.attachment(m)
    if p:
        msg.add_attachment(p.read_bytes(), maintype="application", subtype="pdf", filename=p.name)
    return msg


def _finish(person, mid, status, error=None):
    with s.tx(person) as (d, log):
        d["messages"][mid].update(status=status, error=error, sent_at=s.stamp() if status == "tested" else None)
        log(status, message=mid, error=error)


def send_one(person):
    """Send at most one approved email. Returns (message id, result, detail) or None."""
    acc = account(person)
    if not acc:
        return None
    got = _claim(person)
    if not got:
        return None
    mid, m, c, refused = got
    if refused:
        return mid, "failed", refused
    test, delivering = test_mode(), False
    try:
        msg = build(person, m, c, acc, test)
        with smtplib.SMTP_SSL(acc.get("smtp", "smtp.gmail.com"), 465, timeout=30,
                              context=ssl.create_default_context()) as srv:
            srv.login(acc["address"], acc["app_password"])
            delivering = True
            srv.send_message(msg)
            delivering = False
            if test:
                _finish(person, mid, "tested")
            else:
                s.mark_sent(person, mid, msg["Message-ID"])
            return mid, "tested" if test else "sent", msg["To"]
    except Exception as e:
        if s.load(person)["messages"][mid]["status"] in ("sent", "tested"):
            return mid, "tested" if test else "sent", ""        # only closing the connection failed
        rejected = isinstance(e, (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused))
        status = "unknown" if delivering and not rejected else "failed"
        _finish(person, mid, status, type(e).__name__)
        return mid, status, type(e).__name__


def recover(person):
    """After a crash, a half-sent email is marked unknown and never resent automatically."""
    with s.tx(person) as (d, log):
        rows = [i for i, m in d["messages"].items() if m["status"] == "sending"]
        for i in rows:
            d["messages"][i]["status"] = "unknown"
            log("unknown", message=i)
    return rows


def _text(msg):
    part = msg.get_body(preferencelist=("plain",))
    try:
        return part.get_content().strip() if part else ""
    except (LookupError, UnicodeError):
        return ""


def check_accepts(person):
    """Read-only: LinkedIn's own emails tell us who accepted. LinkedIn itself is never touched."""
    acc, d = account(person), s.load(person)
    asked = {i: t for i, t in s.requests(d).items() if d["contacts"][i].get("stage") == "requested"}
    if not acc or not asked:
        return []
    first, months = min(asked.values()) - timedelta(days=1), "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    subjects = []
    box = imaplib.IMAP4_SSL(acc.get("imap", "imap.gmail.com"), timeout=30)
    try:
        box.login(acc["address"], acc["app_password"])
        box.select("INBOX", readonly=True)
        ids = box.search(None, f'(FROM "linkedin.com" SINCE {first.day}-{months[first.month - 1]}-{first.year})')[1][0].split()
        for i in ids[-60:]:
            raw = box.fetch(i, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")[1][0][1]
            msg = email.message_from_bytes(raw, policy=email.policy.default)
            if parseaddr(str(msg["From"]))[1].lower().endswith(("@linkedin.com", ".linkedin.com")):
                subjects.append(" ".join(str(msg["Subject"]).lower().split()))
    finally:
        try:
            box.logout()
        except Exception:
            pass
    names = [d["contacts"][i]["name"].lower() for i in asked]
    out = []
    for cid in asked:
        name = d["contacts"][cid]["name"].lower()
        hit = any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", x) and ("accepted" in x or "new connection" in x) for x in subjects)
        if hit and " " in name and names.count(name) == 1:      # unclear names are left for the person to confirm
            s.accept(person, cid)
            out.append(cid)
    return out


def _since(t):
    return f'{t.day}-{"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[t.month - 1]}-{t.year}'


def check_sent(person):
    """Read-only look at the Sent folder: emails the person wrote to a contact themselves are recorded too.
    Returns the contact ids. A draft that was waiting for that contact is skipped, so nobody is emailed twice."""
    acc, d, seen = account(person), s.load(person), []
    people = {c["email"].lower(): i for i, c in d["contacts"].items() if c.get("email")}
    if not acc or not people:
        return []
    ours = {m.get("message_id") for m in d["messages"].values()}
    box = imaplib.IMAP4_SSL(acc.get("imap", "imap.gmail.com"), timeout=30)
    try:
        box.login(acc["address"], acc["app_password"])
        folder = next((re.search(r'("[^"]+"|\S+)$', x.decode())[1] for x in box.list()[1] if b"\\Sent" in x), None)
        if not folder:
            return []
        box.select(folder, readonly=True)
        for addr, cid in people.items():
            safe = addr.replace('"', "").replace("\\", "")
            for i in box.search(None, f'(TO "{safe}" SINCE {_since(s.now() - timedelta(days=60))})')[1][0].split()[-10:]:
                head = email.message_from_bytes(box.fetch(i, "(BODY.PEEK[HEADER])")[1][0][1], policy=email.policy.default)
                mid = str(head["Message-ID"] or "").strip()
                if not mid or mid in ours or addr not in [a.lower() for _, a in getaddresses([str(head["To"])])]:
                    continue
                msg = email.message_from_bytes(box.fetch(i, "(BODY.PEEK[])")[1][0][1], policy=email.policy.default)
                at = parsedate_to_datetime(str(head["Date"])).astimezone(s.now().tzinfo)
                seen.append((at, cid, mid, str(head["Subject"] or ""), _text(msg)[:5000]))
    finally:
        try:
            box.logout()
        except Exception:
            pass
    return s.record_sent(person, sorted(seen)) if seen else []


# ---------- mail that needs the person (only for people who switched it on) ----------
CODE = re.compile(r"\b(otp|one[- ]time|verification code|security code|login code|sign[- ]?in code|passcode|verify your (email|account))\b", re.I)
DIGEST = re.compile(r"\b(jobs? (alert|for you|matching|recommend\w*|you may)|new jobs|recommended jobs|newsletter|webinar|unlock|% off|sale|digest|weekly|hiring now|apply now|premium)\b", re.I)
WORK = re.compile(r"\b(application|applied|applying|candida\w+|role|position|opening|hiring|recruit\w*|interview|resume|cv|opportunity|offer)\b", re.I)
KINDS = [("offer", re.compile(r"\b(offer letter|pleased to offer|extend (you )?an offer)\b", re.I)),
         ("rejected", re.compile(r"unfortunately|regret to|not (be )?(moving|proceeding|progress\w*)|(other|another) candidate|not (been )?(selected|shortlisted)|position has been filled", re.I)),
         ("interview", re.compile(r"\b(interview|schedule|availability|available (for|to)|calendly|assessment|coding (test|challenge)|take[- ]home|assignment|next (step|round)s?|shortlisted|(quick|intro\w*|phone|video) (call|chat))\b", re.I)),
         ("received", re.compile(r"(received|got) your application|thank(s| you) for (applying|your (application|interest))|application (was |has been |is )?(received|submitted|sent)", re.I))]
HIRING = re.compile(r"(greenhouse|lever|ashbyhq|workable|smartrecruiters|zohorecruit|keka|breezy|teamtailor|recruitee|personio|rippling|myworkday|icims|hackerrank|hackerearth|codility|calendly|wellfound|instahyre)\b", re.I)


BOARDS = re.compile(r"(monster\w*|foundit|naukri|indeed|glassdoor|shine|timesjobs|ziprecruiter|internshala|hirist|iimjobs|apna|freshersworld|jooble|himalayas|jobalert\w*)[.\w-]*\.", re.I)      # their mails are mostly adverts


def sort_mail(sender, subject, body, bulk, important):
    """offer, interview, rejected, received, other, or None when it needs nobody. Decided here by plain rules: no mail goes to any AI."""
    text = f"{subject}\n{body[:3000]}"
    if CODE.search(subject) or CODE.search(body[:400]):
        return None                                      # login codes are never repeated in a chat
    system = HIRING.search(sender)
    if not (bulk and not system) and not DIGEST.search(subject) and WORK.search(text):
        kind = next((k for k, pat in KINDS if pat.search(subject if BOARDS.search(sender) else text)), None)
        if kind == "interview" and re.search(r"(received|got) your application|thank(s| you) for (applying|your application)", text, re.I) and not re.search(r"interview|assessment|schedule|calendly|assignment", subject, re.I):
            kind = "received"                            # 'we will contact you about next steps'
        if kind:
            return kind
    return "other" if important and not bulk and not DIGEST.search(subject) else None


def check_important(person):
    """Read-only look at new inbox mail. Returns [{kind, from, subject, text, job}]. Nothing is marked as read."""
    acc = account(person)
    if not acc or s.profile(person).get("jobSearch", {}).get("mailAlerts") is not True:
        return []
    path, d, out = s.DATA / person / "mail_seen.json", s.load(person), []
    seen = s.read_json(path, {})
    known = {c["email"].lower() for c in d["contacts"].values() if c.get("email")}           # their answers are already reported
    host = acc.get("imap", "imap.gmail.com")
    box = imaplib.IMAP4_SSL(host, timeout=30)
    try:
        box.login(acc["address"], acc["app_password"])
        box.select("INBOX", readonly=True)
        era = str((box.response("UIDVALIDITY")[1] or [b""])[0])
        last = seen.get("last", 0) if seen.get("era") == era else 0
        find = lambda *q: {int(u) for u in (box.uid("SEARCH", *q)[1][0] or b"").split()}
        days = 30 if last > 0 else 3
        since = ("SINCE", _since(s.now() - timedelta(days=days)))
        if last > 0:
            new = sorted(u for u in find("UID", f"{last+1}:*", *since) if u > last)[:60]
        else:
            new = sorted(u for u in find(*since) if u > last)[-60:]
        try:
            starred = find("X-GM-RAW", f'"is:important newer_than:{days+1}d"') if new and "gmail" in host else set()
        except imaplib.IMAP4.error:
            starred = set()
        for u in new:
            got = box.uid("FETCH", str(u), "(BODY.PEEK[]<0.60000>)")[1]
            if not got or not isinstance(got[0], tuple):
                continue
            msg = email.message_from_bytes(got[0][1], policy=email.policy.default)
            name, addr = parseaddr(str(msg["From"] or ""))
            if addr.lower() in known or addr.lower() == acc["address"].lower() or addr.lower().endswith(("@linkedin.com", ".linkedin.com")) or re.match(r"mailer-daemon|postmaster", addr, re.I):
                continue
            subject, body = " ".join(str(msg["Subject"] or "").split()), _text(msg) or " ".join(re.sub(r"<(style|script).*?</\1>|<[^>]+>", " ", _html(msg), flags=re.S | re.I).split())
            kind = sort_mail(addr, subject, body, bool(msg["List-Unsubscribe"]), u in starred)
            if kind:
                where = s.plain(f"{name} {addr} {subject}")
                job = next((i for i, j in d["jobs"].items() if len(s.plain(d["companies"][j["company"]]["name"])) > 3 and s.plain(d["companies"][j["company"]]["name"]) in where), None)
                out.append({"kind": kind, "from": f"{name} <{addr}>" if name else addr, "subject": subject[:200], "text": " ".join(body.split())[:350] if kind != "other" else "", "job": job, "at": s.stamp()})
    finally:
        try:
            box.logout()
        except Exception:
            pass
    if new:
        keep = [m for m in seen.get("mail", []) if (s.now() - s.parse(m["at"])).days < 14]
        s.write_json(path, {"era": era, "last": max(new), "mail": (keep + out)[-60:]})
        news = [m["job"] for m in out if m["job"] and m["kind"] in ("interview", "rejected", "offer")]
        if news:
            with s.tx(person) as (d, log):
                for jid in news:
                    d["jobs"][jid]["application_news"] = s.stamp()
    return out


def _html(msg):
    part = msg.get_body(preferencelist=("html",))
    try:
        return part.get_content() if part else ""
    except (LookupError, UnicodeError):
        return ""


def check_replies(person):
    """Read-only inbox check for contacts who were emailed. Returns [(contact id, kind, text)].
    A reply counts when it comes from their address, or from anyone answering in the same conversation."""
    acc, d, found, other, cursors = account(person), s.load(person), [], {}, {}
    waiting = {cid: c for cid, c in d["contacts"].items()
               if c.get("email") and c.get("stage") != "closed"
               and any(m["channel"] == "email" for m in s.sent_to(d, cid))}
    if not acc or not waiting:
        return found
    box = imaplib.IMAP4_SSL(acc.get("imap", "imap.gmail.com"), timeout=30)
    try:
        box.login(acc["address"], acc["app_password"])
        box.select("INBOX", readonly=True)
        era = str(box.response("UIDVALIDITY")[1]) if any(c.get("reply_uid") for c in waiting.values()) else None
        for cid, c in waiting.items():
            first = s.parse(s.sent_to(d, cid)[0]["sent_at"])
            day = (first - timedelta(days=1))
            since = _since(day)
            addr = c["email"].replace('"', "").replace("\\", "")
            threads = [m["message_id"].replace('"', "") for m in s.sent_to(d, cid, ("first", "followup", "reply")) if m.get("message_id")]
            for kind, query in (("reply", f'(FROM "{addr}" SINCE {since})'),
                                *(("thread", f'(HEADER {h} "{t}" SINCE {since})') for t in threads for h in ("In-Reply-To", "References")),
                                ("bounce", f'(FROM "mailer-daemon" TEXT "{addr}" SINCE {since})')):
                hit = None
                same_box = c.get("reply_uid") and c.get("reply_era") == era
                if same_box:
                    query = query[:-1] + f' UID {c["reply_uid"] + 1}:*)'
                for i in reversed(box.search(None, query)[1][0].split()[-5:]):      # newest first; an auto-reply must not hide a real one
                    head, raw = box.fetch(i, "(UID BODY.PEEK[])")[1][0]
                    uid = re.search(rb"\bUID (\d+)", head)
                    if same_box and uid and int(uid[1]) <= c["reply_uid"]:
                        continue
                    msg = email.message_from_bytes(raw, policy=email.policy.default)
                    if c.get("replied_at") and not same_box:    # older tracker, or the mailbox was rebuilt
                        try:
                            if parsedate_to_datetime(str(msg["Date"])).astimezone() <= s.parse(c["replied_at"]):
                                continue
                        except (TypeError, ValueError):
                            continue
                    who = parseaddr(str(msg["From"]))[1].lower()
                    if kind != "bounce" and (str(msg.get("Auto-Submitted", "no")).lower() != "no" or who == acc["address"].lower()
                                             or who.startswith(("mailer-daemon", "postmaster", "no-reply", "noreply"))
                                             or kind == "reply" and who != addr.lower()):
                        continue                     # out-of-office, our own copy, or a mail system
                    body = _text(msg) or " ".join(re.sub(r"<[^>]+>", " ", _html(msg)).split())
                    if kind != "bounce" and (CODE.search(body) or CODE.search(str(msg["Subject"] or ""))):
                        continue
                    hit = (cid, "bounce" if kind == "bounce" else "reply", body[:1500])
                    if uid:
                        if era is None:
                            era = str(box.response("UIDVALIDITY")[1])
                        cursors[cid] = {"reply_uid": int(uid[1]), "reply_era": era}
                    if kind == "thread" and who != addr.lower():
                        other[cid] = who
                    break
                if hit:
                    found.append(hit)
                    break
    finally:
        try:
            box.logout()
        except Exception:
            pass
    for cid, kind, text in found:
        with s.tx(person) as (d, log):
            stage = d["contacts"][cid].get("stage")
            if stage == "closed":
                continue
            stage = stage if stage in ("interview", "offer") else "replied"
            s.record_stage(d, log, cid, stage if kind == "reply" else "closed")
            if kind == "reply":
                c = d["contacts"][cid]
                c.update(replied_at=s.stamp(), reply_key=s.new_id("r"), reply_shown=False, **cursors.get(cid, {}))
                c.pop("answer_requested", None)
                c.pop("reply_on_card", None)
                c.pop("writing", None)
                for m in d["messages"].values():
                    if m["contact"] == cid and m["kind"] == "reply" and m["status"] in ("draft", "approved", "manual"):
                        m["status"] = "skipped"
            d["contacts"][cid]["last_reply" if kind == "reply" else "closed_reason"] = \
                text if kind == "reply" else "email bounced"
            for m in d["messages"].values() if kind == "bounce" else ():      # it never arrived, so they have not applied
                j = d["jobs"].get(m.get("job") or "")
                if m["contact"] == cid and m["status"] == "sent" and j and j["status"] == "applied":
                    j.update(status="wanted", applied_at=None, bounced=True)
            if cid in other:                         # someone else answered: the next email goes to them
                d["contacts"][cid].update(email=other[cid], email_source="their reply", first_email=d["contacts"][cid]["email"])
    return found
