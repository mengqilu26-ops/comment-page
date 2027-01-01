"""Waits until the user presses "Send to Claude" or asks for a review on the comment page, then ends and says which. Run it in the background: an agent that is told when a
background program ends, such as Claude Code, then starts to read the marks by itself. It ends also if the page is no longer served.

python wait.py --project P"""
import argparse, json, sys, time, urllib.request
from server import port_of, running

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser(); ap.add_argument("--project", required=True); a = ap.parse_args()
missed = 0
while missed < 20:                                         # the server may be starting, or starting again
    try:
        if missed and not running(a.project): raise OSError("another program answers")
        r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port_of(a.project)}/api/op", b'{"op": "wait"}', {"Content-Type": "application/json"}), timeout=10)
        missed = 0
        j = json.loads(r.read())
        if j["sent"]: print("SENT: the user pressed Send to Claude. Read the marks now, as if they had written \"look\".")
        for what, about in j.get("asked", {}).items():
            if what.startswith("review:"): print(f"REVIEW: the user asks you to review [{what[7:]}]" + (f". They wrote: {about!r}" if about else "") + ". See \"When the user asks for a review\" in SKILL.md.")
        if j["sent"] or j.get("asked"): sys.exit()
    except (OSError, ValueError, KeyError): missed += 1
    time.sleep(2)
sys.exit("the comment page is not running, so nobody can press the button")
