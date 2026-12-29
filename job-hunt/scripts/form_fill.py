"""Opens a job form in a visible browser, fills what it knows and remembers what you type for next time.
  python form_fill.py asha <job id or https link> [resume.pdf]
It never clicks Submit, never ticks a consent box and never opens LinkedIn. Close the browser when you're done.
Uses its own browser profile in private/browser, so any login you do there is remembered."""
import re, sys, time
from pathlib import Path
import store as s

# Never filled and never remembered.
PRIVATE = re.compile(r"password|passcode|\botp\b|captcha|gender|\bsex\b|race|ethnic|disab|veteran|religio|caste|marital|date of birth|\bdob\b|"
                     r"aadha|\bpan\b|passport|social security|\bssn\b|bank|card|cvv|emergency|signature", re.I)
# Filled only from an answer the person gave to the very same question before.
ASK = re.compile(r"salary|ctc|compensation|visa|sponsor|authori[sz]|referr|refer |company|employer|school", re.I)
# True for one company only, so never reused.
ONCE = re.compile(r"\bwhy\b|cover letter|motivat|interest(s|ed)? (you|in)|tell us|describe|message|additional|anything else|start date|join(ing)? date|\bwhen\b|available from", re.I)
NAMELESS = re.compile(r"^(inputid|none|select|browse|type here|\d+|unlabelled field)?$")      # not a question, so not worth remembering
LOGIN = ("accounts.google.com", "login.microsoftonline.com", "appleid.apple.com", "github.com")
NO_GO = re.compile(r"^https?://([^/]*\.)?(linkedin\.com|lnkd\.in)(/|$)", re.I)


def ready():
    import importlib.util
    return importlib.util.find_spec("playwright") is not None


def years(p):
    """Full-time experience counted from the dates in the profile, such as 1.4. Contract work is not included."""
    today, months = s.now(), 0
    for x in p.get("experience", []):
        a, b = (re.fullmatch(r"(\d{4})-(\d\d)", str(x.get(k))) for k in ("startDate", "endDate"))
        if a and x.get("employmentType") == "full-time":
            end = (int(b[1]), int(b[2])) if b else (today.year, today.month)
            months += max(0, (end[0] - int(a[1])) * 12 + end[1] - int(a[2]) + 1)
    return f"{int(months / 12 * 10) / 10:g}" if months else None


def answers(person):
    p = s.profile(person)
    c, name, js = p.get("contact", {}), p.get("name", ""), p.get("jobSearch", {})
    place = [x.strip() for x in (p.get("location") or "").split(",")]
    return [(r"^\W*(total |overall )?(work |professional )?(years of )?experience( \(?in years\)?)?\W*$", years(p)),
            (r"^\W*(current )?country\W*$", place[-1] if len(place) > 1 else None), (r"^\W*(current )?city\W*$", js.get("currentCity") or place[0]),
            (r"first name|given name", name.split(" ")[0]), (r"last name|surname|family name", name.split(" ")[-1]),
            (r"e-?mail", c.get("email")), (r"phone|mobile|^\(\+\d+\)$", c.get("phone")), (r"linked ?in", c.get("linkedin")),
            (r"git ?hub", c.get("github")), (r"portfolio|website|personal site", c.get("website") or c.get("github")),
            (r"notice period", js.get("noticePeriod")),
            (r"full name|your name|^\W*name\W*$", name), (r"\bcity\b|current location|^\W*location\W*$", p.get("location"))]


# ---------- remembered answers ----------
def norm(label):
    return re.sub(r"[^a-z0-9]+", " ", (label or "").lower()).strip()


def saved(person):
    return s.read_json(s.DATA / s.check_person(person) / "answers.json", {})


def worth_saving(label, value):
    return len(norm(label)) >= 3 and not re.search(r"\d{6}", label) and value and len(value) <= 150 and not NAMELESS.match(norm(label)) and "\n" not in value and not PRIVATE.search(label) and not ONCE.search(label)


def remember(person, typed):
    """typed: {question: answer} the person entered by hand. Returns how many are new or changed."""
    new = {norm(q): {"question": q, "answer": a, "at": s.stamp()} for q, a in typed.items() if worth_saving(q, a)}
    with s.lock():
        rows = saved(person)
        new = {k: v for k, v in new.items() if rows.get(k, {}).get("answer") != v["answer"]}
        if new:
            s.write_json(s.DATA / person / "answers.json", {**rows, **new})
    return len(new)


def forget(person, key):
    with s.lock():
        rows = saved(person)
        if rows.pop(key, None) is None:
            raise s.Refused("that answer is not saved")
        s.write_json(s.DATA / person / "answers.json", rows)


# ---------- the page ----------
SCAN = r"""() => {
 const text = e => (e?.innerText || '').replace(/[_*]/g, ' ').replace(/\s+/g, ' ').trim();
 const own = l => { if (!l.querySelector('select,textarea')) return text(l); const c = l.cloneNode(true); c.querySelectorAll('select,textarea').forEach(x => x.remove()); return text(c) };
 const seen = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' };
 const near = e => { for (let b = e.parentElement, n = 0; b && n < 6; b = b.parentElement, n++) {
   if ([...b.querySelectorAll('input:not([type=hidden]),textarea,select')].filter(x => x !== e && seen(x)).length) return '';
   const l = own(b); if (l.length > 1) return l.length < 160 ? l : '' } return '' };
 const row = e => { for (let b = e.parentElement, n = 0; b && n < 14; b = b.parentElement, n++) {          // sites such as Zoho put the name far above the box
   if ([...b.querySelectorAll('input:not([type=hidden]):not([type=file]),textarea,select')].filter(x => x !== e && seen(x)).length) return '';
   const l = (b.innerText || '').split('\n').map(x => x.replace(/[_*]/g, ' ').trim()).find(x => /[a-z]{2}/i.test(x) && !/^-.*-$/.test(x)); if (l) return l.length < 160 ? l : '' } return '' };
 const code = e => { for (let b = e.parentElement, n = 0; b && n < 5; b = b.parentElement, n++) { const t = text(b); if (t.length > 40) return ''; const m = t.match(/\+(\d{1,3})\b/); if (m) return m[1] } return '' };
 const label = e => [e.labels && [...e.labels].map(own).join(' '), e.getAttribute('aria-label'),
   (e.getAttribute('aria-labelledby') || '').split(' ').map(i => text(document.getElementById(i))).join(' '), /[a-z]{2}/i.test(near(e)) && !/^-.*-$/.test(near(e)) ? near(e) : '', e.type === 'file' ? '' : row(e), e.placeholder, e.name, e.id]
   .map(x => (x || '').replace(/[_*]/g, ' ').replace(/\s+/g, ' ').trim()).find(Boolean) || '';
 const group = e => { const f = e.closest('fieldset,[role=radiogroup]'); return f ? text(f.querySelector('legend')) || f.getAttribute('aria-label') ||
   (f.getAttribute('aria-labelledby') || '').split(' ').map(i => text(document.getElementById(i))).join(' ').trim() || '' : '' };
 const out = [], radios = {}; window.__jh = window.__jh || 0;
 for (const e of document.querySelectorAll('input,textarea,select')) {
  const type = e.tagName === 'SELECT' ? 'select' : e.tagName === 'TEXTAREA' ? 'textarea' : (e.type || 'text').toLowerCase();
  if (['hidden','submit','button','checkbox','password','search','image','reset'].includes(type) || e.disabled || e.readOnly) continue;
  if (type !== 'file' && type !== 'radio' && (!seen(e) || e.getAttribute('aria-hidden') === 'true')) continue;
  const isNew = !e.dataset.jh; if (isNew) e.dataset.jh = ++window.__jh;
  if (type === 'radio') { const q = group(e); if (!q) continue; const r = radios[e.name + q] ||= {id: '', type, label: q.slice(0, 160), value: '', isNew, options: []};
    r.options.push([e.dataset.jh, label(e)]); if (e.checked) r.value = label(e); if (!r.id) { r.id = e.dataset.jh; out.push(r) } continue }
  let l = label(e); if (type === 'file') l = [l, e.name, e.id].join(' ').trim();
  if (type === 'file') for (let b = e.parentElement, n = 0; b && n < 4 && !/resume|\bcv\b|cover/i.test(l.replace(/_/g, ' ')); b = b.parentElement, n++) if (text(b).length < 200) l = (l + ' ' + text(b)).trim();
  out.push({id: e.dataset.jh, type, label: l.slice(0, 160), isNew, combo: e.getAttribute('role') === 'combobox', code: code(e), tags: /add.*skill/i.test(e.placeholder || ''),
    value: type === 'file' ? (e.files.length ? 'x' : '') : type === 'select' ? (e.selectedIndex > 0 ? e.options[e.selectedIndex].text.trim() : '') : e.value,
    options: type === 'select' ? [...e.options].map(o => [o.value, o.text.trim()]) : []}) }
 return out }"""
MARK = "([ids, c]) => ids.forEach(i => { const e = document.querySelector(`[data-jh=\"${i}\"]`); if (e) e.style.outline = c })"
HOLD = "on => { window.__jhHold ||= e => { e.preventDefault(); e.stopImmediatePropagation() }; window[on ? 'addEventListener' : 'removeEventListener']('submit', window.__jhHold, true) }"
BANNER = """t => { let b = document.getElementById('jh-note'); if (!b) { b = document.createElement('div'); b.id = 'jh-note';
 b.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#0b0b0c;color:#fff;font:500 14px/1.45 system-ui;padding:12px 16px;border-radius:11px;max-width:320px;box-shadow:0 8px 30px #0006;pointer-events:none';
 document.body.append(b) } if (b.textContent !== t) b.textContent = t }"""


def phone_for(f, value):
    """The number without its country code when the form already shows that code. None when the codes differ."""
    if not value or not f.get("code"):
        return value
    code, digits = f["code"], re.sub(r"\D", "", value)
    if not value.strip().startswith("+"):
        return digits
    return digits[len(code):] if digits.startswith(code) else None


def skills(person):
    groups = [g["items"] for g in s.profile(person).get("skills", {}).values() if g.get("evidence") and not g.get("optional")]
    return [g[i] for i in range(max(map(len, groups), default=0)) for g in groups if i < len(g)][:12]       # a few from each group


def value_for(person, f, bank):
    """What to put in this field, or None to leave it to the person."""
    label = f["label"]
    if PRIVATE.search(label) or ONCE.search(label):
        return None
    if norm(label) in bank:
        return bank[norm(label)]["answer"]
    if ASK.search(label) or f["type"] == "radio" or f["type"] == "textarea":
        return None
    got = next(((pat, v) for pat, v in answers(person) if v and re.search(pat, label, re.I)), None)
    return got and (phone_for(f, got[1]) if "phone" in got[0] else got[1])


def step(page, person, resume=None, ours=None, cover=None):
    """Fill each new empty field once. Returns (filled labels, labels left, {question: answer} typed by the person)."""
    ours = {} if ours is None else ours
    bank, filled, left, typed = saved(person), [], [], {}
    for frame in page.frames:
        if NO_GO.search(frame.url) or s.host(frame.url) in LOGIN:
            continue
        done, todo, found = [], [], frame.evaluate(SCAN)
        key_of = lambda f: (frame.url.split("#")[0], "skills", "") if f.get("tags") else (frame.url.split("#")[0], f["id"], f["label"])     # added skills change the box's name
        mine = lambda f: key_of(f) in ours
        wiped = sum(mine(f) and not f["value"] and not f.get("tags") for f in found) >= 3      # the site reloaded its own form; a person clears one at a time
        for f in found:
            box, key = frame.locator(f'[data-jh="{f["id"]}"]'), key_of(f)
            if f["value"]:
                if ours.get(key) != f["value"] and f["type"] != "file":
                    typed[f["label"]] = f["value"]
                continue
            if f.get("tags") and mine(f):
                continue                                     # skills already added; they sit beside the box
            put = None
            if f["isNew"] or wiped and mine(f):                                  # once only: if the person clears a field, it stays clear
                if f["type"] == "file":
                    if resume and re.search(r"resume|\bcv\b", f["label"], re.I) and not re.search(r"cover|autofill|auto-fill|easyresume|parse", f["label"], re.I):
                        box.set_input_files(str(resume))
                        put = "x"
                    elif cover and re.search(r"cover", f["label"], re.I):
                        box.set_input_files(str(cover))
                        put = "x"
                elif f.get("tags"):
                    frame.evaluate(HOLD, True)               # Enter adds a skill; submitting is blocked while we press it
                    try:
                        for x in skills(person):
                            box.press_sequentially(x, delay=20, timeout=4000)
                            page.wait_for_timeout(500)
                            box.press("Enter")
                            page.wait_for_timeout(200)
                            if box.input_value():            # this site adds skills some other way: leave it to the person
                                box.fill("")
                                break
                            put = "added"
                    finally:
                        frame.evaluate(HOLD, False)
                else:
                    want = value_for(person, f, bank)
                    if want and f["type"] in ("select", "radio"):
                        hit = next((o for o in f["options"] if norm(o[1]) == norm(want)), None)
                        if hit and f["type"] == "select":
                            box.select_option(value=hit[0])
                            put = hit[1]
                        elif hit:
                            frame.locator(f'[data-jh="{hit[0]}"]').check(force=True, timeout=2000)
                            put = hit[1]
                    elif want and not f["combo"] and f["type"] in ("text", "email", "tel", "url", "number", "textarea"):
                        box.fill(want, timeout=2000)
                        put = want
            if put:
                ours[key] = put
                filled.append(f["label"])
                done.append(f["id"])
            else:
                left.append(f["label"] or "unlabelled field")
                todo.append(f["id"])
        frame.evaluate(MARK, [done, ""])
        frame.evaluate(MARK, [todo, "2px solid #e0a100"])
    return filled, left, typed


def fill(page, person, resume=None):
    return step(page, person, resume)[:2]


def refuse_linkedin(url):
    """LinkedIn does not allow automation, so this automated browser stays off it."""
    if s.host(url) in ("linkedin.com", "lnkd.in"):
        sys.exit("REFUSED: LinkedIn is never opened in the automated browser. Apply there by hand.")


def pick(person, what, resume=None):
    """(link, resume path) for a saved job or a plain link."""
    job = s.load(person)["jobs"].get(what)
    url = job["url"] if job else what
    if not url.startswith("https://"):
        sys.exit("This job has no form link. The job link must start with https://")
    refuse_linkedin(url)
    own = s.ROOT / "resumes" / f'{s.profile(person).get("name", "").replace(" ", "-")}-Master-v2.pdf'
    resume = Path(resume) if resume else s.ROOT / job["resume"] if job and job.get("resume") else own if own.is_file() else None
    if resume and not resume.is_file():
        sys.exit("Resume file not found")
    return url, resume


def cover_for(person, what):
    job = s.load(person)["jobs"].get(what) or {}
    return s.attachment({"attachment": job["cover"]}) if job.get("cover") else None


def tell(person, **kw):
    s.write_json(s.DATA / person / "form_last.json", {"at": s.stamp(), **kw})


def main(person, what, resume=None):
    s.check_person(person)
    url, resume = pick(person, what, resume)
    cover = cover_for(person, what)
    from playwright.sync_api import Error, sync_playwright
    note, learned, last, ours, seen = {"job": what, "status": "opening"}, set(), None, {}, {}
    tell(person, **note)
    total = 0
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(s.PRIVATE / "browser" / person), headless=False, no_viewport=True)
        ctx.route(NO_GO, lambda r: r.abort())
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded")
        except Error:
            tell(person, job=what, status="failed", text="the page didn't open")
        while ctx.pages:                                    # until the person closes the browser
            for page in list(ctx.pages):
                try:
                    if time.time() - seen.setdefault((page, page.url.split("#")[0]), time.time()) < 2.5 or page.evaluate("document.readyState") != "complete":
                        continue                            # let the site finish drawing its form first
                    filled, left, typed = step(page, person, resume, ours, cover)
                    total = len(ours)
                    if typed and typed != last:
                        last = dict(typed)
                        learned |= {norm(q) for q, a in typed.items() if worth_saving(q, a)}
                        remember(person, typed)
                    if filled or left:
                        page.evaluate(BANNER, f"Filled {total}. {len(left)} left for you, outlined in yellow. Check everything, then press Submit yourself." if left
                                      else f"Filled {total}. Check everything, then press Submit yourself.")
                    else:
                        page.evaluate(BANNER, "No form here yet. Press Apply (or I'm interested) and I'll fill the next page.")
                    now = {"job": what, "status": "open", "filled": total, "left": len(left), "resume": resume.name if resume else None}
                    if (filled or left) and now != note:
                        note = now
                        tell(person, **note)
                except Error:
                    pass                                    # the page was changing or closing
            try:
                ctx.pages and ctx.pages[-1].wait_for_timeout(1500)
            except Error:
                time.sleep(0.3)
    tell(person, job=what, status="closed", filled=total, learned=len(learned), resume=resume.name if resume else None)
    print(f"Filled {total} fields and remembered {len(learned)} of your answers.")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    try:
        main(*sys.argv[1:])
    except SystemExit as e:
        if e.code and sys.argv[1] in s.people():
            tell(sys.argv[1], job=sys.argv[2], status="failed", text=str(e.code))
        raise
    except Exception as e:
        tell(sys.argv[1], job=sys.argv[2], status="failed", text=type(e).__name__ + ". Is another form still open?")
        raise
