"""Comment page for a project: turns PDFs into a web page on which one can draw and write comments, and reads the marks.

python comment_page.py build paper.pdf supplement.pdf=Supplement        makes the page: site/index.html and site/pages/*.png
python comment_page.py build paper.pdf --single                         makes the page as one file: site/index.html
python comment_page.py marks FILES --out pictures                       lists the marks that were not read before and draws them on as few pictures as possible
python comment_page.py marks FILES --out pictures --again               lists all open marks, also those that were read before
python comment_page.py marks FILES --out pictures --pages 3 7           all open marks on these pages, with a picture of each whole page
python comment_page.py close FILES 3 5 page:7 --reply "..."          prints the document that closes these marks

FILES are the saved documents of the collections "marks" and "closed" (JSON, JSON lines, or folders of such files; for close, separated by a comma).
comment_page.html must lie next to this program. The PDF of every version is kept in versions/, so that marks made on an earlier
version can still be drawn. Needs Pillow and the poppler tools pdftotext, pdftoppm and pdfinfo (Linux: apt-get install poppler-utils)."""
import argparse, base64, hashlib, html, json, re, shutil, subprocess, sys, tempfile, time, zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEXLIVE = sorted(Path("C:/texlive").glob("*/bin/win*"), reverse=True)
COLORS = {"pen": {"purple": "#a21caf", "red": "#dc2626", "blue": "#1d4ed8", "green": "#15803d", "black": "#1d2730"},      # the first one is used
          "highlight": {"yellow": "#ffd400", "green": "#6fdc4b", "blue": "#5cc3ff", "pink": "#ff7ac0"}}                    # if a mark has no color
LIMIT = 15_500_000               # a published page of one file may have 16 MB


def tool(name):
    return next((str(d / (name + ".exe")) for d in TEXLIVE if (d / (name + ".exe")).exists()), shutil.which(name) or name)


def run(*args):
    try: return subprocess.run(args, capture_output=True, check=True, timeout=300).stdout
    except FileNotFoundError: sys.exit(f"{args[0]} is missing: install the poppler tools (Linux: apt-get install poppler-utils)")


def turned(pdf):
    """The numbers of the pages that are shown on their side, such as those of pdflscape. pdftotext gives the size of a page before
    it is turned, but the places of its words after that."""
    out = run(tool("pdfinfo"), "-f", "1", "-l", "99999", str(pdf)).decode("utf-8", "replace")
    return {int(n) for n, turn in re.findall(r"^Page\s+(\d+) rot:\s+(-?\d+)", out, re.M) if int(turn) % 180}


class Version:
    """One state of a PDF: its pages, their sizes, their words, and a fingerprint of the text of every page."""
    def __init__(self, pdf):
        self.pdf, self.pages, self.words = pdf, [], []
        text = run(tool("pdftotext"), "-bbox", "-enc", "UTF-8", str(pdf), "-").decode("utf-8", "replace"); side = turned(pdf)
        for m in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', text, re.S):
            w, h = float(m[1]), float(m[2])
            if len(self.pages) + 1 in side: w, h = h, w
            words = [(float(a) / w, float(b) / h, float(c) / w, float(d) / h, html.unescape(t)) for a, b, c, d, t in
                     re.findall(r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">(.*?)</word>', m[3])]
            key = "|".join("%.3f %.3f %s" % (q[0], q[1], q[4]) for q in words if 0.065 < q[1] < 0.93)      # without the page number
            self.words.append(words); self.pages.append({"w": w, "h": h, "hash": hashlib.sha1(key.encode()).hexdigest()[:12]})
        if not self.pages: sys.exit(f"no pages found in {pdf} (pdftotext must be the one of poppler)")

    def draw(self, page, out, dpi):
        run(tool("pdftoppm"), "-r", str(dpi), "-f", str(page), "-l", str(page), "-png", "-singlefile", str(self.pdf), str(out.with_suffix("")))
        return out


# ---------------------------------------------------------------- the page
def build(a):
    site, kept = Path(a.site), Path(a.versions); kept.mkdir(parents=True, exist_ok=True)
    if (site / "pages").exists(): shutil.rmtree(site / "pages")
    (site / "pages").mkdir(parents=True); notes, jobs = [], []
    for entry in a.files:
        name, _, title = entry.partition("="); pdf = Path(name); raw = pdf.read_bytes()
        nid = re.sub(r"\W+", "_", pdf.stem).strip("_").lower() or "paper"; vid = hashlib.sha1(raw).hexdigest()[:12]
        if nid in [n["id"] for n in notes]: sys.exit("two PDFs have the same name")
        copy = kept / f"{nid}_{vid}.pdf"; copy.write_bytes(raw); v = Version(copy)
        try: where = links(raw)
        except Exception as err: where = []; print("the links of", pdf.name, "were not read:", repr(err))
        for k, p in enumerate(v.pages, 1): p["src"] = f"pages/{nid}_{vid}_{k}.png"; jobs.append((v, k, site / p["src"]))
        notes.append({"id": nid, "title": title or pdf.stem.replace("_", " "), "version": vid, "pages": v.pages, "links": where,
                      "words": [[[round(a, 5), round(b, 5), round(c, 5), round(d, 5), t] for a, b, c, d, t in page] for page in v.words]})   # for the search
    for dpi in (170, 130, 110):
        with ThreadPoolExecutor(3) as pool: list(pool.map(lambda j: j[0].draw(j[1], j[2], dpi), jobs))
        size = sum(j[2].stat().st_size for j in jobs)
        if not a.single or size * 4 / 3 < LIMIT: break
    else: sys.exit("too many pages for one file: build without --single")
    if a.single:
        for n in notes:
            for p in n["pages"]: p["src"] = "data:image/png;base64," + base64.b64encode((site / p["src"]).read_bytes()).decode()
        shutil.rmtree(site / "pages")
    data = json.dumps({"title": a.title or notes[0]["title"], "colors": COLORS, "notes": notes}, ensure_ascii=False).replace("<", "\\u003c")
    page = (HERE / "comment_page.html").read_text("utf-8"); assert page.count("__DATA__") == 1
    (site / "index.html").write_text(page.replace("__DATA__", data), "utf-8", newline="\n")
    print(f"{site / 'index.html'}: {len(jobs)} pages at {dpi} dpi, {(size * (4 / 3 if a.single else 1) + len(data)) / 1e6:.1f} MB" + ("" if a.single else f", {len(jobs) + 1} files"))


# ---------------------------------------------------------------- the marks
def read(files):
    """Finds the marks and the answers in saved documents, however these are wrapped."""
    marks, answers = {}, {}
    def look(x, name=None):
        if isinstance(x, list): [look(q) for q in x]
        elif isinstance(x, dict):
            name = x.get("id") or x.get("path") or name
            if isinstance(x.get("ids"), list) and "at" in x: answers[str(name)] = x
            elif {"type", "page", "version", "created"} <= x.keys(): i = str(name).split("/")[-1]; marks[i] = {**x, "id": i}
            else: [look(q, name) for q in x.values() if isinstance(q, (dict, list))]
    for f in files:
        f = Path(f)
        for p in sorted(q for q in f.rglob("*") if q.is_file()) if f.is_dir() else [f]:
            raw = p.read_text("utf-8")
            try: look(json.loads(raw), p.stem)
            except ValueError:
                for row in raw.splitlines():
                    try: look(json.loads(row))
                    except ValueError: pass
    for m in marks.values():
        hit = [q for q in answers.values() if m["id"] in q["ids"] and q["at"] > m.get("reopened", 0)]
        m["status"] = "done" if hit else "open"
    return sorted(marks.values(), key=lambda m: m["created"])


def color(m): return m.get("color") if m.get("color") in COLORS[m["type"]] else next(iter(COLORS[m["type"]]))
def when(ms): return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ms / 1000))


def words(v, page, box):
    """The words of the page that touch the box, in reading order."""
    x0, y0, x1, y1 = box
    return " ".join(w[4] for w in v.words[page - 1] if w[0] < x1 and w[2] > x0 and w[1] < y1 and w[3] > y0) if v else "(the PDF of this version is not here)"


def font(size):
    from PIL import ImageFont
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "LiberationSans-Bold.ttf"):
        try: return ImageFont.truetype(name, size)
        except OSError: pass
    return ImageFont.load_default()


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
        from PIL import Image, ImageDraw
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


def state(m): return hashlib.sha1(json.dumps([m.get(k) for k in ("version", "points", "x", "y", "text", "reopened")]).encode()).hexdigest()[:12]


def show(a):
    from PIL import Image, ImageDraw
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True); marks = [m for m in read(a.files) if m["status"] == "open"]; order = []; f = font(26); sheets = Sheets(f); rest = []
    known = Path(a.versions) / "read.json"; shown = json.loads(known.read_text("utf-8")) if known.exists() else {}; given = {}
    new = lambda m: a.again or bool(a.pages) or shown.get(m["id"]) != state(m)
    print("times are UTC, now it is", when(time.time() * 1000))
    for note, vid, page in sorted({(m["note"], m["version"], m["page"]) for m in marks}, key=lambda t: (t[0], t[2], t[1])):
        here = [m for m in marks if (m["note"], m["version"], m["page"]) == (note, vid, page)]
        if a.pages and page not in a.pages: continue
        rest += [f"{note} page {page}" for m in here if not new(m)]
        if not any(map(new, here)): continue               # everything on this page was read before
        given.update({m["id"]: state(m) for m in here})
        pdf = Path(a.versions) / f"{note}_{vid}.pdf"; v = Version(pdf) if pdf.exists() else None; print(f"\n== {note}, page {page}, version {vid}")
        lines = [m for m in here if m["type"] != "text"]; ys = [y for m in lines for _, y in m["points"]]; above = 0
        if v:
            with tempfile.TemporaryDirectory() as tmp:
                sheet = lambda k: Image.open(v.draw(k, Path(tmp) / f"{k}.png", 170)).convert("RGB")
                im = sheet(page); W, H = im.size; gap = round(.018 * W)
                for side in ("above", "below"):            # a line that runs on to the next page is shown on both
                    other = page - 1 if side == "above" else page + 1
                    if not ys or not 1 <= other <= len(v.pages) or (min(ys) > -.02 if side == "above" else max(ys) < 1.02): continue
                    more = sheet(other); both = Image.new("RGB", (W, im.height + gap + H), (190, 198, 206))
                    both.paste(more, (0, 0 if side == "above" else im.height + gap)); both.paste(im, (0, H + gap if side == "above" else 0)); im = both
                    if side == "above": above = H + gap
                    print(f"  (a line runs on to page {other}; the picture shows both pages)")
            layer = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(layer)
        groups = []; boxes = []                            # strokes that follow each other within eight seconds belong together
        for m in here:
            if m["type"] == "text":
                if v: X, Y = m["x"] * W, above + m["y"] * H; d.ellipse((X - 20, Y - 20, X + 20, Y + 20), fill=(162, 28, 175, 235)); t = str(m["n"]); b = d.textbbox((0, 0), t, font=f); d.text((X - (b[0] + b[2]) / 2, Y - (b[1] + b[3]) / 2), t, font=f, fill="white")
                if not new(m): continue                    # marks that were read before are drawn too, but not listed
                y = m["y"]; line = words(v, page, (0, y - .004, 1, y + .004)) or words(v, page, (0, y - .015, 1, y + .015))
                order.append((m["created"], f"comment {m['n']}, {note} page {page}: {m['text'][:60]!r}"))
                print(f"  comment {m['n']}, written {when(m['created'])}: {m['text']!r}\n     at x={m['x']:.2f} y={y:.2f}, on the line: {line}")
                if v and not line: boxes.append((m["x"] * W, above + y * H) * 2)      # no words there, such as on a figure
                continue
            if v:
                pts = [(x * W, above + y * H) for x, y in m["points"]]; col = tuple(bytes.fromhex(COLORS[m["type"]][color(m)][1:])) + (255 if m["type"] == "pen" else 110,); wid = 5 if m["type"] == "pen" else 31
                xs, ys = zip(*pts); boxes += [(min(xs), min(ys), max(xs), max(ys))] if new(m) else []
                if len(pts) > 1: d.line(pts, fill=col, width=wid, joint="curve")
                else: d.ellipse((pts[0][0] - wid / 2, pts[0][1] - wid / 2, pts[0][0] + wid / 2, pts[0][1] + wid / 2), fill=col)
            if not new(m): continue
            if groups and (groups[-1][0]["type"], color(groups[-1][0])) == (m["type"], color(m)) and m["created"] - groups[-1][-1]["created"] < 8000: groups[-1].append(m)
            else: groups.append([m])
        for g in groups:
            xs, ys = zip(*[p for m in g for p in m["points"]]); x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            kind = f"{color(g[0])} " + ("drawing" if g[0]["type"] == "pen" else "highlight"); order.append((g[0]["created"], f"{kind}, {note} page {page}"))
            top = .014 if g[0]["type"] == "pen" and y1 - y0 < .015 else 0     # a flat line underlines the words above it
            print(f"  {kind} ({len(g)} strokes), made {when(g[0]['created'])}, x {x0:.2f} to {x1:.2f}, y {y0:.2f} to {y1:.2f}, ids {' '.join(m['id'] for m in g)}\n     words {'above' if top else 'inside'}: {words(v, page, (x0, y0 - top, x1, y1))[:700]}")
        if v and (page in a.pages or boxes): sheets.add(f"{note}, page {page}", Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB"), [] if page in a.pages else boxes)
    if len(order) > 1:
        print("\nIn the order in which they were made:")
        for k, (t, text) in enumerate(sorted(order), 1): print(f"  {k}. {when(t)}  {text}")
    print(f"\n{len(marks)} open marks" + (f", {len(rest)} of them read before and not listed ({', '.join(dict.fromkeys(rest))}); --again lists them" if rest else "")); sheets.save(out)
    if given: known.parent.mkdir(exist_ok=True); known.write_text(json.dumps({**shown, **given}), "utf-8")


def close(a):
    marks = [m for m in read(a.files) if m["status"] == "open" and a.note in (None, m["note"])]
    if a.note is None and len({m["note"] for m in marks}) > 1: sys.exit("say which PDF: --note NAME")
    pages = {int(q[5:]) for q in a.which if q.startswith("page:")}
    hit = [m for m in marks if m["id"] in a.which or str(m.get("n")) in a.which or (m["type"] != "text" and m["page"] in pages)]
    if not hit: sys.exit("none of these marks is open")
    now = max(int(time.time() * 1000), *(int(m["created"]) + 1 for m in hit))
    print(f"write this as the new document closed/{now}:"); print(json.dumps({"ids": [m["id"] for m in hit], "reply": a.reply, "at": now}, ensure_ascii=False))


# ---------------------------------------------------------------- the links of a PDF: where they are on each page and where they lead
SPACE, END = b"\0\t\n\f\r ", b"\0\t\n\f\r ()<>[]{}/%"


class Ref(int): pass             # "12 0 R"; names are str, strings are bytes


class Pdf:
    def __init__(self, raw):
        self.raw, self.at, self.trailer, self.memo, self.packed = raw, {}, {}, {}, {}
        pos = int(re.findall(rb"startxref\s+(\d+)", raw)[-1]); seen = set()
        while pos is not None and pos not in seen:
            seen.add(pos); head = self.table(pos)
            for k, val in head.items(): self.trailer.setdefault(k, val)
            if isinstance(head.get("XRefStm"), int): self.table(head["XRefStm"])
            pos = head.get("Prev")

    # where the objects are
    def table(self, pos):
        raw = self.raw; pos = self.skip(raw, pos)
        if raw[pos:pos + 4] != b"xref":
            head, body = self.stream(pos); w = head["W"]; index = head.get("Index", [0, head["Size"]]); p = 0
            num = lambda a, n, other: int.from_bytes(body[a:a + n], "big") if n else other
            for first, count in zip(index[::2], index[1::2]):
                for n in range(first, first + count):
                    kind, a, b = num(p, w[0], 1), num(p + w[0], w[1], 0), num(p + w[0] + w[1], w[2], 0); p += sum(w)
                    if kind: self.at.setdefault(n, (kind, a, b))
            return head
        pos += 4
        while True:
            m = re.compile(rb"\s*(\d+)\s+(\d+)[ \t]*\r?\n?").match(raw, pos)
            if not m: break
            pos = m.end()
            for n in range(int(m[1]), int(m[1]) + int(m[2])):
                row = raw[pos:pos + 20].split(); pos += 20
                if row[2] == b"n": self.at.setdefault(n, (1, int(row[0]), 0))
        return self.parse(raw, raw.index(b"trailer", pos) + 7)[0]

    # reading one value
    def skip(self, s, p):
        while p < len(s):
            if s[p] in SPACE: p += 1
            elif s[p] == 37:
                while p < len(s) and s[p] not in b"\r\n": p += 1
            else: break
        return p

    def parse(self, s, p):
        p = self.skip(s, p); c = s[p:p + 1]
        if s[p:p + 2] == b"<<":
            out = {}; p = self.skip(s, p + 2)
            while s[p:p + 2] != b">>":
                k, p = self.parse(s, p); out[k], p = self.parse(s, p); p = self.skip(s, p)
            return out, p + 2
        if c == b"[":
            out = []; p = self.skip(s, p + 1)
            while s[p:p + 1] != b"]":
                val, p = self.parse(s, p); out.append(val); p = self.skip(s, p)
            return out, p + 1
        if c == b"<":
            e = s.index(b">", p); h = re.sub(rb"\s", b"", s[p + 1:e]); return bytes.fromhex((h + b"0" * (len(h) % 2)).decode()), e + 1
        if c == b"(": return self.string(s, p + 1)
        q = p + 1
        while q < len(s) and s[q] not in END: q += 1
        word = s[p:q]
        if c == b"/": return re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m[1], 16)), word[1:].decode("latin1")), q
        m = re.compile(rb"(\d+)\s+\d+\s+R(?![^\0\t\n\f\r ()<>\[\]{}/%])").match(s, p)
        if m: return Ref(m[1]), m.end()
        if re.fullmatch(rb"[-+]?\d+", word): return int(word), q
        if re.fullmatch(rb"[-+]?(\d+\.\d*|\.\d+)", word): return float(word), q
        if word in (b"true", b"false", b"null"): return {b"true": True, b"false": False, b"null": None}[word], q
        raise ValueError("cannot read this PDF")

    def string(self, s, p):
        out, depth = bytearray(), 1
        while True:
            c = s[p]; p += 1
            if c == 92:
                m = re.compile(rb"[0-7]{1,3}|\r\n|.", re.S).match(s, p); p = m.end(); e = m[0]
                if e[0] in b"01234567": out.append(int(e, 8) & 255)
                elif e[0] not in b"\r\n": out += {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(e, e)
                continue
            depth += (c == 40) - (c == 41)
            if not depth: return bytes(out), p
            out.append(c)

    # objects
    def stream(self, pos):
        s = self.raw; head, p = self.parse(s, re.compile(rb"\s*\d+\s+\d+\s+obj").match(s, pos).end())
        p = self.skip(s, p) + 6; p += 2 if s[p:p + 2] == b"\r\n" else 1
        body = s[p:p + self.get(head["Length"])]; kind = self.get(head.get("Filter")); how = self.get(head.get("DecodeParms")) or {}
        if isinstance(kind, list): kind = kind[0] if len(kind) == 1 else kind
        if isinstance(how, list): how = self.get(how[0]) or {}
        if kind == "FlateDecode": body = zlib.decompressobj().decompress(body)
        elif kind is not None: raise ValueError("unknown filter")
        return head, self.unpredict(body, how.get("Columns", 1)) if how.get("Predictor", 1) >= 10 else body

    def unpredict(self, body, n):
        out, old = bytearray(), bytearray(n)
        for k in range(0, len(body), n + 1):
            kind, row = body[k], bytearray(body[k + 1:k + 1 + n])
            for i in range(len(row)):
                a, b, c = row[i - 1] if i else 0, old[i], old[i - 1] if i else 0
                near = min((abs(b - c), 0, a), (abs(a - c), 1, b), (abs(a + b - 2 * c), 2, c))[2]
                row[i] = (row[i] + (0, a, b, (a + b) // 2, near)[kind]) & 255
            out += row; old = row
        return bytes(out)

    def get(self, val):
        while isinstance(val, Ref):
            if val not in self.memo: self.memo[val] = self.read(val)
            val = self.memo[val]
        return val

    def read(self, n):
        kind, a, b = self.at.get(n, (0, 0, 0))
        if kind == 1: return self.parse(self.raw, re.compile(rb"\s*\d+\s+\d+\s+obj").match(self.raw, a).end())[0]
        if kind != 2: return None
        if a not in self.packed:
            head, body = self.stream(self.at[a][1]); t = list(map(int, body[:head["First"]].split()))
            self.packed[a] = body, {m: head["First"] + off for m, off in zip(t[::2], t[1::2])}
        body, where = self.packed[a]; return self.parse(body, where[n])[0]


def links(raw):
    pdf = Pdf(raw); get = pdf.get
    if "Encrypt" in pdf.trailer: return []
    root = get(pdf.trailer["Root"]); pages, number = [], {}

    def walk(ref, box, turn, depth=0):
        node = get(ref); box = get(node.get("MediaBox")) or box; turn = get(node.get("Rotate", turn))
        if "Kids" in node and depth < 50:
            for kid in get(node["Kids"]): walk(kid, box, turn, depth + 1)
        else: number[ref] = len(pages); pages.append((node, [get(q) for q in box], turn))
    walk(root["Pages"], [0, 0, 612, 792], 0)

    named = {}
    def names(node, depth=0):
        node = get(node) or {}; flat = get(node.get("Names")) or []
        named.update(zip(map(get, flat[::2]), flat[1::2]))
        for kid in (get(node.get("Kids")) or []) if depth < 50 else []: names(kid, depth + 1)
    names((get(root.get("Names")) or {}).get("Dests")); named.update(get(root.get("Dests")) or {})

    def target(d):
        d = get(d)
        if isinstance(d, (str, bytes)): d = get(named.get(d))
        if isinstance(d, dict): d = get(d.get("D"))
        if not isinstance(d, list) or not d: return None
        k = number.get(d[0]) if isinstance(d[0], Ref) else d[0]
        if k is None or not 0 <= k < len(pages): return None
        how = get(d[1]) if len(d) > 1 else ""; y = get(d[{"XYZ": 3, "FitH": 2, "FitBH": 2, "FitR": 5}[how]]) if how in ("XYZ", "FitH", "FitBH", "FitR") else None
        x0, y0, x1, y1 = pages[k][1]
        return {"page": k + 1, "y": 0 if y is None else round(min(max((y1 - y) / (y1 - y0), 0), 1), 4)}

    out = []
    for node, (x0, y0, x1, y1), turn in pages:
        found = []; out.append(found)
        for a in [] if turn else get(node.get("Annots")) or []:
            a = get(a) or {}
            if get(a.get("Subtype")) != "Link": continue
            act = get(a.get("A")) or {}; url = get(act.get("URI")); goal = None
            if isinstance(url, bytes):
                url = url.decode("utf-8", "replace")
                if re.match(r"(https?://|mailto:)", url, re.I): goal = {"url": url}
            elif "Dest" in a: goal = target(a["Dest"])
            elif get(act.get("S")) == "GoTo": goal = target(act.get("D"))
            if goal is None: continue
            p, q, r, s = [get(v) for v in get(a["Rect"])]; w, h = x1 - x0, y1 - y0
            found.append({"box": [round(v, 5) for v in ((min(p, r) - x0) / w, (y1 - max(q, s)) / h, (max(p, r) - x0) / w, (y1 - min(q, s)) / h)], **goal})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); ap.add_argument("--versions", default="versions"); todo = ap.add_subparsers(dest="todo", required=True)
    b = todo.add_parser("build"); b.add_argument("files", nargs="+"); b.add_argument("--title"); b.add_argument("--site", default="site"); b.add_argument("--single", action="store_true")
    m = todo.add_parser("marks"); m.add_argument("files", nargs="+"); m.add_argument("--out", default="pictures"); m.add_argument("--pages", nargs="+", type=int, default=[]); m.add_argument("--again", action="store_true")
    c = todo.add_parser("close"); c.add_argument("files"); c.add_argument("which", nargs="+"); c.add_argument("--note"); c.add_argument("--reply", default="")
    a = ap.parse_args()
    if a.todo == "close": a.files = a.files.split(",")
    {"build": build, "marks": show, "close": close}[a.todo](a)
