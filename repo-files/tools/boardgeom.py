"""boardgeom: what a mechanical drawing needs from a .kicad_pcb, read without pcbnew.

    import boardgeom
    b = boardgeom.Board('hw/main-board/main-board.kicad_pcb')
    b.outline      # [('line', p, q) | ('arc', start, mid, end) | ('circle', centre, radius) | ('poly', [p...]) |
                   #  ('path', [p...])]: a poly is closed, a path is open
    b.bbox         # (x0, y0, x1, y1) of the outline, board mm (y down, as in the board editor); None: no outline
    b.footprints   # [Footprint]: ref, value, lib_id, side, x, y, rot, box, drill, dnp
    b.stackup      # [(layer, type, thickness mm or None, material)], top to bottom; b.finish, b.thickness

The outline is every graphic on Edge.Cuts, the board's own and those inside footprints (a footprint's graphics
are stored in its own frame: they are scaled, turned and moved to the board here). Boards of KiCad 9, 10 and 11 are
read. A rectangle with rounded corners (since KiCad 10) comes out as a poly, an ellipse (since KiCad 11) as a poly or
a path. Standard library and schdraw's parser only; the board file is read, never written.
"""
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schdraw as D  # noqa: E402


def _xy(node):
    return (float(node[1]), float(node[2]))


def _turn(p, deg):
    """A footprint-frame point turned by the footprint's angle, the way KiCad does it (y points down)."""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c + p[1] * s, p[1] * c - p[0] * s)


def arc_points(start, mid, end, n=24):
    """Points along the arc through three points (for extents and for drawing it as a polyline)."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, mid, end]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a0, a1, a2 = (math.atan2(p[1] - uy, p[0] - ux) for p in (start, mid, end))
    two_pi = 2 * math.pi
    sweep = (a2 - a0) % two_pi                         # go from a0 to a2 through a1: pick the turn that passes it
    if (a1 - a0) % two_pi > sweep:
        sweep -= two_pi
    return [(ux + r * math.cos(a0 + sweep * i / n), uy + r * math.sin(a0 + sweep * i / n)) for i in range(n + 1)]


def ellipse_points(centre, u, v, start=0.0, end=360.0, n=72):
    """Points centre + u cos t + v sin t with t from start to end degrees, the outermost ones in x and y included,
    so that they also give the exact extents."""
    t0, t1 = math.radians(start), math.radians(end)
    turns = [t0 + (t1 - t0) * i / n for i in range(n + 1)]
    for i in (0, 1):
        t = math.atan2(v[i], u[i])                     # farthest there, and half a turn on
        t += math.pi * math.ceil((t0 - t) / math.pi)
        while t < t1:
            if min(abs(t - other) for other in turns) > 1e-3:      # KiCad drops a point that is there twice
                turns.append(t)
            t += math.pi
    return [(centre[0] + u[0] * math.cos(t) + v[0] * math.sin(t), centre[1] + u[1] * math.cos(t) + v[1] * math.sin(t))
            for t in sorted(turns)]


def rect_points(p, q, radius=0.0):
    """The corners of a rectangle given by two opposite ones; with a corner radius, points along its outline."""
    (x0, y0), (x1, y1) = p, q
    r = min(radius, abs(x1 - x0) / 2, abs(y1 - y0) / 2)
    if r <= 0:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    x0, x1, y0, y1 = min(x0, x1) + r, max(x0, x1) - r, min(y0, y1) + r, max(y0, y1) - r
    pts = [c for x, y, a in ((x1, y0, -90), (x1, y1, 0), (x0, y1, 90), (x0, y0, 180))
           for c in ellipse_points((x, y), (r, 0.0), (0.0, r), a, a + 90, 18)]
    return [c for i, c in enumerate(pts) if math.dist(c, pts[i - 1]) > 1e-6]       # no straight side: a point twice


def graphic(g, place=lambda p: p, scale=(1.0, 1.0)):
    """The shape of a gr_ or fp_ node; None for a text or another node with no outline. place: from the node's frame
    to the board's; scale: how much of that is scaling."""
    kind = str(g[0])[3:]

    def at(key):
        return _xy(D.first(g, key))

    def ellipse(centre, u, v, *turns):
        c = place(centre)
        ends = [place((centre[0] + w[0], centre[1] + w[1])) for w in (u, v)]
        return ellipse_points(c, *[(p[0] - c[0], p[1] - c[1]) for p in ends], *turns)

    even = abs(scale[0] - scale[1]) < 1e-9
    if kind == 'line':
        return ('line', place(at('start')), place(at('end')))
    if kind == 'rect':
        radius = D.first(g, 'radius')
        return ('poly', [place(p) for p in rect_points(at('start'), at('end'), float(radius[1]) if radius else 0.0)])
    if kind == 'arc':
        ends = [at(k) for k in ('start', 'mid', 'end')]
        return ('arc',) + tuple(place(p) for p in ends) if even else ('path', [place(p) for p in arc_points(*ends)])
    if kind == 'circle':
        c, e = at('center'), at('end')
        r = math.hypot(e[0] - c[0], e[1] - c[1])
        return ('circle', place(c), r * scale[0]) if even else ('poly', ellipse(c, (r, 0.0), (0.0, r))[:-1])
    if kind == 'poly':
        pts = []
        for p in D.first(g, 'pts')[1:]:                  # corners, and arcs between them
            pts += [_xy(p)] if p[0] == 'xy' else arc_points(*[_xy(D.first(p, k)) for k in ('start', 'mid', 'end')])
        return ('poly', [place(p) for p in pts])
    if kind in ('ellipse', 'ellipse_arc'):
        a, b, turn, start, end = (float(n[1]) if n else 0.0 for n in (D.first(g, k) for k in (
            'major_radius', 'minor_radius', 'rotation_angle', 'start_angle', 'end_angle')))
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        if kind == 'ellipse':
            return ('poly', ellipse(at('center'), (a * c, a * s), (-b * s, b * c))[:-1])
        return ('path', ellipse(at('center'), (a * c, a * s), (-b * s, b * c), start,
                                end if end > start else end + 360.0))
    return None


class Footprint:
    def __init__(self, node):
        self.lib_id = node[1]
        self.scale = (1.0, 1.0)
        at, tr = D.first(node, 'at'), D.first(node, 'transform')
        if tr is not None:                               # KiCad 11
            where = {n[0]: [float(v) for v in n[1:]] for n in tr[1:]}
            at = ['at'] + where.get('translate', [0.0, 0.0]) + where.get('rotate', [])
            self.scale = tuple(where.get('scale', self.scale))
        self.x, self.y = float(at[1]), float(at[2])
        self.rot = float(at[3]) if len(at) > 3 else 0.0
        self.side = 'bottom' if D.first(node, 'layer')[1].startswith('B.') else 'top'
        props = {p[1]: p[2] for p in D.find(node, 'property')}
        self.ref, self.value = props.get('Reference', ''), props.get('Value', '')
        attrs = [str(a) for attr in D.find(node, 'attr') for a in attr[1:]]
        self.dnp = 'dnp' in attrs
        self.edge = []                                   # Edge.Cuts shapes, board frame
        court, pads = [], []
        self.drill = 0.0
        for g in node[2:]:
            if not isinstance(g, list):
                continue
            if g[0] == 'pad':
                pat = D.first(g, 'at')
                c = self.place((float(pat[1]), float(pat[2])))
                turn = float(pat[3]) if len(pat) > 3 else 0.0
                size = [float(v) for v in D.first(g, 'size')[1:3]]
                half = max(self._scaled(size, turn, g[3] == 'circle')) / 2
                pads += [(c[0] - half, c[1] - half), (c[0] + half, c[1] + half)]
                drill = D.first(g, 'drill')
                if drill is not None:
                    nums = [float(v) for v in drill[1:] if re.match(r'^-?[\d.]+$', str(v))]
                    if nums:
                        self.drill = max([self.drill] + self._scaled((nums + nums)[:2], turn, 'oval' not in drill))
            elif str(g[0]).startswith('fp_'):
                layer = D.first(g, 'layer')
                layer = layer[1] if layer else ''
                shape = graphic(g, self.place, self.scale)
                if shape is None:
                    continue
                if layer == 'Edge.Cuts':
                    self.edge.append(shape)
                elif layer.endswith('.CrtYd'):
                    court += shape_points(shape)
        pts = court or pads or [(self.x, self.y)]
        self.box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))

    def place(self, p):
        q = _turn((p[0] * self.scale[0], p[1] * self.scale[1]), self.rot)
        return (self.x + q[0], self.y + q[1])

    def _scaled(self, size, turn, is_round):
        """A pad's or a hole's two sizes as KiCad 11 scales them: round ones by the mean of the footprint's two
        scales, others by the scales mixed according to the pad's angle in the footprint."""
        sx, sy = self.scale
        if is_round:
            return [v * (sx + sy) / 2 for v in size]
        c2 = math.cos(math.radians(turn - self.rot)) ** 2
        return [size[0] * (sx * c2 + sy * (1 - c2)), size[1] * (sx * (1 - c2) + sy * c2)]


def shape_points(shape):
    """Points that bound a shape."""
    kind = shape[0]
    if kind == 'line':
        return [shape[1], shape[2]]
    if kind == 'arc':
        return arc_points(*shape[1:])
    if kind == 'circle':
        (cx, cy), r = shape[1], shape[2]
        return [(cx - r, cy - r), (cx + r, cy + r)]
    return list(shape[1])


class Board:
    def __init__(self, path):
        self.path = path
        tree = D.parse(open(path, encoding='utf-8').read())
        assert tree[0] == 'kicad_pcb', path
        self.outline = []
        for g in tree[1:]:
            if not isinstance(g, list) or not str(g[0]).startswith('gr_'):
                continue
            layer = D.first(g, 'layer')
            if layer is None or layer[1] != 'Edge.Cuts':
                continue
            shape = graphic(g)
            if shape is not None:
                self.outline.append(shape)
        self.footprints = [Footprint(f) for f in D.find(tree, 'footprint')]
        for f in self.footprints:
            self.outline += f.edge
        pts = [p for s in self.outline for p in shape_points(s)]
        self.bbox = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts),
                     max(p[1] for p in pts)) if pts else None
        general = D.first(tree, 'general')
        thick = D.first(general, 'thickness') if general else None
        self.thickness = float(thick[1]) if thick else None
        self.stackup, self.finish = [], None
        setup = D.first(tree, 'setup')
        stack = D.first(setup, 'stackup') if setup else None
        if stack:
            for layer in D.find(stack, 'layer'):
                t = D.first(layer, 'thickness')
                m = D.first(layer, 'material')
                self.stackup.append((layer[1], D.first(layer, 'type')[1] if D.first(layer, 'type') else '',
                                     float(t[1]) if t else None, m[1] if m else ''))
            fin = D.first(stack, 'copper_finish')
            self.finish = fin[1] if fin else None

    @property
    def size(self):
        x0, y0, x1, y1 = self.bbox
        return (x1 - x0, y1 - y0)

    def holes(self):
        """Mounting holes: footprints named H<n> or from a MountingHole library, with their drill."""
        out = [f for f in self.footprints
               if re.match(r'^H\d+$', f.ref) or 'MountingHole' in f.lib_id]
        return sorted(out, key=lambda f: _ref_key(f.ref))

    def connectors(self, extra=()):
        """Footprints J<n>, and any reference named in `extra`."""
        out = [f for f in self.footprints if re.match(r'^J\d+$', f.ref) or f.ref in extra]
        return sorted(out, key=lambda f: _ref_key(f.ref))

    def tabs(self):
        """Break-off tabs: footprints MB<n> or from a mouse-bite footprint (a row of stamp holes)."""
        out = [f for f in self.footprints if re.match(r'^MB\d+$', f.ref) or 'MouseBite' in f.lib_id]
        return sorted(out, key=lambda f: _ref_key(f.ref))

    def rails(self):
        """(left, top, right, bottom) in mm: how far the cuts inside the outline (a panel's routed slots) stay
        from its bounding box. None for a board with no cut inside, or one that is not a rectangle."""
        if not self.bbox:
            return None
        x0, y0, x1, y1 = self.bbox
        eps = 1e-6

        def on_edge(p):
            return abs(p[0] - x0) < eps or abs(p[0] - x1) < eps or abs(p[1] - y0) < eps or abs(p[1] - y1) < eps

        inner, edge_len = [], 0.0
        for s in self.outline:
            pts = shape_points(s)
            if all(on_edge(p) for p in pts):
                if s[0] == 'line':
                    edge_len += math.hypot(s[2][0] - s[1][0], s[2][1] - s[1][1])
                elif s[0] == 'poly':
                    edge_len += sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:] + pts[:1]))
            else:
                inner += pts
        if not inner or edge_len < 2 * (x1 - x0 + y1 - y0) - 1e-3:       # the outline is not the whole rectangle
            return None
        out = (min(p[0] for p in inner) - x0, min(p[1] for p in inner) - y0,
               x1 - max(p[0] for p in inner), y1 - max(p[1] for p in inner))
        return tuple(round(v, 4) for v in out) if min(out) > 0.5 else None


def _ref_key(ref):
    m = re.match(r'^([A-Za-z#]+)(\d*)', ref)
    return (m.group(1), int(m.group(2) or 0)) if m else (ref, 0)


if __name__ == '__main__':
    b = Board(sys.argv[1])
    print('outline: %d shapes, bbox %s' % (len(b.outline), b.bbox))
    for f in b.holes() + b.connectors(sys.argv[2:]):
        print('%-5s %-12s %-6s at %.2f, %.2f  box %s  drill %.2f%s' % (
            f.ref, f.value, f.side, f.x, f.y, tuple(round(v, 2) for v in f.box), f.drill, '  DNP' if f.dnp else ''))
    for row in b.stackup:
        print(row)
    print('finish', b.finish, 'thickness', b.thickness)
