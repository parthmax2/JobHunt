"""Keeps the Telegram bot and the dashboard running, and restarts them if they stop.
  python run.py start      start both in the background and print the dashboard link
  python run.py            start both (safe to run twice: the second copy just exits)
  python run.py stop       stop both
  python run.py status
Windows login start is switched on or off with: python setup.py autostart on|off"""
import json, os, re, socket, subprocess, sys, time, urllib.request
from pathlib import Path
import store as s

WEB = int(os.environ.get("JOBHUNT_PORT") or 8765)
URL = f"http://127.0.0.1:{WEB}"
PORT, HERE = WEB + 1, Path(__file__).resolve().parent       # the port is only used to allow one copy and to ask it to stop
PARTS = ("bot.py", "dashboard.py")
HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def note(text):
    s.PRIVATE.mkdir(exist_ok=True)
    log = s.PRIVATE / "run.log"
    old = log.read_text(encoding="utf-8").splitlines()[-300:] if log.exists() else []
    log.write_text("\n".join(old + [f"{s.stamp()} {text}"]) + "\n", encoding="utf-8")


def python():
    exe = Path(sys.executable)                           # started without a window, children still need plain python
    plain = exe.with_name(exe.name.replace("pythonw", "python"))
    return str(plain if plain.exists() else exe)


def ask(word):
    """Talk to the running copy. None when there isn't one."""
    try:
        with socket.create_connection(("127.0.0.1", PORT), 2) as c:
            c.sendall(word.encode())
            c.settimeout(15)
            return json.loads(c.recv(2000) or "{}")
    except (OSError, ValueError):
        return None


def elsewhere():
    """The folder of the running copy when it isn't this one, otherwise None."""
    root = (ask("where") or {}).get("root")              # copies started before this was added don't say
    return root if root and Path(root) != s.ROOT else None


def answers():
    try:
        return urllib.request.urlopen(URL + "/", timeout=2).status == 200
    except OSError:
        return False


def where():
    """The dashboard link for this copy, or how to get one."""
    other = elsewhere()
    if other:
        return f"another copy is running from {other}, so {URL} shows that one"
    return URL if answers() else "not running. Start it: python job-hunt/scripts/run.py start"


def in_use(name):
    """True when a part should not be started now."""
    if name == "bot.py":                                 # nothing to run until Telegram is set up
        return not re.fullmatch(r"\d+:[\w-]{30,}", s.config().get("telegram_token", ""))
    return name == "dashboard.py" and answers()          # it may already run on its own, for example from a terminal


def background():
    """Start without a window and without tying up the terminal. Returns what to tell the person."""
    other = elsewhere()
    if other:
        return f"another copy is already running from {other}. Stop it first: python job-hunt/scripts/run.py stop"
    if ask("status") is None:
        detach = {"start_new_session": True} if os.name != "nt" else {}
        for flags in ((0x01000000, 0) if os.name == "nt" else (0,)):          # leave the caller's job group when that is allowed
            try:
                subprocess.Popen([python(), str(HERE / "run.py")], cwd=s.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=HIDE | flags, **detach)
                break
            except OSError:
                continue
    end = time.time() + 20
    while time.time() < end:
        if answers():
            return f"Dashboard: {URL}"
        time.sleep(0.5)
    return "It did not start from here. Run this in your own terminal and keep it open: python job-hunt/scripts/run.py"


def stop_all(jobs):
    for j in jobs.values():
        if j["run"] and j["run"].poll() is None:
            j["run"].terminate()
            j["run"].wait(10)


def main(parts=PARTS, folder=HERE):
    door = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        door.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        door.bind(("127.0.0.1", PORT))
    except OSError:
        return "already running"
    door.listen(2)
    door.settimeout(2)
    jobs = {n: {"run": None, "wait": 5, "next": 0, "since": 0} for n in parts}
    note("started")
    try:
        while True:
            for name, j in jobs.items():
                if j["run"] and j["run"].poll() is not None:
                    j["wait"] = 5 if time.time() - j["since"] > 600 else min(j["wait"] * 2, 300)      # slow down if it keeps failing
                    note(f'{name} stopped with code {j["run"].returncode}; trying again in {j["wait"]} seconds')
                    j.update(run=None, next=time.time() + j["wait"])
                if not j["run"] and time.time() >= j["next"]:
                    if in_use(name):
                        j["next"] = time.time() + 30
                        continue
                    j.update(run=subprocess.Popen([python(), "-u", str(Path(folder) / name)], cwd=s.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                  stderr=subprocess.DEVNULL, creationflags=HIDE), since=time.time())
            try:
                c, _ = door.accept()
            except TimeoutError:
                continue
            with c:
                c.settimeout(2)
                try:
                    word = c.recv(20).decode(errors="ignore")
                    if word == "stop":
                        stop_all(jobs)
                    c.sendall(json.dumps({"root": str(s.ROOT)} if word == "where" else {n: bool(j["run"] and j["run"].poll() is None) for n, j in jobs.items()}).encode())
                except OSError:
                    continue
                if word == "stop":
                    return "stopped"
    finally:
        stop_all(jobs)
        door.close()
        note("stopped")


if __name__ == "__main__":
    word = sys.argv[1] if len(sys.argv) > 1 else ""
    if word in ("stop", "status"):
        got = ask(word)
        out = "not running" if got is None else "stopped" if word == "stop" else got
    elif word == "start":
        out = background()
    else:
        out = main()
        other = elsewhere() if out == "already running" else None
        if other:
            out = f"another copy is already running from {other}. Stop it first: python job-hunt/scripts/run.py stop"
    if sys.stdout:
        print(out)
