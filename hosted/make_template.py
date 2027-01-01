"""Makes comment_page.html from the page of the skill: the same page, but the marks are kept in the database of the published page."""
import sys
from pathlib import Path
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
t = src.read_text("utf-8")

def sub(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:80])
    t = t.replace(old, new)

sub('<title>Comment page</title>\n<link rel="icon" href="data:,">',
    '<title>Comment page</title>\n<meta name="claude:search" content="A page for commenting on a PDF. It shows the pages of a document one under the other, with tools at the top to draw with a pen, highlight, write numbered comments and erase. The marks are saved by themselves, and a list at the side shows open and finished ones. Also known as PDF annotation or markup page.">')
# a published page has no server that could read a new PDF or wake an agent
def cut(start, end):
    global t
    assert t.count(start) == 1 and t.count(end) == 1, start
    t = t[:t.index(start)] + t[t.index(end):]
cut('  <button id="add"', '  <div class="group" role="group" aria-label="Tools">')
cut('  <button id="review"', '  <button id="toggle"')
cut('  <div id="drop"', '  <div id="colors" class="float"')
cut('#drop{', 'details{margin-top:14px}')
sub('{ build(spot); compare(); }', 'build(spot);')               # what has changed is compared by the server
cut('/* ---------- adding a PDF ---------- */', '/* ---------- controls ---------- */')

sub('<script>\n"use strict";', '<script id="data" type="application/json">__DATA__</script>\n<script>\n"use strict";')

store = r'''
/* ---------- storage: the database of this page keeps one document for every mark ("marks") and one for every answer ("closed") ---------- */
const DATA = JSON.parse($("#data").textContent), KEY = "comment-page:" + DATA.notes.map(n => n.id).join(",") + ":";
const memo = {get: k => { try { return localStorage.getItem(KEY + k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(KEY + k, v); } catch {} }};
let db = null, stored = new Map(), answers = [], revision = 0, trouble = "", heard;
const first = new Promise(done => { heard = done; });                       // the first full answer of the database
const plain = v => Array.isArray(v) ? v.map(plain) : v && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map(k => [k, plain(v[k])])) : v;
const text = v => JSON.stringify(plain(v));
/* A mark is done if an answer names it, unless it was opened again after that answer. */
function state(m) {
  const a = answers.filter(q => (q.ids || []).includes(m.id) && q.at > (m.reopened || 0)).sort((p, q) => q.at - p.at)[0];
  return a ? {...m, status: "done", reply: String(a.reply || ""), closed: a.at} : {...m, status: "open"};
}
async function act(q) {
  await Promise.race([first, new Promise((_, no) => setTimeout(() => no(new Error("no answer")), 15000))]);
  if (q.op === "delete") { for (const id of q.ids) { const old = stored.get(id); stored.delete(id); try { await db.doc("marks/" + id).delete(); } catch (e) { if (old) stored.set(id, old); throw e; } } return {rev: ++revision}; }
  const m = JSON.parse(JSON.stringify(q.mark)), old = stored.get(m.id);
  m.note = q.note; for (const k of ["status", "reply", "closed"]) delete m[k];
  if (old && state(old).status === "done") m.reopened = Date.now(); else if (old && old.reopened) m.reopened = old.reopened;
  if (m.type === "text") { m.text = m.text.slice(0, 20000);
    const taken = n => [...stored.values()].some(p => p.type === "text" && p.note === q.note && p.n === n);
    m.n = old ? old.n : Number.isInteger(m.n) && m.n > 0 && !taken(m.n) ? m.n : 1 + Math.max(0, +memo.get("last-" + q.note) || 0, ...[...stored.values()].filter(p => p.type === "text" && p.note === q.note).map(p => p.n)); memo.set("last-" + q.note, Math.max(m.n, +memo.get("last-" + q.note) || 0)); }
  else while (m.points.length > 8000) m.points = m.points.filter((_, i) => i % 2 === 0 || i === m.points.length - 1);   // a document may hold 256 KB
  stored.set(m.id, m); const rev = ++revision;
  try { await db.doc("marks/" + m.id).set(m); } catch (e) { if (old) stored.set(m.id, old); else stored.delete(m.id); throw e; }
  return {rev, mark: state(m)};
}
/* The rest of the page asks for its data as it would ask a server. */
async function api(path, init) {
  const u = new URL(path, "http://page"), answer = (body, status = 200) => ({ok: status < 400, status, json: async () => body});
  if (u.pathname === "/api/op") {
    try { return answer(await act(JSON.parse(init.body))); }
    catch (e) { if (["invalid_argument", "quota_exceeded", "transform_error"].includes(e && e.code)) return answer({}, 400); throw e; } }
  if (u.pathname === "/api/state") return answer({project: DATA.title, colors: DATA.colors, notes: DATA.notes.map(n => ({id: n.id, title: n.title, version: n.version, rev: revision}))});
  const n = DATA.notes.find(q => q.id === (u.searchParams.get("id") || u.pathname.split("/")[2]));
  if (u.pathname === "/api/note") return answer({id: n.id, title: n.title, version: n.version, pages: n.pages, rev: revision, marks: [...stored.values()].filter(m => m.note === n.id).map(state)});
  if (u.pathname.startsWith("/words/")) return n.words ? answer(n.words) : answer([], 404);
  return answer(n.links);
}
(async () => {
  const late = setTimeout(() => { trouble = "Your marks cannot be reached yet"; }, 12000);
  try { db = await self.claude.use("db"); } catch {}
  if (!db) { clearTimeout(late); trouble = "Marks cannot be saved in this view"; return; }
  const got = {marks: false, closed: false}, lost = () => { trouble = "The connection to your marks was lost. Reload the page."; };
  const listen = (name, take) => db.collection(name).onSnapshot(snap => {
    if (take(snap.docs.map(d => ({...d.data(), id: d.id})))) { revision++; setTimeout(poll, 0); }
    if (!snap.metadata.fromCache) { got[name] = true; if (got.marks && got.closed) { clearTimeout(late); trouble = ""; heard(); } }
  }, lost);
  listen("marks", all => { const now = new Map(all.map(m => [m.id, m])), changed = now.size !== stored.size || all.some(m => text(m) !== text(stored.get(m.id))); stored = now; return changed; });
  listen("closed", all => { const changed = text(all) !== text(answers); answers = all; return changed; });
})();
'''
sub('/* ---------- saving: every change goes into a queue that survives a reload ---------- */', store.strip() + '\n\n/* ---------- saving: every change goes into a queue that survives a reload ---------- */')
sub('try { queue = JSON.parse(localStorage.getItem("queue") || "[]"); } catch {}', 'try { queue = JSON.parse(memo.get("queue") || "[]"); } catch {}')
sub('const keep = () => { try { localStorage.setItem("queue", JSON.stringify(queue)); } catch {} };', 'const keep = () => memo.set("queue", JSON.stringify(queue));')
sub('await fetch("/api/op"', 'await api("/api/op"')
sub('await fetch("/api/note?id=" + id)', 'await api("/api/note?id=" + id)')
sub('await fetch("/api/state")', 'await api("/api/state")', 2)
sub('await fetch(`/links/${id}/${version}`)', 'await api(`/links/${id}/${version}`)')
sub('await fetch(`/words/${id}/${v}`)', 'await api(`/words/${id}/${v}`)')
sub('say("Search needs the comment page restarted", true)', 'say("Search is not available in this version of the page", true)')
sub('try { localStorage.setItem("note", id); } catch {}', 'memo.set("note", id);')
sub('try { last = localStorage.getItem("note"); } catch {}', 'last = memo.get("note");')
sub('try { c = localStorage.getItem("color-" + t); } catch {}', 'c = memo.get("color-" + t);')
sub('try { localStorage.setItem("color-" + t, name); } catch {}', 'memo.set("color-" + t, name);')
sub('if ($("#status").classList.contains("bad") &&', 'if (trouble) return say(trouble, true);\n    if ($("#status").classList.contains("bad") &&')
sub('catch { say("The comment page is not running", true); }', 'catch { say("Your marks cannot be reached at the moment", true); }')
sub('img.src = `/page/${note}/${info.version}/${k + 1}.png`;', 'img.src = p.src;')
sub('img.onerror = () => setTimeout(() => { if (img.isConnected) img.src = img.src.split("?")[0] + "?again=" + Date.now(); }, 2500);', 'img.onerror = () => setTimeout(() => { if (img.isConnected && !p.src.startsWith("data:")) img.src = p.src + "?again=" + Date.now(); }, 2500);')
# a new version reloads the page, so the place where one was reading is remembered
sub('{ anchor = where(); set = -9; } pageNumber(); }', '{ anchor = where(); set = -9; memo.set("spot-" + note, JSON.stringify(anchor)); } pageNumber(); }')
sub('await load(e.target.value).catch', 'await load(e.target.value, lastSpot(e.target.value)).catch')
sub('await load(first.id); if', 'await load(first.id, lastSpot(first.id)); if')
sub('/* ---------- pages ---------- */', '/* ---------- pages ---------- */\nconst lastSpot = id => { try { const q = JSON.parse(memo.get("spot-" + id)); return q && q.k >= 0 ? q : undefined; } catch { return undefined; } };')
sub('document.title = "Comments: " + (s.project || "").split(/[\\\\/]/).pop();', 'document.title = "Comments: " + DATA.title;')
assert "fetch(" not in t and "/page/$" not in t and t.count("localStorage") == 2, "something was left"
# a name that the inserted part uses must not be declared twice
import re
names = re.findall(r"^(?:const|let|function|async function) (\w+)", t, re.M); twice = {n for n in names if names.count(n) > 1}
assert not twice, twice
dst.write_text(t, "utf-8", newline="\n"); print("written", dst.name, len(t))
