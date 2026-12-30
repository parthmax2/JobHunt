"""Guided setup.
  python setup.py start              guided setup in your own terminal
  python setup.py update             get the newest version
  python setup.py                    shows what is ready and what to do next
  python setup.py install [folder]   gets everything needed: the whole project, pypdf and the resume compiler
  python setup.py new <name> "<Full Name>"   adds a person with an empty profile; no questions, no passwords
  python setup.py person <name>      adds a person, or finishes an unfinished one (asks questions here)
  python setup.py person <name> telegram|email    only that part
  python setup.py autostart on|off   start the bot and dashboard when you log in to Windows
  python setup.py check              looks for private details in the files git would publish (runs before each commit)
  python setup.py share              makes a clean copy for other people in share/, without your data
Passwords are typed here, hidden, and saved only in private/config.json. Never paste them into a chat."""
import filecmp, getpass, http.client, importlib, io, json, os, re, secrets, shutil, smtplib, subprocess, sys, tempfile, time, urllib.request, zipfile
from datetime import timedelta
from pathlib import Path
import form_fill, resume, run, store as s

CONFIG = {"telegram_token": "", "test_mode": True, "daily_new_emails": 10, "daily_connects": 10, "undo_seconds": 60,
          "morning_hour": 9, "evening_hour": 20, "people": {}}
REPO = "https://github.com/parthmax2/JobHunt"
PUBLIC_API = "https://api.github.com/repos/" + REPO.split("github.com/")[1]
TOKEN = r"\d+:[\w-]{30,}"
PROFILE = "Use max-resume to build the profile for {} from my resume."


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
    import worker
    running, other = run.ask("status") is not None, run.elsewhere()
    rows = [("Telegram bot token", bool(re.fullmatch(TOKEN, c.get("telegram_token", ""))), f"{scripts}setup.py person <name>"),
            ("Resume PDFs", resume.pdf_reader(), f"{scripts}setup.py install"),
            ("LaTeX for resumes (optional, the built-in maker gives the same design)", bool(resume.compiler()), f"{scripts}setup.py install"),
            ("Form filler", form_fill.ready(), f"{scripts}setup.py install"),
            ("Reads shared job posts (Codex)", worker.signed_in(), "install the Codex extension in VS Code and sign in"),
            ("Starts when you log in", starts_here(), f"{scripts}setup.py autostart on"),
            ("Running now", running and not other,
             f"another copy is running from {other}. Stop it with {scripts}run.py stop, then start this one with {scripts}run.py" if other else f"{scripts}run.py start")]
    for p in s.people():
        me, prof = c.get("people", {}).get(p, {}), s.profile(p)
        rows += [(f"{p}: profile has work and proof", bool((prof.get("experience") or prof.get("projects")) and prof.get("skills")),
                  f'tell Claude or Codex: "{PROFILE.format(p)}"'),
                 (f"{p}: Telegram", bool(me.get("telegram_id")), f"{scripts}setup.py person {p} telegram"),
                 (f"{p}: email", bool((me.get("email") or {}).get("app_password")), f"{scripts}setup.py person {p} email")]
    return rows


def ask(question, now="", check=None):
    while True:
        got = input(f"{question}{f' [{now}]' if now else ''}: ").strip() or now
        if not got or not check or re.fullmatch(check, got):
            return got
        print("  That doesn't look right. Try again, or press Enter to leave it.")


def good_name(slug):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,30}", slug):
        sys.exit("Use a short lowercase name, such as: asha")


def new(slug, name):
    """An empty profile, so work can start in a chat. Telegram and Gmail are added later by the person, with: person <name>"""
    good_name(slug)
    if slug in s.people():
        raise s.Refused(f"{slug} already exists")
    with s.lock():
        s.write_json(s.DATA / slug / "profile.json", blank(name.strip(), {}, {"pitch": ""}))
    return f"Added {slug}. The profile is empty: build it with max-resume from their resume."


def secret(question, rule):
    """A hidden answer. Ctrl+V doesn't paste in some Windows terminals, so then it is read from the clipboard."""
    for _ in range(3):
        got = getpass.getpass(f"{question} (hidden; right-click or Ctrl+V to paste, Enter to leave): ")
        if "\x16" in got and os.name == "nt":
            got = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], capture_output=True, text=True, errors="replace").stdout
        got = re.sub(r"\s", "", got)
        if not got or re.fullmatch(rule, got):
            print(f"  Got {len(got)} characters." if got else "  Left as it is.")
            return got
        print(f"  That has {len(got)} characters and doesn't look right. Copy it again.")
    return ""


def telegram(slug):
    """One link to tap instead of copying a number."""
    token = s.config().get("telegram_token", "")
    if not re.fullmatch(TOKEN, token):
        print("\nTelegram: open @BotFather, send /newbot, and copy the token it gives you.")
        token = secret("Bot token", TOKEN)
        if not token:
            return print("  Telegram left for later.")
        save_config(lambda c: c.update(telegram_token=token))
    try:
        name = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=20))["result"]["username"]
    except (OSError, ValueError, KeyError):                  # never show the address: it holds the token
        return print("  Telegram didn't accept that token, or there is no internet. Run this again to retry; to replace the token, clear telegram_token in private/config.json.")
    code = secrets.token_urlsafe(12)
    save_config(lambda c: (c.update(link={"code": code, "person": slug, "until": s.stamp(s.now() + timedelta(minutes=15))}), c["people"].setdefault(slug, {}).pop("telegram_id", None)))
    print(run.background())
    print(f"\nOn your phone or computer, open this link and press Start:\n  https://t.me/{name}?start={code}\nWaiting for you (up to 3 minutes)...", flush=True)
    for _ in range(90):
        if s.config().get("people", {}).get(slug, {}).get("telegram_id"):
            return print("  Connected.")
        time.sleep(2)
    print(f"  Not connected yet. The link works for 15 minutes; check with: python job-hunt/scripts/setup.py")


def gmail(slug, usual):
    old = dict((s.config().get("people", {}).get(slug, {}).get("email")) or {})
    if old.get("app_password"):
        print(f"\nGmail: {old['address']} is already set up. Press Enter twice to keep it.")
    else:
        print("\nGmail: turn on 2-Step Verification, then make an app password at https://myaccount.google.com/apppasswords\nMake it while signed in to the same Gmail address you give here.")
    address = ask("Gmail address to send from", old.get("address") or usual or "", r"[^@\s]+@[^@\s]+\.\w+")
    for _ in range(3):
        word = secret(f"App password for {address}", r"[A-Za-z]{16}")
        if not word:
            return
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as box:
                box.login(address, word)
            save_config(lambda c: c["people"].setdefault(slug, {}).update(email={**old, "address": address, "app_password": word}))
            return print("  Gmail accepted it.")
        except smtplib.SMTPAuthenticationError:
            print(f"  Gmail refused it for {address}, so it was not saved. Usual reasons: the password was made in another Google account, or it is your normal password. Try again.")
        except OSError:
            return print("  Couldn't reach Gmail, so it was not saved. Try again later.")


def person(slug, only=None, guided=False):
    if only:
        s.check_person(slug)
        telegram(slug) if only == "telegram" else gmail(slug, s.profile(slug).get("contact", {}).get("email"))
        return show(slug)
    good_name(slug)
    path, new = s.DATA / slug / "profile.json", slug not in s.people()
    old = s.read_json(path, blank("", {}, {}))
    print("Press Enter to skip a question. You can add it later.\n" if guided else "Press Enter to keep what is in brackets, or to leave something for later.\n")
    c, js = old.setdefault("contact", {}), old.setdefault("jobSearch", {})
    me = s.config().get("people", {}).get(slug, {})
    answers = me.get("startAnswers", {})
    def question(text, current="", rule=None):
        if not guided:
            return ask(text, current, rule)
        if current or text in answers:
            return current or answers[text]
        answers[text] = ask(text, "", rule)
        save_config(lambda cfg: cfg["people"].setdefault(slug, {}).update(startAnswers=answers))
        return answers[text]
    js.setdefault("pitch", "")
    old["name"] = question("Full name", old.get("name", "")) or slug.title()
    for key, text, rule in (("email", "Email", r"[^@\s]+@[^@\s]+\.\w+"), ("phone", "Phone", r"[+\d][\d\s()-]{6,}"),
                            ("linkedin", "LinkedIn link", r"https://\S+"), ("github", "GitHub link", r"https://\S+")) if not guided else ():       # the resume has these
        c[key] = question(text, c.get(key) or "", rule)
    if new or guided:
        if not guided:
            js["currentCity"] = old["location"] = question("City you live in", js.get("currentCity") or old.get("location", ""))
        for key, text in (("targetRoles", "Jobs you want (example: Data Analyst, BI Developer)"), ("locations", "Where you'd work (example: Pune, Remote)")):
            if not js.get(key):
                js[key] = [x.strip() for x in question(text).split(",") if x.strip()]
        js["noticePeriod"] = question("Notice period (example: 30 days)", js.get("noticePeriod", ""))
        js["minimumSalary"] = question("Lowest pay you'd accept (kept private)", js.get("minimumSalary", ""))
        boss = question("Current employer, so they are never contacted")
        if boss:
            s.add_dnc("company", boss, f"current employer of {slug}")
    with s.lock():
        s.write_json(path, old)
    if guided:
        def finished(cfg):
            entry = cfg["people"].setdefault(slug, {})
            entry.pop("startAnswers", None)
            entry["startProfileDone"] = True
        save_config(finished)
        return
    save_config(lambda cfg: cfg["people"].setdefault(slug, {}))
    if not s.config()["people"][slug].get("telegram_id"):
        telegram(slug)
    if not (s.config()["people"][slug].get("email") or {}).get("app_password"):
        gmail(slug, c.get("email"))
    print("\nSaved.")
    show(slug)


def show(only=None):
    for what, ok, step in state():
        if not only or what.startswith(only + ":"):
            print(f'{"[ok]  " if ok else "[todo]"} {what}' + ("" if ok else f"\n         -> {step}"))


def start():
    if not sys.stdin or not sys.stdin.isatty():
        return print("In your own terminal, run: python job-hunt/scripts/setup.py start")
    if not s.READY:
        return install(then="start")
    print("Getting JobHunt ready. The first time can take a few minutes.", flush=True)
    if install(quiet=True):
        raise s.Refused("setup is unfinished. Follow the message above, then run setup.py start again.")
    step = lambda n, text: print(f"\n--- Step {n} of 4: {text} ---")
    step(1, "About you")
    slug, name = who()
    me, prof = s.config().get("people", {}).get(slug, {}), s.profile(slug) if slug in s.people() else {}
    built = lambda: any(s.profile(slug).get(k) for k in ("experience", "projects"))
    if prof and (me.get("startProfileDone") or built()):
        print(f"Welcome back, {(prof.get('name') or slug).split()[0]}. Your details are already saved.")
    else:
        if not prof:
            new(slug, name)
        person(slug, guided=True)
    def want(n, label, why, done):
        step(n, label)
        if done:
            return print("Already done.")
        return input(f"{why}\nDo this now? y = yes, Enter = later: ").strip().lower() in ("y", "yes")
    if want(2, "Telegram", "Lets you check and approve everything from your phone.", me.get("telegram_id")):
        telegram(slug)
    if want(3, "Gmail", "Sends the emails you approve and spots replies. Needs a Google app password.", (me.get("email") or {}).get("app_password")):
        gmail(slug, s.profile(slug).get("contact", {}).get("email"))
    if os.name == "nt" and want(4, "Start with Windows", "Starts JobHunt by itself when you log in.", starts_here()):
        autostart(True)
    print("\nStarting JobHunt...\n" + run.background())
    me = s.config().get("people", {}).get(slug, {})
    later = [text for text, done in (("Telegram", me.get("telegram_id")), ("Gmail", (me.get("email") or {}).get("app_password")), ("Start with Windows", os.name != "nt" or starts_here())) if not done]
    print("\nAll set." + (f" Left for later: {', '.join(later)}. Run this command again any time to add them." if later else ""))
    print("\nWhat to do next: open this folder in Claude Code or Codex" + (f" and say:\n  Run the daily job hunt for {slug}." if built() else f", give it your resume and say:\n  {PROFILE.format(slug)}"))


def who():
    """(short name, full name). A known person is recognised; someone else with the same first name gets their own short name."""
    while True:
        name = " ".join(input("Your full name: ").split())
        slug = re.sub(r"[^a-z]", "", (name.split() or [""])[0].lower())
        if name and not re.fullmatch(r"[a-z]{2,30}", slug):
            slug = input("A short name in English letters, such as asha: ").strip().lower()
        while slug in s.people():
            known = s.profile(slug).get("name") or slug
            if s.plain(name) in (s.plain(known), s.plain(slug)) or input(f"{known} is already set up here. Is that you? y = yes, Enter = no: ").strip().lower() in ("y", "yes"):
                return slug, known
            slug = input("Choose another short name for yourself, such as asha2: ").strip().lower()
        if re.fullmatch(r"[a-z][a-z0-9_-]{1,30}", slug):
            return slug, name
        print("  That doesn't look right. Try again.")


# ---------- install ----------
def fetch(target, archive=False):
    """The whole project from GitHub, with git when there is git."""
    if not archive and shutil.which("git"):
        if subprocess.run(["git", "clone", "--quiet", "--depth", "1", REPO + ".git", str(target)]).returncode:
            raise s.Refused("could not download the project. Check the internet connection, or allow network access if a sandbox blocks it")
        return
    try:
        version = latest()
        raw = urllib.request.urlopen("https://codeload.github.com/" + REPO.split("github.com/")[1] + "/zip/" + version, timeout=120).read()
    except (OSError, KeyError, TypeError, ValueError) as e:
        raise s.Refused(f"could not download the project ({type(e).__name__}). Check the internet connection, or allow network access if a sandbox blocks it")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        roots = {name.split("/")[0] for name in z.namelist()}
        if len(roots) != 1 or not re.fullmatch(r"[\w-]+", top := roots.pop()):
            raise s.Refused("the download is incomplete. Try again later.")
        tmp = target.with_name(target.name + ".part")
        z.extractall(tmp)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.rmdir()                                  # only ever an empty folder, checked by the caller
    shutil.move(str(tmp / top), str(target))
    tmp.rmdir()
    if not archive and s.is_project(target):
        s.write_json(target / ".jobhunt-version", version)
    return version


def bring(here, target):
    """Copy the people from an older setup in the folder above. The old folder is never changed, and nobody here is overwritten."""
    old, now = here / "data", target / "data"
    if here == target or not old.is_dir() or not any(old.glob("*/profile.json")) or any(now.glob("*/profile.json")):
        return
    shutil.copytree(old, now, dirs_exist_ok=True)
    print(f"Copied the people already in {old}. The old folder is unchanged, but use {target} from now on.", flush=True)


def signpost(here, target):
    """People often keep chatting in the folder above the project, so leave a note there for the AI. Never changes a file that exists."""
    if target.parent != here or here == Path.home():
        return
    note = (f"# JobHunt is in `{target.name}/`\n\nFor anything about jobs, resumes (including making a resume PDF), applications or outreach, "
            f"read `{target.name}/AGENTS.md` first and work inside `{target.name}/`. "
            f"Older job search scripts or data next to it (such as `jh.py`, `feeds.py`, `makepack.py`, `data/`) are out of date: don't use them.\n")
    for name, text in (("AGENTS.md", note), ("CLAUDE.md", "@AGENTS.md\n")):
        if not (here / name).exists():
            (here / name).write_text(text, encoding="utf-8")


def install(folder=None, then="install", quiet=False):
    """Safe to run again. A skill folder on its own first gets the whole project, then that copy finishes the work."""
    if not s.READY:
        here = Path.cwd()
        target = Path(folder or here / "JobHunt").resolve()
        if target.is_dir() and any(target.iterdir()):
            raise s.Refused(f"{target} already has other files in it. Choose a new folder: setup.py install <folder>")
        print(f"Only the skill folder is here. Getting the whole project into {target}", flush=True)
        fetch(target)
        if not s.is_project(target):
            raise s.Refused(f"the download in {target} is not complete")
        bring(here, target)
        signpost(here, target)
        try:
            s.POINTER.write_text(str(target), encoding="utf-8")
        except OSError:
            print(f"Could not save the location in {s.POINTER}. Always work inside {target}.", flush=True)
        return subprocess.run([sys.executable, str(target / "job-hunt/scripts/setup.py"), then], cwd=target).returncode
    if not os.environ.get("JOBHUNT_HOME") and s.is_project(s.ROOT):      # the project was cloned into a folder that is already in use
        above = s.ROOT.parent
        if any((above / "data").glob("*/profile.json")):
            bring(above, s.ROOT)
            signpost(above, s.ROOT)
    if not resume.pdf_reader():
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "pypdf"])
        importlib.invalidate_caches()
    build = [sys.executable, str(resume.BASE / "max-resume/scripts/build_pdf.py")]
    if not resume.compiler():
        subprocess.run([*build, "--install-engine", str(s.ROOT / "tools/tectonic")])
    if not form_fill.ready():
        print("Getting the form filler and its browser (about 150 MB)", flush=True)
        form_fill.install()
    ok = resume.pdf_reader()
    if resume.compiler():                                               # the first build downloads fonts and packages; later ones work offline
        print("Building a test page. The first time can take a few minutes.", flush=True)
        tmp = s.ROOT / "tools/test-page"
        tmp.mkdir(parents=True, exist_ok=True)
        shutil.copy(resume.BASE / "max-resume/assets/resume_template.tex", tmp / "test.tex")
        r = subprocess.run([*build, str(tmp / "test.tex"), "--max-pages", "9", "--search-dir", str(Path(resume.compiler()).parent), "--no-backup"], capture_output=True, text=True, errors="replace")
        if r.returncode:
            print("LaTeX doesn't work here yet, so resumes will use the built-in maker, which gives the same design:\n" + (r.stdout + r.stderr)[-600:], flush=True)
    if quiet and ok:
        return 0
    print()
    show()
    print(f"\nProject folder: {s.ROOT}\nOpen this folder in Claude Code or Codex from now on." if ok else "\nNOT FINISHED: resumes can't be made yet. See the messages above, then run this again.")
    return 0 if ok else 1


# ---------- update ----------
def latest():
    with urllib.request.urlopen(PUBLIC_API + "/commits/main", timeout=4) as reply:
        version = json.load(reply)["sha"]
    if not isinstance(version, str) or not re.fullmatch("[0-9a-f]{40}", version):
        raise ValueError("missing version")
    return version


def newer():
    """Ask about version numbers only. GitHub must confirm that main is ahead of this copy."""
    try:
        if (s.ROOT / ".git").exists():
            installed = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=s.ROOT, capture_output=True,
                                       check=True, timeout=2).stdout.decode("ascii").strip()
        else:
            installed = s.read_json(s.ROOT / ".jobhunt-version", "")
        if not re.fullmatch("[0-9a-f]{40}", installed):
            return
        version = latest()
        if installed == version:
            return
        with urllib.request.urlopen(f"{PUBLIC_API}/compare/{installed}...{version}?per_page=1", timeout=4) as reply:
            if json.load(reply)["status"] == "ahead":
                return version
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return


def update_zip():
    tops = {"job-hunt", "max-resume", "docs", "site", ".github", ".gitattributes", ".gitignore", "AGENTS.md",
            "CITATION.cff", "CLAUDE.md", "LICENSE", "llms.txt", "README.md", "skills.sh.json"}
    share = s.ROOT / "share"
    if share.resolve() != share:
        raise s.Refused("the backup folder points somewhere else. Check the share folder and try again.")
    backup = share / f"before-update-{s.now():%Y-%m-%d-%H%M%S-%f}"
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "JobHunt"
        version = fetch(source, archive=True)
        if not s.is_project(source):
            raise s.Refused("the download is incomplete. Your files are unchanged. Try again later.")
        changes = []
        for src in source.rglob("*"):
            rel = src.relative_to(source)
            if rel.parts[0] not in tops or not src.is_file() or ".env" in (p.lower() for p in rel.parts):
                continue
            dst = s.ROOT / rel
            if dst.resolve() != dst or dst.exists() and not dst.is_file():
                raise s.Refused(f"cannot safely replace {rel}. Your files are unchanged. Check that path first.")
            if not dst.exists() or not filecmp.cmp(src, dst, shallow=False):
                changes.append(rel)
        for rel in changes:
            if (s.ROOT / rel).exists():
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s.ROOT / rel, backup / rel)
        if backup.exists():
            print(f"Earlier files are in {backup}. To undo a replacement, copy its earlier file back.")
        if changes:
            s.write_json(s.ROOT / ".jobhunt-update-pending", True)
        for rel in changes:
            dst = s.ROOT / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as tmp:
                staged = Path(tmp.name)
            try:
                shutil.copy2(source / rel, staged)
                staged.replace(dst)
            finally:
                staged.unlink(missing_ok=True)
        s.write_json(s.ROOT / ".jobhunt-version", version)
        return bool(changes)


def update():
    stage = "Checking for an update"
    pending = s.ROOT / ".jobhunt-update-pending"
    try:
        running = (run.ask("where") or {}).get("root") == str(s.ROOT)
        if (s.ROOT / ".git").exists():
            def git(*args):
                return subprocess.run(["git", *args], cwd=s.ROOT, capture_output=True, check=True).stdout
            try:
                dirty = git("status", "--porcelain", "--untracked-files=no").decode("utf-8", "replace").strip("\r\n")
            except FileNotFoundError:
                raise s.Refused("this copy needs Git to update. Install Git for Windows, then run setup.py update again. Your files are unchanged.") from None
            if dirty:
                raise s.Refused("these files have edits. Save your changes in git or set them aside, then try again. Nothing was updated.\n" + dirty)
            before = git("rev-parse", "HEAD")
            stage = "Git could not finish the update. Check git status and your connection"
            git("pull", "--ff-only")
            changed = before != git("rev-parse", "HEAD")
        else:
            stage = "The file update did not finish. Earlier copies of replaced files are under share"
            changed = update_zip()
        if not changed and not pending.exists():
            return print("Already up to date.")
        stage = "The files are updated. To finish setup and restart this copy if needed, run python job-hunt/scripts/setup.py update again"
        s.write_json(pending, True)
        subprocess.run([sys.executable, str(s.ROOT / "job-hunt/scripts/setup.py"), "install"], cwd=s.ROOT, check=True,
                       env={**os.environ, "JOBHUNT_HOME": str(s.ROOT)})  # don't import people from a folder above during an update
        if running and (run.ask("where") or {}).get("root") == str(s.ROOT):
            stage = "The files are updated. Check the running program with python job-hunt/scripts/run.py status"
            if run.ask("stop") is None:
                raise s.Refused(stage)
            for _ in range(30):
                if not run.ask("where"):
                    break
                time.sleep(0.1)
            if run.ask("where"):
                raise s.Refused(stage)
            result = run.background()
            if not result.startswith("Dashboard:"):
                raise s.Refused("The files are updated. " + result)
            print(result)
        pending.unlink()
        print("Updated.")
    except (OSError, http.client.HTTPException, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
        raise s.Refused(f"{stage}. Try again when ready. ({type(e).__name__})") from None


# ---------- start at login ----------
def shortcut():
    return Path(os.environ.get("APPDATA", str(s.PRIVATE))) / "Microsoft/Windows/Start Menu/Programs/Startup/job-hunt.vbs"


def starts_here():
    """True when the login shortcut starts this copy, not one in another folder."""
    try:
        return str(Path(__file__).resolve().with_name("run.py")).lower() in shortcut().read_text(encoding="utf-16").lower()
    except (OSError, UnicodeError):
        return False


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
- Fill a job form: run exactly `python job-hunt/scripts/form_fill.py open <person> <link>` and tell the person what it says is left. Never write your own browser code for this, and never answer the leftover questions for them.

People are the folders in `data/`. If it's unclear who a request is for, ask. New person: `python job-hunt/scripts/setup.py new <name> "<Full Name>"`. Telegram and Gmail: they run `setup.py person <name>` in their own terminal.
Before the first task in a chat, run `python job-hunt/scripts/setup.py` and fix what is missing with `setup.py install`. Never replace a missing part with your own script or design.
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
        hits += [f"{name}: {w}" for w in words if w in text and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text)]
        if re.search(r"\b\d{8,10}:[\w-]{35}\b", text):
            hits.append(f"{name}: a bot token")
    return sorted(hits)


def check():
    """Reads what git would publish: staged versions first, otherwise files on disk."""
    git = lambda *a: subprocess.run(["git", *a], cwd=s.ROOT, capture_output=True, check=True).stdout
    files, names = {}, list(filter(None, git("ls-files", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")))
    out = subprocess.run(["git", "cat-file", "--batch"], cwd=s.ROOT, input="".join(f":{n}\n" for n in names).encode(), capture_output=True, check=True).stdout
    at = 0
    for name in names:                                   # one git process for all files: starting one each took over a minute
        end = out.index(b"\n", at)
        head, at = out[at:end], end + 1
        if head.endswith(b" missing"):                   # not staged
            if (s.ROOT / name).is_file():
                files[name] = (s.ROOT / name).read_bytes()
            continue
        size = int(head.rsplit(b" ", 1)[1])
        files[name], at = out[at:at + size], at + size + 1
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
        if a[:1] == ["install"] and len(a) <= 2:
            sys.exit(install(*a[1:]))
        if a == ["start"]:
            sys.exit(start())
        if not s.READY and a:
            raise s.Refused(s.PART)
        if not s.READY:
            sys.exit("[todo] The whole project\n         -> " + s.PART)
        if not a:
            show()
        elif a == ["update"]:
            update()
        elif a[0] == "new" and len(a) == 3:
            print(new(a[1], a[2]))
        elif a[0] == "person" and (len(a) == 2 or len(a) == 3 and a[2] in ("telegram", "email")):
            person(*a[1:])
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
