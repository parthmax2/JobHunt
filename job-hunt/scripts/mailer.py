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


def check_replies(person):
    """Read-only inbox check for contacts who were emailed. Returns [(contact id, kind, text)].
    A reply counts when it comes from their address, or from anyone answering in the same conversation."""
    acc, d, found, other = account(person), s.load(person), [], {}
    waiting = {cid: c for cid, c in d["contacts"].items()
               if c.get("email") and not c.get("replied_at") and c.get("stage") != "closed"
               and any(m["channel"] == "email" for m in s.sent_to(d, cid))}
    if not acc or not waiting:
        return found
    box = imaplib.IMAP4_SSL(acc.get("imap", "imap.gmail.com"), timeout=30)
    try:
        box.login(acc["address"], acc["app_password"])
        box.select("INBOX", readonly=True)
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
                for i in reversed(box.search(None, query)[1][0].split()[-5:]):      # newest first; an auto-reply must not hide a real one
                    msg = email.message_from_bytes(box.fetch(i, "(BODY.PEEK[])")[1][0][1], policy=email.policy.default)
                    who = parseaddr(str(msg["From"]))[1].lower()
                    if kind != "bounce" and (str(msg.get("Auto-Submitted", "no")).lower() != "no" or who == acc["address"].lower()
                                             or who.startswith(("mailer-daemon", "postmaster", "no-reply", "noreply"))
                                             or kind == "reply" and who != addr.lower()):
                        continue                     # out-of-office, our own copy, or a mail system
                    hit = (cid, "bounce" if kind == "bounce" else "reply", _text(msg)[:1500])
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
        s.set_stage(person, cid, "replied" if kind == "reply" else "closed")
        with s.tx(person) as (d, log):
            d["contacts"][cid]["last_reply" if kind == "reply" else "closed_reason"] = \
                text if kind == "reply" else "email bounced"
            if cid in other:                         # someone else answered: the next email goes to them
                d["contacts"][cid].update(email=other[cid], email_source="their reply", first_email=d["contacts"][cid]["email"])
    return found
