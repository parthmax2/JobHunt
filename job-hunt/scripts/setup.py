"""Guided setup.
  python setup.py                    shows what is ready and what to do next
  python setup.py person <name>      adds a person, or finishes an unfinished one (asks questions here)
  python setup.py autostart on|off   start the bot and dashboard when you log in to Windows
  python setup.py check              looks for private details in the files git would publish (runs before each commit)
  python setup.py share              makes a clean copy for other people in share/, without your data
Passwords are typed here, hidden, and saved only in private/config.json. Never paste them into a chat."""
import getpass, json, os, re, shutil, smtplib, subprocess, sys, zipfile
from pathlib import Path
import form_fill, run, store as s

CONFIG = {"telegram_token": "", "test_mode": True, "daily_new_emails": 10, "daily_connects": 10, "undo_seconds": 60,
          "morning_hour": 9, "evening_hour": 20, "people": {}}
TOKEN = r"\d+:[\w-]{30,}"


def save_config(change):
    with s.lock():
        c = {**CONFIG, **s.config()}
        change(c)
        s.write_json(s.PRIVATE / "config.json", c)


def blank(name, contact, js):
    """A new profile. Facts are added later from the person's own resume, never invented here."""
    return {"name": name, "location": js.get("currentCity", ""), "headline": "", "targetRoles": [], "contact": contact, "jobSearch": js, "summary": "",
            "rules": {"forbiddenTerms": [], "notes": []}, "experience": [], "projects": [], "skills": {}, "education": [], "certifications": [], "openQuestions": []}


def state():
    """[(what, ready, next step)]. Yes or no only: no secret is ever shown."""
    c, scripts = s.config(), "python job-hunt/scripts/"
    try:
        import worker
        worker.codex()
        codex = True
    except (s.Refused, OSError):
        codex = False
    rows = [("Telegram bot token", bool(re.fullmatch(TOKEN, c.get("telegram_token", ""))), f"{scripts}setup.py person <name>"),
            ("Resume compiler", (s.ROOT / "tools/tectonic/tectonic.exe").is_file() or bool(shutil.which("tectonic")), "see Resume compiler in job-hunt/SETUP.md"),
            ("Form filler", form_fill.ready(), "see Form filler in job-hunt/SETUP.md"),
            ("Reads shared job posts (Codex)", codex, "install the Codex extension in VS Code and sign in"),
            ("Starts when you log in", shortcut().is_file(), f"{scripts}setup.py autostart on"),
            ("Running now", run.ask("status") is not None, f"{scripts}run.py")]
    for p in s.people():
        me, prof = c.get("people", {}).get(p, {}), s.profile(p)
        rows += [(f"{p}: profile has work and proof", bool((prof.get("experience") or prof.get("projects")) and prof.get("skills")),
                  f'tell Claude: "use max-resume to build the profile for {p} from my resume"'),
                 (f"{p}: Telegram", bool(me.get("telegram_id")), f"send /start to the bot, then {scripts}setup.py person {p}"),
                 (f"{p}: email", bool((me.get("email") or {}).get("app_password")), f"{scripts}setup.py person {p}")]
    return rows


def ask(question, now="", check=None):
    while True:
        got = input(f"{question}{f' [{now}]' if now else ''}: ").strip() or now
        if not got or not check or re.fullmatch(check, got):
            return got
        print("  That doesn't look right. Try again, or press Enter to leave it.")


def person(slug):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,30}", slug):
        sys.exit("Use a short lowercase name, such as: asha")
    path, new = s.DATA / slug / "profile.json", slug not in s.people()
    old = s.read_json(path, blank("", {}, {}))
    print("Press Enter to keep what is in brackets, or to leave something for later.\n")
    c, js = old.setdefault("contact", {}), old.setdefault("jobSearch", {})
    js.setdefault("pitch", "")
    old["name"] = ask("Full name", old.get("name", "")) or slug.title()
    for key, text, rule in (("email", "Email", r"[^@\s]+@[^@\s]+\.\w+"), ("phone", "Phone", r"[+\d][\d\s()-]{6,}"),
                            ("linkedin", "LinkedIn link", r"https://\S+"), ("github", "GitHub link", r"https://\S+")):
        c[key] = ask(text, c.get(key) or "", rule)
    if new:
        js["currentCity"] = old["location"] = ask("City you live in")
        for key, text in (("targetRoles", "Roles you want, separated by commas"), ("locations", "Where you'd work, separated by commas")):
            js[key] = [x.strip() for x in ask(text).split(",") if x.strip()]
        js["noticePeriod"] = ask("Notice period")
        js["minimumSalary"] = ask("Lowest pay you'd accept (kept private)")
        boss = ask("Current employer, so they are never contacted")
        if boss:
            s.add_dnc("company", boss, f"current employer of {slug}")
    with s.lock():
        s.write_json(path, old)
    me = s.config().get("people", {}).get(slug, {})
    mail = dict(me.get("email") or {})
    token = s.config().get("telegram_token", "")
    if not re.fullmatch(TOKEN, token):
        print("\nTelegram: open @BotFather, send /newbot, and copy the token it gives you.")
        token = getpass.getpass("Bot token (hidden): ").strip()
        token = token if re.fullmatch(TOKEN, token) else ""
    print("\nStart the bot (python job-hunt/scripts/run.py) and send it /start. It replies with a number.")
    tid = ask("That number", str(me.get("telegram_id") or ""), r"\d{5,15}")
    print("\nGmail: turn on 2-Step Verification, then make an app password at https://myaccount.google.com/apppasswords")
    word = getpass.getpass("App password (hidden, Enter to keep or leave): ").replace(" ", "")
    if word:
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as box:
                box.login(c["email"], word)
            mail = {**mail, "address": c["email"], "app_password": word}
            print("  Gmail accepted it.")
        except smtplib.SMTPAuthenticationError:
            print("  Gmail refused it, so it was not saved. Check the email address and make a new app password.")
        except OSError:
            print("  Couldn't reach Gmail, so it was not saved. Try again later.")

    def change(cfg):
        cfg["telegram_token"] = token or cfg.get("telegram_token", "")
        cfg["people"][slug] = {**me, "telegram_id": tid, "email": mail or {"address": c.get("email", ""), "app_password": ""}}
    save_config(change)
    print("\nSaved.")
    show(slug)


def show(only=None):
    for what, ok, step in state():
        if not only or what.startswith(only + ":"):
            print(f'{"[ok]  " if ok else "[todo]"} {what}' + ("" if ok else f"\n         -> {step}"))


# ---------- start at login ----------
def shortcut():
    return Path(os.environ.get("APPDATA", str(s.PRIVATE))) / "Microsoft/Windows/Start Menu/Programs/Startup/job-hunt.vbs"


def autostart(on):
    if os.name != "nt":
        sys.exit("This works on Windows only. Elsewhere, start job-hunt/scripts/run.py with your system's login items.")
    f = shortcut()
    if not on:
        f.unlink(missing_ok=True)
        return "off"
    exe = Path(sys.executable).with_name("pythonw.exe")
    target = Path(__file__).resolve().with_name("run.py")
    f.write_text(f'\' Starts the job-hunt bot and dashboard. Delete this file to switch it off.\r\n'
                 f'CreateObject("WScript.Shell").Run """{exe if exe.exists() else sys.executable}"" ""{target}""", 0, False\r\n', encoding="utf-16")
    return "on"


# ---------- clean copy ----------
RULES = """# JobHunt

Two skills live in this folder. Read the matching file before starting:
- Job search, companies, outreach, follow-ups, replies, "what should I do today": `job-hunt/SKILL.md`
- Resumes and applications: `max-resume/SKILL.md` (this copy, not an installed one). Workspace: `data/<person>/`

People are the folders in `data/`. If it's unclear who a request is for, ask. New person: `python job-hunt/scripts/setup.py person <name>`, run by them in their own terminal.
Never open, print or edit `private/`. Never send, approve or submit anything for a person. `data/` and `resumes/` are private: don't publish or commit them.
Never control or read LinkedIn with any browser tool, script or extension. People do every LinkedIn action by hand.
"""


# The author's public credit. Only these exact lines may name them; anywhere else the name is still refused.
CREDITS = ('https://github.com/parthmax2/JobHunt', '"name": "Saksham Pathak", "url": "https://github.com/parthmax2"',
           'Created by <a href="https://github.com/parthmax2">Saksham Pathak</a>', 'Created by Saksham Pathak (https://github.com/parthmax2)',
           'author: Saksham Pathak (https://github.com/parthmax2)', '<meta name="author" content="Saksham Pathak">', '"https://huggingface.co/parthmax"',
           '<a href="https://huggingface.co/parthmax">Hugging Face</a>', 'family-names: Pathak', 'given-names: Saksham', 'alias: parthmax2',
           '**Saksham Pathak** (Parthmax), Generative AI engineer working on voice AI, LLMs and agents. [GitHub](https://github.com/parthmax2) · [Hugging Face](https://huggingface.co/parthmax)')


def private_words():
    """Everything that would identify the people here or whoever they contacted."""
    words = set()
    for p in s.people():
        prof, d = s.profile(p), s.load(p)
        words |= {p, *prof.get("name", "").split(), *(t for t in prof.get("rules", {}).get("forbiddenTerms", []) if not t[:1].isdigit())}   # "2+ years" is no secret
        words |= {str(v) for v in prof.get("contact", {}).values() if v} | {str(v).rstrip("/").split("/")[-1] for v in prof.get("contact", {}).values() if v} | {x.get("company") for x in prof.get("experience", [])}
        words |= {v for c in d["contacts"].values() for v in (c["name"], c.get("email"), c.get("linkedin")) if v}
    words |= {str(v) for x in s.config().get("people", {}).values() for v in (x.get("telegram_id"), *(x.get("email") or {}).values()) if v}
    words |= {s.config().get("telegram_token")} | {e["value"] for e in s.dnc()}
    return {w.lower() for w in words if w and len(str(w)) > 3}


def find_private(files):
    """files: {path: bytes}. Returns ["path: word"] for anything that would identify someone."""
    words, hits = private_words(), []
    for name, raw in files.items():
        text = raw.decode("utf-8", "ignore")
        for line in CREDITS:
            text = text.replace(line, "")
        text = text.lower()
        hits += [f"{name}: {w}" for w in words if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text)]
        if re.search(r"\b\d{8,10}:[\w-]{35}\b", text):
            hits.append(f"{name}: a bot token")
    return sorted(hits)


def check():
    """Reads what git would publish: staged versions first, otherwise files on disk."""
    git = lambda *a: subprocess.run(["git", *a], cwd=s.ROOT, capture_output=True, check=True).stdout
    files = {}
    for name in filter(None, git("ls-files", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")):
        staged = subprocess.run(["git", "show", ":" + name], cwd=s.ROOT, capture_output=True)
        if staged.returncode == 0:
            files[name] = staged.stdout
        elif (s.ROOT / name).is_file():
            files[name] = (s.ROOT / name).read_bytes()
    bad = [n for n in files if n.split("/")[0] in ("data", "private", "resumes", "share")]
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=s.ROOT, capture_output=True, text=True).stdout
    owner = re.search(r"github\.com[/:]([\w-]+)/", url)                                   # the repo's own address is public
    own = f"{owner[1]}/".encode() if owner else None
    bad += find_private({n: b.replace(own, b"") if own else b for n, b in files.items() if n not in ("max-resume/LICENSE", "LICENSE")})     # a licence names its author
    if bad:
        raise s.Refused("private details would be published: " + "; ".join(bad[:10]))
    return len(files)


def share(folder=None):
    out = Path(folder or s.ROOT / "share") / f"job-hunt-{s.now():%Y-%m-%d}.zip"
    files = {}
    for top in ("job-hunt", "max-resume"):
        for f in (s.ROOT / top).rglob("*"):
            if f.is_file() and not {"__pycache__", ".git"} & set(f.parts) and f.suffix not in (".pyc", ".log", ".bak"):
                files[f.relative_to(s.ROOT).as_posix()] = f.read_bytes()
    files |= {"AGENTS.md": RULES.encode(), "CLAUDE.md": b"@AGENTS.md\n", ".gitignore": b"data/\nprivate/\nresumes/\nshare/\ntools/\n__pycache__/\n",
              "private/config.json": json.dumps(CONFIG, indent=2).encode()}
    hits = find_private({n: b for n, b in files.items() if n != "max-resume/LICENSE"})      # the author's own copyright line
    if hits:
        raise s.Refused("personal details found, so nothing was made: " + "; ".join(hits[:10]))
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, raw in sorted(files.items()):
            z.writestr("JobHunt/" + name, raw)
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if not a:
            show()
        elif a[0] == "person" and len(a) == 2:
            person(a[1])
        elif a[0] == "autostart" and a[1:] in (["on"], ["off"]):
            print("Start at login is", autostart(a[1] == "on"))
        elif a == ["check"]:
            print(f"Safe to commit: {check()} files checked, no private details found.")
        elif a == ["share"]:
            print("Made", share())
        else:
            sys.exit(__doc__)
    except s.Refused as e:
        sys.exit(f"REFUSED: {e}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Run it again to finish.")
