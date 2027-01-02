"""Lists the marks made on the comment page and draws them on their pages.

python read_comments.py --project P --out FOLDER              the marks that were not read before, with the words next to them, and the drawings on as few pictures as possible
python read_comments.py --project P --out FOLDER --again      all open marks, also those that were read before
python read_comments.py --project P --out FOLDER --pages 3 7  all open marks on these pages, with a picture of each whole page
python read_comments.py --project P done NOTE 3 5 --reply "..."     close marks of a PDF (comment numbers or ids), with a reply
python read_comments.py --project P done NOTE page:7 --reply "..."  close all drawings made on page 7
python read_comments.py --project P ask NOTE 3 --text "..."        ask the user something about a mark; the question appears beside it
python read_comments.py --project P review NOTE --file FILE.json   put your own comments on the PDF: [{"words": "exact words of the PDF", "text": "the comment"}]
P is the project folder, the one that contains comment_page. NOTE is the name in square brackets in the list."""
import argparse, hashlib, json, sys, time, urllib.error, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from server import COLORS, Store, port_of, running, waits

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser(); ap.add_argument("what", nargs="*"); ap.add_argument("--reply", default=""); ap.add_argument("--text", default=""); ap.add_argument("--file"); ap.add_argument("--out")
ap.add_argument("--again", action="store_true"); ap.add_argument("--pages", nargs="+", type=int, default=[])
ap.add_argument("--project", required=True)
a = ap.parse_args(); store = Store(a.project)
known = store.cache / "shown.json"; shown = json.loads(known.read_text("utf-8")) if known.exists() else {}      # the marks that were read


def server(op):
    """The server makes the change if it runs, so that nothing is overwritten."""
    try: return json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port_of(a.project)}/api/op", json.dumps(op).encode(), {"Content-Type": "application/json"}), timeout=60).read())
    except urllib.error.HTTPError as err: sys.exit(f"not done: {json.loads(err.read()).get('error')} (after an update of the comment page, server.py must be started again)")


if a.what[:1] == ["ask"]:
    if len(a.what) < 3 or not a.text.strip(): sys.exit("say which marks, and what you ask: ask NOTE 3 --text \"...\"")
    note, ids = a.what[1], a.what[2:]
    if note not in store.notes: sys.exit(f"there is no PDF [{note}]")
    hit = server({"op": "ask", "note": note, "ids": ids, "text": a.text})["changed"] if running(a.project) else store.ask(note, set(ids), a.text)[1]
    sys.exit(print("asked about marks:", hit) if hit else "none of these marks is open")

if a.what[:1] == ["review"]:
    if len(a.what) != 2 or not a.file: sys.exit("say which PDF and give the comments: review NOTE --file FILE.json")
    note, items = a.what[1], json.loads(Path(a.file).read_text("utf-8"))
    if note not in store.notes: sys.exit(f"there is no PDF [{note}]")
    if not isinstance(items, list): sys.exit("the file must hold a list")
    if running(a.project): j = server({"op": "review", "note": note, "items": items}); added, wrong = j["added"], j["wrong"]
    else: added, wrong = store.review(note, items)[1:]
    print(f"{len(added)} comments put on the PDF" + (f", numbers {', '.join(map(str, added))}" if added else ""))
    sys.exit("not put on the PDF, correct these and give only them again:\n  " + "\n  ".join(wrong) if wrong else 0)

if a.what: a.what[0] == "done" or sys.exit(f"unknown command {a.what[0]!r}")
if a.what[:1] == ["done"]:
    note, ids = a.what[1], a.what[2:]
    pages = {int(q[5:]) for q in ids if q.startswith("page:")}
    ids = [q for q in ids if not q.startswith("page:")] + [m["id"] for m in store.load(note)["marks"] if m["type"] != "text" and m["status"] == "open" and m["page"] in pages]
    body = json.dumps({"op": "done", "note": note, "ids": ids, "reply": a.reply}).encode()
    if running(a.project):                                 # the server does it, so that nothing is overwritten
        r = urllib.request.urlopen(urllib.request.Request(f"http://localhost:{port_of(a.project)}/api/op", body, {"Content-Type": "application/json"}), timeout=10)
        print("closed:", json.loads(r.read())["changed"])
    else: print("closed (the page is not open):", store.done(note, set(ids), a.reply)[1])
    over = {f"{note}/{m['id']}" for m in store.load(note)["marks"] if m["status"] == "done"}        # if the user opens one of them again, it is read again
    known.write_text(json.dumps({k: q for k, q in shown.items() if k not in over}), "utf-8"); sys.exit()


def words(v, page, box):
    """The words of the page that touch the box, in reading order."""
    if not v: return "(the PDF of this version is not here)"
    x0, y0, x1, y1 = box
    return " ".join(w[4] for w in v.words[page - 1] if w[0] < x1 and w[2] > x0 and w[1] < y1 and w[3] > y0)


def color(m): return m.get("color") or next(iter(COLORS[m["type"]]))


def when(m): return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(m["created"] / 1000))


def bold(size):
    for name in ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"):
        try: return ImageFont.truetype(name, size)
        except OSError: pass
    return ImageFont.load_default()


def bounds(points): xs, ys = zip(*points); return min(xs), min(ys), max(xs), max(ys)


class Sheets:
    """Puts the marked parts of the pages under each other, so that many marks need only one or two pictures."""
    def __init__(self, font): self.font, self.parts = font, []

    def add(self, label, im, boxes):
        """Cuts out the part around the boxes (in pixels); without boxes the whole page is used."""
        W, H = im.size
        if boxes:
            x0, y0, x1, y1 = (pick(q) for pick, q in zip((min, min, max, max), zip(*boxes)))
            x0, y0, x1, y1 = x0 - 130, y0 - 100, x1 + 130, y1 + 100; more = max(0, 700 - (x1 - x0)) / 2
            im = im.crop((int(max(0, x0 - more)), int(max(0, y0)), int(min(W, x1 + more)), int(min(H, y1))))
        self.parts.append((label, im))

    def save(self, out):
        for old in out.glob("marks_*.png"): old.unlink()   # the pictures of the last time are not needed any more
        sheets = []
        for label, im in self.parts:
            tall = im.height + 40
            if not sheets or sum(q.height + 40 for _, q in sheets[-1]) + tall > 1560: sheets.append([])
            sheets[-1].append((label, im))
        for k, parts in enumerate(sheets, 1):
            sheet = Image.new("RGB", (max(q.width for _, q in parts), sum(q.height + 40 for _, q in parts)), (40, 50, 60)); d = ImageDraw.Draw(sheet); y = 0
            for label, im in parts: d.text((10, y + 5), label, font=self.font, fill="white"); sheet.paste(im, (0, y + 40)); y += im.height + 40
            sheet.thumbnail((1560, 1560)); pic = out / f"marks_{k}.png"; sheet.save(pic); print(f"picture {k} of {len(sheets)}: {pic}")
        if not sheets: print("no picture is needed")


def quiet(m): return m.get("by") == "claude" and waits(m)     # a comment of the review that the user has not decided yet


def new(m): return a.again or bool(a.pages) or not quiet(m) and shown.get(f"{note}/{m['id']}") != state(m)


def state(m):
    said = [q["text"] for q in m.get("talk", []) if q["who"] == "user"] + ([m["verdict"]] if m.get("verdict") else [])
    return hashlib.sha1(json.dumps([m.get(k) for k in ("version", "points", "x", "y", "text")] + ([said] if said else [])).encode()).hexdigest()[:12]


def talk(m):
    """What was said about a mark after it was made."""
    for q in m.get("talk", []): print(f"     {'you asked' if q['who'] == 'claude' else 'THE USER ANSWERED'}: {q['text']!r}")
    if m.get("by") == "claude": print("     " + ("THE USER ACCEPTED IT: do what it says" if m.get("verdict") == "accepted" else "not decided by the user yet, so do nothing" if waits(m) else "THE USER REPLIED but has not accepted it"))


if not a.pages and running(a.project): server({"op": "unsend", "what": "marks"})      # the marks are read now, so a request that still waits is fulfilled
out = Path(a.out) if a.out else store.cache / "marks"; out.mkdir(parents=True, exist_ok=True); font = bold(26); total = undecided = 0; order = []
sheets = Sheets(font); drawn = {}; rest = []
for note, q in store.notes.items():
    marks = [m for m in store.load(note)["marks"] if m["status"] == "open"]; total += len(marks); undecided += sum(map(quiet, marks))
    try: now = store.latest(note)
    except FileNotFoundError: now = None
    for vid, page in sorted({(m["version"], m["page"]) for m in marks}, key=lambda t: (t[1], t[0])):
        here = sorted((m for m in marks if (m["version"], m["page"]) == (vid, page)), key=lambda m: m["created"])
        if a.pages and page not in a.pages: continue
        rest += [f"{note} page {page}" for m in here if not new(m) and not quiet(m)]
        if not any(map(new, here)): continue               # everything on this page was read before
        hashes = [p["hash"] for p in now.pages] if now else []; said = page
        try: v = store.version(note, vid)
        except KeyError: v = None                          # comments/versions is left out of git, so the copy may be missing
        same = "" if now and vid == now.id else (f"; earlier version, now page {hashes.index(here[0]['hash']) + 1}" if here[0]["hash"] in hashes else "; EARLIER VERSION, the page has changed since")
        print(f"\n== {q['title']} [{note}], page {page}{same}")
        if not v and here[0]["hash"] in hashes: v, vid, page = now, now.id, hashes.index(here[0]["hash"]) + 1     # the same text, so the marks fit there
        if not v: print("  (the PDF of this version is not here, so there is no picture)")
        im = Image.open(store.image(note, vid, page)).convert("RGB") if v else Image.new("RGB", (1, 1)); W, H = im.size
        ys = [y for m in here if m["type"] != "text" for _, y in m["points"]]; gap = round(.018 * W); above = 0
        for side in ("above", "below"):                    # a line that runs on to the next page is shown on both
            other = page - 1 if side == "above" else page + 1
            if not v or not ys or not 1 <= other <= len(v.pages) or (min(ys) > -.02 if side == "above" else max(ys) < 1.02): continue
            both = Image.new("RGB", (W, im.height + gap + H), (190, 198, 206)); more = Image.open(store.image(note, vid, other)).convert("RGB")
            both.paste(more, (0, 0 if side == "above" else im.height + gap)); both.paste(im, (0, H + gap if side == "above" else 0)); im = both
            if side == "above": above = H + gap
            print(f"  (a line runs on to page {other}; the picture shows both pages)")
        layer = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
        groups = []; boxes = []                            # strokes that follow each other within eight seconds belong together
        for m in here:
            if v or m["type"] == "text": drawn[f"{note}/{m['id']}"] = state(m)
            if m["type"] == "text":
                X, Y = m["x"] * W, above + m["y"] * H      # marks that were read before are drawn too, but not listed
                d.ellipse((X - 20, Y - 20, X + 20, Y + 20), fill=(11, 99, 181, 235) if m.get("by") else (162, 28, 175, 235)); d.text((X, Y), str(m["n"]), font=font, fill="white", anchor="mm")
                if not new(m): continue
                y = m["y"]; line = words(v, page, (0, y - .004, 1, y + .004)) or words(v, page, (0, y - .015, 1, y + .015))
                who = "YOUR comment" if m.get("by") else "comment"
                if m.get("by") and m.get("boxes") and v: line = " ".join(words(v, page, (b[0], b[1] + .002, b[2], b[3] - .002)) for b in m["boxes"])
                order.append((m["created"], f"{who} {m['n']}, {note} page {page}: {m['text'][:60]!r}"))
                print(f"  {who} {m['n']}, written {when(m)}: {m['text']!r}\n     at x={m['x']:.2f} y={y:.2f}, on the line: {line}"); talk(m)
                if v and not line: boxes.append((X, Y, X, Y))      # no words there, such as on a figure
                continue
            pts = [(x * W, above + y * H) for x, y in m["points"]]
            col = tuple(bytes.fromhex(COLORS[m["type"]][color(m)][1:])) + (255 if m["type"] == "pen" else 110,); wid = 5 if m["type"] == "pen" else 31
            if len(pts) > 1: d.line(pts, fill=col, width=wid, joint="curve")
            else: d.ellipse((pts[0][0] - wid / 2, pts[0][1] - wid / 2, pts[0][0] + wid / 2, pts[0][1] + wid / 2), fill=col)
            if not new(m): continue
            if v: boxes.append(bounds(pts))
            if groups and (groups[-1][0]["type"], color(groups[-1][0])) == (m["type"], color(m)) and m["created"] - groups[-1][-1]["created"] < 8000: groups[-1].append(m)
            else: groups.append([m])
        for g in groups:
            x0, y0, x1, y1 = bounds([p for m in g for p in m["points"]])
            kind = f"{color(g[0])} " + ("drawing" if g[0]["type"] == "pen" else "highlight"); order.append((g[0]["created"], f"{kind}, {note} page {page}"))
            top = .014 if g[0]["type"] == "pen" and y1 - y0 < .015 else 0     # a flat line underlines the words above it
            under = words(v, page, (x0, y0 - top, x1, y1)); under = under if len(under) < 700 else under[:700] + " ..."
            print(f"  {kind} ({len(g)} strokes), made {when(g[0])}, x {x0:.2f} to {x1:.2f}, y {y0:.2f} to {y1:.2f}, ids {' '.join(m['id'] for m in g)}\n     words {'above' if top else 'inside'}: {under}")
            for m in {tuple((q['who'], q['text']) for q in m.get('talk', [])): m for m in g}.values(): talk(m)     # one question about several strokes is shown once
        if not v: continue
        whole = said in a.pages
        if v and (whole or boxes): sheets.add(f"{note}, page {said}", Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB"), [] if whole else boxes)
if len(order) > 1:
    print("\nIn the order in which they were made:")
    for k, (t, text) in enumerate(sorted(order), 1): print(f"  {k}. {when({'created': t})}  {text}")
print(f"\n{total - undecided} open marks" + (f" and {undecided} comments of your review that the user has not decided yet" if undecided else "") + (f", {len(rest)} of them read before and not listed ({', '.join(dict.fromkeys(rest))}); --again lists them" if rest else "")); sheets.save(out)
known.write_text(json.dumps({**shown, **drawn}), "utf-8")
