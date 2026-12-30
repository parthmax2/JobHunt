"""The job list in Telegram: one message with tabs, ticks and pages, changed in place. Also sorts what a job asks for that the person lacks."""
import html, re
import form_fill, store as s, talk

PAGE = 6
TABS = {"new": "🆕 New", "ready": "📝 Ready", "no": "🙅 No match", "done": "✅ Applied"}
DOES = {"new": [("prepare", "📄 Prepare"), ("skip", "⏭ Skip")], "ready": [("fill", "📝 Apply"), ("applied", "✅ I applied"), ("skip", "⏭ Skip")],
        "no": [("prepare", "📄 Prepare anyway"), ("skip", "⏭ Remove")], "done": []}
YEARS = re.compile(r"\byears?\b|\byrs\b", re.I)
ABOUT_JOB = re.compile(r"salary|compensation|\bpay\b|undisclosed|unconfirmed|not confirmed (on|by)|posting|vacancy|careers (page|site)|official|founding|writing samples?|tone|older than", re.I)
TERMS = re.compile(r"willing|availab|shift|working hours|camera|weekend|backup|background check|assessment consent|headset|relocat|equipment|fluen|english|degree", re.I)


def tab(state):
    if state in ("found, not decided", "chosen, not prepared yet"):
        return "new"
    if state in ("not a match", "could not be prepared"):
        return "no"
    if state in ("applied", "interview", "offer", "rejected", "already applied"):
        return "done"
    return None if state in ("skipped", "being prepared", "ready") else "ready"


def years_asked(text, missing=0):
    """The lower end of a stated requirement, or missing."""
    for m in re.finditer(r"\b(\d{1,2}(?:\.\d+)?)\s*(\+|(?:[-–]|to)\s*\d{1,2}(?:\.\d+)?)?\s*(?:years?|yrs?)\b", text or "", re.I):
        before, after = text[max(0, m.start() - 45):m.start()], text[m.end():m.end() + 65]
        if re.search(r"\b(?:we|our (?:company|team|business))\s+(?:have|has|bring|brings|celebrate)\s+(?:(?:over|more than|nearly)\s+)?$", before, re.I):
            continue
        if re.match(r"\s+(?:ago|in business|of (?:our|history|growth|service to|building our|company history))\b", after, re.I):
            continue
        if m[2] or re.search(r"(?:minimum(?: of)?|at least|experience(?: required)?\s*[:=-]?)\s*$", before, re.I) or re.match(r"[^.\n\d]{0,45}?\b(?:experience|exp)\b", after, re.I):
            return float(m[1]) if "." in m[1] else int(m[1])
    return missing


def mine(person):
    return float(form_fill.years(s.profile(person)) or 0)


def posted(text):
    m = re.search(r"^Posted: (\d{4}-\d\d-\d\d\S*)", text or "", re.M)
    try:
        return s.parse(m[1].replace("Z", "+00:00")).astimezone() if m else None
    except ValueError:
        return None


def facts(text, have):
    asks, date = years_asked(text, None), posted(text)
    exp = "Experience: not stated"
    if asks is not None:
        mark = "✅ fits" if asks <= have else "⚠️ asks more"
        exp = f"Asks for: {asks}+ years · {mark} (you: {have:g})"
    if not date:
        return exp + " · Posted date unknown"
    days = max(0, (s.now().date() - date.date()).days)
    approx = "+" if re.search(r"^Posted: \S+ or earlier$", text, re.M) else ""
    return exp + " · Posted " + ("today" if not days else f"{days}{approx} day{'s' if days != 1 else ''} ago")


def rows(person, which):
    have = mine(person)
    out = [{**r, "asks": years_asked(r.get("text"))} for r in talk.items(person) if tab(r["state"]) == which]
    out.sort(key=lambda r: r.get("at") or "", reverse=True)
    if which == "new":
        import boards
        w = boards.wants(person)
        out.sort(key=lambda r: boards.rank(w, ("himalayas" if "himalayas.app/" in r["url"] else "", r["title"]), r["asks"], have, posted(r["text"])))
    return out


def view(person, v):
    """v: {tab, page, sel} -> (text, buttons)"""
    x = lambda t, n: html.escape(t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…", quote=False)
    every = {t: rows(person, t) for t in TABS}
    which = v.get("tab", "new")
    all_rows, have = every[which], mine(person)
    pages = max(1, -(-len(all_rows) // PAGE))
    v["tab"], v["page"] = which, min(max(v.get("page", 0), 0), pages - 1)
    v["sel"] = [i for i in v.get("sel", []) if any(r["id"] == i for r in all_rows)]
    lines, ticks = [f"<b>{TABS[which]}: {len(all_rows)}</b>"], []
    for n, r in enumerate(all_rows[v["page"] * PAGE:(v["page"] + 1) * PAGE], v["page"] * PAGE + 1):
        on = r["id"] in v["sel"]
        details = [x(r.get("place") or "", 40), facts(r["text"], have), f'match {r["fit"]}/100' if r.get("fit") else ""]
        note = r["state"] if which in ("ready", "done") else ""
        title = f'<a href="{html.escape(r["url"])}">{x(r["title"], 70)}</a>' if r["url"].startswith("http") else x(r["title"], 70)
        lines.append(f'\n{"☑️" if on else f"{n}."} <b>{title}</b>\n{x(r["company"], 40)}' + "".join(f" · {f}" for f in details if f) + (f"\n<i>{x(note, 60)}</i>" if note else ""))
        ticks.append({"text": f'{"☑️" if on else "☐"} {n}', "callback_data": f'jl:s:{r["id"]}'})
    if not all_rows:
        lines.append("\nNothing here.")
    elif DOES[which]:
        lines.append("\nTick the ones you want, then choose what to do." if not v["sel"] else f'\n{len(v["sel"])} ticked.')
    b = lambda text, *p: {"text": text, "callback_data": ":".join(("jl", *p))}
    keys = [[b(f'{"• " if t == which else ""}{name} {len(every[t])}', "t", t) for t, name in list(TABS.items())[k:k + 2]] for k in (0, 2)]
    keys += [ticks[i:i + 3] for i in range(0, len(ticks), 3)] if DOES[which] else []
    if v["sel"]:
        acts = [b(f'{name} ({len(v["sel"])})', "a", a) for a, name in DOES[which]]
        keys += [acts[i:i + 2] for i in range(0, len(acts), 2)]
        if len(v["sel"]) == 1:
            keys.append([b("ℹ️ Details", "i", v["sel"][0])])
    if pages > 1:
        keys.append([b("◀️", "p", str(v["page"] - 1)), b(f'{v["page"] + 1} of {pages}', "p", str(v["page"])), b("▶️", "p", str(v["page"] + 1))])
    return "\n".join(lines), keys


def sort_gaps(gaps):
    """What a post asks for that isn't in the profile, by what can be done about it."""
    out = {"years": [], "skills": [], "terms": [], "job": []}
    for g in gaps or []:
        kind = "years" if YEARS.search(g) else "job" if ABOUT_JOB.search(g) else "terms" if TERMS.search(g) else "skills"
        out[kind].append(g)
    return out
