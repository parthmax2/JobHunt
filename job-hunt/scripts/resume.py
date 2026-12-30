"""One-page resume PDF made only from facts in profile.json.
  python resume.py asha                  the main resume, worded by data/asha/master.json (same format) when it exists
  python resume.py asha <pick.json>      a resume for one job, saved beside pick.json
pick.json: {"headline": "", "summary": "", "facts": ["e0.1"], "skills": [""], "wording": [{"id": "e0.1", "text": "the same fact, said for this job"}]}
The AI may reword a fact for a job, but drift() refuses new numbers, new tools, bigger claims and lost limits."""
import importlib.util, json, re, shutil, subprocess, sys
from pathlib import Path
import store as s

BASE = next((p for p in (s.CODE, s.ROOT) if (p / "max-resume/assets/resume_template.tex").is_file()), s.CODE)

OK = ("verified", "stated")


def facts(p):
    """id -> text, for every fact that may be used."""
    out = {}
    for tag, rows in (("e", p.get("experience", [])), ("p", p.get("projects", []))):
        for i, row in enumerate(rows):
            for k, f in enumerate(row.get("highlights", [])):
                if f.get("status") in OK and f.get("scope") != "unknown":        # not until they say what their part was
                    out[f"{tag}{i}.{k}"] = f["text"]
    for k, f in enumerate(p.get("achievements", [])):
        if f.get("status") in OK:
            out[f"a.{k}"] = f["text"]
    return out


def skills(p):
    return [x for g in p.get("skills", {}).values() if g.get("evidence") for x in g["items"]]


def headlines(p):
    return list(dict.fromkeys([p.get("headline", ""), *(r for r in p.get("jobSearch", {}).get("targetRoles", []) if "intern" not in r.lower())]))


ALIAS = {"stt": "speech-to-text", "tts": "text-to-speech", "vad": "voice activity detection", "llms": "llm", "apis": "api"}
BIGGER = ("led", "owned", "architected", "launched", "solely", "founded", "managed", "headed", "spearheaded", "pioneered")      # more ownership than the fact states
RESULT = r"\b(cut|cutting|reduc\w+|improv\w+|increas\w+|rais(?:ed|ing)|boost\w*|doubl\w+|tripl\w+|halv\w+|sav(?:ed|ing)|faster|fewer|revenue|customers?|clients?|award\w*|first|best|only|every|all|never|zero)\b"
LIMITS = ("co-built", "co-led", "team", "pilot", "prototype", "simulated", "unofficial", "hackathon")
LONGEST = 34


def words(t):
    return re.findall(r"[a-z0-9]+", str(t).lower())


def figures(t):
    """Numbers with what surrounds them: '2,700+' and '~135' are not '2,700' and '135'."""
    return set(re.findall(r"~?\d[\d,.]*(?<![,.])[+%]?", str(t).replace("\u2013", "-")))


def terms(t):
    """Names of tools, products and companies: capitals or digits anywhere but the first word of a sentence."""
    out = set()
    for part in re.split(r"(?<=[.:;!?])\s+", str(t)):
        for i, w in enumerate(re.findall(r"[A-Za-z0-9][\w+#.-]*", part)):
            w = w.rstrip(".-")
            if re.search(r"[A-Z]", w[1:]) or i and re.search(r"[A-Z]", w):
                out.add(w)
    return out


def drift(text, fact, around="", longest=LONGEST):
    """Why a reworded line says more than its fact, or None. around: names the line may use, such as the project's."""
    low, base = text.lower(), (fact + " " + around).lower()
    known = set(words(base)) | {k for k, v in ALIAS.items() if v in base} | {w for k, v in ALIAS.items() if k in words(base) for w in words(v)}
    if len(text.split()) > longest:
        return f"it is over {longest} words"
    if figures(text) - figures(fact + " " + around):
        return f"numbers not in the fact: {sorted(figures(text) - figures(fact + ' ' + around))}"
    new = sorted(w for w in terms(text) if not all(x in known or x.removesuffix("s") in known for x in words(w)))
    if new:
        return f"names not in the fact: {new}"
    more = sorted({w for w in BIGGER if w in words(low) and w not in words(base)} | {w for w in re.findall(RESULT, low) if w not in words(base)})
    if more:
        return f"claims not in the fact: {more}"
    lost = [w for w in LIMITS if w in fact.lower() and w not in low and not (w in ("co-built", "co-led", "team") and re.search(r"\bco-|\bteam|\bwith (two|three|four|colleagues)", low))]
    return f"it must keep: {lost}" if lost else None


def reworded(pick):
    return {x["id"]: " ".join(x["text"].split()) for x in pick.get("wording") or [] if x["text"].strip()}


def wording_problems(p, pick):
    """id -> what is wrong, for each reworded fact and the summary."""
    have, out = facts(p), {}
    for i, text in reworded(pick).items():
        if i not in have:
            out[i] = "not a fact id"
            continue
        row = None if i[0] == "a" else p["experience" if i[0] == "e" else "projects"][int(i[1:].split(".")[0])]
        bad = drift(text, have[i], " ".join(str(row.get(k) or "") for k in ("name", "tagline", "title", "company")) if row else "")
        if bad:
            out[i] = bad
    if (pick.get("summary") or "").strip():
        every = json.dumps([list(have.values()), p.get("summary"), p.get("headline"), headlines(p), skills(p), p.get("education"), [{k: x.get(k) for k in ("title", "company", "name", "tagline")}
                            for x in p.get("experience", []) + p.get("projects", [])]], ensure_ascii=False)
        bad, low = drift(pick["summary"], every, longest=50), pick["summary"].lower()
        if bad and bad.startswith("it must keep"):               # limits belong to single facts: apply those whose own numbers are used
            bad = next((f"it must keep: {w}" for f in have.values() for w in LIMITS if w in f.lower() and w not in low and not (w == "team" and "co-" in low)
                        and figures(pick["summary"]) & figures(f) - figures(" ".join(x for x in have.values() if x != f))), None)
        if bad:
            out["summary"] = bad
    return out


def check(p, pick):
    bad = [x for x in pick["facts"] if x not in facts(p)] + [x for x in pick["skills"] if x not in skills(p)]
    if bad:
        raise s.Refused(f"resume uses things that are not in the profile: {bad}")
    if pick["headline"] not in headlines(p):
        raise s.Refused(f"resume headline must be one of {headlines(p)}")
    if len(set(pick["facts"])) < 3:
        raise s.Refused("resume needs at least 3 facts")
    bad = wording_problems(p, pick)
    if bad:
        raise s.Refused("reworded lines say more than the profile: " + "; ".join(f"{k}: {v}" for k, v in bad.items()))


def master(p):
    """Everything except items marked optional, which are only for jobs that need them."""
    rows = [(f"{t}{i}.{k}", x.get("optional") or f.get("optional")) for t, xs in (("e", p.get("experience", [])), ("p", p.get("projects", [])))
            for i, x in enumerate(xs) for k, f in enumerate(x["highlights"])]
    skip = {i for i, no in rows if no}
    extra = {x for g in p.get("skills", {}).values() if g.get("optional") for x in g["items"]}
    return {"headline": p["headline"], "facts": [i for i in facts(p) if i not in skip], "skills": [x for x in skills(p) if x not in extra]}


def when(v):
    m = re.fullmatch(r"(\d{4})-(\d\d)", str(v))
    return f'{"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[int(m[2]) - 1]} {m[1]}' if m else str(v)


def tex(v):
    """Plain text -> safe LaTeX. Nothing in the profile can run as a LaTeX command."""
    table = {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "₹": "Rs ", **{c: "\\" + c for c in "{}$&#_%"}}
    return "".join(table.get(c, c) for c in str(v)).replace(" | ", r" \textbar{} ")


def strong(f, text=None):
    out = tex(text or f["text"])
    for phrase in f.get("bold", []):
        out = out.replace(tex(phrase), r"\textbf{" + tex(phrase) + "}", 1)
    return out


def link(u, label=None):
    return r"\href{" + tex(u) + "}{" + tex(label or re.sub(r"^https?://(www[.])?", "", u).rstrip("/")) + "}"


def short_link(u):
    """Short clickable name for a project link; underlined so people see it is a link."""
    host = re.sub(r"^https?://(www[.])?", "", u).split("/")[0]
    name = {"github.com": "GitHub", "gitlab.com": "GitLab", "pypi.org": "PyPI", "npmjs.com": "npm", "huggingface.co": "Hugging Face"}.get(host, "Live demo")
    return r"\href{" + tex(u) + r"}{\underline{\smash{" + name + "}}}"


def source(p, pick, chosen):
    """The whole .tex file: max-resume's preamble (the look) plus this person's chosen facts."""
    rows = {**{f"e{i}": x["highlights"] for i, x in enumerate(p.get("experience", []))},
            **{f"p{i}": x["highlights"] for i, x in enumerate(p.get("projects", []))}, "a": p.get("achievements", [])}
    c, said = p["contact"], reworded(pick)

    def bullets(tag):
        got = [strong(rows[tag][int(x.split(".")[1])], said.get(x)) for x in chosen if x.split(".")[0] == tag]
        return "\\begin{itemize}\n" + "".join(f"    \\item {x}\n" for x in got) + "\\end{itemize}\n\\vspace{2pt}\n" if got else "\\vspace{2pt}\n"

    def heading(a, b, right):
        return f"\\resumeHeading{{{tex(a)}}}{{{b}}}{{{right}}}\n"

    out = [r"\begin{document}", r"\resumeBody", r"\begin{center}", f"    \\resumeName{{{tex(p['name'])}}}\\\\[3pt]", f"    \\textbf{{{tex(pick['headline'])}}}\\\\[3pt]", r"    \small"]
    line = [tex(p["location"])] if p.get("location") else []
    line += [link("tel:" + c["phone"].replace(" ", ""), c["phone"])] if c.get("phone") else []
    line += [link("mailto:" + c["email"], c["email"])] if c.get("email") else []
    out += ["    " + r" \sep ".join(line) + r"\\[1.5pt]", "    " + r" \sep ".join(link(c[k]) for k in ("linkedin", "github", "huggingface", "website") if c.get(k)),
            r"\end{center}", r"\vspace{-9pt}", "", r"\section{Summary}", tex((pick.get("summary") or "").strip() or p.get("summary") or p["jobSearch"]["pitch"]), "", r"\section{Experience}"]
    for i, x in enumerate(p.get("experience", [])):
        title = x["title"] + (" (contract)" if x.get("employmentType") == "contract" and "Assistant" not in x["title"] else "")
        firm = tex(x["company"] + (f' (formerly {x["formerName"]})' if x.get("formerName") else ""))
        out.append(heading(title, firm, f'{when(x["startDate"])} -- {when(x["endDate"])}') + bullets(f"e{i}"))
    order = list(dict.fromkeys(x.split(".")[0] for x in chosen if x[0] == "p"))
    if order:
        out.append(r"\section{Projects}")
    for tag in order:
        x = p["projects"][int(tag[1:])]
        out.append(heading(x["name"], tex(x.get("tagline", "")), r" \sep ".join(short_link(u) for u in list(x.get("links", {}).values())[:2] if u)) + bullets(tag))
    out.append(r"\section{Skills}")
    groups = [(g.get("label", k.replace("_", " ").capitalize()), [x for x in pick["skills"] if x in g["items"]]) for k, g in p.get("skills", {}).items()]
    for label, items in sorted((g for g in groups if g[1]), key=lambda g: pick["skills"].index(g[1][0])):
        out.append(f"\\skillLine{{{tex(label)}}}{{{tex(', '.join(items))}}}")
    out.append("\n" + r"\section{Education}")
    for x in p.get("education", []):
        detail = tex(x["institution"]) + (r" \sep " + tex(x["grade"]) if x.get("grade") else "")
        out.append(heading(f'{x["degree"]} {"in " if x["degree"].startswith("Master") else ""}{x["field"]}', detail, tex(x["year"])) + r"\vspace{1pt}")
    if any(x[0] == "a" for x in chosen):
        out.append("\n" + r"\section{Achievements}" + "\n" + bullets("a"))
    if p.get("certifications"):
        out.append(r"\vspace{2pt}" + "\n" + r"\skillLine{Certifications}{" + ", ".join(tex(f'{x["name"]} ({x["issuer"]})') for x in p["certifications"]) + "}")
    look = (BASE / "max-resume/assets/resume_template.tex").read_text(encoding="utf-8").split(r"\begin{document}")[0]
    look = "\n".join(x for x in look.splitlines() if not x.startswith("% "))
    return look.strip() + "\n\n" + "\n".join(out) + "\n\n" + r"\end{document}" + "\n"


def compiler():
    return next((str(x) for x in [*(p / "tools/tectonic" / n for p in (s.CODE, s.ROOT) for n in ("tectonic.exe", "tectonic")), shutil.which("tectonic")] if x and Path(x).is_file()), None)


def pdf_reader():
    return importlib.util.find_spec("pypdf") is not None


def need():
    """Stop early, with the fix, when something a resume needs is not installed."""
    if not pdf_reader():
        raise s.Refused("the Python package pypdf is missing. Run: python -m pip install pypdf   (or python job-hunt/scripts/setup.py install)")


def backup(path):
    """The same design without LaTeX, drawn by max-resume/scripts/backup_pdf.py."""
    folder = str(BASE / "max-resume/scripts")
    if folder not in sys.path:
        sys.path.append(folder)
    import backup_pdf
    try:
        backup_pdf.draw(path)
    except (backup_pdf.CannotDraw, OSError) as e:
        raise s.Refused(f"the resume could not be drawn: {e}")


def compile_tex(path):
    """LaTeX when it is installed and works, otherwise the built-in way. --untrusted turns off shell commands."""
    exe = compiler()
    if not exe:
        return backup(path)
    for extra in (["--only-cached"], []):                # offline when possible; the first ever run downloads LaTeX packages
        r = subprocess.run([exe, "-X", "compile", "--untrusted", *extra, str(path)], capture_output=True, timeout=150)
        log = r.stderr.decode("utf-8", "replace")
        if r.returncode == 0:
            break
    else:
        try:
            return backup(path)
        except s.Refused:
            raise s.Refused("LaTeX failed: " + "; ".join(x for x in log.splitlines() if x.startswith("error"))[:300])
    if "could not represent" in log.lower():
        raise s.Refused("the resume has a character the font cannot print")


def write(p, pick, pdf):
    """Make pdf (and its .tex) on one page. Drops facts from the end until it fits; returns what was dropped."""
    need()
    from pypdf import PdfReader
    check(p, pick)
    chosen, dropped, path = list(dict.fromkeys(pick["facts"])), [], pdf.with_suffix(".tex")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    while True:
        text = source(p, pick, chosen)
        hidden = [x for x in p.get("rules", {}).get("forbiddenTerms", []) if re.search(rf"(?<!\w){re.escape(x)}(?!\w)", text, re.I)]
        if hidden:
            raise s.Refused(f"the resume mentions something private: {hidden}")
        path.write_text(text, encoding="utf-8", newline="\n")
        compile_tex(path)
        if len(PdfReader(str(pdf)).pages) == 1:
            return dropped
        if len(chosen) <= 3:
            raise s.Refused("resume does not fit on one page")
        dropped.append(chosen.pop())


def letter(p, text, pdf):
    """A one-page cover letter in the same style as the resume."""
    need()
    from pypdf import PdfReader
    c = p["contact"]
    paragraphs = "\n\n\\vspace{6pt}\n".join(r"\noindent " + tex(" ".join(x.split())) for x in re.split(r"\n\s*\n", text.strip()))
    look = (BASE / "max-resume/assets/resume_template.tex").read_text(encoding="utf-8").split(r"\begin{document}")[0]
    body = [r"\begin{document}", r"\resumeBody", r"\noindent\resumeName{" + tex(p["name"]) + r"}\\[4pt]",
            r"{\small " + r" \sep ".join([link(x) if x.startswith("http") else tex(x) for x in (c.get("phone"), c.get("email"), c.get("linkedin")) if x]) + "}",
            r"\par\vspace{18pt}", paragraphs, r"\end{document}"]
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.with_suffix(".tex").write_text(look + "\n".join(body) + "\n", encoding="utf-8", newline="\n")
    compile_tex(pdf.with_suffix(".tex"))
    if len(PdfReader(str(pdf)).pages) != 1:
        raise s.Refused("the cover letter does not fit on one page")


def build(person, pick, folder):
    p = s.profile(person)
    pdf = s.DATA / person / "jobs" / folder / (re.sub(r"[^A-Za-z]+", "-", p["name"]).strip("-") + "-Resume.pdf")
    write(p, pick, pdf)
    return pdf.relative_to(s.ROOT).as_posix()


if __name__ == "__main__":
    try:
        who = s.profile(s.check_person(sys.argv[1])) if len(sys.argv) in (2, 3) else sys.exit(__doc__)
        if len(sys.argv) == 3:
            plan = Path(sys.argv[2])
            choice = {"summary": "", "wording": [], **json.loads(plan.read_text(encoding="utf-8"))}
            target = plan.resolve().parent / (re.sub(r"[^A-Za-z]+", "-", who["name"]).strip("-") + "-Resume.pdf")
            print(target, "| left out to fit:", write(who, choice, target) or "nothing", "| reworded", len(set(reworded(choice)) & set(choice["facts"])), "of", len(choice["facts"]), "lines")
            sys.exit()
        target = s.ROOT / "resumes" / (who["name"].replace(" ", "-") + "-Master-v2.pdf")
        plan = s.read_json(s.DATA / sys.argv[1] / "master.json", {})
        print(target, "| left out to fit:", write(who, {**master(who), **plan}, target) or "nothing", "| reworded", len(reworded(plan)), "lines")
    except s.Refused as e:
        sys.exit(f"REFUSED: {e}")
