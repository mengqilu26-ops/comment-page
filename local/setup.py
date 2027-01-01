"""Prepares the comment page of a project and says how to open it. It can be run again at any time, also to add a PDF.

python setup.py --project FOLDER --add "file.pdf" "Title" --add "other.pdf" "Other title"

--project  the folder of the paper; comment_page/ is made in it, with the list of PDFs and the marks
--session  only for the Claude Code desktop app: the folder in which the session was started; its .claude/launch.json gets
           the entry for preview_start"""
import argparse, json, os, re, sys
from pathlib import Path
from server import HERE, port_of, running

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser(); ap.add_argument("--project", required=True); ap.add_argument("--session")
ap.add_argument("--add", nargs="+", action="append", default=[], metavar=("PDF", "TITLE")); a = ap.parse_args()
project, session = Path(a.project).resolve(), Path(a.session).resolve() if a.session else None
if not project.is_dir() or (session and not session.is_dir()): sys.exit("the project folder or the session folder does not exist")
name = lambda text: re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40]

page = project / "comment_page"; listed = page / "notes.json"
notes = json.loads(listed.read_text("utf-8")) if listed.exists() else {}
for pdf, *title in a.add:
    pdf = Path(pdf).resolve()
    if not pdf.is_file() or pdf.suffix.lower() != ".pdf": sys.exit(f"not a PDF file: {pdf}")
    title = " ".join(title) or pdf.stem
    key = next((k for k, q in notes.items() if (page / q["pdf"]).resolve() == pdf), None)
    if key is None:
        key = base = name(pdf.stem) or "note"; n = 2
        while key in notes: key, n = f"{base}_{n}", n + 1
    try: where = os.path.relpath(pdf, page).replace("\\", "/")
    except ValueError: where = str(pdf)                    # on another drive
    notes[key] = {"title": title, "pdf": where}
if not notes: sys.exit("no PDF yet: use --add")
page.mkdir(exist_ok=True); listed.write_text(json.dumps(notes, ensure_ascii=False, indent=1), "utf-8")
if not (page / ".gitignore").exists(): (page / ".gitignore").write_text("# copies of the PDFs on which marks were made\ncomments/versions/\n", "utf-8")

port = port_of(project); entry = "comment-page-" + (name(project.name) or "project").replace("_", "-")
if session:
    launch = session / ".claude" / "launch.json"; launch.parent.mkdir(exist_ok=True)
    conf = json.loads(launch.read_text("utf-8")) if launch.exists() else {"version": "0.0.1", "configurations": []}
    conf["configurations"] = [q for q in conf.get("configurations", []) if q.get("name") != entry] + [
        {"name": entry, "runtimeExecutable": sys.executable, "runtimeArgs": ["-B", str(HERE / "server.py"), "--project", str(project), "--port", str(port)], "port": port}]
    launch.write_text(json.dumps(conf, ensure_ascii=False, indent=2), "utf-8")

for k, q in notes.items(): print(f"[{k}] {q['title']}: {q['pdf']}")
if running(project): print(f"RUNNING already at http://localhost:{port}" + (" (open it with preview_start and this url)" if session else ""))
elif session: print(f"READY. Start and open it with preview_start, name {entry}  (http://localhost:{port})")
else: server = HERE / "server.py"; print(f'READY. Start it in the background with\n  "{sys.executable}" -B "{server}" --project "{project}"\nand open http://localhost:{port}')
