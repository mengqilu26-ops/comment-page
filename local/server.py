"""Comment page: shows the PDFs of a project in a browser, where one can draw on them and write comments.

Run:   python server.py --project FOLDER        (setup.py prepares the folder and says how to open the page)

FOLDER/comment_page/notes.json lists the PDFs. Marks are stored in FOLDER/comment_page/comments/<note>.json, and the PDF on
which they were made is kept in comments/versions, so that a rebuilt PDF does not lose them. The page is served to this
computer only. read_comments.py lists the marks and draws them."""
import argparse, functools, hashlib, html, json, os, re, secrets, shutil, socket, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from changes import changes
from links import links

HERE = Path(__file__).resolve().parent
TEXLIVE = sorted(Path("C:/texlive").glob("*/bin/win*"), reverse=True)     # its pdftotext gives word positions, the one of xpdf does not
REGISTRY = Path.home() / ".comment_page" / "projects.json"                 # the port of every project; not next to the program, as an update of a plugin replaces that folder
DPI = 170
COLORS = {"pen": {"purple": "#a21caf", "red": "#dc2626", "blue": "#1d4ed8", "green": "#15803d", "black": "#1d2730"},      # the first one is used
          "highlight": {"yellow": "#ffd400", "green": "#6fdc4b", "blue": "#5cc3ff", "pink": "#ff7ac0"}}                    # if a mark has no color
LARGEST = 200_000_000            # bytes of a PDF that is dropped on the page
SETTLE = 2.5                     # seconds without a change before a rebuilt PDF is shown (LaTeX writes it several times)


def tool(name):
    return next((str(d / (name + ".exe")) for d in TEXLIVE if (d / (name + ".exe")).exists()), shutil.which(name) or name)


def run(*args):
    return subprocess.run(args, capture_output=True, check=True, timeout=120,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def replace(src, dst):           # a program that syncs the folder may hold a file for a moment
    for k in range(20):
        try:
            os.replace(src, dst); return
        except PermissionError:
            time.sleep(0.1)
    os.replace(src, dst)


def name(text): return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40]


def new_key(notes, stem):
    """A short name for a PDF that is not in the list yet."""
    key = name(stem) or "note"
    if re.fullmatch(r"con|prn|aux|nul|(com|lpt)\d", key): key = "note_" + key      # Windows does not allow files with these names
    base, n = key, 2
    while key in notes: key, n = f"{base}_{n}", n + 1
    return key


def fold(text): return re.sub(r"[-\u2010\u00ad\s]+", "", unicodedata.normalize("NFKC", text)).lower()


def waits(m):
    """Is it the user's turn, because Claude has asked something or has made a comment that is not decided yet?"""
    return not m.get("verdict") and (m["talk"][-1]["who"] if m.get("talk") else m.get("by")) == "claude"


def port_of(project):
    """Every project keeps its own port, so that several pages can be open at the same time."""
    old = HERE / "projects.json"                           # where earlier versions kept it
    known = next((json.loads(f.read_text("utf-8")) for f in (REGISTRY, old) if f.exists()), {})
    key = str(Path(project).resolve())
    if key not in known:
        port = 8765
        while port in known.values() or not free(port): port += 1
        known[key] = port; REGISTRY.parent.mkdir(exist_ok=True); REGISTRY.write_text(json.dumps(known, ensure_ascii=False, indent=1), "utf-8")
    return known[key]


def free(port):
    with socket.socket() as s:
        if os.name != "nt": s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # a port that was closed a moment ago is free
        try: s.bind(("127.0.0.1", port)); return True
        except OSError: return False


def running(project):
    """Is the page of this project being served?"""
    if free(port_of(project)): return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port_of(project)}/api/state", timeout=5) as r:
            return json.loads(r.read()).get("project") == str(Path(project).resolve())
    except (OSError, ValueError): return False


def turned(pdf):
    """The numbers of the pages that are shown on their side, such as those of pdflscape. pdftotext gives the size of a page before
    it is turned, but the places of its words after that."""
    try: out = run(tool("pdfinfo"), "-f", "1", "-l", "99999", str(pdf)).decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError) as err: print("landscape pages are not recognized, pdfinfo does not work -", err, flush=True); return set()
    return {int(n) for n, turn in re.findall(r"^Page\s+(\d+) rot:\s+(-?\d+)", out, re.M) if int(turn) % 180}


class Version:
    """One state of a PDF: its pages, their sizes, their words, and a fingerprint of the text of every page."""
    def __init__(self, vid, pdf):
        self.id, self.pdf, self.pages, self.words = vid, pdf, [], []
        text = run(tool("pdftotext"), "-bbox", "-enc", "UTF-8", str(pdf), "-").decode("utf-8", "replace"); side = turned(pdf)
        for m in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', text, re.S):
            w, h = float(m[1]), float(m[2])
            if len(self.pages) + 1 in side: w, h = h, w
            words = [(float(a) / w, float(b) / h, float(c) / w, float(d) / h, html.unescape(t)) for a, b, c, d, t in
                     re.findall(r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)">(.*?)</word>', m[3])]
            body = [q for q in words if 0.065 < q[1] < 0.93]          # without the page number
            key = "|".join("%.3f %.3f %s" % (q[0], q[1], q[4]) for q in body)
            self.words.append(words)
            self.pages.append({"w": w, "h": h, "hash": hashlib.sha1(key.encode()).hexdigest()[:12]})
        if not self.pages:
            raise ValueError("no pages")

    @functools.cached_property
    def links(self):             # the page is a picture, so the page program lays the links of the PDF over it
        try: return links(self.pdf.read_bytes())
        except Exception as err: print("no links from", self.pdf.name, "-", repr(err), flush=True); return []


class Store:
    def __init__(self, project):
        self.project = Path(project).resolve(); self.base = self.project / "comment_page"
        self.listed, self.known = None, {}
        self.data = self.base / "comments"; self.kept = self.data / "versions"
        self.kept.mkdir(parents=True, exist_ok=True); self.heard, self.asked = -1e9, {}      # when an agent last waited, and what the user has asked for since
        tag = hashlib.sha1(str(self.data).encode()).hexdigest()[:8]
        self.cache = Path(tempfile.gettempdir()) / ("comment_page_" + tag); self.cache.mkdir(exist_ok=True)
        self.lock, self.slots, self.drawing = threading.RLock(), threading.Semaphore(3), {}
        self.versions, self.current, self.stat, self.compared = {}, {}, {}, {}

    @property
    def notes(self):
        """The list of PDFs. A PDF that is added while the page is open appears after a reload."""
        f = self.base / "notes.json"; stamp = f.stat().st_mtime_ns
        if stamp != self.listed:
            try: self.known, self.listed = json.loads(f.read_text("utf-8")), stamp
            except ValueError as err: print("cannot read notes.json -", err, flush=True)
        return self.known

    # the PDF files
    def latest(self, note):
        """The version to show. A PDF that is being written at the moment is left out until it is complete."""
        with self.lock:
            pdf = (self.base / self.notes[note]["pdf"]).resolve(); why = "cannot be read"
            try:
                st = pdf.stat(); sig = (st.st_mtime_ns, st.st_size)
                if self.stat.get(note) == sig:
                    return self.current[note]
                if time.time() - st.st_mtime > SETTLE or note not in self.current:
                    raw = pdf.read_bytes()
                    if b"%%EOF" not in raw[-1024:]: why = "is not a complete PDF"     # some programs add a few bytes after the end
                    else:
                        vid = hashlib.sha1(raw).hexdigest()[:12]; copy = self.cache / f"{note}_{vid}.pdf"
                        if not copy.exists():
                            copy.write_bytes(raw)
                        v = self.versions.get((note, vid)) or Version(vid, copy)
                        self.versions[note, vid] = self.current[note] = v; self.stat[note] = sig
            except (OSError, ValueError, subprocess.SubprocessError) as err:
                print("cannot read", pdf.name, "-", err, flush=True)
            if note not in self.current:
                raise FileNotFoundError(f"{pdf.name} {why if pdf.exists() else 'does not exist'}")
            return self.current[note]

    def version(self, note, vid):
        with self.lock:
            if (note, vid) not in self.versions:
                for folder in (self.kept, self.cache):
                    if (folder / f"{note}_{vid}.pdf").exists():
                        self.versions[note, vid] = Version(vid, folder / f"{note}_{vid}.pdf"); break
            return self.versions[note, vid]

    def image(self, note, vid, page):
        out = self.cache / f"{note}_{vid}_{page}.png"
        if not out.exists():
            v = self.version(note, vid)
            if not 1 <= page <= len(v.pages):
                raise KeyError(page)
            with self.lock:
                one = self.drawing.setdefault(out.name, threading.Lock())
            with one, self.slots:                          # every page is drawn once, at most three at the same time
                if not out.exists():
                    tmp = self.cache / f"tmp_{note}_{vid}_{page}"
                    run(tool("pdftoppm"), "-r", str(DPI), "-f", str(page), "-l", str(page), "-png", "-singlefile", str(v.pdf), str(tmp))
                    replace(str(tmp) + ".png", out)
        return out

    def prepare(self):
        """Draws the pages of the current versions in the background, one after the other, so that scrolling is quick."""
        ready = set()
        while True:
            for note in list(self.notes):
                try:
                    v = self.latest(note)
                    if v.id in ready: continue
                    for page in range(1, len(v.pages) + 1):
                        if self.current[note] is not v: break
                        self.image(note, v.id, page)
                    else: ready.add(v.id); self.tidy(note, v.id)
                except Exception as err: print("not prepared:", note, repr(err), flush=True)
            time.sleep(3)

    def tidy(self, note, vid):
        """Deletes the page pictures of earlier versions, which would pile up with every build. They are drawn again if they are needed."""
        for f in self.cache.glob(f"{note}_*.png"):
            if re.fullmatch(re.escape(note) + r"_(?!" + vid + r")[0-9a-f]{12}_\d+\.png", f.name):
                try: f.unlink()
                except OSError: pass

    # the button "Send to Claude"
    def listening(self): return time.monotonic() - self.heard < 8

    def wait(self):
        """An agent asks if the button was pressed."""
        with self.lock: self.heard = time.monotonic(); asked, self.asked = self.asked, {}; return asked

    def send(self, what, about=""):
        """A button was pressed: "marks", or "review:<note>". It is kept until an agent waits; the page shows that, and the user can take it back."""
        if what != "marks" and not (what.startswith("review:") and what[7:] in self.notes): raise ValueError("unknown request")
        with self.lock: self.asked[what] = about[:2000]

    def unsend(self, what):
        with self.lock: self.asked.pop(what, None)

    def button(self): return {"listening": self.listening(), "sent": "marks" in self.asked, "asked": list(self.asked)}

    # the marks
    def load(self, note):
        f = self.data / f"{note}.json"
        return json.loads(f.read_text("utf-8")) if f.exists() else {"rev": 0, "last": 0, "marks": []}

    def save(self, note, d):
        d["rev"] += 1
        tmp = self.data / f"{note}.json.tmp"
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8"); replace(tmp, self.data / f"{note}.json")

    def put(self, note, m):
        """Add a mark or change one."""
        with self.lock:
            d = self.load(note); old = next((q for q in d["marks"] if q["id"] == m["id"]), None); clean = self.check(note, m, old)
            if clean["type"] == "text":
                n = m.get("n")
                if old: clean["n"] = old["n"]
                elif type(n) is int and 0 < n <= d["last"] and all(q.get("n") != n for q in d["marks"]): clean["n"] = n     # an erased comment comes back
                else: d["last"] += 1; clean["n"] = d["last"]
            if old: d["marks"][d["marks"].index(old)] = clean
            else: d["marks"].append(clean)
            self.keep(note, clean["version"]); self.save(note, d); return d["rev"], clean

    def keep(self, note, vid):
        """Keeps the PDF on which a mark was made."""
        copy = self.kept / f"{note}_{vid}.pdf"
        if not copy.exists() and (note, vid) in self.versions: shutil.copyfile(self.versions[note, vid].pdf, copy)

    def ask(self, note, ids, text):
        """Claude asks something about open marks. The question appears beside the mark, and it is the user's turn."""
        if not text.strip(): raise ValueError("the question is empty")
        with self.lock:
            d = self.load(note); hit = 0
            for q in d["marks"]:
                if q["status"] == "open" and (q["id"] in ids or str(q.get("n")) in ids):
                    q.setdefault("talk", []).append({"who": "claude", "text": text[:5000], "at": time.time() * 1000}); q.pop("verdict", None); hit += 1
            if hit: self.save(note, d)
            return d["rev"], hit

    def answer(self, note, i, text, at, verdict=None):
        """The user answers a question of Claude, or accepts or dismisses one of its comments."""
        with self.lock:
            d = self.load(note); q = next((q for q in d["marks"] if q["id"] == i), None)
            if not q: raise ValueError("this mark does not exist")
            if verdict not in (None, "accepted", "dismissed") or (verdict and q.get("by") != "claude"): raise ValueError("bad answer")
            said = {"who": "user", "text": text[:5000], "at": float(at)}
            if text.strip() and said not in q.get("talk", []): q.setdefault("talk", []).append(said)      # the page may send it twice
            if verdict: q["verdict"] = verdict
            if verdict == "dismissed": q["status"], q["closed"] = "done", time.strftime("%Y-%m-%d %H:%M"); q.pop("reply", None)
            elif q["status"] == "done": q["status"] = "open"; q.pop("reply", None); q.pop("closed", None)      # it was closed in the meantime
            self.save(note, d); return d["rev"], q

    def find(self, v, words, page=None):
        """The one place where these words stand: the page and the boxes of the words."""
        want = fold(words); hits = []
        if not want: raise ValueError("no words given")
        for k, listed in enumerate(v.words, 1):
            if page and k != page: continue
            text, owner = "", []
            for i, w in enumerate(listed): part = fold(w[4]); text += part; owner += [i] * len(part)
            at = text.find(want)
            while at >= 0: hits.append((k, sorted(set(owner[at:at + len(want)])))); at = text.find(want, at + 1)
        where = f" on page {page}" if page else ""
        if not hits: raise ValueError(f"these words were not found{where}")
        if len(hits) > 1: raise ValueError(f"these words stand in {len(hits)} places{where} (pages {', '.join(map(str, sorted({h[0] for h in hits})))}); quote more of the sentence")
        k, which = hits[0]; rows = []
        for x0, y0, x1, y1, _ in (v.words[k - 1][i] for i in which):
            if rows and abs(rows[-1][1] - y0) < (y1 - y0) / 2 and -.002 <= x0 - rows[-1][2] < .05: rows[-1][1:] = [min(rows[-1][1], y0), x1, max(rows[-1][3], y1)]
            else: rows.append([x0, y0, x1, y1])
        return k, [[round(q, 5) for q in row] for row in rows[:40]]

    def review(self, note, items):
        """Claude puts its own comments on the current version: [{"words": ..., "page": ..., "text": ...}]; words or page may be left out."""
        v = self.latest(note); wrong = []; added = []
        with self.lock:
            d = self.load(note); self.asked.pop("review:" + note, None)
            for k, q in enumerate(items, 1):
                try:
                    text, page = str(q.get("text") or "").strip(), int(q["page"]) if q.get("page") else None
                    if not text: raise ValueError("the text is empty")
                    if page and not 1 <= page <= len(v.pages): raise ValueError(f"there is no page {page}")
                    if q.get("words"): page, boxes = self.find(v, str(q["words"]), page)
                    elif page: boxes = []
                    else: raise ValueError("neither words nor a page given")
                except (ValueError, TypeError, AttributeError) as err: wrong.append(f"comment {k}: {err}"); continue
                x = .035 if boxes and max(b[2] for b in boxes) < .53 else .965; y = (boxes[0][1] + boxes[0][3]) / 2 if boxes else .04       # in the margin next to the words
                while any(m["type"] == "text" and m["status"] == "open" and m["version"] == v.id and m["page"] == page and abs(m["x"] - x) < .03 and abs(m["y"] - y) < .02 for m in d["marks"]) and y < .97: y += .021
                d["last"] += 1
                d["marks"].append({"id": secrets.token_hex(6), "type": "text", "by": "claude", "page": page, "version": v.id, "hash": v.pages[page - 1]["hash"], "status": "open",
                                   "created": time.time() * 1000 + k, "x": x, "y": round(y, 5), "text": text[:20000], "boxes": boxes, "n": d["last"]}); added.append(d["last"])
            if added: self.keep(note, v.id); self.save(note, d)
            return d["rev"], added, wrong

    def compare(self, note, before, after):
        key = note, before, after
        if key not in self.compared: self.compared[key] = changes(self.version(note, before).words, self.version(note, after).words)
        return self.compared[key]

    def add(self, title, raw):
        """Adds a PDF that was dropped on the page. A copy is kept in comment_page/pdfs, as a browser does not tell where the file is."""
        if b"%PDF-" not in raw[:1024]: raise ValueError("this is not a PDF")
        if b"%%EOF" not in raw[-1024:]: raise ValueError("this PDF is not complete")
        vid = hashlib.sha1(raw).hexdigest()[:12]
        with self.lock:
            notes = dict(self.notes)
            for k in notes:                                # the same file is opened, not added twice
                try:
                    if self.latest(k).id == vid: return k
                except FileNotFoundError: pass
            folder = self.base / "pdfs"; folder.mkdir(exist_ok=True)
            key = new_key({**notes, **{f.stem: 0 for f in folder.glob("*.pdf")}}, title); copy = self.cache / f"{key}_{vid}.pdf"; copy.write_bytes(raw)
            try: self.versions[key, vid] = Version(vid, copy)
            except (ValueError, subprocess.SubprocessError):
                copy.unlink(); raise ValueError("this PDF cannot be read; it may be damaged or need a password") from None
            (folder / f"{key}.pdf").write_bytes(raw); notes[key] = {"title": title[:200] or key, "pdf": f"pdfs/{key}.pdf"}
            tmp = self.base / "notes.json.tmp"; tmp.write_text(json.dumps(notes, ensure_ascii=False, indent=1), "utf-8"); replace(tmp, self.base / "notes.json")
            self.listed = None; return key

    def delete(self, note, ids):
        with self.lock:
            d = self.load(note); d["marks"] = [q for q in d["marks"] if q["id"] not in ids]
            self.save(note, d); return d["rev"]

    def done(self, note, ids, reply):
        with self.lock:
            d = self.load(note); hit = 0
            for q in d["marks"]:
                if q["id"] in ids or str(q.get("n")) in ids:
                    q["status"], q["reply"], q["closed"] = "done", reply, time.strftime("%Y-%m-%d %H:%M"); hit += 1
            if hit: self.save(note, d)
            return d["rev"], hit

    def check(self, note, m, old=None):
        num = lambda q: round(min(max(float(q), -1.0), 2.0), 5)
        if not re.fullmatch(r"[a-z0-9]{6,20}", str(m["id"])) or m["type"] not in ("pen", "highlight", "text"):
            raise ValueError("bad mark")
        vid, page = str(m["version"]), int(m["page"])
        try:
            v = self.version(note, vid)
            if not 1 <= page <= len(v.pages): raise ValueError("bad page")
            mark = v.pages[page - 1]["hash"]
        except KeyError:         # the copy of this version is not here (it is left out of git); a mark that is known can still be changed
            if not old or (old["version"], old["page"]) != (vid, page): raise
            mark = old["hash"]
        c = {"id": m["id"], "type": m["type"], "page": page, "version": vid, "hash": mark,
             "status": "done" if m.get("status") == "done" else "open", "created": float(m["created"])}
        if m["type"] == "text":
            c["x"], c["y"], c["text"] = num(m["x"]), num(m["y"]), str(m["text"])[:20000]
        else:
            c["points"] = [[num(a), num(b)] for a, b in m["points"][:20000]]
            if m.get("color") in COLORS[m["type"]]: c["color"] = m["color"]
        for k in ("reply", "closed"):
            if m.get(k): c[k] = str(m[k])[:5000]
        known = old or m         # what Claude has written is taken from the page only if an erased mark comes back
        if known.get("by") == "claude" and m["type"] == "text":
            c["by"], c["boxes"] = "claude", [[num(v) for v in b[:4]] for b in known.get("boxes", [])[:40]]
            if m.get("verdict") in ("accepted", "dismissed"): c["verdict"] = m["verdict"]
        talk = [{"who": "claude" if q["who"] == "claude" else "user", "text": str(q["text"])[:5000], "at": float(q["at"])} for q in known.get("talk", [])[:500]]
        if talk: c["talk"] = talk
        return c


def make_handler(store, port):
    hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a): pass

        def send(self, code, body, kind="application/json; charset=utf-8", cache="no-store"):
            if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            for k, val in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", cache), ("X-Content-Type-Options", "nosniff")):
                self.send_header(k, val)
            self.end_headers(); self.wfile.write(body)

        def allowed(self):       # only pages of this server may ask, so that no other web page can read or change the marks
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (origin is None or origin in {"http://" + h for h in hosts})

        def guarded(self, act):
            if not self.allowed():
                self.close_connection = True; return self.send(403, {"error": "not allowed"})
            try: act()
            except (KeyError, ValueError, TypeError) as err: self.send(400, {"error": str(err)})
            except FileNotFoundError as err: self.send(404, {"error": str(err)})
            except (ConnectionError, TimeoutError): self.close_connection = True
            except Exception as err:
                print("error:", repr(err), flush=True); self.send(500, {"error": str(err)})

        def do_GET(self): self.guarded(self.get)
        def do_POST(self): self.guarded(self.post)

        def get(self):
            u = urlparse(self.path)
            if u.path == "/":
                return self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/state":
                out = []
                for k, q in store.notes.items():
                    try: out.append({"id": k, "title": q["title"], "version": store.latest(k).id, "rev": store.load(k)["rev"]})
                    except FileNotFoundError: out.append({"id": k, "title": q["title"], "version": None, "rev": 0})
                return self.send(200, {"project": str(store.project), "notes": out, "colors": COLORS})
            if u.path == "/api/button": return self.send(200, store.button())
            if u.path == "/api/note":
                k = parse_qs(u.query)["id"][0]; v = store.latest(k); d = store.load(k)
                return self.send(200, {"id": k, "title": store.notes[k]["title"], "version": v.id, "pages": v.pages, "rev": d["rev"], "marks": d["marks"]})
            m = re.fullmatch(r"/links/(\w+)/([0-9a-f]{12})", u.path)
            if m and m[1] in store.notes: return self.send(200, store.version(m[1], m[2]).links)
            m = re.fullmatch(r"/changes/(\w+)/([0-9a-f]{12})/([0-9a-f]{12})", u.path)
            if m and m[1] in store.notes: return self.send(200, store.compare(m[1], m[2], m[3]))
            m = re.fullmatch(r"/words/(\w+)/([0-9a-f]{12})", u.path)          # for the search on the page
            if m and m[1] in store.notes:
                words = [[[round(a, 5), round(b, 5), round(c, 5), round(d, 5), t] for a, b, c, d, t in page] for page in store.version(m[1], m[2]).words]
                return self.send(200, words, cache="private, max-age=31536000, immutable")
            m = re.fullmatch(r"/page/(\w+)/([0-9a-f]{12})/(\d+)\.png", u.path)
            if m and m[1] in store.notes:
                return self.send(200, store.image(m[1], m[2], int(m[3])).read_bytes(), "image/png", "private, max-age=31536000, immutable")
            self.send(404, {"error": "not found"})

        def post(self):
            size = int(self.headers.get("Content-Length", 0)); u = urlparse(self.path)
            if u.path == "/api/add" and 0 < size <= LARGEST and self.headers.get("Content-Type") == "application/pdf":
                return self.send(200, {"id": store.add(parse_qs(u.query).get("title", [""])[0].strip(), self.rfile.read(size))})
            if self.path != "/api/op" or size > 5_000_000 or not self.headers.get("Content-Type", "").startswith("application/json"):
                self.close_connection = True; return self.send(400, {"error": "bad request"})
            q = json.loads(self.rfile.read(size))
            if q["op"] == "wait": asked = store.wait(); return self.send(200, {"sent": "marks" in asked, "asked": asked})
            if q["op"] == "send": store.send(str(q.get("what", "marks")), str(q.get("about", ""))); return self.send(200, store.button())
            if q["op"] == "unsend": store.unsend(str(q.get("what", "marks"))); return self.send(200, store.button())
            note = q["note"]; store.notes[note]
            if q["op"] == "put": rev, mark = store.put(note, q["mark"]); return self.send(200, {"rev": rev, "mark": mark})
            if q["op"] == "delete": return self.send(200, {"rev": store.delete(note, set(q["ids"]))})
            if q["op"] == "done":
                rev, hit = store.done(note, set(map(str, q["ids"])), str(q.get("reply", ""))); return self.send(200, {"rev": rev, "changed": hit})
            if q["op"] == "answer": rev, mark = store.answer(note, str(q["id"]), str(q.get("text", "")), q["at"], q.get("verdict")); return self.send(200, {"rev": rev, "mark": mark})
            if q["op"] == "ask": rev, hit = store.ask(note, set(map(str, q["ids"])), str(q["text"])); return self.send(200, {"rev": rev, "changed": hit})
            if q["op"] == "review": rev, added, wrong = store.review(note, list(q["items"])); return self.send(200, {"rev": rev, "added": added, "wrong": wrong})
            raise ValueError("unknown operation")
    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"     # on Windows a second server could otherwise take the same port


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--project", required=True); ap.add_argument("--port", type=int)
    a = ap.parse_args()
    if not (Path(a.project) / "comment_page" / "notes.json").exists(): sys.exit("no comment_page/notes.json in this folder: run setup.py first")
    a.port = a.port or port_of(a.project)
    if running(a.project): sys.exit(f"already running: http://localhost:{a.port}")
    if not free(a.port): sys.exit(f"port {a.port} is used by another program")
    store = Store(a.project)
    print(f"comment page: http://localhost:{a.port}", flush=True)
    threading.Thread(target=store.prepare, daemon=True).start()
    Server(("127.0.0.1", a.port), make_handler(store, a.port)).serve_forever()
