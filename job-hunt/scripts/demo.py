"""Try JobHunt in a minute, with invented people and companies. No accounts, no setup, nothing is sent.
  python job-hunt/scripts/demo.py             opens the dashboard in your browser
  python job-hunt/scripts/demo.py --check     starts, tests itself and stops
Your own data is never opened: the demo uses a temporary folder and deletes it when you stop."""
import json, os, shutil, sys, tempfile, threading, urllib.request

HOME = tempfile.mkdtemp(prefix="jobhunt-demo-")
os.environ["JOBHUNT_HOME"] = HOME                        # must be set before store is loaded
import dashboard, jh, learn, linkedin_open, store as s

FIRST = ("Thanks for connecting, {}. {} I built callcheck, a small open-source tool that replays recorded calls as tests.\n\n{}")
# company, what it does, why now, fit, contact, role, connection note, detail, question, job, gap
ROWS = [
    ("Sample Voice", "Voice agents for clinics.", "Launched call booking this week.", 91, "Ravi Example", "Co-founder and CTO",
     "Hi Ravi, your demo of an agent changing a booking mid-call caught my eye. I build call testing tools and would like to connect.",
     "Your demo shows a caller changing a booking halfway through.", "How do you test a call where the caller changes their mind?", "Voice AI Engineer", "Asks for 2+ years"),
    ("Northwind Calls", "Phone agents for delivery companies.", "Raised a seed round last month.", 84, "Meera Sample", "Head of Engineering",
     "Hi Meera, I read your post on noisy delivery calls. I work on the same problem and would like to connect.",
     "Your post says street noise causes most failed calls.", "Do you test with real street noise, or add it later?", "Applied AI Engineer", "Kubernetes isn't in your profile"),
    ("Lakeside Labs", "Testing tools for LLM apps.", "Hiring its first engineers.", 78, "Dev Placeholder", "Founder",
     "Hi Dev, your write-up on flaky agent tests matches what I see in my own work. I would like to connect.",
     "Your write-up says most agent tests fail for the wrong reason.", "Which failures do you ignore on purpose?", "Founding AI Engineer", "Pay not stated"),
    ("Harbor Assist", "Support agents for online shops.", "Opened a remote role in India.", 74, "Lina Demo", "Engineering Manager",
     "Hi Lina, your talk on handing calls to a person was useful. I build voice agents and would like to connect.",
     "Your talk covered handing a call to a person.", "What tells your agent it's time to hand over?", "GenAI Engineer", "Pay not stated"),
]


def fill():
    s.write_json(s.PRIVATE / "config.json", {"people": {}, "test_mode": True, "daily_connects": 10})
    s.write_json(s.DATA / "asha" / "profile.json", {"name": "Asha Demo", "location": "Pune, India", "contact": {"email": "asha@example.com"},
                 "projects": [{"slug": "callcheck"}], "experience": [], "jobSearch": {"targetRoles": ["Voice AI Engineer"], "locations": ["Remote"],
                 "minimumSalary": "demo", "noticePeriod": "15 days", "startDate": "after notice"}})
    people = []
    for name, summary, why, fit, who, role, note, detail, question, job, gap in ROWS:
        site = f"https://{name.lower().replace(' ', '')}.example"
        made = jh.add("asha", {"company": {"name": name, "website": site, "summary": summary, "why_now": why, "fit": fit, "verdict": "go", "sources": [site],
            "checks": [{"name": "Real", "result": "yes: product and named team", "source": site}, {"name": "Hiring", "result": "yes: on its careers page", "source": site + "/careers"}]},
            "contacts": [{"name": who, "role": role, "source": site + "/team", "linkedin": "https://www.linkedin.com/in/demo-" + who.lower().replace(" ", "-"),
                          "connect": {"body": note}, "message": {"channel": "linkedin", "body": FIRST.format(who.split()[0], detail, question), "proof": "callcheck", "hook_source": site}}],
            "jobs": [{"title": job, "url": site + "/careers/1", "location": "Remote, India", "fit": fit, "summary": summary, "gaps": [gap]}]})
        people.append((made["contacts"][0], made["messages"][0]))
    cid, mid = people[-1]                                # one person has already accepted
    shown = lambda: s.digest(s.load("asha")["messages"][mid], s.load("asha")["contacts"][cid])
    s.approve("asha", mid, shown())
    s.mark_sent("asha", mid)
    s.accept("asha", cid)
    learn.learned("asha", "Name one detail from their product in the first line.", "you")


def open_approved(person, mid):
    """The text is copied as in the real app, but no profile opens, because these people are invented."""
    try:
        linkedin_open.copy(s.load(person)["messages"][mid]["body"])
    except Exception:
        raise s.Refused("This is the demo. The real app opens this profile in Chrome and copies the text")


def no_form(person, jid):
    raise s.Refused("This is the demo, so no form opens. In the real app your details and resume are filled in here")


def start(port=0):
    fill()
    linkedin_open.open_approved, dashboard.open_form = open_approved, no_form
    srv = dashboard.ThreadingHTTPServer(("127.0.0.1", port), dashboard.Handler)
    dashboard.PORT = srv.server_port
    return srv, f"http://127.0.0.1:{srv.server_port}"


if __name__ == "__main__":
    import webbrowser
    try:
        server, url = start()
        if "--check" in sys.argv:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            assert b"<html" in urllib.request.urlopen(url, timeout=10).read().lower()
            assert len(json.dumps(dashboard.payload())) > 1000 and len(s.load("asha")["contacts"]) == len(ROWS)
            print("The demo works.")
            raise SystemExit
        print(f"JobHunt demo: {url}\nEverything here is invented and nothing is sent. Press Ctrl+C to stop.", flush=True)
        webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
