"""Comment page: shows the PDFs of a project in a browser, where one can draw on them and write comments.

Run:   python server.py --project FOLDER        (setup.py prepares the folder and says how to open the page)

FOLDER/comment_page/notes.json lists the PDFs. Marks are stored in FOLDER/comment_page/comments/<note>.json, and the PDF on
which they were made is kept in comments/versions, so that a rebuilt PDF does not lose them. The page is served to this
computer only. read_comments.py lists the marks and draws them."""
import argparse, functools, hashlib, html, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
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
        self.kept.mkdir(parents=True, exist_ok=True); self.heard, self.sent = -1e9, False      # when an agent last waited for the button, and if it was pressed
        tag = hashlib.sha1(str(self.data).encode()).hexdigest()[:8]
        self.cache = Path(tempfile.gettempdir()) / ("comment_page_" + tag); self.cache.mkdir(exist_ok=True)
        self.lock, self.slots, self.drawing = threading.RLock(), threading.Semaphore(3), {}
        self.versions, self.current, self.stat = {}, {}, {}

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
        with self.lock: self.heard = time.monotonic(); sent, self.sent = self.sent, False; return sent

    def send(self):
        """The button was pressed. Without an agent that waits, nothing is kept, so that it does not start much later."""
        with self.lock: self.sent = self.listening(); return self.sent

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
            keep = self.kept / f"{note}_{clean['version']}.pdf"
            if not keep.exists() and (note, clean["version"]) in self.versions:
                shutil.copyfile(self.version(note, clean["version"]).pdf, keep)
            self.save(note, d); return d["rev"], clean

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
            if u.path == "/api/button": return self.send(200, {"listening": store.listening(), "sent": store.sent and store.listening()})
            if u.path == "/api/note":
                k = parse_qs(u.query)["id"][0]; v = store.latest(k); d = store.load(k)
                return self.send(200, {"id": k, "title": store.notes[k]["title"], "version": v.id, "pages": v.pages, "rev": d["rev"], "marks": d["marks"]})
            m = re.fullmatch(r"/links/(\w+)/([0-9a-f]{12})", u.path)
            if m and m[1] in store.notes: return self.send(200, store.version(m[1], m[2]).links)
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
            if q["op"] == "wait": return self.send(200, {"sent": store.wait()})
            if q["op"] == "send": return self.send(200, {"sent": store.send()})
            note = q["note"]; store.notes[note]
            if q["op"] == "put": rev, mark = store.put(note, q["mark"]); return self.send(200, {"rev": rev, "mark": mark})
            if q["op"] == "delete": return self.send(200, {"rev": store.delete(note, set(q["ids"]))})
            if q["op"] == "done":
                rev, hit = store.done(note, set(map(str, q["ids"])), str(q.get("reply", ""))); return self.send(200, {"rev": rev, "changed": hit})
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
