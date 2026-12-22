#!/usr/bin/env python3
"""Small in-place-style edits to .hwpx files: highlighter, pictures, table rows.

Only the XML that has to change is touched; every other part of the file is copied
byte for byte, so styles, memos and settings written by Hancom survive.
Python 3.9+ standard library only (macOS, Windows, Linux). Sizes are in mm.

  hwpx_edit.py pics        IN
  hwpx_edit.py set-pic     IN OUT --pic N [--width MM] [--height MM] [--x MM] [--y MM]
                           [--inline yes|no] [--halign LEFT|CENTER|RIGHT] [--valign TOP|CENTER|BOTTOM]
                           [--hrel PAPER|PAGE|COLUMN|PARA] [--vrel PAPER|PAGE|PARA] [--wrap SQUARE|TOP_AND_BOTTOM|...]
  hwpx_edit.py highlight   IN OUT --find TEXT [--color FFFF99] [--nth N]
  hwpx_edit.py unhighlight IN OUT [--color FFFF99]
  hwpx_edit.py copy-rows   IN OUT --table T --rows A-B [--heights MM,MM]   (blank copies added at the end)
  hwpx_edit.py set-cell    IN OUT --table T --row R --col C --text TEXT
  hwpx_edit.py add-pic     IN OUT --table T --row R --col C --image FILE --width MM [--height MM]
                           [--style-from ROW,COL]   (paragraph style, e.g. centring, of another cell)

Tables, rows, columns and pictures count from 0. OUT must not exist yet.

macOS/Linux: python3 hwpx_edit.py ...     Windows: py hwpx_edit.py ...
In PowerShell write colours without the # (FFFF99); lists may use commas or spaces.
"""
import argparse
import io
import re
import struct
import sys
import unicodedata
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

MM = 7200 / 25.4  # HWPUNIT per mm
SECTION = re.compile(r"Contents/section(\d+)\.xml$")


def die(msg):
    sys.exit(f"hwpx_edit: {msg}")


def nfc(text):
    """Composed Hangul, as Hancom stores it (macOS file names are often decomposed)."""
    return unicodedata.normalize("NFC", text)


def color(text):
    m = re.fullmatch(r"#?([0-9A-Fa-f]{6})", text)
    if not m:
        raise argparse.ArgumentTypeError("a colour looks like FFFF99")
    return "#" + m[1].upper()


def numbers(values):
    """--opt 1,2 and --opt 1 2 alike: PowerShell turns the first form into the second."""
    try:
        return [float(v) for v in " ".join(values).replace(",", " ").split()]
    except ValueError:
        die(f"not a list of numbers: {' '.join(values)}")


def hu(mm):
    return round(mm * MM)


# ---------------------------------------------------------------- file

class Doc:
    def __init__(self, path):
        try:
            with zipfile.ZipFile(path) as z:
                self.parts = [(i, z.read(i)) for i in z.infolist()]
        except zipfile.BadZipFile:
            die(f"{path} is not an .hwpx file (convert .hwp to .hwpx first)")
        names = [i.filename for i, _ in self.parts]
        self.sections = sorted((n for n in names if SECTION.match(n)),
                               key=lambda n: int(SECTION.match(n)[1]))
        if not self.sections:
            die("no Contents/section*.xml; is this an .hwpx file?")
        self.edited, self.added = {}, []

    def text(self, name):
        if name in self.edited:
            return self.edited[name]
        return next(d for i, d in self.parts if i.filename == name).decode("utf-8")

    def save(self, out):
        import xml.etree.ElementTree as ET
        for name, s in self.edited.items():
            try:
                ET.fromstring(s.encode("utf-8"))
            except ET.ParseError as e:
                die(f"internal error, {name} would be invalid ({e}); nothing written")
        out = Path(out)
        if out.exists():
            die(f"{out} already exists; choose another name")
        buf = io.BytesIO()  # built in memory, so a failure leaves no half-written file
        with zipfile.ZipFile(buf, "w") as z:
            for info, data in self.parts:
                if info.filename in self.edited:
                    data = self.edited[info.filename].encode("utf-8")
                z.writestr(info, data, compress_type=info.compress_type)
            for name, data in self.added:
                z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        with open(out, "xb") as f:
            f.write(buf.getvalue())


# ---------------------------------------------------------------- xml spans

def spans(s, tag, start=0, end=None):
    """(start, end) of the outermost <hp:tag> elements inside s[start:end]."""
    end = len(s) if end is None else end
    out, depth, first = [], 0, 0
    for m in re.compile(rf"<(/?)hp:{tag}(?=[\s/>])[^>]*?(/?)>").finditer(s, start, end):
        if m[1]:
            depth -= 1
            if depth == 0:
                out.append((first, m.end()))
        elif m[2]:
            if depth == 0:
                out.append((m.start(), m.end()))
        else:
            if depth == 0:
                first = m.start()
            depth += 1
    return out


def inner(s, a, b):
    """Range between an element's start tag and end tag."""
    return s.index(">", a) + 1, s.rindex("</", a, b)


def attr(tag_text, name, value):
    new, n = re.subn(rf'(\s{name}=")[^"]*"', lambda m: f'{m[1]}{value}"', tag_text, count=1)
    if not n:
        die(f"attribute {name} not found")
    return new


def sub_tag(s, tag, **attrs):
    """Set attributes on the first <tag ...> in s."""
    m = re.search(rf"<{tag}\s[^>]*>", s)
    if not m:
        die(f"<{tag}> not found")
    t = m[0]
    for k, v in attrs.items():
        t = attr(t, k, v)
    return s[:m.start()] + t + s[m.end():]


def tables(doc):
    """Top-level tables in document order, as (section, start, end)."""
    return [(n, a, b) for n in doc.sections for a, b in spans(doc.text(n), "tbl")]


def rows(s, a, b):
    return spans(s, "tr", *inner(s, a, b))


def find_table(doc, t):
    all_ = tables(doc)
    if not 0 <= t < len(all_):
        die(f"table {t} not found; the document has {len(all_)}")
    return all_[t]


def find_cell(doc, t, r, c):
    n, a, b = find_table(doc, t)
    s = doc.text(n)
    for ra, rb in rows(s, a, b):
        for ca, cb in spans(s, "tc", *inner(s, ra, rb)):
            m = re.findall(r'<hp:cellAddr colAddr="(\d+)" rowAddr="(\d+)"/>', s[ca:cb])
            if m and m[-1] == (str(c), str(r)):
                return n, s, ca, cb
    die(f"table {t} has no cell at row {r}, column {c}")


def drop_layout(s):
    """Cached line layout; Hancom recomputes it on open."""
    return re.sub(r"<hp:linesegarray>.*?</hp:linesegarray>", "", s, flags=re.S)


# ---------------------------------------------------------------- pictures

def pictures(doc):
    return [(n, m.start(), m.end()) for n in doc.sections
            for m in re.finditer(r"<hp:pic\s.*?</hp:pic>", doc.text(n), re.S)]


def get(s, tag, name):
    m = re.search(rf'<{tag}\s[^>]*?\b{name}="([^"]*)"', s)
    return m[1] if m else "?"


def cmd_pics(doc, a):
    for i, (n, x, y) in enumerate(pictures(doc)):
        p = doc.text(n)[x:y]
        w, h = (int(get(p, "hp:sz", k)) / MM for k in ("width", "height"))
        name = re.search(r"이름: ([^\n<]+)", p)
        off = [int(get(p, "hp:pos", k)) for k in ("horzOffset", "vertOffset")]
        off = [(v - 2**32 if v >= 2**31 else v) / MM for v in off]  # stored unsigned
        inline = "inline" if get(p, "hp:pos", "treatAsChar") == "1" else "floating"
        print(f"{i}: {n[9:-4]}  {w:.1f} x {h:.1f} mm  {inline}  x={off[0]:.1f} y={off[1]:.1f}  "
              f"{get(p, 'hp:pos', 'horzAlign')}/{get(p, 'hp:pos', 'vertAlign')}  "
              f"{get(p, 'hc:img', 'binaryItemIDRef')}  {name[1].strip() if name else ''}")


def cmd_set_pic(doc, a):
    all_ = pictures(doc)
    if not 0 <= a.pic < len(all_):
        die(f"picture {a.pic} not found; the document has {len(all_)}")
    n, x, y = all_[a.pic]
    s = doc.text(n)
    p = s[x:y]
    if a.width or a.height:
        w0, h0 = int(get(p, "hp:sz", "width")), int(get(p, "hp:sz", "height"))
        w = hu(a.width) if a.width else round(w0 * hu(a.height) / h0)
        h = hu(a.height) if a.height else round(h0 * w / w0)
        ow, oh = int(get(p, "hp:orgSz", "width")), int(get(p, "hp:orgSz", "height"))
        ox, oy = int(get(p, "hp:offset", "x")), int(get(p, "hp:offset", "y"))
        p = sub_tag(p, "hp:curSz", width=w, height=h)
        p = sub_tag(p, "hp:sz", width=w, height=h)
        p = sub_tag(p, "hp:rotationInfo", centerX=w // 2, centerY=h // 2)
        p = sub_tag(p, "hc:scaMatrix", e1=f"{w / ow:.6f}", e5=f"{h / oh:.6f}")
        if ox == 0 and oy == 0:
            p = sub_tag(p, "hc:scaMatrix", e3=0, e6=0)
    pos = {}
    if a.x is not None or a.y is not None:
        if a.inline is None and get(p, "hp:pos", "treatAsChar") == "1":
            die("this picture is inline (글자처럼 취급), so x/y have no effect; add --inline no")
        if a.x is not None:
            pos["horzOffset"] = hu(a.x) % 2**32
        if a.y is not None:
            pos["vertOffset"] = hu(a.y) % 2**32
    if a.inline:
        pos["treatAsChar"] = 1 if a.inline == "yes" else 0
    for k, v in (("horzAlign", a.halign), ("vertAlign", a.valign),
                 ("horzRelTo", a.hrel), ("vertRelTo", a.vrel)):
        if v:
            pos[k] = v
    if pos:
        p = sub_tag(p, "hp:pos", **pos)
    if a.wrap:
        p = sub_tag(p, "hp:pic", textWrap=a.wrap)
    # Drop the cached layout of the paragraph(s) after this picture, up to the enclosing </hp:p>.
    tail = s[y:]
    end = tail.index("</hp:p>")
    doc.edited[n] = s[:x] + p + drop_layout(tail[:end]) + tail[end:]


def image_size(data, path):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        i, turned = 2, False
        while i + 9 < len(data):
            marker, size = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker == 0xE1 and data[i + 4:i + 8] == b"Exif":
                turned = exif_rotated(data[i + 10:i + 2 + size])
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                if turned:
                    die(f"{path} is stored rotated (EXIF); export an upright copy first")
                return w, h
            i += 2 + size
    die(f"{path}: only PNG and JPEG are supported")


def exif_rotated(t):
    e = "<" if t[:2] == b"II" else ">"
    p = struct.unpack(e + "I", t[4:8])[0]
    for k in range(struct.unpack(e + "H", t[p:p + 2])[0]):
        tag, _, _, v = struct.unpack(e + "HHIH", t[p + 2 + 12 * k:p + 12 + 12 * k])
        if tag == 0x0112:
            return v not in (0, 1)
    return False


def cmd_add_pic(doc, a):
    img = Path(a.image)
    data = img.read_bytes()
    pw, ph = image_size(data, img)
    w = hu(a.width)
    h = hu(a.height) if a.height else round(w * ph / pw)
    ow, oh = pw * 75, ph * 75
    n, s, ca, cb = find_cell(doc, a.table, a.row, a.col)

    names = [i.filename for i, _ in doc.parts]
    k = 1 + max([int(m[1]) for m in (re.match(r"BinData/image(\d+)\.", x) for x in names) if m] or [0])
    ext = "png" if data[:4] == b"\x89PNG" else "jpg"
    doc.added.append((f"BinData/image{k}.{ext}", data))
    hpf = doc.text("Contents/content.hpf")
    item = (f'<opf:item id="image{k}" href="BinData/image{k}.{ext}" '
            f'media-type="image/{"png" if ext == "png" else "jpg"}" isEmbeded="1"/>')
    doc.edited["Contents/content.hpf"] = hpf.replace("</opf:manifest>", item + "</opf:manifest>", 1)

    whole = "".join(doc.text(x) for x in doc.sections)
    ids = [int(v) for v in re.findall(r'<hp:(?:pic|tbl|rect|line|container|ole|equation)\s[^>]*?\bid="(\d+)"', whole)]
    inst = [int(v) for v in re.findall(r'\binstid="(\d+)"', whole)]
    z = [int(v) for v in re.findall(r'\bzOrder="(\d+)"', whole)]
    pic = (
        f'<hp:pic id="{max(ids or [0]) + 1}" zOrder="{max(z or [0]) + 1}" numberingType="PICTURE" '
        'textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" href="" '
        f'groupLevel="0" instid="{max(inst or [0]) + 1}" reverse="0"><hp:offset x="0" y="0"/>'
        f'<hp:orgSz width="{ow}" height="{oh}"/><hp:curSz width="{w}" height="{h}"/>'
        f'<hp:flip horizontal="0" vertical="0"/><hp:rotationInfo angle="0" centerX="{w // 2}" '
        f'centerY="{h // 2}" rotateimage="1"/><hp:renderingInfo>'
        '<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
        f'<hc:scaMatrix e1="{w / ow:.6f}" e2="0" e3="0" e4="0" e5="{h / oh:.6f}" e6="0"/>'
        '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>'
        f'<hc:img binaryItemIDRef="image{k}" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>'
        f'<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="{ow}" y="0"/><hc:pt2 x="{ow}" y="{oh}"/>'
        f'<hc:pt3 x="0" y="{oh}"/></hp:imgRect><hp:imgClip left="0" right="{ow}" top="0" bottom="{oh}"/>'
        '<hp:inMargin left="0" right="0" top="0" bottom="0"/>'
        f'<hp:imgDim dimwidth="{ow}" dimheight="{oh}"/><hp:effects/>'
        f'<hp:sz width="{w}" widthRelTo="ABSOLUTE" height="{h}" heightRelTo="ABSOLUTE" protect="0"/>'
        '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
        'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
        '<hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:shapeComment>그림입니다.\n'
        f'원본 그림의 이름: {escape(nfc(img.name))}\n원본 그림의 크기: 가로 {pw}pixel, 세로 {ph}pixel'
        '</hp:shapeComment></hp:pic>')
    style = None
    if a.style_from:
        at = numbers(a.style_from)
        if len(at) != 2:
            die("--style-from looks like 0,0")
        _, _, x, y = find_cell(doc, a.table, int(at[0]), int(at[1]))
        style = re.search(r'<hp:p\s[^>]*?paraPrIDRef="(\d+)"', s[x:y])[1]
    doc.edited[n] = s[:ca] + fill_cell(s[ca:cb], pic + "<hp:t/>", style) + s[cb:]


# ---------------------------------------------------------------- tables

def fill_cell(cell, content, para_style=None):
    """Replace a cell's content, keeping its first paragraph's and run's styles."""
    a, b = spans(cell, "subList")[0]
    ia, ib = inner(cell, a, b)
    para = cell[slice(*spans(cell, "p", ia, ib)[0])]
    p_tag = para[:para.index(">") + 1]
    if para_style:
        p_tag = attr(p_tag, "paraPrIDRef", para_style)
    run = re.search(r'<hp:run\s[^>]*?charPrIDRef="(\d+)"', para)
    body = f'<hp:run charPrIDRef="{run[1] if run else 0}">{content}</hp:run>' if content else \
           f'<hp:run charPrIDRef="{run[1] if run else 0}"/>'
    return cell[:ia] + p_tag + body + "</hp:p>" + cell[ib:]


def cmd_set_cell(doc, a):
    n, s, ca, cb = find_cell(doc, a.table, a.row, a.col)
    content = f"<hp:t>{escape(nfc(a.text))}</hp:t>" if a.text else ""
    doc.edited[n] = s[:ca] + fill_cell(s[ca:cb], content) + s[cb:]


def cmd_copy_rows(doc, a):
    n, ta, tb = find_table(doc, a.table)
    s = doc.text(n)
    trs = rows(s, ta, tb)
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", a.rows) or die("--rows looks like 0 or 0-1")
    lo, hi = int(m[1]), int(m[2] or m[1])
    if not lo <= hi < len(trs):
        die(f"table {a.table} has rows 0-{len(trs) - 1}")
    heights = [hu(v) for v in numbers(a.heights)] if a.heights else []
    if heights and len(heights) != hi - lo + 1:
        die("--heights needs one value per copied row")
    new, height = "", 0
    for off, r in enumerate(range(lo, hi + 1)):
        row = s[slice(*trs[r])]
        out, last, tallest = "", 0, 0
        for ca, cb in spans(row, "tc", *inner(row, 0, len(row))):
            c = fill_cell(row[ca:cb], "")
            if re.findall(r'<hp:cellSpan\s[^>]*rowSpan="(\d+)"', c)[-1] != "1":
                die("rows with vertically merged cells cannot be copied")
            c = re.sub(r'(<hp:cellAddr colAddr="\d+" rowAddr=")\d+', rf"\g<1>{len(trs) + off}", c)
            if heights:
                c = re.sub(r'(<hp:cellSz\s[^>]*height=")\d+', rf"\g<1>{heights[off]}", c)
            tallest = max(tallest, int(re.findall(r'<hp:cellSz\s[^>]*height="(\d+)"', c)[-1]))
            out, last = out + row[last:ca] + c, cb
        new, height = new + out + row[last:], height + tallest
    head_end = s.index(">", ta) + 1
    head = attr(s[ta:head_end], "rowCnt", len(trs) + hi - lo + 1)
    body = s[head_end:trs[-1][1]]
    size = re.search(r'<hp:sz\s[^>]*?height="(\d+)"', body)
    body = sub_tag(body, "hp:sz", height=int(size[1]) + height)
    doc.edited[n] = s[:ta] + head + body + new + s[trs[-1][1]:]


# ---------------------------------------------------------------- highlighter (형광펜)

def cmd_highlight(doc, a):
    want, seen, done = escape(nfc(a.find)), 0, 0
    if not want:
        die("--find is empty")
    for n in doc.sections:
        def mark(m):
            nonlocal seen, done
            pieces, on = re.split(r"(<[^>]*>)", m[2]), False
            for i, piece in enumerate(pieces):
                if piece.startswith("<"):
                    on = {"<hp:markpenBegin": True, "<hp:markpenEnd": False}.get(re.split(r"[\s/>]", piece)[0], on)
                    continue
                parts = piece.split(want)
                buf = parts[0]
                for rest in parts[1:]:
                    hit = not on and (a.nth is None or a.nth == seen)
                    seen += 1
                    done += hit
                    buf += (f'<hp:markpenBegin color="{a.color}"/>{want}<hp:markpenEnd/>' if hit else want) + rest
                pieces[i] = buf
            return m[1] + "".join(pieces) + m[3]
        s = doc.text(n)
        t = re.sub(r"(<hp:t(?:\s[^>]*)?(?<!/)>)(.*?)(</hp:t>)", mark, s, flags=re.S)
        if t != s:
            doc.edited[n] = t
    if not done:
        die("text not found (or already highlighted). Text split across different styles must be "
            "highlighted piece by piece")
    print(f"highlighted {done} place(s)", file=sys.stderr)


def cmd_unhighlight(doc, a):
    """Remove highlighter marks. An unclosed mark in one <hp:t> ends with it, so pairs are local."""
    removed = 0
    for n in doc.sections:
        def clean(m):
            nonlocal removed
            out, drop = [], False
            for piece in re.split(r"(<hp:markpen(?:Begin|End)\b[^>]*>)", m[0]):
                if piece.startswith("<hp:markpenBegin"):
                    drop = not a.color or a.color in piece.upper()
                    removed += drop
                    if drop:
                        continue
                elif piece.startswith("<hp:markpenEnd") and drop:
                    drop = False
                    continue
                out.append(piece)
            return "".join(out)
        s = doc.text(n)
        # Marks can open in one <hp:t> and close in a later one, so scan the whole section.
        t = clean(re.match(r".*", s, re.S))
        if t != s:
            doc.edited[n] = t
    if not removed:
        die("no matching highlighter marks")
    print(f"removed {removed} highlight(s)", file=sys.stderr)


# ---------------------------------------------------------------- cli

def main():
    if hasattr(sys.stdout, "reconfigure"):  # Korean text on Windows consoles
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, out=True):
        p = sp.add_parser(name)
        p.add_argument("input")
        if out:
            p.add_argument("output")
        p.set_defaults(fn=fn)
        return p

    cmd("pics", cmd_pics, out=False)
    p = cmd("set-pic", cmd_set_pic)
    p.add_argument("--pic", type=int, required=True)
    for k in ("width", "height", "x", "y"):
        p.add_argument(f"--{k}", type=float)
    p.add_argument("--inline", choices=["yes", "no"])
    p.add_argument("--halign", choices=["LEFT", "CENTER", "RIGHT"])
    p.add_argument("--valign", choices=["TOP", "CENTER", "BOTTOM"])
    p.add_argument("--hrel", choices=["PAPER", "PAGE", "COLUMN", "PARA"])
    p.add_argument("--vrel", choices=["PAPER", "PAGE", "PARA"])
    p.add_argument("--wrap", choices=["SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT"])
    p = cmd("highlight", cmd_highlight)
    p.add_argument("--find", required=True)
    p.add_argument("--color", type=color, default="#FFFF99")
    p.add_argument("--nth", type=int)
    p = cmd("unhighlight", cmd_unhighlight)
    p.add_argument("--color", type=color)
    p = cmd("copy-rows", cmd_copy_rows)
    p.add_argument("--table", type=int, required=True)
    p.add_argument("--rows", required=True)
    p.add_argument("--heights", nargs="+")
    for name, fn in (("set-cell", cmd_set_cell), ("add-pic", cmd_add_pic)):
        p = cmd(name, fn)
        for k in ("table", "row", "col"):
            p.add_argument(f"--{k}", type=int, required=True)
        if name == "set-cell":
            p.add_argument("--text", required=True)
        else:
            p.add_argument("--image", required=True)
            p.add_argument("--width", type=float, required=True)
            p.add_argument("--height", type=float)
            p.add_argument("--style-from", nargs="+")
    a = ap.parse_args()
    if a.cmd != "pics" and Path(a.output).exists():
        die(f"{a.output} already exists; choose another name")
    doc = Doc(a.input)
    a.fn(doc, a)
    if a.cmd != "pics":
        doc.save(a.output)
        print(a.output)


if __name__ == "__main__":
    try:
        main()
    except PermissionError as e:
        die(f"cannot access {e.filename}; if it is open in Hancom or HOP, close it and retry")
    except OSError as e:
        die(str(e))
