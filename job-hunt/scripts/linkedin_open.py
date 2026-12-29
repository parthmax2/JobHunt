"""Opens one approved LinkedIn profile in the person's own saved Chrome profile and copies the text.

STRICT: this starts ordinary Chrome and stops there. No automation library, debugging port, extension
or script is attached, so nothing here can click, type, scroll, send or read a LinkedIn page. Keep it so.

First use, to log in by hand once:   python linkedin_open.py asha
"""
import os, subprocess, sys, time
from pathlib import Path
import store as s

GAP_SECONDS = 15


def chrome():
    for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        p = Path(os.environ.get(base, "")) / "Google/Chrome/Application/chrome.exe"
        if p.is_file():
            return str(p)
    raise s.Refused("Google Chrome was not found on this computer")


def launch(person, url):
    folder = s.PRIVATE / "chrome" / s.check_person(person)
    folder.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([chrome(), f"--user-data-dir={folder.resolve()}", "--no-first-run",
                             "--no-default-browser-check", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def copy(text):
    subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::InputEncoding=[Text.UTF8Encoding]::new($false);"
                    "$t=[Console]::In.ReadToEnd(); if($t){Set-Clipboard -Value $t}"],
                   input=text.encode("utf-8"), check=True, timeout=20)


def open_approved(person, mid):
    """One tap by the person opens one profile, and only for text they approved."""
    d = s.load(person)
    m = d["messages"].get(mid)
    if not m or m["status"] != "manual" or m["channel"] != "linkedin":
        raise s.Refused("only an approved LinkedIn message can be opened")
    c = d["contacts"][m["contact"]]
    if s.digest(m, c) != m["approved_hash"]:
        raise s.Refused("the text changed after approval; undo and approve it again")
    s.may_message(person, d, m)
    url = s.linkedin_url(c["linkedin"])
    stampfile = s.PRIVATE / "linkedin_opened.json"
    last = s.read_json(stampfile, {})
    if time.time() - last.get(person, 0) < GAP_SECONDS:
        raise s.Refused(f"wait {GAP_SECONDS} seconds between profiles")
    s.write_json(stampfile, {**last, person: time.time()})
    copy(m["body"])
    launch(person, url)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        launch(sys.argv[1], "https://www.linkedin.com/login")
        print("Log in to LinkedIn yourself in the window that opened. Chrome remembers it for next time.")
    except s.Refused as e:
        sys.exit(f"REFUSED: {e}")
