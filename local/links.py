"""Reads the links of a PDF: where they are on each page and where they lead. Uses the standard library only.

links(raw) gives one list per page. Every entry has "box" = [x0, y0, x1, y1] in fractions of the page, measured from its
upper left corner, and either "page" (counted from 1) and "y", or "url". Encrypted files and rotated pages give no links."""
import re, zlib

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
