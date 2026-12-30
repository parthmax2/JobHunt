"""Opens a job form in a visible browser, fills what it knows and remembers what you type for next time.
  python form_fill.py open asha <job id or https link> [resume.pdf]   opens it, says what is filled and left, and returns (use this from a chat)
  python form_fill.py asha <job id or https link> [resume.pdf]        the same, but runs until the browser is closed
From a chat, run it as it is: don't import it or write other browser code, and leave what it leaves to the person.
It never clicks Submit, never ticks a consent box and never opens LinkedIn. (Only the Telegram bot can start `apply`, for a person who switched
it on: that presses Submit once, after they approved the exact answers. See apply.py.) Close the browser when you're done.
Uses its own browser profile in private/browser, so any login you do there is remembered."""
import contextlib, importlib.util, os, re, subprocess, sys, time, unicodedata
from pathlib import Path
import store as s

# Never filled and never remembered.
PRIVATE = re.compile(r"password|passcode|\botp\b|captcha|gender|\bsex\b|race|ethnic|disab|veteran|religio|caste|marital|date of birth|\bdob\b|"
                     r"aadha|\bpan\b|passport|social security|\bssn\b|bank|card|cvv|emergency|signature", re.I)
# Filled only from an answer the person gave to the very same question before.
ASK = re.compile(r"salary|ctc|compensation|visa|sponsor|authori[sz]|referr|refer |company|employer|school", re.I)
# True for one company only, so never reused.
ONCE = re.compile(r"\bwhy\b|cover letter|motivat|interest(s|ed)? (you|in)|tell us|describe|message|additional|anything else|start date|join(ing)? date|\bwhen\b|available from", re.I)
# Looks like a basic field but asks for something else, or is a yes/no question.
OTHER = re.compile(r"pronounc|pronunc|remark|comment|preferred|nick ?name|maiden|father|mother|spouse|guardian|manager|supervisor|reference|previous|former|permanent|alternat|secondary|"
                   r"extension|(phone|device) type|home ?town|home (city|district)|birth|^\W*(are|do|does|did|can|could|would|will|have|has|is)\b", re.I)
NAMELESS = re.compile(r"^(inputid|none|select|browse|type here|\d+|unlabelled field)?$")      # not a question, so not worth remembering
LOGIN = ("accounts.google.com", "login.microsoftonline.com", "appleid.apple.com", "github.com")
NO_GO = re.compile(r"^https?://(?:[^/?#]*@)?(?:[^/?#:@]*\.)?(linkedin\.com|lnkd\.in)\.*(?=[:/?#]|$)", re.I)


def ready():
    """The package and its browser are both here."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            return Path(pw.chromium.executable_path).is_file()
    except Exception:
        return False


def install():
    if not importlib.util.find_spec("playwright"):
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "playwright"])
        importlib.invalidate_caches()
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], stdout=subprocess.DEVNULL)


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
            (r"^\W*(current )?country( of residence| ?/ ?region)?\W*$", place[-1] if len(place) > 1 else None), (r"^\W*(current )?city\W*$", js.get("currentCity") or place[0]),
            (r"first name|given name|^\W*first\W*$", name.split(" ")[0]), (r"last name|surname|family name|^\W*last\W*$", name.split(" ")[-1]),
            (r"e-?mail", c.get("email")), (r"phone|mobile|^\(\+\d+\)$", c.get("phone")), (r"linked ?in", c.get("linkedin")),
            (r"git ?hub", c.get("github")), (r"portfolio|website|personal site", c.get("website") or c.get("github")),
            (r"notice period", js.get("noticePeriod")),
            (r"full name|your name|^\W*(full )?legal name\b|^\W*name\W*$", name),
            (r"current location|^\W*location\W*$|\bcity\W+(and |& )?(state|country|region)", p.get("location")), (r"\bcity\b", js.get("currentCity") or place[0])]


# ---------- remembered answers ----------
def norm(label):
    return re.sub(r"[^a-z0-9]+", " ", (label or "").lower()).strip()


def saved(person):
    return s.read_json(s.DATA / s.check_person(person) / "answers.json", {})


def worth_saving(label, value):
    return len(norm(label)) >= 3 and not re.search(r"\d{6}", label) and value and len(value) <= 150 and not NAMELESS.match(norm(label)) and "\n" not in value and not PRIVATE.search(label) and not ONCE.search(label)


def question(label):
    # Keep qualifiers, including currency symbols and the punctuation in skill names.
    q = " ".join(label.lower().strip(" ?*").split())
    if not re.search(r"notice period|salary|ctc|visa|sponsor|relocat|years?|hear|find out about", q):
        return q
    q = re.sub(r"^(?:please (?:enter|provide|specify)|what(?: is| are|'s)|how long is)\s+(?:your |the )?|^your ", "", q)
    q = re.sub(r"\s+", " ", re.sub(r"[()]", " ", q)).strip()
    q = re.sub(r"\b(?:salary|ctc) expectations?\b|\bexpected (?:salary|ctc)\b", "expected pay", q)
    q = re.sub(r"\bcurrent (?:salary|ctc)\b", "current pay", q)
    q = re.sub(r"^notice period in (days?|weeks?|months?)$", r"notice period \1", q)
    q = re.sub(r"^(expected|current) pay in (usd|inr|eur|gbp|cad|aud|lpa)\b", r"\1 pay \2", q)
    q = re.sub(r"^(?:can you|are you (?:willing|open) to|would you be willing to) relocate\b|^are you open to relocating\b|^relocation willingness\b", "relocate", q)
    q = re.sub(r"^(do|will) you (?:need|require) (?:visa )?sponsorship\b", r"\1 need sponsorship", q)
    q = re.sub(r"^(?:how many |number of )?years? (?:of )?experience (?:do you have )?(?:in|with|using) ", "years with ", q)
    q = re.sub(r"^how many years have you (?:used|worked with) ", "years with ", q)
    q = re.sub(r"^how many years of (.+?) experience do you have$", r"years with \1", q)
    q = re.sub(r"^years of (.+?) experience$", r"years with \1", q)
    return re.sub(r"^how did you (?:hear about|find out about) (?:us|this (?:job|role|position|opening|opportunity))$", "how did you hear", q)


def earlier(label, bank):
    if PRIVATE.search(label) or ONCE.search(label):
        return None
    key = question(label)
    hits = {r["answer"] for r in bank.values() if worth_saving(r["question"], r["answer"]) and question(r["question"]) == key}
    return hits.pop() if len(hits) == 1 else None


def remember(person, typed):
    """typed: {question: answer} the person entered by hand. Returns how many are new or changed."""
    new = {re.sub(r"[^\w+#$£€₹¥.%]+", " ", q.lower()).strip(" ."): {"question": q, "answer": a, "at": s.stamp()} for q, a in typed.items() if worth_saving(q, a)}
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
 const up = e => e.parentElement || e.getRootNode().host || null;                                          // also climbs out of a web component
 const byId = (e, i) => e.getRootNode().getElementById?.(i) || document.getElementById(i);
 const all = q => { const out = [], walk = r => { out.push(...r.querySelectorAll(q)); r.querySelectorAll('*').forEach(x => x.shadowRoot && walk(x.shadowRoot)) }; walk(document); return out };
 const inside = (b, q) => [...b.querySelectorAll(q)];
 const BOXES = 'input:not([type=hidden]),textarea,select';
 const trap = e => { const r = e.getBoundingClientRect(); if (r.right + scrollX <= 0 || r.bottom + scrollY <= 0 || r.width < 3 || r.height < 3) return true;     // boxes only bots can see
   for (let b = e, n = 0; b && n < 5; b = up(b), n++) if (getComputedStyle(b).opacity === '0' && e.getAttribute('role') !== 'combobox') return true;
   return /honey|leave (this|it)?.*(blank|empty)|not a human/i.test(e.name + ' ' + e.id + ' ' + (e.labels?.[0]?.innerText || '')) };
 const near = e => { for (let b = up(e), n = 0; b && n < 6; b = up(b), n++) {
   if (inside(b, BOXES).filter(x => x !== e && seen(x)).length) return '';
   const l = own(b); if (l.length > 1) return l.length < 160 ? l : '' } return '' };
 const row = e => { for (let b = up(e), n = 0; b && n < 14; b = up(b), n++) {          // sites such as Zoho put the name far above the box
   if (inside(b, 'input:not([type=hidden]):not([type=file]),textarea,select').filter(x => x !== e && seen(x)).length) return '';
   const l = (b.innerText || '').split('\n').map(x => x.replace(/[_*]/g, ' ').trim()).find(x => /[a-z]{2}/i.test(x) && !/^-.*-$/.test(x)); if (l) return l.length < 160 ? l : '' } return '' };
 const before = e => { for (let b = e, n = 0; b && n < 4; b = up(b), n++) { const p = b.previousElementSibling; if (p && !p.querySelector(BOXES) && !p.matches(BOXES) && /[a-z]{2}/i.test(text(p))) return text(p).slice(0, 160); if (p) return '' } return '' };
 const code = e => { for (let b = up(e), n = 0; b && n < 5; b = up(b), n++) { const t = text(b); if (t.length > 40) return ''; const m = t.match(/\+(\d{1,3})\b/); if (m) return m[1] } return '' };
 const by = e => (e.getAttribute('aria-labelledby') || '').split(' ').map(i => text(byId(e, i))).join(' ').trim();
 const aria = e => { const l = e.getAttribute('aria-label') || ''; return /^(search|select|choose|toggle.*|open.*)$/i.test(l.trim()) ? '' : l };
 const label = e => [e.labels && [...e.labels].map(own).join(' '), aria(e), by(e),
   /[a-z]{2}/i.test(near(e)) && !/^-.*-$/.test(near(e)) ? near(e) : '', e.type === 'file' ? '' : row(e), e.type === 'file' ? '' : before(e), e.placeholder, e.name, e.id]
   .map(x => (x || '').replace(/[_*]/g, ' ').replace(/\s+/g, ' ').trim()).find(Boolean) || '';
 const group = e => { const f = e.closest('fieldset,[role=radiogroup],[role=group]'); return f ? text(f.querySelector('legend')) || f.getAttribute('aria-label') || by(f) : '' };
 const ask = els => { const skip = new Set(els.map(x => (text(x) || label(x)).toLowerCase()));            // the question above a set of choices
   let b = up(els[0]); while (b && !els.every(x => b.contains(x))) b = up(b);
   for (let n = 0; b && n < 7; b = up(b), n++) {
     if (inside(b, BOXES + ',[role=radio]').some(x => !els.includes(x) && seen(x) && !(els[0].tagName === 'BUTTON' && x.type === 'checkbox'))) break;
     const l = (b.innerText || '').split('\n').map(x => x.replace(/[_*]/g, ' ').replace(/\s+/g, ' ').trim()).find(x => /[a-z]{2}/i.test(x) && !skip.has(x.toLowerCase()) && x.toLowerCase().replace(/\W/g, '') !== [...skip].join('').replace(/\W/g, '')); if (l) return l.slice(0, 160) }
   return 'Choose: ' + [...skip].slice(0, 4).join(' / ').slice(0, 120) };
 window.__jh = window.__jh || 0; window.__jhEls = window.__jhEls || {};
 const mark = e => { const isNew = !e.dataset.jh; if (isNew) e.dataset.jh = ++window.__jh; window.__jhEls[e.dataset.jh] = e; return isNew };
 const must = e => e.required || e.getAttribute('aria-required') === 'true' || /\*/.test(e.labels?.[0]?.innerText || '');
 const star = els => { if (els.some(must) || els[0].closest('[aria-required=true]')) return true;             // a * beside the question means it must be answered
   for (let b = up(els[0]), n = 0; b && n < 6; b = up(b), n++) { if (inside(b, BOXES + ',[role=radio],[role=combobox]').some(x => !els.includes(x) && seen(x)) || els[0].type === 'file' && inside(b, '[type=file]').length > 1) return false; if (/\*|\(required\)/i.test(b.innerText || '')) return true } return false };
 const out = [], done = new Set();
 const choices = (els, type, q, on) => { const isNew = els.map(mark)[0]; els.forEach(x => done.add(x)); const name = x => type === 'press' ? text(x) || x.getAttribute('aria-label') || x.dataset.value || '' : label(x);
   out.push({id: els[0].dataset.jh, type, label: q.slice(0, 160), isNew, req: star(els), options: els.map(x => [x.dataset.jh, name(x)]), value: els.filter(on).map(name).join(', ')}) };
 const HINT = /^(select|choose|please|pick|search|start typing|type|none selected|-+)/i;
 for (const e of all('input,textarea,select,button,[role=combobox],[aria-haspopup=listbox],[role=radio],[contenteditable=true]')) {
  const type = e.tagName === 'SELECT' ? 'select' : e.tagName === 'TEXTAREA' ? 'textarea' : e.tagName === 'INPUT' ? (e.type || 'text').toLowerCase() : '', role = e.getAttribute('role');
  if (done.has(e) || e.disabled || e.getAttribute('aria-disabled') === 'true') continue;
  if (!type) {                                              // choices and dropdowns made of buttons and divs
   if (!seen(e) || e.closest('nav,header,footer,[role=navigation]')) continue;
   if (role === 'radio') { const g = e.closest('[role=radiogroup]') || up(e), els = inside(g, '[role=radio]').filter(seen); if (els.some(x => x.querySelector('input'))) continue; choices(els, 'press', group(e) || ask(els), x => x.getAttribute('aria-checked') === 'true') }
   else if (e.tagName === 'BUTTON' && /^yes$/i.test(text(e))) { let g = up(e); const no = () => inside(g, 'button').filter(x => /^(yes|no)$/i.test(text(x))); if (no().length < 2) g = up(g); if (g && no().length === 2) choices(no(), 'press', ask(no()), x => ['aria-pressed', 'aria-checked'].some(k => x.getAttribute(k) === 'true')) }
   else if (role === 'combobox' || e.getAttribute('aria-haspopup') === 'listbox') { if (inside(e, 'input').some(seen) || (up(e) && inside(up(e), 'input[role=combobox]').length)) continue; const v = text(e), isNew = mark(e); let l = [by(e), aria(e), near(e), row(e), before(e)].find(t => t && t !== v) || ''; if (l.endsWith(v) && l !== v) l = l.slice(0, -v.length).trim();
     out.push({id: e.dataset.jh, type: 'combo', label: (l || v).slice(0, 160), isNew, req: star([e]), options: [], value: HINT.test(v) || v === l ? '' : v}) }
   else if (e.isContentEditable && role !== 'combobox') { const isNew = mark(e); out.push({id: e.dataset.jh, type: 'textarea', label: (by(e) || aria(e) || near(e) || row(e) || before(e)).slice(0, 160), isNew, req: star([e]), options: [], value: (e.innerText || '').trim()}) }
   continue }
  if (['hidden','submit','button','password','search','image','reset'].includes(type) || e.readOnly && role !== 'combobox') continue;
  if (type === 'radio' || type === 'checkbox') {
   const root = e.getRootNode(), box = e.closest('fieldset,[role=group],[role=radiogroup]');
   let els = e.name ? inside(root, 'input[type=' + type + ']').filter(x => x.name === e.name && x.form === e.form) : box ? inside(box, 'input[type=' + type + ']') : [e];
   if (type === 'checkbox' && els.length < 2 && box) els = inside(box, 'input[type=checkbox]');
   els = els.filter(x => !x.disabled && !done.has(x)); const shown = x => seen(x) && !trap(x) || [...(x.labels || [])].some(seen);
   if (!els.some(shown)) continue;
   if (type === 'checkbox' && els.length < 2) { if (must(e)) { const isNew = mark(e); done.add(e); out.push({id: e.dataset.jh, type: 'tick', label: 'Tick yourself: ' + label(e).slice(0, 140), isNew, req: true, options: [], value: e.checked ? 'x' : ''}) } continue }
   choices(els, type === 'radio' ? 'radio' : 'checks', group(e) || ask(els), x => x.checked); continue }
  const combo = role === 'combobox' || e.getAttribute('aria-haspopup') === 'listbox';
  if (type !== 'file' && (!seen(e) && !combo || e.getAttribute('aria-hidden') === 'true' || trap(e) && !combo)) continue;
  const isNew = mark(e);
  let l = label(e); if (type === 'file') { l = [l, e.name, e.id, e.dataset.testid].join(' ').trim();
   for (let b = up(e), n = 0; b && n < 5 && !/r[eé]sum[eé]|\bcv\b|cover|lebenslauf/i.test(l.replace(/_/g, ' ')); b = up(b), n++) { if (inside(b, '[type=file]').length > 1) break; if (text(b).length < 200) l = (l + ' ' + text(b)).trim() } }
  let value = type === 'file' ? (e.files.length ? 'x' : '') : type === 'select' ? (e.selectedIndex > 0 ? e.options[e.selectedIndex].text.trim() : '') : e.value;
  if (combo) { const c = e.closest('[class*=control],[class*=Control]') || up(e); value = inside(c, '[class*=singleValue],[class*=single-value],[class*=multiValue],[class*=multi-value]').map(text).join(', ') || (e.getAttribute('aria-expanded') === 'true' ? '' : e.value) }
  out.push({id: e.dataset.jh, type: combo ? 'combo' : type, label: l.slice(0, 160), isNew, req: star([e]), code: code(e), tags: /add.*skill/i.test(e.placeholder || ''), value,
    options: type === 'select' ? [...e.options].map(o => [o.value, o.text.trim()]) : []}) }
 return out }"""
MARK = "([ids, c]) => ids.forEach(i => { const e = (window.__jhEls || {})[i]; if (e) e.style.outline = c })"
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
    answer = earlier(label, bank)
    if answer:
        return answer
    if ASK.search(label) or OTHER.search(label) or f["type"] in ("radio", "press"):
        return None
    if f["type"] == "textarea" and not (len(label) <= 40 and re.search(r"linked ?in|git ?hub|portfolio|website", label, re.I)):
        return None
    got = next(((pat, v) for pat, v in answers(person) if v and re.search(pat, label, re.I)), None)
    return got and (phone_for(f, got[1]) if "phone" in got[0] else got[1])


def plain(label):
    """Résumé -> Resume"""
    return unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()


def match(options, want):
    """The one option that says the same thing. 'India (+91)' and 'India' are the same."""
    bare = lambda x: re.sub(r"[\d ]+$", "", norm(x))
    for same in (lambda o: norm(o[1]) == norm(want), lambda o: bare(want) and bare(o[1]) == bare(want)):
        hits = [o for o in options if same(o)]
        if hits:
            return hits[0] if len(hits) == 1 or norm(hits[0][1]) == norm(want) else None
    return None


def choose(frame, box, f, want):
    """Pick from a custom dropdown, only when one option says exactly what we want. Otherwise put it back as it was."""
    typing = box.evaluate("e => e.tagName === 'INPUT' && !e.readOnly")
    frame.evaluate(HOLD, True)
    try:
        box.click(timeout=2000)
        if typing:
            box.press_sequentially(want.split(",")[0], delay=15, timeout=4000)
        shown, options = frame.locator("[role=option]:visible"), []
        for _ in range(20):
            frame.page.wait_for_timeout(250)
            options = [[i, " ".join(x.split())] for i, x in enumerate(shown.all_inner_texts()[:300])]
            if match(options, want):
                break
        hit = match(options, want)
        if not hit and "," in want:                          # a place: 'Pune, India' is 'Pune, Maharashtra, India'
            ends = [norm(x) for x in want.split(",")]
            near = [o for o in options if norm(o[1]).split(" ")[:len(ends[0].split())] == ends[0].split() and norm(o[1]).endswith(ends[-1])]
            hit = near[0] if len(near) == 1 else None
        if hit:
            shown.nth(hit[0]).click(timeout=2000)
            return hit[1]
        if typing:
            box.fill("", timeout=2000)
        box.press("Escape", timeout=2000)
    finally:
        frame.evaluate(HOLD, False)


def frames(page):
    return (fr for fr in page.frames if not NO_GO.search(fr.url))


def step(page, person, resume=None, ours=None, cover=None, reused=None):
    """Fill each new empty field once. Returns (filled labels, labels left, {question: answer} typed by the person)."""
    ours = {} if ours is None else ours
    bank, filled, left, typed = saved(person), [], [], {}
    for frame in frames(page):
        if s.host(frame.url) in LOGIN or ROBOT.search(frame.url):
            continue
        done, todo, found = [], [], frame.evaluate(SCAN)
        key_of = lambda f: (frame.url.split("#")[0], "skills", "") if f.get("tags") else (frame.url.split("#")[0], f["id"], f["label"])     # added skills change the box's name
        mine = lambda f: key_of(f) in ours
        wiped = sum(mine(f) and not f["value"] and not f.get("tags") and f["type"] not in ("combo", "press") for f in found) >= 3      # the site reloaded its own form; a person clears one at a time
        for f in found:
            box, key = frame.locator(f'[data-jh="{f["id"]}"]'), key_of(f)
            if f["value"]:
                if ours.get(key) != f["value"] and f["type"] not in ("file", "checks", "tick"):
                    typed[f["label"]] = f["value"]
                continue
            if f.get("tags") and mine(f):
                continue                                     # skills already added; they sit beside the box
            if f["type"] in ("combo", "press") and mine(f):
                continue                                     # chosen by us; some sites show it where we can't read it
            put = None
            if f["isNew"] or wiped and mine(f):                                  # once only: if the person clears a field, it stays clear
                if f["type"] == "file":
                    if resume and re.search(r"resume|\bcv\b|lebenslauf|curriculum", plain(f["label"]).replace("_", " "), re.I) and not re.search(r"cover|autofill|auto-fill|easyresume|parse", f["label"], re.I):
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
                    if want and f["type"] in ("select", "radio", "press"):
                        hit = match(f["options"], want)
                        if hit and f["type"] == "select":
                            box.select_option(value=hit[0])
                            put = hit[1]
                        elif hit and f["type"] == "press":
                            button = frame.locator(f'[data-jh="{hit[0]}"]')
                            if button.evaluate("e => e.tagName !== 'BUTTON' || e.type === 'button' || !e.form"):      # never one that could submit
                                button.click(timeout=2000)
                                put = hit[1]
                        elif hit:
                            frame.locator(f'[data-jh="{hit[0]}"]').check(force=True, timeout=2000)
                            put = hit[1]
                    elif want and f["type"] == "combo":
                        put = choose(frame, box, f, want)
                    elif want and f["type"] in ("text", "email", "tel", "url", "number", "textarea"):
                        box.fill(want, timeout=2000)
                        put = want
            if put:
                ours[key] = put
                if reused is not None and not f.get("tags") and f["type"] != "file" and earlier(f["label"], bank):
                    reused[key] = put
                filled.append(f["label"])
                done.append(f["id"])
            else:
                left.append(f["label"] or "unlabelled field")
                todo.append(f["id"])
        frame.evaluate(MARK, [done, ""])
        frame.evaluate(MARK, [todo, "2px solid #e0a100"])
    return filled, left, typed


# ---------- applying on the site, only for people who switched it on (see apply.py) ----------
GO = r"""() => { const text = e => (e.innerText || e.value || e.getAttribute('aria-label') || '').replace(/[^\p{L}\p{N}'& ]/gu, ' ').replace(/\s+/g, ' ').trim();
 const seen = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' };
 const all = q => { const out = [], walk = r => { out.push(...r.querySelectorAll(q)); r.querySelectorAll('*').forEach(x => x.shadowRoot && walk(x.shadowRoot)) }; walk(document); return out };
 const SEND = /^(submit|send|finish|complete)( (my|your|the|this))?( (job )?(application|form|response|resume|details|profile))?( now)?$|^apply( now| for (this|the) (job|role|position))?$/i;
 const NEXT = /^(next|next step|next page|continue|proceed|save (and|&) (continue|next)|review|review (my |your )?application)$/i;
 all('[data-jh-go]').forEach(e => e.removeAttribute('data-jh-go'));
 let b = all('button,input[type=submit],input[type=button],[role=button]').filter(e => seen(e) && (SEND.test(text(e)) || NEXT.test(text(e))));
 const forms = new Set(Object.values(window.__jhEls || {}).filter(e => e.isConnected && e.form && !e.closest('header,footer,nav')).map(e => e.form));
 if (forms.size) b = b.filter(e => forms.has(e.form || e.closest('form')) || !e.form && !e.closest('form') && !/^apply/i.test(text(e)));
 for (const keep of [e => SEND.test(text(e)), e => forms.has(e.form || e.closest('form')), e => /^(submit|send)/i.test(text(e)), e => e.type === 'submit']) if (b.length > 1 && b.some(keep)) b = b.filter(keep);
 if (b.length === 1) b[0].setAttribute('data-jh-go', '1');
 return {n: b.length, text: b[0] ? text(b[0]) : '', kind: b[0] && SEND.test(text(b[0])) ? 'submit' : 'next', off: !!b[0] && (b[0].disabled || b[0].getAttribute('aria-disabled') === 'true')} }"""
WRONG = r"""() => { const out = [], seen = e => e.getClientRects().length > 0, add = t => { t = (t || '').replace(/\s+/g, ' ').trim(); if (t.length > 2 && t.length < 200 && !out.includes(t)) out.push(t) };
 document.querySelectorAll('input:invalid,select:invalid,textarea:invalid').forEach(e => seen(e) && add((e.labels?.[0]?.innerText || e.name || '') + ': ' + e.validationMessage));
 document.querySelectorAll('[aria-invalid=true]').forEach(e => seen(e) && add((e.labels?.[0]?.innerText || e.getAttribute('aria-label') || e.name || 'one answer') + ' was not accepted'));
 document.querySelectorAll('[role=alert],[class*=error i],[class*=invalid i]').forEach(e => seen(e) && !e.querySelector('input,select,textarea') && add(e.innerText)); return out.slice(0, 5) }"""
DONE = re.compile(r"thank(s| you)[^.!\n]{0,30} (for )?(applying|your (application|interest|submission))|application (has been |was |is |have been )?(successfully )?(received|submitted|sent)|"
                  r"(received|got) your (application|submission|resume)|successfully (applied|submitted|sent)|(response|form|submission) (has been |was )?(successfully )?(recorded|submitted|received)", re.I)
BEFORE = re.compile(r"you('ve| have)? already applied|already submitted an application", re.I)
CLOSED = re.compile(r"no longer (accepting|available|open|active)|(position|job|role) (has been |is |was )?(filled|closed|expired)|job not found|page not found", re.I)
START = re.compile(r"^\W*(apply( now| here| online| (for|to) this (job|role|position|opening))?|i'?m interested|start (my |your )?application)\W*$", re.I)
NOISE = re.compile(r"rum\b|collect|analytic|sentry|segment\.|hotjar|clarity|facebook|doubleclick|datadog|mixpanel|posthog|amplitude|newrelic|nr-data|intercom|captcha|turnstile|cdn-cgi|telemetry|/log(s|ging)?\b|beacon|gtm", re.I)
ROBOT = re.compile(r"recaptcha|hcaptcha|challenges\.cloudflare|turnstile|arkoselabs|funcaptcha", re.I)
WAIT_RESULT = 45
PAUSE = 1500                                                # lets the site draw before the form is read again
KEEP_OPEN = 20 * 60                                         # seconds the window waits for an answer; after that it closes and is filled again when they reply


def fields(page, ours, resume, cover=None):
    """Everything on the form as it stands now: what each question says and what is in it."""
    out, count = [], {}
    for frame in frames(page):
        if s.host(frame.url) in LOGIN or ROBOT.search(frame.url):
            continue
        for f in frame.evaluate(SCAN):
            if re.search(r"captcha", f["label"], re.I):
                continue                                     # only the person may answer that, see robot()
            key = norm(f["label"]) or "field"
            count[key] = count.get(key, 0) + 1
            key += f"#{count[key]}" if count[key] > 1 else ""
            put = ours.get((frame.url.split("#")[0], "skills", "") if f.get("tags") else (frame.url.split("#")[0], f["id"], f["label"]))
            value = f["value"] or put or ""
            if f["type"] == "file":
                mine = cover if re.search(r"cover", f["label"], re.I) and not re.search(r"resume|\bcv\b", plain(f["label"]), re.I) else resume
                value = mine.name if value and mine else ""
            elif f["type"] == "tick":
                value = "Yes" if value else ""
            elif f.get("tags") and put:
                value = "Your skills"
            out.append({"key": key, "label": f["label"].removeprefix("Tick yourself: ") or "Question without a name", "type": f["type"], "value": value, "required": bool(f.get("req")),
                        "options": ["Yes"] if f["type"] == "tick" else [o[1] for o in f["options"] if o[1] and (f["type"] != "select" or o[0])], "box": (frame, f)})
    return out


def change(page, given, ours, resume, cover=None):
    """Put the person's own answers in. Returns (labels changed, keys the form didn't take)."""
    done, bad = [], []
    for x in fields(page, ours, resume, cover):
        if x["key"] not in given or x["type"] == "file" or x["value"] == given[x["key"]]:
            continue
        (frame, f), want, put = x["box"], given[x["key"]], None
        if ours.get((frame.url.split("#")[0], f["id"], f["label"])) == want and (x["value"] or x["type"] in ("combo", "press")):
            continue                                         # done already; the site shows it in its own way
        box = frame.locator(f'[data-jh="{f["id"]}"]')
        try:
            if x["type"] in ("select", "radio", "press"):
                hit = match(f["options"], want) if want else None
                if hit and x["type"] == "select":
                    box.select_option(value=hit[0])
                elif hit:
                    b = frame.locator(f'[data-jh="{hit[0]}"]')
                    if x["type"] == "radio":
                        b.check(force=True, timeout=2000)
                    elif b.evaluate("e => e.tagName !== 'BUTTON' || e.type === 'button' || !e.form"):
                        b.click(timeout=2000)
                    else:
                        hit = None
                put = hit and hit[1]
            elif x["type"] == "checks":
                wants = [norm(w) for w in want.split(",") if w.strip()]
                if all(any(norm(o[1]) == w for o in f["options"]) for w in wants):
                    for i, name in f["options"]:
                        frame.locator(f'[data-jh="{i}"]').set_checked(norm(name) in wants, force=True, timeout=2000)
                    put = want
            elif x["type"] == "tick":
                box.set_checked(bool(want), force=True, timeout=2000)
                put = want
            elif x["type"] == "combo":
                put = choose(frame, box, f, want) if want else None
            else:
                box.fill(want, timeout=2000)
                put = want
        except Exception as e:
            if type(e).__name__ not in ("Error", "TimeoutError"):
                raise
        if put is None:
            bad.append(x["key"])
        else:
            ours[(frame.url.split("#")[0], f["id"], f["label"])] = put
            if x["type"] != "combo" or put == want:
                done.append(x["label"])
            else:
                given[x["key"]] = put                        # the list writes it a little differently
    return done, bad


def peek(frame, f):
    """The choices in a custom dropdown, when there are few enough to show."""
    box = frame.locator(f'[data-jh="{f["id"]}"]')
    frame.evaluate(HOLD, True)
    try:
        box.click(timeout=2000)
        frame.page.wait_for_timeout(700)
        got = [" ".join(x.split()) for x in frame.locator("[role=option]:visible").all_inner_texts()]
        box.press("Escape", timeout=2000)
        return got if len(got) <= 12 else []
    except Exception:
        return []
    finally:
        frame.evaluate(HOLD, False)


def robot(page):
    """A visible 'I'm not a robot' box that isn't ticked. Only the person may do that."""
    for fr in frames(page):
        if ROBOT.search(fr.url) and "invisible" not in fr.url:
            with contextlib.suppress(Exception):
                box = fr.frame_element().is_visible() and fr.frame_element().bounding_box()
                if box and box["width"] > 60 and box["height"] > 50 and box["y"] > -500:
                    return not any(x.evaluate("() => [...document.querySelectorAll('[name*=captcha-response],[name=cf-turnstile-response]')].some(e => e.value)") for x in frames(page) if not ROBOT.search(x.url))
        elif not ROBOT.search(fr.url):                       # letters in a picture, to be typed
            with contextlib.suppress(Exception):
                if any(re.search(r"captcha", f["label"], re.I) and f["type"] == "text" and not f["value"] for f in fr.evaluate(SCAN)):
                    return True
    return False


def sign_in(page):
    return any(s.host(fr.url) in LOGIN or fr.locator("input[type=password]:visible").count()
               or fr.get_by_text(re.compile(r"^\s*(?:sign in|log in) to (?:apply|continue)\s*$", re.I)).first.is_visible()
               for fr in frames(page) if not ROBOT.search(fr.url))


def words(page):
    out = ""
    for f in frames(page):
        with contextlib.suppress(Exception):
            out += f.evaluate("document.body?.innerText || ''") + "\n"
    return out


def open_form(ctx, page):
    """Go from the job page to its form. An Apply link is followed; an Apply button is pressed with sending blocked, because on some sites it applies at once."""
    for frame in frames(page):
        for b in frame.locator("a,button,[role=button]").all()[:400]:
            if not b.is_visible() or not START.match(b.inner_text(timeout=1000) or ""):
                continue
            href = b.evaluate("e => e.tagName === 'A' && /^https?:/.test(e.href) ? e.href : ''")
            if href and href.split("#")[0] != page.url.split("#")[0]:
                if NO_GO.search(href):
                    return "it only takes applications on LinkedIn, which I never open"
                page.goto(href, wait_until="domcontentloaded")
                return None
            stop = lambda r: r.fallback() if r.request.method in ("GET", "HEAD", "OPTIONS") else r.abort()
            ctx.route("**/*", stop)
            try:
                b.click(timeout=3000)
                page.wait_for_timeout(3000)
            finally:
                ctx.unroute("**/*", stop)
            return None
    return None


def press(page, frame, beat, note):
    """Press the one approved button and find out what happened: applied, next, invalid or unknown."""
    sent, codes, old, was = [], [], words(page), {x["key"] for x in fields(page, {}, None)}
    seen = lambda r: sent.append(r) if r.method not in ("GET", "HEAD", "OPTIONS") and r.resource_type in ("document", "fetch", "xhr") and not NOISE.search(r.url) else None
    came = lambda r: codes.append(r.status) if r.request in sent else None
    page.context.on("request", seen)
    page.context.on("response", came)
    try:
        frame.locator("[data-jh-go]").click(timeout=8000, no_wait_after=True)
    except Exception:
        if not sent:
            page.wait_for_timeout(1500)
        if not sent and frame.locator("[data-jh-go]").count():
            return "invalid", "the button could not be pressed"
    end, told = time.time() + WAIT_RESULT, ""
    while time.time() < end:
        try:
            page = page.context.pages[-1]
            page.wait_for_timeout(1000)
            beat()
            action = "sign in" if sign_in(page) else "finish the 'I'm not a robot' check" if robot(page) else ""
            if action and action != told:                   # some sites ask only now
                told, end = action, time.time() + 300
                note(f"{action} on {s.host(page.url)} in the open window on your computer")
            new, now = words(page), fields(page, {}, None)
            if (DONE.search(new) and not DONE.search(old)) or (not now and re.search(r"thank|success|confirm|submitted", page.url, re.I)):
                return "applied", None
            if action:
                continue
            failed = bool(codes) and len(codes) == len(sent) and all(400 <= c < 500 for c in codes)      # the site turned it down
            wrong = [w for f in frames(page) if not ROBOT.search(f.url) for w in f.evaluate(WRONG) if w not in old]
            if now and wrong and (not sent or failed) and {x["key"] for x in now} & was:
                return "invalid", "; ".join(wrong)[:400]
            if now and not {x["key"] for x in now} <= was and not wrong:
                return "next", None
        except Exception as e:
            if type(e).__name__ not in ("Error", "TimeoutError"):
                raise
            if not page.context.pages:
                return "unknown", "the window was closed right after pressing the button"
            time.sleep(0.5)
    return "unknown", "the site didn't clearly say that it arrived"


def apply_site(person, jid, launch=None, keep=KEEP_OPEN):
    """Fill the form, show it through apply.py, wait for the person's tap, and only then press the button once."""
    import apply
    from playwright.sync_api import Error, sync_playwright
    if not apply.enabled(person):
        raise s.Refused("applying on the site is not switched on for " + person)
    if not apply.update(person, jid, apply.TO_DO, status="filling", error=None, starts=0):
        raise s.Refused("nothing to do for this job")
    put = lambda **kw: apply.update(person, jid, apply.BUSY + apply.TO_DO, **kw)
    beat = lambda: apply.alive(person)
    beat()
    shot = s.DATA / person / "applications" / f"{jid}.png"
    shot.parent.mkdir(exist_ok=True)

    def picture(page):
        with contextlib.suppress(Error):
            page.screenshot(path=str(shot), full_page=True, timeout=15000)

    try:
        url, resume = pick(person, jid, lookup=True)
        cover = cover_for(person, jid)
        with sync_playwright() as pw:
            ctx = launch(pw) if launch else pw.chromium.launch_persistent_context(str(s.PRIVATE / "browser" / person), headless=False, no_viewport=True)
            ctx.route(NO_GO, lambda r: r.abort())
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            ours, reused, tried, until, number = {}, {}, 0, time.time() + keep, 1
            while time.time() < until:
                if not ctx.pages:
                    raise s.Refused("the window was closed. Nothing was sent")
                page = ctx.pages[-1]
                now = apply.rows(person)[jid]
                if now["status"] == "cancelled":
                    return "cancelled"
                if now["status"] in ("asking", "review"):    # their turn
                    if any(i != jid and r["status"] in apply.TO_DO for i, r in apply.rows(person).items()):
                        return now["status"]                 # let the next form in; this one is filled again when they reply
                    beat()
                    page.wait_for_timeout(1000)
                    continue
                if now["status"] in apply.TO_DO:
                    until = time.time() + keep
                    apply.update(person, jid, apply.TO_DO, status="filling")
                given, calm, bad = dict(now.get("given", {})), 0, []
                for _ in range(14):                          # until nothing new appears
                    page = ctx.pages[-1]
                    try:
                        page.wait_for_timeout(PAUSE)
                        filled = step(page, person, resume, ours, cover, reused)[0]
                        done, bad = change(page, given, ours, resume, cover)
                        calm = 0 if filled or done else calm + 1
                    except Error:
                        calm = 0
                    beat()
                    if calm >= 2:
                        break
                try:
                    form, text = fields(page, ours, resume, cover), words(page)
                    for x in form:
                        fr, f = x["box"]
                        if x["key"] not in given and x["value"] and reused.get((fr.url.split("#")[0], f["id"], f["label"])) == x["value"]:
                            x["earlier"] = True
                    login = sign_in(page)
                    if BEFORE.search(text):
                        apply.update(person, jid, status="duplicate", error="the site says you already applied")
                        return "duplicate"
                    frame, go = next(((fr, g) for fr in frames(page) if not ROBOT.search(fr.url) for g in [fr.evaluate(GO)] if g["n"]), (None, {"n": 0}))
                    real = any(x["type"] == "file" for x in form) or form and go["n"] == 1 or sum(bool(re.search(r"e-?mail|name|phone", x["label"], re.I)) for x in form) > 1
                    human = robot(page)
                    if not login and not human and (not real or not go["n"] and tried < 3):
                        if CLOSED.search(text):
                            raise s.Refused("the job looks closed")
                        if tried < 3:
                            tried += 1
                            why = open_form(ctx, page)
                            if why:
                                raise s.Refused(why)
                            until = max(until, time.time() + 5)
                            continue
                        note = f"open the application form on {s.host(page.url)} in the open window on your computer"
                        if now.get("error") != note:
                            put(status="person", error=note)
                        page.wait_for_timeout(3000)
                        continue
                    if login:
                        note = f"sign in on {s.host(page.url)} in the open window on your computer"
                        if now.get("error") != note:
                            put(status="person", error=note)
                        page.wait_for_timeout(2000)
                        continue
                    if not human:
                        apply.update(person, jid, ("person",), status="filling", error=None)
                except Error:
                    continue                                 # the page was changing
                error = now.get("error") if now["status"] != "person" else None
                if bad:
                    given = {k: v for k, v in given.items() if k not in bad}
                    error = "the form didn't take your answer to: " + ", ".join(x["label"] for x in form if x["key"] in bad)
                    for x in form:
                        if x["key"] in bad and x["type"] == "combo":
                            x["options"] = peek(*x["box"])
                need = [x for x in form if x["required"] and not x["value"]] + [x for x in form if x["key"] in bad and (x["value"] or not x["required"])]
                missing = [x["label"] for x in need if x["type"] == "file"]
                if missing and not cover and any(re.search(r"cover", m, re.I) for m in missing):
                    beat()                                   # written from their own facts, and shown to them before anything is sent
                    import worker
                    worker.cover(person, jid)
                    cover = cover_for(person, jid)
                    until = max(until, time.time() + 5)
                    for k in [k for k in ours if re.search(r"cover", k[2], re.I)]:
                        ours.pop(k)
                    for f in frames(page):                   # let the filler look at that box again
                        f.evaluate("() => Object.values(window.__jhEls || {}).forEach(e => e.type === 'file' && !e.files.length && delete e.dataset.jh)")
                    continue
                if missing:
                    raise s.Refused("it needs a file I don't have: " + ", ".join(missing)[:200])
                for x in need:
                    if x["type"] == "combo" and not x["options"]:
                        x["options"] = peek(*x["box"])
                host = s.host(page.url)
                site = (s.host(frame.url) if frame else "") or host
                where = host if site == host else host + "|" + site
                fp = apply.fingerprint(f'{where}|{number}|{go.get("text", "")}', form, resume, cover)
                facts = dict(cover=str(cover) if cover and any(x["value"] == cover.name for x in form) else None, fields=[{k: v for k, v in x.items() if k != "box"} for x in form], fp=fp, given=given, page=number, site=site, kind=go.get("kind"), button=go.get("text"), shot=str(shot))
                if need:
                    put(status="asking", ask=[x["key"] for x in need], error=error, **facts)
                    until = time.time() + keep
                    continue
                if human:                                    # after the questions, so they are only called to the computer once
                    note = f"finish the 'I'm not a robot' check on {s.host(page.url)} in the open window on your computer"
                    if now.get("error") != note:
                        put(status="person", error=note)
                    page.wait_for_timeout(2000)
                    continue
                if go["n"] != 1 or go["off"]:
                    raise s.Refused("I couldn't find one clear Submit button" if not go["n"] or go["n"] > 1 else "the site keeps its Submit button switched off")
                if fp not in now.get("ok", {}):              # never pressed before they have seen exactly this
                    picture(page)
                    if "submit" in now.get("ok", {}).values() and not error:
                        error = "the form changed after you approved it, so please check it again"
                    put(status="review", ask=[], error=error, **facts)
                    until = time.time() + keep
                    continue
                apply.claim(person, jid, fp)
                result, why = press(page, frame, beat, lambda t: apply.update(person, jid, ("submitting",), error=t))
                page = ctx.pages[-1] if ctx.pages else page
                picture(page)
                if result == "applied":
                    apply.applied(person, jid)
                    return "applied"
                if result == "next" and now["ok"][fp] == "next":
                    number += 1
                    until = time.time() + max(keep, 5)
                    apply.update(person, jid, ("submitting",), status="filling", error=None)
                    continue
                if result == "invalid":
                    apply.update(person, jid, ("submitting",), status="filling", error="the site didn't accept it: " + why, ok={k: v for k, v in now["ok"].items() if k != fp})
                    until = time.time() + max(keep, 5)
                    continue
                apply.update(person, jid, ("submitting",), status="unknown", error=why or "the site showed another page after the button was pressed")
                return "unknown"
            if apply.rows(person)[jid]["status"] == "person":
                raise s.Refused("it needed you at the computer and I closed it after waiting: " + apply.rows(person)[jid]["error"].replace(" and I'll carry on", ""))
            if apply.rows(person)[jid]["status"] == "filling":
                raise s.Refused("I waited, but the form didn't get ready")
            return apply.rows(person)[jid]["status"]
    except apply.AlreadyApplied as e:
        put(status="duplicate", error=str(e))
        return "duplicate"
    except Exception as e:
        why = str(e) if isinstance(e, s.Refused) else "the page didn't open, or another form window is still open"
        if not apply.update(person, jid, ("submitting",), status="unknown", error="something went wrong right after pressing the button"):
            apply.update(person, jid, apply.BUSY + apply.TO_DO + ("asking", "review"), status="failed", error=why)
        return "failed"
    finally:
        apply.alive(person, False)


def fill(page, person, resume=None):
    return step(page, person, resume)[:2]


def refuse_linkedin(url):
    """LinkedIn does not allow automation, so this automated browser stays off it."""
    if NO_GO.search(url):
        sys.exit("REFUSED: LinkedIn is never opened in the automated browser. Apply there by hand.")


def pick(person, what, resume=None, lookup=False):
    """(link, resume path) for a saved job or a plain link."""
    import apply, worker
    jobs = s.load(person)["jobs"]
    jid = what if what in jobs else next((i for i, j in jobs.items() if what in (j.get("url"), j.get("apply_url"))), None)
    job = jobs.get(jid)
    if lookup and job and worker.LISTING.search(s.host(job["url"])):
        with s.tx(person) as (d, log):
            job = d["jobs"][jid]
            search = not job.get("apply_url") and not job.get("apply_url_tried")
            if search:
                job["apply_url_tried"] = True
                company = d["companies"][job["company"]]
        if search:
            found = worker.company_form(company, job)
            if found:
                with s.tx(person) as (d, log):
                    current = d["jobs"][jid]
                    if all(current.get(k) == job.get(k) for k in ("company", "title", "url", "location")):
                        current["apply_url"] = found
        d = s.load(person)
        apply.check(person, d, jid)
        job = d["jobs"][jid]
    url = (job.get("apply_url") or job["url"]) if job else what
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
    url, resume = pick(person, what, resume, lookup=True)
    cover = cover_for(person, what)
    if not ready():
        sys.exit("The form filler is not installed yet. Run: python job-hunt/scripts/setup.py install")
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
                    if NO_GO.search(page.url):
                        continue
                    if time.time() - seen.setdefault((page, page.url.split("#")[0]), time.time()) < 2.5 or page.evaluate("document.readyState") != "complete":
                        continue                            # let the site finish drawing its form first
                    filled, left, typed = step(page, person, resume, ours, cover)
                    if sign_in(page):
                        left.append(f"sign in on {s.host(page.url)} in the open window")
                    elif robot(page):
                        left = [q for q in left if not re.search("captcha", q, re.I)]
                        left.append(f"finish the 'I'm not a robot' check on {s.host(page.url)} in the open window")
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
                    now = {"job": what, "status": "open", "filled": total, "left": len(left), "resume": resume.name if resume else None, "todo": left}
                    if (filled or left) and now != note:
                        note = now
                        tell(person, **note)
                        print(f"Open: filled {total}. Left for the person: {'; '.join(left) or 'nothing'}. Runs until they close the browser.", flush=True)
                except Error:
                    pass                                    # the page was changing or closing
            try:
                ctx.pages and ctx.pages[-1].wait_for_timeout(1500)
            except Error:
                time.sleep(0.3)
    tell(person, job=what, status="closed", filled=total, learned=len(learned), resume=resume.name if resume else None)
    print(f"Filled {total} fields and remembered {len(learned)} of your answers.")


def start(person, what, resume=None):
    """Open the form in a process of its own, so it stays when the chat's command ends. Returns once the first page is filled."""
    s.check_person(person)
    pick(person, what, resume)
    if not ready():
        sys.exit("The form filler is not installed yet. Run: python job-hunt/scripts/setup.py install")
    tell(person, job=what, status="opening")
    cmd, quiet = [sys.executable, str(Path(__file__).resolve()), person, what, *([str(resume)] if resume else [])], dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            run = subprocess.Popen(cmd, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **quiet)
        except OSError:                                      # some sandboxes don't let it leave
            run = subprocess.Popen(cmd, creationflags=flags, **quiet)
    else:
        run = subprocess.Popen(cmd, start_new_session=True, **quiet)
    for _ in range(80):
        time.sleep(0.5)
        now = s.read_json(s.DATA / person / "form_last.json", {})
        if now.get("status") == "failed" or run.poll() is not None:
            sys.exit(f"The form didn't stay open: {now.get('text') or 'the browser closed'}")
        if now.get("status") == "open":
            return f"Filled {now['filled']}. Resume attached: {now['resume'] or 'none'}. Left for the person: {'; '.join(now['todo']) or 'nothing'}."
    return "I'm still looking for the form. In the browser window on your computer, press Apply or sign in if asked."


if __name__ == "__main__":
    if sys.argv[1:2] == ["apply"] and len(sys.argv) == 4:
        try:
            print(apply_site(*sys.argv[2:]))
        except s.Refused as e:
            sys.exit(f"REFUSED: {e}")
        sys.exit()
    if sys.argv[1:2] == ["open"] and len(sys.argv) in (4, 5):
        try:
            print(start(*sys.argv[2:]) + "\nIf the window closes when this chat's command ends, the person can press Fill the form in the dashboard instead. They check it and press Submit.")
        except s.Refused as e:
            sys.exit(f"REFUSED: {e}")
        sys.exit()
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    try:
        main(*sys.argv[1:])
    except s.Refused as e:
        tell(sys.argv[1], job=sys.argv[2], status="failed", text=str(e))
        sys.exit(f"REFUSED: {e}")
    except SystemExit as e:
        if e.code and sys.argv[1] in s.people():
            tell(sys.argv[1], job=sys.argv[2], status="failed", text=str(e.code))
        raise
    except Exception as e:
        tell(sys.argv[1], job=sys.argv[2], status="failed", text=type(e).__name__ + ". Is another form still open?")
        raise
