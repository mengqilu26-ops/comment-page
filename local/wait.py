"""Waits until the user presses "Send to Claude" on the comment page, then ends. Run it in the background: an agent that is told when a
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
        if json.loads(r.read())["sent"]: print("SENT: the user pressed Send to Claude. Read the marks now, as if they had written \"look\"."); sys.exit()
    except (OSError, ValueError, KeyError): missed += 1
    time.sleep(2)
sys.exit("the comment page is not running, so nobody can press the button")
