"""Lists the marks made on the comment page and draws them on their pages.

python read_comments.py --project P --out FOLDER              all open marks, the words next to them, one picture for every page
python read_comments.py --project P done NOTE 3 5 --reply "..."     close marks of a PDF (comment numbers or ids), with a reply
python read_comments.py --project P done NOTE page:7 --reply "..."  close all drawings made on page 7
P is the project folder, the one that contains comment_page. NOTE is the name in square brackets in the list."""
import argparse, json, sys, time, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from server import COLORS, Store, port_of, running

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser(); ap.add_argument("what", nargs="*"); ap.add_argument("--reply", default=""); ap.add_argument("--out", default=".")
ap.add_argument("--project", required=True)
a = ap.parse_args(); store = Store(a.project)

if a.what[:1] == ["done"]:
    note, ids = a.what[1], a.what[2:]
    pages = {int(q[5:]) for q in ids if q.startswith("page:")}
    ids = [q for q in ids if not q.startswith("page:")] + [m["id"] for m in store.load(note)["marks"] if m["type"] != "text" and m["status"] == "open" and m["page"] in pages]
    body = json.dumps({"op": "done", "note": note, "ids": ids, "reply": a.reply}).encode()
    if running(a.project):                                 # the server does it, so that nothing is overwritten
        r = urllib.request.urlopen(urllib.request.Request(f"http://localhost:{port_of(a.project)}/api/op", body, {"Content-Type": "application/json"}), timeout=10)
        print("closed:", json.loads(r.read())["changed"])
    else: print("closed (the page is not open):", store.done(note, set(ids), a.reply)[1])
    sys.exit()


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


out = Path(a.out); out.mkdir(parents=True, exist_ok=True); font = bold(26); total = 0; order = []
for note, q in store.notes.items():
    marks = [m for m in store.load(note)["marks"] if m["status"] == "open"]; total += len(marks)
    try: now = store.latest(note)
    except FileNotFoundError: now = None
    for vid, page in sorted({(m["version"], m["page"]) for m in marks}, key=lambda t: (t[1], t[0])):
        here = sorted((m for m in marks if (m["version"], m["page"]) == (vid, page)), key=lambda m: m["created"])
        hashes = [p["hash"] for p in now.pages] if now else []; name = f"{note}_p{page:02d}_{vid[:4]}.png"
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
        groups = []                                        # strokes that follow each other within eight seconds belong together
        for m in here:
            if m["type"] == "text":
                y = m["y"]; line = words(v, page, (0, y - .004, 1, y + .004)) or words(v, page, (0, y - .015, 1, y + .015))
                order.append((m["created"], f"comment {m['n']}, {note} page {page}: {m['text'][:60]!r}"))
                print(f"  comment {m['n']}, written {when(m)}: {m['text']!r}\n     at x={m['x']:.2f} y={y:.2f}, on the line: {line}")
                X, Y = m["x"] * W, above + y * H; d.ellipse((X - 20, Y - 20, X + 20, Y + 20), fill=(162, 28, 175, 235)); d.text((X, Y), str(m["n"]), font=font, fill="white", anchor="mm")
                continue
            pts = [(x * W, above + y * H) for x, y in m["points"]]
            col = tuple(bytes.fromhex(COLORS[m["type"]][color(m)][1:])) + (255 if m["type"] == "pen" else 110,); wid = 5 if m["type"] == "pen" else 31
            if len(pts) > 1: d.line(pts, fill=col, width=wid, joint="curve")
            else: d.ellipse((pts[0][0] - wid / 2, pts[0][1] - wid / 2, pts[0][0] + wid / 2, pts[0][1] + wid / 2), fill=col)
            if groups and (groups[-1][0]["type"], color(groups[-1][0])) == (m["type"], color(m)) and m["created"] - groups[-1][-1]["created"] < 8000: groups[-1].append(m)
            else: groups.append([m])
        for g in groups:
            x0, y0, x1, y1 = bounds([p for m in g for p in m["points"]])
            kind = f"{color(g[0])} " + ("drawing" if g[0]["type"] == "pen" else "highlight"); order.append((g[0]["created"], f"{kind}, {note} page {page}"))
            top = .014 if g[0]["type"] == "pen" and y1 - y0 < .015 else 0     # a flat line underlines the words above it
            under = words(v, page, (x0, y0 - top, x1, y1)); under = under if len(under) < 700 else under[:700] + " ..."
            print(f"  {kind} ({len(g)} strokes), made {when(g[0])}, x {x0:.2f} to {x1:.2f}, y {y0:.2f} to {y1:.2f}, ids {' '.join(m['id'] for m in g)}\n     words {'above' if top else 'inside'}: {under}")
        if not v: continue
        pic = out / name; Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB").save(pic); print("  picture:", pic)
if len(order) > 1:
    print("\nIn the order in which they were made:")
    for k, (t, text) in enumerate(sorted(order), 1): print(f"  {k}. {when({'created': t})}  {text}")
print(f"\n{total} open marks")
