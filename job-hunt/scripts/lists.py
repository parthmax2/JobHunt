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


def years_asked(text):
    """The lowest number of years the post asks for, or 0."""
    m = re.search(r"(\d{1,2})\s*(?:\+|(?:-|–|to)\s*\d{1,2})?\s*\+?\s*(?:years|yrs)\b[^.\n]{0,40}(?:experience|exp\b)|experience[^.\n]{0,20}?(\d{1,2})\s*\+?\s*(?:years|yrs)", text or "", re.I)
    n = int(m[1] or m[2]) if m else 0
    return n if n < 20 else 0


def mine(person):
    return float(form_fill.years(s.profile(person)) or 0)


def rows(person, which):
    have = mine(person)
    out = [{**r, "asks": years_asked(r.get("text"))} for r in talk.items(person) if tab(r["state"]) == which]
    out.sort(key=lambda r: r.get("at") or "", reverse=True)
    return sorted(out, key=lambda r: r["asks"] > have + 1) if which == "new" else out      # within reach first, newest first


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
        facts = [x(r.get("place") or "", 40), f'asks {r["asks"]}+ years' + (f" (you: {have:g})" if r["asks"] > have else "") if r["asks"] else "", f'match {r["fit"]}/100' if r.get("fit") else ""]
        note = r["state"] if which in ("ready", "done") else ""
        title = f'<a href="{html.escape(r["url"])}">{x(r["title"], 70)}</a>' if r["url"].startswith("http") else x(r["title"], 70)
        lines.append(f'\n{"☑️" if on else f"{n}."} <b>{title}</b>\n{x(r["company"], 40)}' + "".join(f" · {f}" for f in facts if f) + (f"\n<i>{x(note, 60)}</i>" if note else ""))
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
