"""Compares the words of two versions of a PDF, so that the page can show what a rebuild has changed. Only text is compared, not figures."""
import difflib
from collections import Counter

HYPHENS = str.maketrans("", "", "-\u2010\u00ad")


def tokens(pages):
    """The words of all pages as (key, text, boxes). A word broken at the end of a line is one word, so that new line breaks are no change."""
    out, broken = [], False
    for k, page in enumerate(pages, 1):
        last = None
        for x0, y0, x1, y1, text in page:
            if not 0.065 < y0 < 0.93: continue             # the page number and the running title
            box = [k, x0, y0, x1, y1]
            if broken and (last is None or y0 > last[1] + (last[3] - last[1]) / 2):
                key, said, boxes = out[-1]; out[-1] = (key + text.translate(HYPHENS), said[:-1] + text, boxes + [box])
            else: out.append((text.translate(HYPHENS) or text, text, [box]))
            broken = len(text) > 1 and text[-1] in "-\u2010"; last = (x0, y0, x1, y1)
    return out


def rows(boxes):
    """Puts the boxes of words that follow each other on one line together."""
    out = []
    for k, x0, y0, x1, y1 in boxes:
        q = out[-1] if out else None
        if q and q[0] == k and abs(q[2] - y0) < (y1 - y0) / 2 and -.002 <= x0 - q[3] < .05: q[2], q[3], q[4] = min(q[2], y0), x1, max(q[4], y1)
        else: out.append([k, x0, y0, x1, y1])
    return [[q[0]] + [round(v, 5) for v in q[1:]] for q in out]


def changes(before, after):
    """A list of {"boxes": [[page, x0, y0, x1, y1], ...], "old": the words that were there before, "gone": nothing took their place}."""
    a, b = tokens(before), tokens(after); ka, kb = [t[0] for t in a], [t[0] for t in b]; ops = []
    for kind, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb).get_opcodes():
        if kind == "equal": continue
        if ops and j1 - ops[-1][3] <= 2 and j1 > ops[-1][3] and i2 > i1 and j2 > j1 and ops[-1][1] > ops[-1][0] and ops[-1][3] > ops[-1][2]: ops[-1][1], ops[-1][3] = i2, j2    # one or two equal words between two changes
        else: ops.append([i1, i2, j1, j2])
    # a block that only stands somewhere else now, such as a caption or a footnote, is no change
    left = Counter(tuple(ka[i1:i2]) for i1, i2, j1, j2 in ops if j1 == j2 and i2 - i1 > 3); right = Counter(tuple(kb[j1:j2]) for i1, i2, j1, j2 in ops if i1 == i2 and j2 - j1 > 3)
    moved = left & right; skip = [moved.copy(), moved.copy()]; out = []
    for i1, i2, j1, j2 in ops:
        if i1 == i2 or j1 == j2:
            side, key = (0, tuple(ka[i1:i2])) if j1 == j2 else (1, tuple(kb[j1:j2]))
            if skip[side][key] > 0: skip[side][key] -= 1; continue
        old = " ".join(t[1] for t in a[i1:i2]); old = old if len(old) < 400 else old[:400] + " ..."
        if j1 < j2: boxes = rows([q for t in b[j1:j2] for q in t[2]])
        elif j1 < len(b): k, x0, y0, x1, y1 = b[j1][2][0]; boxes = [[k, max(0, x0 - .004), y0, x0, y1]]       # a thin line where the words were
        elif b: k, x0, y0, x1, y1 = b[-1][2][-1]; boxes = [[k, x1, y0, min(1, x1 + .004), y1]]
        else: continue
        out.append({"boxes": boxes, "old": old, "gone": j1 == j2})
    return out
