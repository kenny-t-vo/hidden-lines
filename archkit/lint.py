"""Check a drawing for the faults that break fills and look careless on paper.

  kit.py lint FILE.svg|FILE.dxf [--scale N] [--json]

errors (exit 1)
  open-cut     a path on a cut layer that is not closed, so it cannot take a fill or a hatch
  near-miss    a line end that stops short of, or overshoots onto, other linework by a hair:
               farther than lint.touch_mm (model) and nearer than lint.near_pt (paper); a path's own stretch
               until it first leaves the circle of near_pt round the end is not other linework
warnings, the worst of each of the first five kinds, then the second of each; what repeats is one line with its count
and the worst places, and what is past five lines of a kind is named in one more. Planting and shadow come after drawn
edges. A line gives places no line above it names; one whose places its own kind has all named goes with those past five,
and in the first ten lines one whose places other kinds have all named says so in their stead
  jog          in a cut or outline path, a step of 0.05 to 1.2 pt between two edges that carry on in one direction
  gap          line ends of a layer that stop one distance, under 3 pt, short of another layer's lines, or of other lines
               of their own, more often than chance would have them
  double       two lines running side by side for 3 pt or more, under lint.double_pt between their middles or with under
               0.24 pt of white between their strokes, summed over the stretches of the pair that do (a line against
               itself too), the lesser standing out of the heavier by over 0.1 pt (the fringe); by what shows, the run's
               length times how far the white has closed or, once it has, times how much the two are wider than the
               heavier alone. A stroke's width is what prints: a DXF's lineweight, an SVG's widened by its transform. A hidden-line
               drawing is measured between the lines' middles alone, from
               lint.touch_mm to lint.double_pt apart, and one that keeps its doubles (its <desc> says doubles: kept, its
               DXF's KIT_DOUBLES) has them counted in one warning
  open         three or more neighbouring lines of a pattern (a fine layer, shadows left out) ending on one straight line
               with no line there
  setback      the same, with a line running parallel up to 3 pt ahead of them
  duplicate    straight segments lying on top of each other, but a heavier cut drawn over a lighter cut's edge
  covered      pairs side by side as for a double, the lesser stroke inside the heavier or out of it by 0.1 pt at most
  stray        a path shorter than lint.min_len_pt on paper
  beside       in a hidden-line drawing (doubles kept or simplified), a line end within near_pt of lines that each run
               within 20 degrees of its own and lie to its side, not ahead: the model's double or converging line,
               counted in one warning, not a near miss
  weight       a stroke weight, in any direction the path runs, that is not the one the layer's role sets at this scale, or its sublayer's data-weight
               (a band name or pt) where a group inside the layer carries one (SVG)
  colour       a stroke or fill that is not a token colour (SVG); on a word sheet the word rules check colour
  label        a label box crossing linework (a label with a knockout, data-knockout in the SVG, crosses only
               the layers above its own, since it masks those beneath)
  role         a layer the tokens do not know and whose name carries no {role} tag
  unread       DXF entities lint does not read, so did not check (hatches are fills and are left out)
errors on a word sheet, which kit.py word writes with a <desc> saying so (archkit/word.py, lint)
  word-accent  a colour beside the greys on anything but words the diagram supplies or selects or an element of a
               class the sheet declares, in its colour (or a tint of it on a glyph or band); or two such colours on a
               sheet that declares no classes
  word-fill    a fill on anything but a bar, for a word withheld, a glyph, a band, or a dot
  word-heavy   more than one heavy line
  word-fn      a function word not in the text face's semibold at 7 pt, black and lower case
  word-family  an unquoted font family, which librsvg drops when a word of it starts with a digit

Only what prints through the drawing's window is checked: an SVG group's rectangle clip-path, or a DXF's KIT_CLIP
header (x0,y0,x1,y1 in model units), and a line end on the window's edge is not a drawn end.

A layer's role comes from, in order: data-role on an SVG group, the layer id in the tokens,
a {role} tag in the layer name, or a suggestion from role_words, each matched at the start of a
word (reported, not applied). Dimensions, marks, text and non-printing layers are skipped for
line-end checks. Paths marked data-free-ends="true" carry deliberate mark or visibility stops,
not structural joins; their ends are skipped, but their weights and linework are checked.
SVG styles come from attributes, class rules in <style>, then style attributes;
a length in px is a user unit. Curves in an SVG are flattened to within 0.002 pt.

Time: every byte of the drawing is read, since any path may hold a fault, so the least is its parse, and to say whether two of n
lines lie within a distance is the closeness problem, n log n in the algebraic decision tree model (Ben-Or, 1983). Hashing
to a grid uses the floor function and is outside that model: a segment goes in the cells its stroke and half the white round
it meet, about its length over the cell for a stroke narrower than one and its area over the cell's for a wider, and is
paired with what shares one, so the search is linear in those cells and in the pairs that share one. The pairs reported can
be n squared of them on a drawing that lays every line on every other, which no method avoids listing; and a place a finding
may be told of is compared with every one told of within a cell of it, k squared for k findings in one place.
"""
import gc, json, math, re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from functools import lru_cache, partial
from statistics import median
from pathlib import Path
import xml.etree.ElementTree as ET
from .project import load, PT_PER_MM, UNIT_MM

LINE_ROLES = {'cut', 'outline', 'accent', 'medium', 'light', 'fine', 'hidden', 'projection', 'existing', 'boundary', 'context'}
TAG = re.compile(r'\{([a-z]+)\}')
NUMBER = r'[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?'
POINT = r'-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?'
PLAIN = re.compile(f'M {POINT}(?: L {POINT})+').fullmatch       # straight, open, as the kit writes a line
CURVED = re.compile('[CcSsQqTtAa]').search
CLIP_REF = re.compile(r'\s*url\(#([^)]+)\)\s*').fullmatch


class Path2:
    """one drawn thing on paper: straight segments, whether closed, where it came from, the clip it prints through"""
    curved = False                                      # flattened from a curve, to curve_tol
    uneven = None                                       # (the width as written, a b c d of its transform) where it scales unevenly
    def __init__(self, layer, segs, closed, kind, src, width=None, stroke=None, fill=None, clip=None, want=None, free_ends=False):
        self.free_ends = free_ends
        self.layer, self.closed, self.kind, self.src = layer, closed, kind, src
        if callable(segs):
            self.later = segs
        else:
            self.segs = segs
        self.width, self.stroke, self.fill, self.clip = width, stroke, fill, clip
        self.want = want                                # the weight its sublayer sets (data-weight), a band or pt

    def __getattr__(self, name):
        """segs a check first asks for, of a circle whose chords were left (later)"""
        if name != 'segs' or 'later' not in self.__dict__:
            raise AttributeError(name)
        self.segs = self.later()
        return self.segs

    def start(self):
        if 'segs' in self.__dict__:
            return self.segs[0][0]
        m, cx, cy, rx, _, _ = self.later.args
        return _ap(m, (cx + rx, cy))

    def ends(self):
        if self.closed or self.free_ends or not self.segs:
            return []
        return [self.segs[0][0], self.segs[-1][1]]

    def length(self):
        return sum(math.dist(a, b) for a, b in self.segs)

    def wide(self, s, t):
        """the stroke's width on paper, pt, where it runs from s to t: a transform scales it across that direction"""
        if not self.uneven:
            return DEFAULT_WIDTH if self.width is None else self.width
        w, (a, b, c, d) = self.uneven
        x, y = t[0] - s[0], t[1] - s[1]
        return w * math.hypot(d * x - c * y, a * y - b * x) / math.hypot(x, y)


# ---------------------------------------------------------------- readers

def _percent(el):
    return any(str(el.get(k, '')).strip().endswith('%') for k in ('x', 'y', 'width', 'height'))

def text_width(txt, size, spacing=0.0):
    """a label's width on paper: capitals at 0.62 em and the rest at 0.5, which covers the house sans
    with a little to spare, plus letter-spacing. Illustrator's own bounds, read by Audit Linework,
    are exact."""
    return sum(0.62 if ch.isupper() or ch.isdigit() else 0.5 for ch in txt) * size + spacing * len(txt)


def _mat_mul(a, b):
    return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1], a[0] * b[2] + a[2] * b[3],
            a[1] * b[2] + a[3] * b[3], a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5])


def _parse_transform(s):
    m = (1, 0, 0, 1, 0, 0)
    for name, args in re.findall(r'(\w+)\s*\(([^)]*)\)', s or ''):
        v = [float(x) for x in re.findall(NUMBER, args)]
        if name == 'matrix':
            t = tuple(v)
        elif name == 'translate':
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == 'scale':
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == 'rotate':
            a = math.radians(v[0])
            r = (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)
            if len(v) == 3:
                t = _mat_mul(_mat_mul((1, 0, 0, 1, v[1], v[2]), r), (1, 0, 0, 1, -v[1], -v[2]))
            else:
                t = r
        else:
            continue
        m = _mat_mul(m, t)
    return m


def _ap(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def _arc_count(radius, tol, sweep=math.tau):
    # the ellipse is a contraction of the circle on its longer axis
    return max(1, math.ceil(abs(sweep) / (4 * math.asin(math.sqrt(min(1, tol / (2 * radius)))))))


def _arc_pts(x1, y1, rx, ry, phi, fa, fs, x2, y2, n=12, tol=None):
    """svg endpoint arc to points (spec F.6.5)"""
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return [(x2, y2)]
    cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p ** 2) / rx ** 2 + (y1p ** 2) / ry ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    co = math.sqrt(max(0, num / den)) * (-1 if fa == fs else 1)
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx, cy = cp * cxp - sp * cyp + (x1 + x2) / 2, sp * cxp + cp * cyp + (y1 + y2) / 2
    ang = lambda u, v: math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])
    t1 = ang((1, 0), ((x1p - cxp) / rx, (y1p - cyp) / ry))
    dt = ang(((x1p - cxp) / rx, (y1p - cyp) / ry), ((-x1p - cxp) / rx, (-y1p - cyp) / ry))
    if not fs and dt > 0:
        dt -= 2 * math.pi
    elif fs and dt < 0:
        dt += 2 * math.pi
    if tol:
        n = _arc_count(max(rx, ry), tol, dt)
    out = []
    for i in range(1, n + 1):
        t = t1 + dt * i / n
        out.append((cx + rx * math.cos(t) * cp - ry * math.sin(t) * sp, cy + rx * math.cos(t) * sp + ry * math.sin(t) * cp))
    out[-1] = (x2, y2)
    return out


def _path_subpaths(d, tol=None):
    """svg path data to [(points, closed)], curves sampled"""
    if tol and PLAIN(d):
        v = map(float, d[2:].replace(' L ', ',').split(','))
        return [(list(zip(v, v)), False)]
    previous, control = None, None
    toks = re.findall('[MmLlHhVvCcSsQqTtAaZz]|' + NUMBER, d)
    i, cmd, cur, start, subs, pts = 0, None, (0.0, 0.0), (0.0, 0.0), [], []

    def flush(closed):
        if len(pts) > 1:
            subs.append((list(pts), closed))
    while i < len(toks):
        if re.match(r'[A-Za-z]', toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in 'Zz':
                flush(True)
                pts.clear()
                cur = start
                previous = None
                continue
        rel = cmd.islower()
        c = cmd.upper()
        if c == 'M':
            x, y = float(toks[i]), float(toks[i + 1])
            i += 2
            if rel:
                x, y = cur[0] + x, cur[1] + y
            flush(False)
            pts.clear()
            cur = start = (x, y)
            pts.append(cur)
            cmd = 'l' if rel else 'L'
        elif c == 'L' or (c == 'T' and not tol):
            x, y = float(toks[i]), float(toks[i + 1])
            i += 2
            cur = (cur[0] + x, cur[1] + y) if rel else (x, y)
            pts.append(cur)
        elif c == 'H':
            x = float(toks[i])
            i += 1
            cur = (cur[0] + x if rel else x, cur[1])
            pts.append(cur)
        elif c == 'V':
            y = float(toks[i])
            i += 1
            cur = (cur[0], cur[1] + y if rel else y)
            pts.append(cur)
        elif c in 'CSQT':
            n = {'C': 6, 'S': 4, 'Q': 4, 'T': 2}[c]
            v = [float(t) for t in toks[i:i + n]]
            i += n
            if rel:
                v = [v[j] + (cur[0] if j % 2 == 0 else cur[1]) for j in range(n)]
            ctrl = [(v[j], v[j + 1]) for j in range(0, n - 2, 2)]
            end = (v[-2], v[-1])
            steps = 8
            if tol:
                if c in 'ST':
                    reflect = previous in (('C', 'S') if c == 'S' else ('Q', 'T'))
                    ctrl.insert(0, (2 * cur[0] - control[0], 2 * cur[1] - control[1]) if reflect else cur)
                control = ctrl[-1]
                # linear interpolation error <= max |B''| / (8 * steps²), bounded by the second derivative's controls
                points = [cur] + ctrl + [end]
                degree = len(points) - 1
                bend = max(math.hypot(a[0] - 2 * b[0] + z[0], a[1] - 2 * b[1] + z[1])
                           for a, b, z in zip(points, points[1:], points[2:]))
                steps = max(1, math.ceil(math.sqrt(degree * (degree - 1) * bend / (8 * tol))))
            ctrls = [cur] + ctrl + [end]
            for s in range(1, steps + 1):
                t = s / steps
                q = ctrls
                while len(q) > 1:
                    q = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(q, q[1:])]
                pts.append(q[0])
            pts[-1] = end
            cur = end
        elif c == 'A':
            rx, ry, phi, fa, fs, x, y = [float(t) for t in toks[i:i + 7]]
            i += 7
            if rel:
                x, y = cur[0] + x, cur[1] + y
            pts.extend(_arc_pts(cur[0], cur[1], abs(rx), abs(ry), phi, int(fa), int(fs), x, y, tol=tol))
            cur = (x, y)
        else:
            i += 1
        previous = c
    flush(False)
    return subs


STYLE_KEYS = ('stroke', 'stroke-width', 'fill', 'display', 'font-size', 'letter-spacing', 'text-anchor')


STYLED = frozenset(STYLE_KEYS + ('class', 'style'))


def _decls(css):
    out = {}
    for part in (css or '').split(';'):
        if ':' in part:
            k, v = part.split(':', 1)
            if k.strip() in STYLE_KEYS:
                out[k.strip()] = v.strip()
    return out


def _style(el, inherited, classes=None):
    if STYLED.isdisjoint(el.keys()):
        return inherited
    s = dict(inherited)
    for k, v in el.items():
        if k in STYLE_KEYS:
            s[k] = v
    for c in (el.get('class') or '').split():
        s.update((classes or {}).get(c, {}))
    s.update(_decls(el.get('style')))
    return s


@lru_cache(4096)
def _len(v):
    """an svg length in user units: a bare number or px; None for any other unit"""
    m = re.fullmatch(rf'\s*({NUMBER})(?:px)?\s*', str(v))
    return float(m.group(1)) if m else None


def _hex6(c):
    """#abc as #aabbcc, in lower case"""
    c = c.strip().lower()
    return '#' + ''.join(ch * 2 for ch in c[1:]) if len(c) == 4 else c


def _clip_seg(a, b, r):
    """the part of segment ab inside the rectangle r = (x0, y0, x1, y1), or None (Liang-Barsky)"""
    t0, t1, dx, dy = 0.0, 1.0, b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] - r[0]), (dx, r[2] - a[0]), (-dy, a[1] - r[1]), (dy, r[3] - a[1])):
        if p == 0:
            if q < 0:
                return None
        elif p < 0:
            t0 = max(t0, q / p)
        else:
            t1 = min(t1, q / p)
        if t0 > t1:
            return None
    return (a[0] + t0 * dx, a[1] + t0 * dy), (a[0] + t1 * dx, a[1] + t1 * dy)


def _text_box(at, w, cap, fx, fy, rot):
    """paper corners of a label w wide and cap high whose anchor, at, sits fx along it and fy up it, turned rot degrees"""
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    x0, x1, top, base = -fx * w, (1 - fx) * w, cap * fy - cap, cap * fy
    return [(at[0] + dx * c + dy * s, at[1] - dx * s + dy * c) for dx, dy in ((x0, top), (x1, top), (x1, base), (x0, base))]


def _ring(cx, cy, rx, ry, n):
    return [(cx + rx * math.cos(math.tau * i / n), cy + ry * math.sin(math.tau * i / n)) for i in range(n)]


def _chorded(m, *ring):
    """the segments of an ellipse's ring of points, through the transform m"""
    pts = [_ap(m, p) for p in _ring(*ring)] if m != (1, 0, 0, 1, 0, 0) else _ring(*ring)
    pts.append(pts[0])
    return [(a, b) for a, b in zip(pts, pts[1:]) if a != b]


def _clear(m, cx, cy, rx, ry, clip):
    """whether an ellipse is sure to have chords on paper and none of them meets the window's edge, so that they can wait
    until a check asks: most of a planted sheet's segments are of filled dots, which no check of lines looks at"""
    x, y = _ap(m, (cx, cy))
    if not all(map(math.isfinite, (*m, cx, cy, rx, ry))):
        return False
    if min(rx, ry) < 1e-3 or abs(m[0] * m[3] - m[1] * m[2]) < 1e-6 or max(abs(cx), abs(cy), abs(x), abs(y)) > 1e6:
        return False
    w, h = abs(m[0]) * rx + abs(m[2]) * ry + 1e-6, abs(m[1]) * rx + abs(m[3]) * ry + 1e-6
    return not clip or (clip[0] < x - w and x + w < clip[2] and clip[1] < y - h and y + h < clip[3])


def read_svg(path, *, curve_tol=None):
    root = ET.parse(path).getroot()
    ns = lru_cache(None)(lambda tag: tag.split('}')[-1])
    meta = {}
    for el in root:
        if ns(el.tag) == 'desc' and el.text:
            try:
                meta = json.loads(el.text)
            except ValueError:
                pass
    paths, texts, layer_roles, classes, clips, order = [], [], {}, {}, {}, {}
    for el in root.iter():
        if ns(el.tag) == 'style' and el.text:
            for sel, body in re.findall(r'([^{}]+)\{([^}]*)\}', re.sub(r'/\*.*?\*/', '', el.text, flags=re.S)):
                for s in sel.split(','):
                    if re.fullmatch(r'\s*\.[\w-]+\s*', s):
                        classes.setdefault(s.strip()[1:], {}).update(_decls(body))
        if ns(el.tag) == 'clipPath':                    # a rectangle clip, as a map's window
            r = next((c for c in el if ns(c.tag) == 'rect'), None)
            if r is not None and not _percent(r):
                x, y, ww, hh = (float(r.get(k, 0)) for k in ('x', 'y', 'width', 'height'))
                clips[el.get('id')] = ((x, y), (x + ww, y + hh))

    def walk(el, m, style, layer, clip=None, want=None):
        tag = ns(el.tag)
        if el.get('transform'):
            m = _mat_mul(m, _parse_transform(el.get('transform')))
        style = _style(el, style, classes)
        ref = el.get('clip-path')
        ref = ref and CLIP_REF(ref)
        if ref and ref.group(1) in clips:
            a, b = (_ap(m, p) for p in clips[ref.group(1)])
            clip = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        if style.get('display') == 'none':
            return
        if tag == 'g':
            name = el.get('{http://www.inkscape.org/namespaces/inkscape}label') or el.get('data-name') or el.get('id')
            if layer is None and name:
                layer = name
                order.setdefault(layer, len(order))
                if el.get('data-role'):
                    layer_roles[layer] = el.get('data-role')
            elif el.get('data-weight'):                 # a sublayer of one weight
                want = el.get('data-weight')
            for ch in el:
                walk(ch, m, style, layer, clip, want)
            return
        if tag in ('defs', 'clipPath', 'title', 'desc', 'metadata', 'style'):
            return
        w = _len(style.get('stroke-width'))
        sub, later = [], None
        tol = curve_tol
        if tol and m[:4] != (1, 0, 0, 1):
            # largest singular value: paper points per user unit under the full transform
            a, b, c, d = m[:4]
            tol /= (math.hypot(a + d, b - c) + math.hypot(a - d, b + c)) / 2 or 1
        if tag == 'path':
            sub = _path_subpaths(el.get('d', ''), tol)
        elif tag == 'line':
            sub = [([(float(el.get('x1', 0)), float(el.get('y1', 0))), (float(el.get('x2', 0)), float(el.get('y2', 0)))], False)]
        elif tag in ('polyline', 'polygon'):
            v = [float(x) for x in re.findall(NUMBER, el.get('points') or '')]
            sub = [([(v[j], v[j + 1]) for j in range(0, len(v) - 1, 2)], tag == 'polygon')]
        elif tag == 'rect':
            if _percent(el):                            # a page background sized in percent, as previews write
                sub = []
            else:
                x, y, ww, hh = (float(el.get(k, 0)) for k in ('x', 'y', 'width', 'height'))
                sub = [([(x, y), (x + ww, y), (x + ww, y + hh), (x, y + hh)], True)]
        elif tag in ('circle', 'ellipse'):
            cx, cy = float(el.get('cx', 0)), float(el.get('cy', 0))
            rx = float(el.get('r') or el.get('rx') or 0)
            ry = float(el.get('r') or el.get('ry') or 0)
            n = max(3, _arc_count(max(rx, ry), tol)) if tol and max(rx, ry) > 0 else 24
            if _clear(m, cx, cy, rx, ry, clip):
                sub, later = [((), True)], partial(_chorded, m, cx, cy, rx, ry, n)
            else:
                sub = [(_ring(cx, cy, rx, ry, n), True)]
        elif tag == 'text':
            if el.get('data-knockout') == 'halo':          # a label's paper halo, not a label
                return
            txt = ''.join(el.itertext())
            size = _len(style.get('font-size', 6)) or 6
            anchor = style.get('text-anchor', 'start')
            x, y = float(el.get('x', 0)), float(el.get('y', 0))
            wdt = text_width(txt, size, _len(style.get('letter-spacing', 0)) or 0)
            x0 = x - (wdt / 2 if anchor == 'middle' else wdt if anchor == 'end' else 0)
            corners = [_ap(m, p) for p in ((x0, y - 0.7 * size), (x0 + wdt, y - 0.7 * size), (x0 + wdt, y), (x0, y))]
            texts.append(dict(layer=layer, text=txt, box=corners, masks=el.get('data-knockout') is not None))
            return
        curved = bool(tol) and (tag in ('circle', 'ellipse') or tag == 'path' and bool(CURVED(el.get('d', ''))))
        for pts, closed in sub:
            segs = later
            if not later:
                if m != (1, 0, 0, 1, 0, 0):
                    pts = [_ap(m, p) for p in pts]
                if closed and pts[0] != pts[-1]:
                    pts = pts + [pts[0]]
                segs = [(a, b) for a, b in zip(pts, pts[1:]) if a != b]
                if clip and segs:
                    xs, ys = zip(*pts)
                    if min(xs) < clip[0] or max(xs) > clip[2] or min(ys) < clip[1] or max(ys) > clip[3]:
                        segs = [s for s in (_clip_seg(a, b, clip) for a, b in segs) if s and s[0] != s[1]]
            if segs:
                scale_m = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
                paths.append(Path2(layer, segs, closed, tag, el.get('id', ''), w * scale_m if w is not None else None,
                                   style.get('stroke'), style.get('fill'), clip, want, el.get('data-free-ends') == 'true'))
                paths[-1].curved = curved
                if m[:4] == (1, 0, 0, 1):
                    continue
                a, b, c, d = m[:4]
                even = sorted((math.hypot(a + d, b - c), math.hypot(a - d, b + c)))     # the lesser is 0 at one scale both ways
                if w is not None and even[0] > 1e-9 * even[1]:
                    paths[-1].uneven = w, m[:4]
        for ch in el:
            walk(ch, m, style, layer, clip, want)

    walk(root, (1, 0, 0, 1, 0, 0), {}, None)
    walk = None                                         # it names itself, a cycle that held every path until a collection
    scale = float(meta['scale'].split(':')[1]) if meta.get('scale') else None
    return dict(paths=paths, texts=texts, roles=layer_roles, scale=scale, k=1.0, units='pt', order=order,
                kind=meta.get('kind'), doubles=meta.get('doubles'))


def read_dxf(path, scale):
    import ezdxf
    from ezdxf import path as dxfpath
    doc = ezdxf.readfile(path)
    units = {1: 'in', 2: 'ft', 4: 'mm', 5: 'cm', 6: 'm'}.get(doc.units, 'mm')
    if scale is None:
        try:
            scale = float(doc.header.custom_vars.get('KIT_SCALE'))
        except (TypeError, ValueError):
            scale = None
    if scale is None:
        raise SystemExit('this DXF carries no scale; give --scale N')
    k = PT_PER_MM * UNIT_MM[units] / scale
    paths, texts, unread = [], [], defaultdict(int)
    P = lambda v: (v[0] * k, -v[1] * k)

    def weight(e, lay, block):
        # hundredths of a mm on paper; -1 by layer, -2 by block, -3 the default, 0.25 mm in AutoCAD
        lw = e.dxf.lineweight
        if lw == -1:
            lw = doc.layers.get(lay).dxf.lineweight if lay in doc.layers else -3
        return block if lw == -2 else (25 if lw < 0 else lw) / 100 * PT_PER_MM

    def add(e, lay, block=0.25 * PT_PER_MM):
        t = e.dxftype()
        first = len(paths)
        if t == 'LINE':
            paths.append(Path2(lay, [(P(e.dxf.start), P(e.dxf.end))], False, t, e.dxf.handle))
        elif t in ('LWPOLYLINE', 'SPLINE', 'ELLIPSE'):
            if t == 'LWPOLYLINE' and not e.has_arc:
                pts = [P(p) for p in e.get_points('xy')]
                closed = bool(e.closed)
                if closed:
                    pts.append(pts[0])
            else:                                               # arcs and curves, flattened to within 0.1 pt on paper
                pts = [P(v) for v in dxfpath.make_path(e).flattening(0.1 / k)]
                closed = (math.isclose(abs(e.dxf.end_param - e.dxf.start_param), math.tau, abs_tol=1e-6) if t == 'ELLIPSE'
                          else bool(e.closed))
            segs = [(a, b) for a, b in zip(pts, pts[1:]) if a != b]
            if segs:
                paths.append(Path2(lay, segs, closed, t, e.dxf.handle))
        elif t == 'POLYLINE':
            pts = [P(v.dxf.location) for v in e.vertices]
            closed = e.is_closed
            if closed:
                pts.append(pts[0])
            segs = [(a, b) for a, b in zip(pts, pts[1:]) if a != b]
            if segs:
                paths.append(Path2(lay, segs, closed, t, e.dxf.handle))
        elif t in ('ARC', 'CIRCLE'):
            c, r = e.dxf.center, e.dxf.radius
            a0, a1 = (math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)) if t == 'ARC' else (0, 2 * math.pi)
            if a1 <= a0:
                a1 += 2 * math.pi
            n = max(8, int((a1 - a0) / (math.pi / 12)))
            pts = [P((c[0] + r * math.cos(a0 + (a1 - a0) * i / n), c[1] + r * math.sin(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]
            paths.append(Path2(lay, list(zip(pts, pts[1:])), t == 'CIRCLE', t, e.dxf.handle))
        elif t in ('TEXT', 'MTEXT'):
            if t == 'TEXT':
                txt, h, ha, va = e.dxf.text, e.dxf.height * k / 0.7, e.dxf.halign, e.dxf.valign
                fitted = ha in (3, 5)                           # aligned and fit run from insert to align_point
                at = e.dxf.align_point if (ha or va) and not fitted and e.dxf.hasattr('align_point') else e.dxf.insert
                fx = 0.0 if fitted else {1: 0.5, 2: 1.0, 4: 0.5}.get(ha, 0.0)
                fy = 0.5 if ha == 4 else 0.0 if fitted else {2: 0.5, 3: 1.0}.get(va, 0.0)
                rot = e.dxf.rotation
            else:
                txt, h, ap = e.plain_text(), e.dxf.char_height * k / 0.7, e.dxf.attachment_point
                at, fx, fy, rot = e.dxf.insert, (ap - 1) % 3 / 2, 1 - (ap - 1) // 3 / 2, e.get_rotation()
            wdt = max(text_width(ln, h) for ln in txt.split('\n'))
            texts.append(dict(layer=lay, text=txt, box=_text_box(P(at), wdt, 0.7 * h, fx, fy, rot)))
        elif t == 'INSERT':
            for v in e.virtual_entities():
                add(v, lay if v.dxf.layer == '0' else v.dxf.layer, weight(e, lay, block))  # a block's layer-0 contents take the insert's layer
            return
        elif t != 'HATCH':
            unread[t] += 1
        for p in paths[first:]:
            p.width = weight(e, lay, block)

    for e in doc.modelspace():
        add(e, e.dxf.layer)
    clip = doc.header.custom_vars.get('KIT_CLIP')       # x0,y0,x1,y1 in model units: only what prints through it is checked
    if clip:
        x0, y0, x1, y1 = (float(v) for v in clip.split(','))
        (ax, ay), (bx, by) = P((x0, y0)), P((x1, y1))
        box = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
        kept = []
        for p in paths:
            p.segs = [s for s in (_clip_seg(a, b, box) for a, b in p.segs) if s and s[0] != s[1]]
            p.clip = box
            if p.segs:
                kept.append(p)
        paths = kept
    return dict(paths=paths, texts=texts, roles={}, scale=scale, k=k, units=units, unread=dict(unread),
                doubles=doc.header.custom_vars.get('KIT_DOUBLES'))


# ---------------------------------------------------------------- checks
def _seg_dist(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def _cross(a, b, c, d):
    def o(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(v) < 1e-12 else (1 if v > 0 else -1)
    return o(a, b, c) != o(a, b, d) and o(c, d, a) != o(c, d, b)


def within(p, box):
    """is p inside the convex box (its corners in order), so a turned label is not read as its upright bounds"""
    sides = [(b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) for a, b in zip(box, box[1:] + box[:1])]
    return all(v > 0 for v in sides) or all(v < 0 for v in sides)


def role_of(layer, t, svg_roles):
    if layer in svg_roles:
        return svg_roles[layer], 'svg'
    lid = (layer or '').split(' › ', 1)[0].replace(' ', '_')
    for kind in ('drawing', 'map'):
        for L in t['layers'][kind]:
            if L['id'].replace(' ', '_') == lid:           # PROPERTY LINES as written, or as PROPERTY_LINES
                return L['role'], 'tokens'
    m = TAG.search(layer or '')
    if m and m.group(1) in t['roles']:
        return m.group(1), 'tag'
    low = (layer or '').lower()
    for role, words in t['role_words'].items():
        if not role.startswith('_') and any(re.search(r'(^|[^a-z])' + re.escape(w), low) for w in words):
            return role, 'guess'
    return None, None


class _Places:
    """places told of, in cells a little wider than PLACE, so those within it of a point lie in the nine round it"""
    CELL = 6.06             # pt, over PLACE

    def __init__(self):
        self.cells = defaultdict(list)

    def add(self, p, kind):
        self.cells[p[0] // self.CELL, p[1] // self.CELL].append((p, kind))

    def at(self, p):
        """the kinds told of within PLACE of p"""
        x, y = p[0] // self.CELL, p[1] // self.CELL
        return [kind for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1) for q, kind in self.cells.get((i, j), ())
                if math.dist(p, q) <= PLACE]


def check(data, t):
    near, minlen = t['lint']['near_pt'], t['lint']['min_len_pt']
    if data['units'] == 'pt':
        touch = max(t['lint']['touch_mm'] * PT_PER_MM / data['scale'], 0.005) if data['scale'] else 0.005
    else:
        touch = max(t['lint']['touch_mm'] / UNIT_MM[data['units']] * data['k'], 0.005)
    found = []
    roles, notes = {}, []
    for p in data['paths']:
        if p.layer not in roles:
            r, how = role_of(p.layer, t, data['roles'])
            roles[p.layer] = None if how == 'guess' else r
            if how == 'guess':
                notes.append(('role', f'layer "{p.layer}": no {{role}} tag; reads as {r}; name it "{p.layer} {{{r}}}" to apply'))
            elif r is None and p.layer:
                notes.append(('role', f'layer "{p.layer}": role unknown; add a {{role}} tag'))
    lines = [p for p in data['paths'] if roles.get(p.layer) in LINE_ROLES and p.stroke != 'none']   # a fill alone draws no line

    # open cuts
    for p in data['paths']:
        if roles.get(p.layer) == 'cut' and not p.closed:
            found.append(('error', 'open-cut', f'{p.layer}: open path {p.src or p.kind} on a cut layer, from {_fmt(p.segs[0][0])} to {_fmt(p.segs[-1][1])}', p.segs[0][0]))

    # grid of segments
    cell = max(near * 2, 1.0)
    grid = defaultdict(list)
    for pi, p in enumerate(lines):
        for si, (a, b) in enumerate(p.segs):
            item = pi, si
            gx, gy = math.floor(a[0] / cell), math.floor(a[1] / cell)
            if gx == math.floor(b[0] / cell) and gy == math.floor(b[1] / cell):
                grid[gx, gy].append(item)
            else:
                for key in _cells(a, b, cell):
                    grid[key].append(item)

    def nearby(a, b, pad=0):
        seen = set()
        for key in _cells(a, b, cell, pad):
            for item in grid.get(key, ()):
                if item not in seen:
                    seen.add(item)
                    yield item

    gaps = defaultdict(list)
    # near misses
    beside = []                                         # in a hidden-line drawing, ends beside the line they run along
    for pi, p in enumerate(lines):
        if data.get('doubles') and roles.get(p.layer) == 'hidden':
            continue                                    # dashed ends are visibility stops
        for ei, e in enumerate(p.ends()):
            if p.clip and not (p.clip[0] + 1e-6 < e[0] < p.clip[2] - 1e-6 and p.clip[1] + 1e-6 < e[1] < p.clip[3] - 1e-6):
                continue                                # an end the clip cuts is not a drawn end
            own = 0 if ei == 0 else len(p.segs) - 1
            itself = set()                              # the path's own stretch until it first leaves the circle of
            for si in (range(len(p.segs)) if ei == 0 else range(len(p.segs) - 1, -1, -1)):   # near round the end:
                itself.add(si)                          # coming back into it later is a hook
                if math.dist(e, p.segs[si][1] if ei == 0 else p.segs[si][0]) >= near:
                    break
            best, near_segs = None, []
            clear = True
            for qi, si in nearby(e, e, near):
                if qi == pi and (abs(si - own) <= 1 or si in itself):
                    continue
                if data.get('doubles') and ((roles.get(p.layer) == 'hidden') != (roles.get(lines[qi].layer) == 'hidden')):
                    continue
                a, b = lines[qi].segs[si]
                dd = _seg_dist(e, a, b)
                if qi != pi and dd <= near:
                    clear = False
                best = dd if best is None or dd < best else best
                if dd < near:
                    near_segs.append((a, b))
            if best is not None and touch < best < near:
                if data.get('doubles') and _end_beside(p, ei, near_segs):
                    beside.append(e)
                    continue
                found.append(('error', 'near-miss', f'{p.layer}: line end {best:.3f} pt from other linework at {_fmt(e)}', e))
            if clear:
                q = p.segs[own][1 - ei]
                length = math.dist(e, q)
                if not length:
                    continue
                u = (e[0] - q[0]) / length, (e[1] - q[1]) / length
                far = e[0] + AHEAD * u[0], e[1] + AHEAD * u[1]
                first, widest = math.inf, 0
                for qi, si in nearby(e, far):
                    if qi != pi:
                        distance, width = _ray(e, u, *lines[qi].segs[si], length), lines[qi].wide(*lines[qi].segs[si])
                        # of lines lying on each other, the heaviest is the one seen
                        if distance < first - touch or (distance <= first + touch and width > widest):
                            first, widest, other = distance, width, lines[qi].layer
                if first <= AHEAD:
                    gaps[p.layer, other].append((first, e))
    named = _Places()                                   # places told so far, and the kind of finding there
    for *_, at in found[:FIRST]:
        named.add(at, None)

    def tell(kind, pts, say, most=PLACES, drop=False):
        """add a finding by the first of its places, worst first, that no line above names; one with none left says so in
        the first lines, and with drop is left out, False, where a line of its own kind has told of it"""
        got = []
        for i, p in enumerate(pts):
            if not named.at(p) and all(math.dist(p, pts[j]) > PLACE for j in got):
                got.append(i)
                if len(got) == most:
                    break
        if not got and drop and kind in named.at(pts[0]):
            return False
        if not got and len(found) >= FIRST:
            got = [0]
        at = [pts[i] for i in got]
        for p in at:
            named.add(p, kind)
        found.append(('warning', kind, say(_places(at) if at else 'a place named above', got[0] if got else 0), at[0] if at else pts[0]))
        return True

    if beside:
        found.append(('warning', 'beside', f'{len(beside)} line ends lie beside a line their own runs along, as the model has '
                      f'them: a hidden-line drawing keeps them', beside[0]))

    by_kind = defaultdict(list)
    for kind, *group in (*_jogs(lines, roles), *_spikes(gaps, near), *_edge_groups(_edges(lines, roles, nearby)),
                         *doubles(lines, t['lint']['double_pt'], minlen, touch, kept=data.get('doubles') == 'kept',
                                  roles=roles, model=bool(data.get('doubles')))):
        by_kind[kind].append(group)
    # the worst of each kind, then the second of each; what prints as one line comes after
    kinds = 'jog', 'gap', 'double', 'open', 'setback'
    waiting, more = {kind: list(by_kind[kind]) for kind in kinds}, defaultdict(list)
    for _ in range(EXAMPLES):
        for kind in kinds:
            while waiting[kind]:
                label, pts, say = waiting[kind].pop(0)
                if tell(kind, pts, say, drop=True):
                    break
                more[kind].append(label)
    for kind in kinds:
        names = more[kind] + [label for label, _, _ in waiting[kind]]
        if names:
            found.append(('warning', kind, f'{len(names)} more: ' + '; '.join(names[:MORE]) +
                          (f'; and {len(names) - MORE} others' if len(names) > MORE else ''), by_kind[kind][-1][1][0]))
    for kind in ('duplicate', 'covered'):
        for _, pts, say in by_kind[kind]:
            tell(kind, pts, say, most=1)

    strays = sorted((p for p in lines if p.length() < minlen), key=Path2.length)
    if strays:
        first = lambda p: f'{p.layer}: {p.kind} {p.length():.3f} pt long at '
        tell('stray', [p.segs[0][0] for p in strays], lambda at, i:
             (f'{len(strays)} paths, the shortest{_rest(i)} ' if len(strays) > 1 else '') + first(strays[i]) + at)

    repeats = defaultdict(list)                         # (kind, message) -> where
    # weights and colours (svg)
    if data['units'] == 'pt' and data['scale']:
        hexes = {c['hex'].lower() for n, c in t['colors'].items() if not n.startswith('_')}
        wants = {}                                      # (layer, its sublayer's weight): the weight set there

        def set_at(layer, given):
            lid = (layer or '').replace(' ', '_')
            try:
                if given:                               # its sublayer's own weight
                    return t.weight(float(given) if re.fullmatch(r'[\d.]+', given) else given, data['scale'])
                for kind in ('drawing', 'map'):
                    ids = [L['id'] for L in t['layers'][kind] if L['id'].replace(' ', '_') == lid]
                    if ids:
                        return t.look(kind, ids[0], data['scale'])['weight']
                r = roles.get(layer)
                if r in t['roles'] and t['roles'][r].get('weight'):
                    return t.weight(t['roles'][r]['weight'], data['scale'])
            except KeyError:
                pass

        for p in data['paths']:
            r = roles.get(p.layer)
            if (p.layer, p.want) not in wants:
                wants[p.layer, p.want] = set_at(p.layer, p.want)
            want = wants[p.layer, p.want]
            if want and p.width and p.stroke not in (None, 'none') and r in LINE_ROLES:
                # an uneven scale prints each direction of a path at its own width: the one farthest off is told
                width, at = max(((round(p.wide(*s), 3) if p.uneven else p.width, s[0]) for s in (p.segs if p.uneven else p.segs[:1])),
                                key=lambda w: abs(w[0] - want))
                if abs(width - want) > 0.011:
                    repeats['weight', f'{p.layer}: {width:g} pt where {r} is {want:g} pt at 1:{data["scale"]:g}'].append(at)
            for c in (p.stroke, p.fill):
                if c and c.startswith('#') and _hex6(c) not in hexes:
                    repeats['colour', f'{p.layer}: {c} is not a token colour'].append(p.start())

    # labels crossing linework; a label with a knockout masks the layers under its own
    order = data.get('order') or {}
    under = lambda tx, p: tx.get('masks') and order.get(p.layer, 1e9) < order.get(tx['layer'], -1)
    for tx in data['texts']:
        box = tx['box']
        edges = list(zip(box, box[1:] + box[:1]))
        hit = None
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        for gx in range(int(min(xs) // cell), int(max(xs) // cell) + 1):
            for gy in range(int(min(ys) // cell), int(max(ys) // cell) + 1):
                for qi, si in grid.get((gx, gy), []):
                    if under(tx, lines[qi]):
                        continue
                    a, b = lines[qi].segs[si]
                    if within(a, box) or any(_cross(a, b, c, d) for c, d in edges):
                        hit = lines[qi].layer
                        break
                if hit:
                    break
            if hit:
                break
        if hit:
            repeats['label', f'"{tx["text"]}" on {tx["layer"]} crosses {hit}'].append(box[0])
    for (kind, msg), pts in sorted(repeats.items(), key=lambda kv: -len(kv[1])):
        if len(pts) > 1:
            tell(kind, pts, lambda at, _: f'{msg}, {len(pts)} times, at {at}')
        else:
            found.append(('warning', kind, msg, pts[0]))

    if data.get('unread'):
        notes.append(('unread', 'not read, so not checked: ' + ', '.join(f'{n} {k}' for k, n in sorted(data['unread'].items()))))
    for kind, msg in notes:
        found.append(('warning', kind, msg, None))
    return found


DOUBLE_DEG = 5           # hidden-line simplification and overlapping segments
DOUBLE_RUN = 3.0         # pt summed over a pair of paths
WHITE = 0.24             # pt, two dots at 600 dpi
FRINGE = 0.1             # pt of the lesser stroke standing out
DEFAULT_WIDTH = 0.25     # pt when no width was supplied
PARALLEL_DEG = 2
DUPLICATE_OFF = 0.05     # pt, two lines read as one
JOG_MIN, JOG_MAX = 0.05, 1.2
JOG_RATIO, JOG_RUN, JOG_DEG = 2, 3, 60
AHEAD = 3.0
ROUNDED = 0.015          # pt, the most that coordinates written to 0.01 pt move one point from another
GAP_BIN, GAP_SIDE, GAP_LEAST = 2 * ROUNDED, 12, 6    # pt, windows either side, ends
GAP_FLOOR, GAP_CHANCE = 0.5, 1e-6
GAP_MERGE = 0.05         # pt
RAY_LEAST = 2.0          # pt, a line's length below which its rounded ends turn it no further
JOG_ALIKE, EDGE_ALIKE = 2 * ROUNDED, 0.1             # pt between steps, or setbacks, read as one
EDGE_PITCH, EDGE_LEAST = 24.0, 3
EDGE_LINE, EDGE_CLIP = 2.0, 0.1
EDGE_STRAIGHT, EDGE_BOUND = 0.08, 0.35
EDGE_CONTINUE, EDGE_SINE = 0.3, 0.02
EDGE_ACROSS, EDGE_SLOPE = 0.25, 3
EDGE_ROW = 2 * ROUNDED   # pt across, ends of one line
EDGE_DIRECTION = 400     # pt per unit difference of direction
EDGE_PARALLEL = 0.1      # sine
CURVE_TOL = 0.002        # pt on paper
CHORD_TOL = 0.02         # pt, a flattened curve's chords in the search for doubles
EXAMPLES = 5             # groups printed of a kind
PLACES = 3               # places given for a group
MORE = 8                 # names in one line before the rest are counted
FIRST = 10               # lines no place is named twice in
PLACE = 6.0              # pt, nearer than which two findings are in one place
SOFT = re.compile(r'(^|[^A-Z])(SHADOWS?|PLANT(S|ING)?|TREES?|CROWNS?|SHRUBS?)([^A-Z]|$)')     # layers told after drawn edges


def _soft(layer):
    return bool(SOFT.search((layer or '').upper()))


def _cells(a, b, cell, pad=0.0):
    """cells met by a segment widened by pad on both sides, one column at a time"""
    (x, y), (u, v) = (a, b) if a[0] <= b[0] else (b, a)
    first, last = math.floor((x - pad) / cell), math.floor((u + pad) / cell)
    if first == last or y == v:
        low, high = (y, v) if y <= v else (v, y)
        for i in range(first, last + 1):
            for j in range(math.floor((low - pad) / cell), math.floor((high + pad) / cell) + 1):
                yield i, j
        return
    slope = (v - y) / (u - x) if u != x else 0
    for i in range(first, last + 1):
        left, right = i * cell - pad, (i + 1) * cell + pad
        p = y if left <= x else y + (left - x) * slope
        q = v if right >= u else y + (right - x) * slope
        if p > q:
            p, q = q, p
        for j in range(math.floor((p - pad) / cell), math.floor((q + pad) / cell) + 1):
            yield i, j


def _jogs(lines, roles):
    groups = defaultdict(list)
    carry, turn = math.cos(math.radians(PARALLEL_DEG)), math.cos(math.radians(JOG_DEG))
    for p in lines:
        if roles[p.layer] not in ('cut', 'outline'):
            continue
        n = len(p.segs)
        for i in (range(n) if p.closed else range(1, n - 1)):
            a, b = p.segs[i]
            step = math.dist(a, b)
            if not JOG_MIN <= step <= JOG_MAX:
                continue
            c, end = p.segs[i - 1]
            start, d = p.segs[(i + 1) % n]
            if end != a or start != b:
                continue
            left, right = math.dist(c, a), math.dist(b, d)
            if min(left, right) < JOG_RATIO * step or max(left, right) < JOG_RUN:
                continue
            ux, uy = (a[0] - c[0]) / left, (a[1] - c[1]) / left
            vx, vy = (d[0] - b[0]) / right, (d[1] - b[1]) / right
            dx, dy = b[0] - a[0], b[1] - a[1]
            if ux * vx + uy * vy >= carry and max(abs(ux * dx + uy * dy), abs(vx * dx + vy * dy)) <= turn * step:
                groups[p.layer].append((step, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)))
    steps = [(layer, median(s for s, _ in hits), [at for _, at in hits]) for layer, found in groups.items()
             for hits in _alike(found, JOG_ALIKE)]
    for layer, step, pts in sorted(steps, key=lambda s: (-len(s[2]), -s[1])):
        yield ('jog', f'{layer} {step:.2f} pt', pts,
               lambda at, _, msg=f'{layer}: {len(pts)} × {step:.2f} pt step at ': msg + at)


def _alike(hits, within):
    """hits, each a measure first, in groups whose measures lie within one distance of the group's least; a grid of
    rounded measures would part equal ones that round-off puts either side of a half"""
    groups = []
    for hit in sorted(hits, key=lambda h: h[0]):
        if not groups or hit[0] - groups[-1][0][0] > within:
            groups.append([])
        groups[-1].append(hit)
    return groups


def _ray(e, u, a, b, length=math.inf):
    """distance along the unit ray to segment ab, met across it or at an end near enough to it, so also a line in line;
    the rounded ends of the line the ray carries on, length pt long, turn it the more the shorter it is"""
    off = ROUNDED * (1 + AHEAD / max(length, RAY_LEAST))
    (x, y), (v, w) = (a[0] - e[0], a[1] - e[1]), (b[0] - e[0], b[1] - e[1])
    (s, p), (t, q) = sorted(((x * u[0] + y * u[1], x * u[1] - y * u[0]), (v * u[0] + w * u[1], v * u[1] - w * u[0])))
    if t < 0:                                           # s and t are the ends' distances along it, p and q off it
        return math.inf
    if abs(p) <= off and (s >= 0 or abs(q) <= off):
        return max(0, s)
    if p * q < 0:
        s += (t - s) * p / (p - q)
        return s if s >= 0 else math.inf
    return t if abs(q) <= off else math.inf


def _rare(n, mean):
    """Poisson upper tail, starting at n and stopping as soon as it cannot be a spike"""
    if n <= mean:
        return False
    term = total = math.exp(n * math.log(mean) - mean - math.lgamma(n + 1))
    while total < GAP_CHANCE:
        n += 1
        term *= mean / n
        if total + term == total:
            return True
        total += term
    return False


def _spikes(gaps, near):
    """distances more ends stop at than the distances around them account for; a window starts at a distance measured,
    not on a fixed grid, which would part equal ones, and those around it stay where a gap can be, from near to AHEAD"""
    hits = []
    for (layer, other), values in gaps.items():
        values = sorted(values)
        dists = [d for d, e in values]
        from_ = lambda d: bisect_left(dists, d)
        middle = lambda low, high: (dists[(low + high - 1) // 2] + dists[(low + high) // 2]) / 2
        full = [(from_(d + GAP_BIN) - i, -i) for i, d in enumerate(dists) if not i or d > dists[i - 1]]
        found = []
        for n, i in sorted((w for w in full if w[0] >= GAP_LEAST), reverse=True):
            d = dists[-i]
            at = middle(-i, n - i)
            if any(abs(at - old) < GAP_MERGE for old in found):
                continue
            around = [d + j * GAP_BIN for j in range(-GAP_SIDE, GAP_SIDE + 1) if abs(j) > 1]
            mean = median(from_(a + GAP_BIN) - from_(a) for a in around if near <= a and a + GAP_BIN <= AHEAD)
            if _rare(n, max(GAP_FLOOR, mean)):
                low, high = from_(at - GAP_BIN), bisect_right(dists, at + GAP_BIN)
                found.append(at)
                hits.append((high - low, middle(low, high), [e for _, e in values[low:high]], layer, other))
    groups = []                                         # one setback of a layer, short of several others
    for hit in sorted(hits, key=lambda h: (-h[0], h[1])):
        for group in groups:
            if group[0][3] == hit[3] and abs(group[0][1] - hit[1]) <= GAP_BIN:
                group.append(hit)
                break
        else:
            groups.append([hit])
    for group in sorted(groups, key=lambda g: (_soft(g[0][3]) or all(_soft(h[4]) for h in g), -sum(h[0] for h in g))):
        _, d, _, layer, other = group[0]
        n = sum(h[0] for h in group)
        short = other if len(group) == 1 else ', '.join(f'{h[4]} ({h[0]})' for h in group[:MORE])
        if len(group) > MORE:
            short += f' and {len(group) - MORE} more layers'
        msg = f'{layer}: {n} ends stop {d:.2f} pt short of {short}, e.g. '
        yield ('gap', f'{layer} {d:.2f} pt', [h[2][0] for h in group] + [e for h in group for e in h[2][1:]],
               lambda at, _, msg=msg: msg + at)


def _chains(ends):
    """link each end to the next across its family, keeping the nearest predecessor at forks"""
    bins = defaultdict(list)
    for i, (x, y, ux, uy, family, pi) in enumerate(ends):
        bins[family, math.floor(x / EDGE_PITCH), math.floor(y / EDGE_PITCH)].append(i)
    prev, nxt = {}, {}
    for i, (x, y, ux, uy, family, pi) in enumerate(ends):
        gx, gy = math.floor(x / EDGE_PITCH), math.floor(y / EDGE_PITCH)
        near = []
        for col in range(gx - 1, gx + 2):
            for row in range(gy - 1, gy + 2):
                for j in bins.get((family, col, row), ()):
                    a, b, vx, vy, _, pj = ends[j]
                    if pi == pj:
                        continue
                    dx, dy = a - x, b - y
                    across, along = dy * ux - dx * uy, abs(dx * ux + dy * uy)
                    if across < EDGE_ACROSS or along > EDGE_SLOPE * across:
                        continue
                    dist = dx * dx + dy * dy
                    if dist + EDGE_DIRECTION ** 2 * ((ux - vx) ** 2 + (uy - vy) ** 2) > EDGE_PITCH ** 2:
                        continue
                    near.append((across, along, j, dist))
        if near:                                        # the next line over, and of its ends the one least along
            least = min(near)[0]
            _, _, j, dist = min((n for n in near if n[0] <= least + EDGE_ROW), key=lambda n: n[1:])
            if j not in prev or dist < prev[j][0]:
                prev[j] = dist, i
    for j, (_, i) in prev.items():
        nxt[i] = j
    for i in nxt:
        if i in prev:
            continue
        run = [i]
        while run[-1] in nxt:
            j = nxt[run[-1]]
            if len(run) > 1:
                x, y = ends[run[0]][:2]
                a, b = ends[run[-1]][:2]
                dx, dy = ends[j][0] - x, ends[j][1] - y
                if abs(dx * (b - y) - dy * (a - x)) > EDGE_STRAIGHT * math.hypot(dx, dy):
                    if len(run) >= EDGE_LEAST:
                        yield run
                    run = [run[-1]]
            run.append(j)
        if len(run) >= EDGE_LEAST:
            yield run


def _edges(lines, roles, nearby):
    ends = []
    for pi, p in enumerate(lines):
        if (roles[p.layer] != 'fine' or p.closed or p.free_ends or len(p.segs) != 1 or
                'SHADOW' in (p.layer or '').upper() or p.length() < EDGE_LINE):
            continue
        a, b = p.segs[0]
        for e, q in ((a, b), (b, a)):
            x, y = e
            c = p.clip
            if c and not (c[0] + EDGE_CLIP < x < c[2] - EDGE_CLIP and c[1] + EDGE_CLIP < y < c[3] - EDGE_CLIP):
                continue
            length = math.dist(e, q)
            ux, uy = (x - q[0]) / length, (y - q[1]) / length
            for j, si in nearby(e, e, EDGE_STRAIGHT):
                if j == pi:
                    continue
                s, t = lines[j].segs[si]
                if abs((t[0] - s[0]) * uy - (t[1] - s[1]) * ux) >= EDGE_SINE * math.dist(s, t):
                    continue
                if _seg_dist(e, s, t) <= EDGE_STRAIGHT and max((z[0] - x) * ux + (z[1] - y) * uy for z in (s, t)) > EDGE_CONTINUE:
                    break                               # the line carries on in another tone
            else:
                ends.append((x, y, ux, uy, (p.layer, p.want), pi))

    for run in _chains(ends):
        pts = [ends[i][:2] for i in run]
        mine = {ends[i][-1] for i in run}
        _, _, ux, uy, (layer, _), _ = ends[run[0]]
        (x, y), (a, b) = pts[0], pts[-1]
        length = math.hypot(a - x, b - y)
        wx, wy = (a - x) / length, (b - y) / length
        on, offsets = 0, []
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            m = ((x0 + x1) / 2, (y0 + y1) / 2)
            end = m[0] + ux * AHEAD, m[1] + uy * AHEAD
            best = math.inf
            for j, si in nearby(m, end, EDGE_BOUND):
                if j in mine:
                    continue
                s, t = lines[j].segs[si]
                d = _seg_dist(m, s, t)
                if d <= EDGE_BOUND:
                    on += 1
                    break
                if abs((t[0] - s[0]) * wy - (t[1] - s[1]) * wx) <= EDGE_PARALLEL * math.dist(s, t):
                    if _ray(m, (ux, uy), s, t) <= AHEAD:
                        best = min(d, best)
            else:
                if best < math.inf:
                    offsets.append(best)
        half = (len(run) - 1) / 2
        if on >= half:
            kind, setback = 'bounded', 0
        elif len(offsets) >= half:
            kind, setback = 'setback', median(offsets)
        else:
            kind, setback = 'open', 0
        yield kind, length, len(run), layer, ((x + a) / 2, (y + b) / 2), setback


def _edge_groups(edges):
    """the open edges of a layer in one finding, and its edges set back by one distance in another, longest first"""
    groups = defaultdict(list)
    for kind, length, n, layer, at, d in edges:
        if kind != 'bounded':
            groups[kind, layer].append((d, length, n, at))
    alike = [(kind, layer, hits) for (kind, layer), found in groups.items() for hits in _alike(found, EDGE_ALIKE)]
    for kind, layer, hits in sorted(alike, key=lambda g: (_soft(g[1]), -sum(h[1] for h in g[2]))):
        d = median(h[0] for h in hits)
        hits = sorted((h[1:] for h in hits), reverse=True)
        what = f'set back {d:.1f} pt' if d else 'open'

        def say(at, i, layer=layer, hits=hits, what=what):
            length, n, _ = hits[i]
            if len(hits) == 1:
                return f'{layer}: {n} lines, {length:.1f} pt edge {what} at {at}'
            return f'{layer}: {len(hits)} edges {what}, the longest{_rest(i)} {n} lines over {length:.1f} pt, at {at}'
        yield kind, layer or '' if not d else f'{layer} {d:.1f} pt', [h[2] for h in hits], say


def _rest(i):
    """after a superlative: the i-th of a finding's places is told, those before it being in the lines above"""
    return ' of those not named above,' if i else ''


def _end_beside(p, ei, others, deg=20.0, back=0.3):
    """the end ei (0 or 1) of path p lies beside each of the segments others: each within deg of the way the path
    runs into its end, over back pt, and to its side, not ahead (a double kept, or a line converging on another)"""
    segs = p.segs if ei else [(b, a) for a, b in reversed(p.segs)]
    e, run, q = segs[-1][1], 0.0, segs[-1][0]
    for a, b in reversed(segs):
        run += math.dist(a, b)
        q = a
        if run >= back:
            break
    u = (e[0] - q[0], e[1] - q[1])
    nu = math.hypot(*u)
    if not nu or not others:
        return False
    u, c = (u[0] / nu, u[1] / nu), math.cos(math.radians(deg))
    for a, b in others:
        d = (b[0] - a[0], b[1] - a[1])
        nd = math.hypot(*d)
        if not nd or abs(u[0] * d[0] + u[1] * d[1]) < c * nd:
            return False
        t = max(0.0, min(1.0, ((e[0] - a[0]) * d[0] + (e[1] - a[1]) * d[1]) / (nd * nd)))
        o = (a[0] + d[0] * t - e[0], a[1] + d[1] * t - e[1])
        if abs(o[0] * u[0] + o[1] * u[1]) > 0.5 * math.hypot(*o):
            return False
    return True


def _beside(s, q, gap, touch):
    """how far segment q runs beside segment s, between touch and gap off it, measured along s, and where; (0, None)
    when they are not near parallel or do not run side by side"""
    (ax, ay), (bx, by) = s
    L = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / L, (by - ay) / L
    (cx, cy), (dx, dy) = q
    M = math.hypot(dx - cx, dy - cy)
    if abs(ux * (dy - cy) - uy * (dx - cx)) / M > math.sin(math.radians(DOUBLE_DEG)):
        return 0.0, None
    tc, td = (cx - ax) * ux + (cy - ay) * uy, (dx - ax) * ux + (dy - ay) * uy
    nc, nd = (cx - ax) * -uy + (cy - ay) * ux, (dx - ax) * -uy + (dy - ay) * ux
    if tc > td:
        tc, td, nc, nd = td, tc, nd, nc
    t0, t1 = max(0.0, tc), min(L, td)
    if t1 - t0 <= 0:
        return 0.0, None
    n = lambda t: nc + (nd - nc) * (t - tc) / (td - tc) if td > tc else nc
    lo, hi = t0, t1
    n0, n1 = n(t0), n(t1)
    if n0 * n1 < 0:                                     # they cross: only the side with more run counts
        tx = t0 + (t1 - t0) * abs(n0) / (abs(n0) + abs(n1))
        lo, hi = (t0, tx) if tx - t0 > t1 - tx else (tx, t1)
    fa, fb = abs(n(lo)), abs(n(hi))                     # the offset's size, linear from lo to hi
    if abs(fb - fa) < 1e-12:
        if not touch < fa < gap:
            return 0.0, None
    else:
        u = sorted(((touch - fa) / (fb - fa), (gap - fa) / (fb - fa)))
        lo, hi = lo + (hi - lo) * max(0.0, u[0]), lo + (hi - lo) * min(1.0, u[1])
    if hi <= lo:
        return 0.0, None
    m = (lo + hi) / 2
    return hi - lo, (ax + ux * m, ay + uy * m)


def _chords(segs):
    """a flattened curve on fewer chords, each within CHORD_TOL of the points it passes: a chord can go on while it
    aims between the limits every point passed has set, and ends no nearer its start than any of them"""
    start, end = segs[0]
    ahead = low = high = None                           # the first aim, and the limits either side of it, radians
    reach = 0
    for a, b in segs[1:]:
        r = math.dist(start, a)
        if r > CHORD_TOL:
            aim, slack = math.atan2(a[1] - start[1], a[0] - start[0]), math.asin(CHORD_TOL / r)
            if ahead is None:
                ahead, low, high = aim, -slack, slack
            else:
                aim = math.remainder(aim - ahead, math.tau)
                low, high = max(low, aim - slack), min(high, aim + slack)
        reach = max(reach, r)
        on = a == end and math.dist(start, b) >= reach
        if on and ahead is not None:
            on = low <= math.remainder(math.atan2(b[1] - start[1], b[0] - start[0]) - ahead, math.tau) <= high
        if not on:
            yield start, end
            start, ahead, reach = a, None, 0
        end = b
    yield start, end


def _pairs(lines, cell, minlen, gap, sine=math.inf):
    """candidate pairs once, in drawing order; each stroke carries half the white, or half the gap between middles, to the
    meeting cell. sine: of the widest angle between two that the caller keeps; nine pairs in ten on a plan are past it, and
    are dropped, with a margin for rounding, before anything else is asked of them"""
    grid, met = defaultdict(list), []                   # met: by segment, the last one it was paired with
    drawn = [list(_chords(p.segs)) if p.curved else p.segs for p in lines]
    sine += 1e-9
    for pi, p in enumerate(lines):
        closed, curved = p.closed, p.curved
        width = None if p.uneven else p.wide(None, None)
        for si, (a, b) in enumerate(drawn[pi]):
            length = math.dist(a, b)
            if length < minlen:
                continue
            # a chord's angle to the curve at its ends
            bend = 4 * CHORD_TOL / length if curved else 0
            if p.uneven:
                width = p.wide(a, b)
            pad = max(width + WHITE, gap) / 2
            n, ux, uy, turned = len(met), (b[0] - a[0]) / length, (b[1] - a[1]) / length, sine + bend
            met.append(-1)
            item = n, ux, uy, pi, si, length, bend, width
            for key in _cells(a, b, cell, pad):
                bucket = grid[key]
                for k, vx, vy, qi, sj, size, turn, wide in bucket:
                    if not -turned - turn <= ux * vy - uy * vx <= turned + turn or met[k] == n:
                        continue
                    met[k] = n
                    if qi == pi and closed:
                        continue
                    s, q = drawn[qi][sj], (a, b)
                    if length > size:
                        s, q, long, short = q, s, length, size
                    else:
                        long, short = size, length
                    yield qi, pi, s, q, long, short, pi == qi and si == sj + 1, bend + turn, wide, width
                bucket.append(item)


def _part(left, right, low, high):
    """where on a run, from 0 to 1, an offset going evenly from left to right lies from low up to high"""
    if abs(right - left) < 1e-9:
        return (0, 1) if low <= left < high else (0, 0)
    u, v = sorted(((low - left) / (right - left), (high - left) / (right - left)))
    return max(0, u), min(1, v)


def doubles(lines, gap, minlen, touch, kept=False, *, roles=None, model=False):
    """measure overlaps on the longer segment's axis; locate each path pair at its longest stretch"""
    roles = roles or {}
    model = model or kept
    parallel = math.sin(math.radians(PARALLEL_DEG))
    overlap = math.sin(math.radians(DOUBLE_DEG))
    flush = touch if model else DUPLICATE_OFF           # a model's lines past touch are measured as doubles
    runs, covered = {}, {}
    laid = []                                           # overlaps

    def add(target, key, run, at, offset=0, white=0, fringe=0):
        summed, best = target.get(key, (0, 0))[:2]
        if run > best:
            target[key] = [summed + run, run, at, offset, white, fringe]
        else:
            target[key][0] += run

    for i, j, s, q, length, size, adjacent, bend, wi, wj in _pairs(lines, max(gap * 2, 1), minlen, gap, overlap):
        (x, y), (a, b) = s
        (c, d), (e, f) = q
        ux, uy = (a - x) / length, (b - y) / length
        sine = abs(ux * (f - d) - uy * (e - c)) / size
        if sine > overlap + bend:
            continue
        t0, t1 = (c - x) * ux + (d - y) * uy, (e - x) * ux + (f - y) * uy
        lo, hi = max(0, min(t0, t1)), min(length, max(t0, t1))
        run = hi - lo
        if run <= 0:
            continue
        n0, n1 = (d - y) * ux - (c - x) * uy, (f - y) * ux - (e - x) * uy
        slope = (n1 - n0) / (t1 - t0)
        left, right = n0 + (lo - t0) * slope, n0 + (hi - t0) * slope
        p, r = lines[i], lines[j]
        if run > minlen and max(abs(left), abs(right)) <= flush:
            if not (roles.get(p.layer) == roles.get(r.layer) == 'cut' and wj > wi):
                mid = (lo + hi) / 2
                laid.append((run, p.layer, r.layer, (x + ux * mid, y + uy * mid)))
            if not model:
                continue
        if adjacent or (model and (roles.get(p.layer) == 'hidden') != (roles.get(r.layer) == 'hidden')):
            continue
        heavy, light = max(wi, wj), min(wi, wj)
        if model:
            # HL checks the same centre-line clearance it uses to simplify the model
            run, at = _beside(s, q, gap, touch)
            if run:
                add(runs, (i, j), run, at)
            continue
        if sine > parallel + bend:
            continue
        # offsets between middles, either side: inside the heavier stroke, then a double out to the house's gap or the white
        inner = (heavy - light) / 2 + FRINGE + 1e-9
        outer = max(gap, (heavy + light) / 2 + WHITE) - 1e-9
        for target, low, high in ((covered, -inner, inner), (runs, inner, outer), (runs, -outer, -inner)):
            u, v = _part(left, right, low, high)
            if v > u:
                mid, offset = lo + run * (u + v) / 2, abs(left + (right - left) * (u + v) / 2)
                add(target, (i, j), run * (v - u), (x + ux * mid, y + uy * mid),
                    offset, offset - (heavy + light) / 2, offset - (heavy - light) / 2)

    enough = DOUBLE_RUN - 1e-6
    groups = defaultdict(list)
    for (i, j), (run, _, at, offset, white, fringe) in runs.items():
        if run >= enough:
            layers = tuple(sorted((lines[i].layer or '', lines[j].layer or '')))
            # what shows: the length, by how far the white has closed or, once it has, by how much the two are wider than
            # the heavier alone, whose width is 2 * offset - white - fringe; a model's doubles by their length
            seen = fringe / (2 * offset - white - fringe) if white < 0 else 1 - white / gap
            groups[layers, i == j].append((run * seen, run, at, offset, white, fringe))
    if kept and groups:
        hits = sorted((h for g in groups.values() for h in g), key=lambda h: -h[1])
        yield ('double', '', [h[2] for h in hits], lambda at, _, n=len(hits):
               f'{n} pairs of lines run side by side under {gap:g} pt, kept as the model has them')
        groups = {}
    for hits in groups.values():
        hits.sort(key=lambda h: h[:2], reverse=True)
    for ((la, lb), own), hits in sorted(groups.items(), key=lambda g: (any(map(_soft, g[0][0])), -g[1][0][0])):
        def say(at, i, la=la, lb=lb, own=own, hits=hits):
            _, run, _, offset, white, fringe = hits[i]
            if model:
                measure = f'under {gap:g} pt apart'
            else:
                space = f'{white:.2f} pt white' if white >= 0 else f'{-white:.2f} pt ink overlap'
                measure = f'{offset:.2f} pt apart with {space}, {fringe:.2f} pt fringe'
            what = f'{la}: a line runs beside itself' if own else f'{la} / {lb}: two lines run side by side'
            if len(hits) > 1:
                what = (f'{la}: {len(hits)} lines run beside themselves' if own else f'{la} / {lb}: {len(hits)} pairs of lines '
                        'run side by side') + f', the worst{_rest(i)}'
            return f'{what} {measure} for {run:.1f} pt near {at}'
        yield 'double', f'{la} beside itself ({len(hits)})' if own else f'{la} / {lb} ({len(hits)})', [h[2] for h in hits], say
    if laid:
        laid.sort(key=lambda h: -h[0])
        yield ('duplicate', '', [h[3] for h in laid], lambda at, i: f'{len(laid)} overlaps ({sum(h[0] for h in laid):.1f} pt); '
               f'longest{_rest(i)} {laid[i][1]} / {laid[i][2]}: {laid[i][0]:.2f} pt at {at}')
    inside = sorted(((v[0], i, j, v[2]) for (i, j), v in covered.items() if v[0] >= enough and
                     ((i, j) not in runs or runs[i, j][0] < enough)), reverse=True)
    if inside:
        yield ('covered', '', [h[3] for h in inside], lambda at, i: f'{len(inside)} pairs with one stroke inside the other or out '
               f'of it by {FRINGE:g} pt at most; longest{_rest(i)} {lines[inside[i][1]].layer} / {lines[inside[i][2]].layer}: '
               f'{inside[i][0]:.1f} pt at {at}')


def _fmt(p):
    return f'({p[0]:.1f}, {p[1]:.1f})'


def _places(pts):
    return ', '.join(dict.fromkeys(map(_fmt, pts)))


_SUSPECTS = {}


def cause_of(at, f, t):
    """the likely cause of a finding at page point at, from the suspects of the hidden-lines report beside the drawing
    f (ID-report.json): the nearest within near_pt, as {confidence, why, ids, kinds}, or None"""
    if at is None or f.suffix.lower() != '.svg':
        return None
    if f not in _SUSPECTS:
        rp = f.with_name(f.stem + '-report.json')
        try:
            _SUSPECTS[f] = json.loads(rp.read_text(encoding='utf-8')).get('suspects') or [] if rp.is_file() else []
        except (OSError, ValueError):
            _SUSPECTS[f] = []
    near = [(math.dist(at, s['at_pt']), s) for s in _SUSPECTS[f] if math.dist(at, s['at_pt']) <= float(t['lint']['near_pt'])]
    if not near:
        return None
    s = min(near, key=lambda x: x[0])[1]
    return dict(confidence=s['confidence'], why=s['why'], ids=s['ids'], kinds=s['kinds'])


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    files = [a for a in argv if not a.startswith('--') and not re.fullmatch(r'\d+(\.\d+)?', a)]
    scale = float(argv[argv.index('--scale') + 1].split(':')[-1]) if '--scale' in argv else None
    bad, collecting = 0, gc.isenabled()
    for f in files:
        gc.disable()                                    # millions of points and no cycles among them: two fifths of the time
        try:
            bad += _report(Path(f).absolute(), scale, '--json' in argv)
        finally:
            if collecting:
                gc.enable()
    return 1 if bad else 0


def _report(f, scale, as_json):
    """check one drawing and print what is found: its number of errors"""
    t = load(f)
    data = read_svg(f, curve_tol=CURVE_TOL) if f.suffix.lower() == '.svg' else read_dxf(f, scale)
    if scale and data['units'] == 'pt':
        data['scale'] = scale
    found = check(data, t)
    found = [x + (cause_of(x[3], f, t),) for x in found]
    if data.get('kind') == 'word':
        try:
            from . import word
        except ImportError:
            word = None
        if word is not None:
            allowed = word.allowed_colours(f)
            found = [x for x in found if x[:2] != ('warning', 'colour')
                     or _hex6(x[2].rsplit(': ', 1)[-1].split()[0]) not in allowed]
            found += [(level, kind, msg, None, None) for level, kind, msg in word.lint(f)]
    errors = [x for x in found if x[0] == 'error']
    if as_json:
        print(json.dumps(dict(file=str(f), found=[dict(level=a, kind=b, msg=c, **(dict(cause=x) if x else {}))
                                                  for a, b, c, _, x in found]), ensure_ascii=False))
        return len(errors)
    print(f'{f.name}: {len(data["paths"])} paths, {len(data["texts"])} labels, 1:{data["scale"]:g}' if data['scale'] else f'{f.name}')
    for level, kind, msg, _, cause in sorted(found, key=lambda x: x[0] != 'error'):
        print(f'  {level:7} {kind:10} {msg}' + (f'; probably the model ({cause["confidence"]}): {cause["why"]}' if cause else ''))
    print(f'  {len(errors)} errors, {len(found) - len(errors)} warnings')
    return len(errors)
