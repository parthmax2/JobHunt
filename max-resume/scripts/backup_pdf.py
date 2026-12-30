"""Draws the resume template as a PDF without LaTeX, so the design is the same when no compiler is installed.
Used by build_pdf.py; standard library only. It knows the commands in assets/resume_template.tex and refuses anything else,
so nothing is ever left out silently."""
import re, struct, zlib
from pathlib import Path

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"
BODY, LEAD, INDENT = 10, 12.6, 11.5
SKIP = {"noindent", "smash", "mbox", "par", "resumeBody", "relax", "selectfont", "raggedright", "hfill", "strut"}
SIGNS = {"textbar": "|", "textbackslash": "\\", "textasciitilde": "~", "textasciicircum": "^", "enspace": "\u00a0\u00a0", "quad": "\u00a0\u00a0\u00a0", "textendash": "–",
         "textemdash": "—", "textbullet": "•", "ldots": "…", "dots": "…", "textquotesingle": "'", "textperiodcentered": "·", "sep": "\u00a0\u00a0| \u00a0"}


class CannotDraw(Exception):
    pass


class Font:
    def __init__(self, name):
        b = (FONTS / f"{name}.otf").read_bytes()
        at = {b[i:i + 4].decode(): struct.unpack(">II", b[i + 8:i + 16]) for i in range(12, 12 + 16 * struct.unpack(">H", b[4:6])[0], 16)}
        self.name, (o, size) = name, at["CFF "]
        self.cff, self.em = b[o:o + size], struct.unpack(">H", b[at["head"][0] + 18:at["head"][0] + 20])[0]
        many, hmtx, cmap = struct.unpack(">H", b[at["hhea"][0] + 34:at["hhea"][0] + 36])[0], at["hmtx"][0], at["cmap"][0]
        glyphs = {}
        for i in range(struct.unpack(">H", b[cmap + 2:cmap + 4])[0]):
            t = cmap + struct.unpack(">I", b[cmap + 8 + 8 * i:cmap + 12 + 8 * i])[0]
            if struct.unpack(">H", b[t:t + 2])[0] != 4:
                continue
            n = struct.unpack(">H", b[t + 6:t + 8])[0] // 2
            row = lambda k, sign="H": struct.unpack(f">{n}{sign}", b[t + k:t + k + 2 * n])
            ends, starts, deltas, ranges = row(14), row(16 + 2 * n), row(16 + 4 * n, "h"), row(16 + 6 * n)
            for k in range(n):
                for c in range(starts[k], min(ends[k], 0xFFFE) + 1):
                    g = c
                    if ranges[k]:
                        p = t + 16 + 6 * n + 2 * k + ranges[k] + 2 * (c - starts[k])
                        g = struct.unpack(">H", b[p:p + 2])[0]
                    if g:
                        glyphs[c] = (g + deltas[k]) % 65536
        self.wide = {}
        for code in range(32, 256):
            try:
                c = ord(bytes([code]).decode("cp1252"))
            except UnicodeDecodeError:
                continue
            c = 32 if c == 160 else c
            if c in glyphs:
                p = hmtx + 4 * min(glyphs[c], many - 1)
                self.wide[code] = struct.unpack(">H", b[p:p + 2])[0] * 1000 / self.em

    def width(self, text, size):
        return sum(self.wide[x] for x in code(text, self)) * size / 1000


def code(text, font):
    try:
        out = text.encode("cp1252")
    except UnicodeEncodeError as e:
        raise CannotDraw(f"the character {text[e.start]!r} is not in the font; write it another way")
    if any(x not in font.wide for x in out):
        raise CannotDraw(f"the font has no sign for something in {text!r}")
    return out


# ---------- reading the .tex ----------
def group(t, i):
    """The text inside the {...} that starts at or after i, and where it ends."""
    while i < len(t) and t[i].isspace():
        i += 1
    if t[i:i + 1] != "{":
        raise CannotDraw(f"expected {{ near: {t[i:i + 40]!r}")
    deep, k = 0, i
    while k < len(t):
        if t[k] == "\\":
            k += 2
            continue
        deep += {"{": 1, "}": -1}.get(t[k], 0)
        if deep == 0:
            return t[i + 1:k], k + 1
        k += 1
    raise CannotDraw("a { is never closed")


def points(v):
    m = re.fullmatch(r"\s*(-?[\d.]+)\s*(pt|em|ex|in|cm|mm)\s*", v)
    if not m:
        raise CannotDraw(f"unknown length {v!r}")
    return float(m[1]) * {"pt": 1, "em": 10, "ex": 4.5, "in": 72.27, "cm": 28.45, "mm": 2.845}[m[2]]


def inline(t, bold=False, size=BODY, link=None, under=False):
    """TeX words -> [(text, bold, size, link, underlined)]; a line break is ("\\n", extra space)."""
    out, i, plain = [], 0, ""

    def flush():
        nonlocal plain
        if plain:
            text = re.sub(r"[ \t\r\n]+", " ", plain).replace("---", "—").replace("--", "–").replace("``", "“").replace("''", "”").replace("`", "‘").replace("'", "’").replace("~", "\u00a0")
            out.append((text.replace("\ue001", "~").replace("\ue002", "'").replace("\ue003", "-"), bold, size, link, under))
        plain = ""
    while i < len(t):
        c = t[i]
        if c == "{":
            flush()
            inner, i = group(t, i)
            out += inline(inner, bold, size, link, under)
        elif c == "$":
            raise CannotDraw("maths ($...$) can't be drawn here; write it as text")
        elif c != "\\":
            plain, i = plain + c, i + 1
        else:
            m = re.match(r"\\([A-Za-z]+)\*?\s*|\\(.)", t[i:], re.S)
            word, i = m[1] or m[2], i + m.end()
            if word == "\\":
                flush()
                gap = re.match(r"\s*\[([^\]]*)\]", t[i:])
                out.append(("\n", points(gap[1]) if gap else 0))
                i += gap.end() if gap else 0
            elif word in "&%$#_{} ":
                plain += word
            elif word in ",;:!/-@":
                plain += {",": " ", ";": " ", ":": " "}.get(word, "")
            elif word in SIGNS:
                plain += {"textasciitilde": "\ue001", "textquotesingle": "\ue002"}.get(word, SIGNS[word])
                if t[i:i + 2] == "{}":
                    i += 2
            elif word in ("textbf", "underline", "resumeName", "textit", "emph", "text", "textrm"):
                flush()
                inner, i = group(t, i)
                out += inline(inner, bold or word in ("textbf", "resumeName"), 21 if word == "resumeName" else size, link, under or word == "underline")
            elif word == "href":
                flush()
                to, i = group(t, i)
                inner, i = group(t, i)
                out += inline(inner, bold, size, re.sub(r"\\(.)", r"\1", to), under)
            elif word == "url":
                flush()
                to, i = group(t, i)
                out.append((re.sub(r"\\(.)", r"\1", to), bold, size, to, under))
            elif word == "bfseries":
                flush()
                bold = True
            elif word in ("small", "normalsize"):
                pass                                        # both are 10pt in this template
            elif word == "vspace":
                _, i = group(t, i)
            elif word not in SKIP:
                raise CannotDraw(f"\\{word} is not part of the template")
    flush()
    return out


class Page:
    def __init__(self, tex):
        head, sep, body = tex.partition(r"\begin{document}")
        if not sep or r"\newcommand{\resumeHeading}" not in head:
            raise CannotDraw("this .tex doesn't use the max-resume template, so it needs a LaTeX compiler")
        self.size = (612, 792) if "letterpaper" in re.sub(r"%.*", "", head) else (595.28, 841.89)
        inch = lambda side, d: float((re.search(side + r"=([\d.]+)in", head) or [0, d])[1]) * 72
        self.left, self.right = inch("left", .6), self.size[0] - inch("right", .6)
        self.top, self.bottom = self.size[1] - inch("top", .5), inch("bottom", .5)
        self.fonts = [Font("XCharter-Roman"), Font("XCharter-Bold")]
        self.pages, self.links = [[]], [[]]
        self.y, self.first, self.gap = self.top, True, 0      # gap: space just added, which a section heading merges with
        body = re.sub(r"(?<!\\)%.*\n?", "", body.split(r"\end{document}")[0])
        if "<<" in body:
            raise CannotDraw("there are still <<placeholders>> to fill in")
        self.read(body)

    def down(self, by, gap=0):
        self.y -= by
        self.gap = gap

    def draw(self, runs, x, y):
        for text, bold, size, link, under in runs:
            f = self.fonts[bold]
            wide = f.width(text, size)
            raw = code(text, f).replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
            self.pages[-1].append(b"BT /F%d %.2f Tf 1 0 0 1 %.2f %.2f Tm (" % (bold, size, x, y) + raw + b") Tj ET")
            if under:
                self.pages[-1].append(b"%.2f %.2f %.2f 0.4 re f" % (x, y - 1.6, wide))
            if link:
                self.links[-1].append((x, y - 2.5, x + wide, y + size * .75, link))
            x += wide

    def wide(self, runs):
        return sum(self.fonts[r[1]].width(r[0], r[2]) for r in runs)

    def line(self, runs, x, lead, center=False):
        self.down(lead)
        if self.y < self.bottom:
            self.pages.append([])
            self.links.append([])
            self.y = self.top - lead
        self.draw(runs, x if not center else self.left + (self.right - self.left - self.wide(runs)) / 2, self.y)

    def text(self, runs, x=None, hang=0, center=False, room=0):
        """Wrap at spaces and draw. Links and bold can start in the middle of a word."""
        x = self.left if x is None else x
        words, word = [], []
        for r in runs:
            if r[0] == "\n":
                words += [word, r]
                word = []
                continue
            for k, piece in enumerate(re.split(r"( )", r[0])):
                if piece == " ":
                    words.append(word)
                    word = []
                    words.append([(" ", *r[1:])])
                elif piece:
                    word = word + [(piece, *r[1:])]
        words.append(word)
        rows, row, at = [], [], x
        blank = lambda w: len(w) == 1 and w[0][0] == " "
        for w in words:
            if w and w[0] == "\n":
                rows.append((row, w[1], at))
                row, at = [], x + hang
            elif w and not (blank(w) and not row):
                if row and not blank(w) and at + self.wide(row) + self.wide(w) > self.right - room + .01:
                    rows.append((row, 0, at))
                    row, at = [], x + hang
                row = row + w
        rows.append((row, 0, at))
        gap = 0
        for row, after, at in rows:
            while row and row[-1][0] == " ":
                row = row[:-1]
            if row:
                joined = []                                     # one piece per style, so copied text and links stay whole
                for r in row:
                    if joined and joined[-1][1:] == r[1:]:
                        joined[-1] = (joined[-1][0] + r[0], *r[1:])
                    else:
                        joined.append(r)
                big = max(r[2] for r in row)
                self.line(joined, at, (24 if big > 12 else LEAD) + gap - (9 if big > 12 and self.first else 0), center)
                self.first, gap = False, after

    def read(self, t):
        i, loose = 0, ""

        def flush(**how):
            nonlocal loose
            for para in re.split(r"\n\s*\n", loose):
                if para.strip():
                    runs = inline(para.strip())
                    if any(r[0].strip() for r in runs):
                        self.text(runs, **how)
            loose = ""
        for_blocks = re.compile(r"\\(begin|section|resumeHeading|skillLine|vspace|resumeBody|par|noindent|newpage|end|item)(?![A-Za-z])\*?")
        while i < len(t):
            m = for_blocks.search(t, i)
            if not m:
                loose += t[i:]
                break
            word = m[1]
            if t.count("{", i, m.start()) - t.count("\\{", i, m.start()) != t.count("}", i, m.start()) - t.count("\\}", i, m.start()):
                loose, i = loose + t[i:m.end()], m.end()         # inside some other command: inline() deals with it
                continue
            loose, i = loose + t[i:m.start()], m.end()
            if word in ("resumeBody", "noindent"):
                continue
            flush()
            if word == "vspace":
                v, i = group(t, i)
                self.down(points(v))
            elif word == "newpage":
                self.y = self.bottom
            elif word == "section":
                v, i = group(t, i)
                self.down(max(8 - self.gap, 0))
                self.line([(r[0], True, 11.5, *r[3:]) for r in inline(v)], self.left, 13)
                self.down(3.7)
                self.pages[-1].append(b"%.2f %.2f %.2f 0.6 re f" % (self.left, self.y, self.right - self.left))
                self.down(0.5)
            elif word == "resumeHeading":
                a, i = group(t, i)
                b, i = group(t, i)
                c, i = group(t, i)
                right = inline(c)
                room = self.wide(right)
                top = self.y
                self.text(inline(a, bold=True) + (inline(", " + b) if b.strip() else []), room=room + 8 if right else 0)
                if right:
                    self.draw(right, self.right - room, self.y)
            elif word == "skillLine":
                a, i = group(t, i)
                b, i = group(t, i)
                self.text(inline(a + ":", bold=True) + inline(" " + b), hang=INDENT)
                self.down(1.5)
            elif word == "begin":
                kind, i = group(t, i)
                stop = t.find(r"\end{" + kind + "}", i)
                if kind not in ("center", "itemize") or stop < 0:
                    raise CannotDraw(f"\\begin{{{kind}}} is not part of the template")
                inner, i = t[i:stop], stop + len(kind) + 6
                if kind == "center":
                    self.down(0 if self.first else 9)
                    self.text([r if r[0] != "\n" else r for r in inline(inner.strip())], center=True)
                    self.down(12, 12)
                    continue
                if r"\begin" in inner:
                    raise CannotDraw("a list inside a list is not part of the template")
                self.down(2)
                items = re.split(r"\\item(?![A-Za-z])", re.sub(r"^\s*\[[^\]]*\]", "", inner))[1:]
                for n, item in enumerate(items):
                    self.down(1.8 if n else 0)
                    before = len(self.pages[-1])
                    page = len(self.pages)
                    self.text(inline(item.strip()), x=self.left + INDENT)
                    row = self.pages[-1][before if page == len(self.pages) else 0]
                    y = float(re.search(rb"1 0 0 1 \S+ (\S+) Tm", row)[1])
                    dot = self.fonts[0].width("•", BODY)
                    self.draw([("•", False, BODY, None, False)], self.left + INDENT - 4.5 - dot, y)
                self.down(2, 2)
            elif word in ("end", "item"):
                raise CannotDraw(f"\\{word} without its \\begin")
        flush()

    def pdf(self, title):
        objs = [b"", b""]

        def put(x):
            objs.append(x)
            return len(objs)
        stream = lambda data, extra=b"": b"<< /Length %d /Filter /FlateDecode %s>>\nstream\n" % (len(z := zlib.compress(data, 9)), extra) + z + b"\nendstream"
        names = []
        for f in self.fonts:
            file = put(stream(f.cff, b"/Subtype /Type1C "))
            desc = put(b"<< /Type /FontDescriptor /FontName /%s /Flags 34 /FontBBox [-200 -250 1200 950] /ItalicAngle 0 /Ascent 800 /Descent -220 /CapHeight 670 /StemV %d /FontFile3 %d 0 R >>"
                       % (f.name.encode(), 140 if "Bold" in f.name else 80, file))
            wide = b" ".join(b"%.1f" % f.wide.get(c, 0) for c in range(32, 256))
            names.append(put(b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /FirstChar 32 /LastChar 255 /Widths [%s] /Encoding /WinAnsiEncoding /FontDescriptor %d 0 R >>" % (f.name.encode(), wide, desc)))
        kids = []
        safe = lambda v: v.encode("utf-8").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        for ops, links in zip(self.pages, self.links):
            body = put(stream(b"\n".join(ops)))
            notes = [put(b"<< /Type /Annot /Subtype /Link /Rect [%.2f %.2f %.2f %.2f] /Border [0 0 0] /A << /S /URI /URI (%s) >> >>" % (*x[:4], safe(x[4]))) for x in links]
            kids.append(put(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Contents %d 0 R /Resources << /Font << /F0 %d 0 R /F1 %d 0 R >> >> /Annots [%s] >>"
                            % (*self.size, body, *names, b" ".join(b"%d 0 R" % n for n in notes))))
        objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objs[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids))
        info = put(b"<< /Producer (max-resume template) /Title <FEFF%s> >>" % title.encode("utf-16-be").hex().encode())
        out, at = b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n", []
        for n, x in enumerate(objs, 1):
            at.append(len(out))
            out += b"%d 0 obj\n" % n + x + b"\nendobj\n"
        end = len(out)
        return out + b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at) \
            + b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, info, end)


def draw(tex):
    """tex file -> pdf beside it. Raises CannotDraw, and then writes nothing."""
    tex = Path(tex)
    text = tex.read_text(encoding="utf-8")
    page = Page(text)
    name = re.search(r"\\resumeName\{([^{}]*)\}", text.split(r"\begin{document}")[1])
    pdf = tex.with_suffix(".pdf")
    pdf.write_bytes(page.pdf(name[1] if name else "Resume"))
    return pdf
