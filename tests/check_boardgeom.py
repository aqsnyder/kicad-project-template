"""Check boardgeom.py, which reads a board for the Mechanical page, on what KiCad 10 and 11 added to the board file:
rounded corners, a footprint's (transform ...) with a scale, and ellipses.

usage:
  python3 tests/check_boardgeom.py                    against numbers worked out by hand; no KiCad needed
  python3 tests/check_boardgeom.py --kicad BOARD_DIR  against KiCad 11: outline sizes and holes as its board
                                                      statistics give them, and a board as it rewrites it for
                                                      KiCad 10 and 9. BOARD_DIR: a board in KiCad 11's format
Exits 1 on any difference.
"""
import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), 'repo-files', 'tools')]
import boardgeom  # noqa: E402
import frontpages  # noqa: E402
import schdraw as D  # noqa: E402
from make_fixture import BoardText  # noqa: E402

LINE, EDGE = '(stroke (width 0.01) (type solid)) (fill no)', ' (layer "Edge.Cuts") %(uuid)s)'
ELLIPSE = '(center 100 80) (major_radius 30) (minor_radius 12) (rotation_angle 35)'
ROUND = 0.015                       # mm: KiCad measures an outline after making a polygon of its curves
SCALES = [(0, 1, 1), (30, 2, 2), (0, 1.5, 0.75), (115, 1.5, 0.75), (-90, 0.5, 2)]     # rotation, x and y scale


def transform(rot, sx, sy):
    return '(transform (translate 100 80) (rotate %s) (scale %s %s))' % (rot, sx, sy)


def footprint(place, body, side='F', ref='H1'):
    text = '(effects (font (size 1 1) (thickness 0.15)))'
    return ('(footprint "Test:Test" (layer "%s.Cu") %%(uuid)s %s\n'
            '\t\t(property "Reference" "%s" (at 0 0 0) (layer "%s.SilkS") %%(uuid)s %s)\n'
            '\t\t(property "Value" "Test" (at 0 0 0) (layer "%s.Fab") %%(uuid)s %s)\n\t\t%s\n\t)'
            % (side, place, ref, side, text, side, text, body))


def pad(kind, at, size, drill):
    return '(pad "1" thru_hole %s (at %s) (size %s) (drill %s) (layers "*.Cu" "*.Mask") %%(uuid)s)' % (
        kind, at, size, drill)


def shapes(prefix, layer):
    """One of each graphic, for a board (gr_) or a footprint (fp_)."""
    end = '%s (layer "%s") %%(uuid)s)' % (LINE, layer)
    open_end = end.replace(' (fill no)', '')
    return ''.join('\n\t\t(%s_%s' % (prefix, s) for s in (
        'line (start -1 -2) (end 3 1) ' + open_end, 'rect (start -4 -2) (end -2 3) ' + end,
        'arc (start 5 0) (mid 6.5 1) (end 7 3) ' + open_end, 'circle (center 0 5) (end 1.5 5) ' + end,
        'poly (pts (xy 1 -4) (xy 3 -5) (xy 4 -3)) ' + end, 'rect (start 13 2) (end 10 4) (radius 0.7) ' + end,
        'poly (pts (xy 10 -4) (xy 12 -4) (arc (start 12 -2) (mid 11 -1.3) (end 10 -2))) ' + end,
        'ellipse (center -5 -6) (major_radius 2) (minor_radius 1) (rotation_angle 30) ' + end,
        'ellipse_arc (center 6 -6) (major_radius 2) (minor_radius 0.8) (rotation_angle 20) (start_angle 40) '
        '(end_angle 200) ' + open_end))


class Report:
    def __init__(self):
        self.bad = self.done = 0

    def close(self, got, want, what, tolerance=1e-4):
        self.done += 1
        if len(got) != len(want) or any(abs(g - w) > tolerance for g, w in zip(got, want)):
            self.bad += 1
            print('FAIL %s: %s, expected %s' % (what, [round(v, 4) for v in got], [round(v, 4) for v in want]))


def extents(points):
    return (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points),
            max(p[1] for p in points))


def length(shape):
    points = boardgeom.shape_points(shape)
    if shape[0] == 'circle':
        return 2 * math.pi * shape[2]
    return sum(math.dist(a, b) for a, b in zip(points, points[1:] + (points[:1] if shape[0] == 'poly' else [])))


def by_hand(rep):
    def fp(place, body):
        return boardgeom.Footprint(D.parse(footprint(place, body) % {'uuid': ''}))

    body = shapes('fp', 'Edge.Cuts') + shapes('fp', 'F.CrtYd') + pad('oval', '1 2 90', '3 1.5', 'oval 2.2 0.9')
    old, new = fp('(at 100 80 30)', body), fp(transform(30, 1, 1), body)
    rep.close([new.x, new.y, new.rot, new.drill] + list(new.box), [100, 80, 30, 2.2] + list(old.box),
              'the same footprint placed with (transform ...) and with (at ...)')
    for a, b in zip(old.edge, new.edge):
        rep.close([c for p in boardgeom.shape_points(b) for c in p], [c for p in boardgeom.shape_points(a) for c in p],
                  'its %s' % a[0])
    rect = '(fp_rect (start -1 -2) (end 3 4) (layer "F.CrtYd"))'
    circle = '(fp_circle (center 1 0) (end 3 0) (layer "Edge.Cuts"))'
    f = fp(transform(0, 2, 2), rect + circle + pad('circle', '0 0', '2 2', '1.5'))
    rep.close(list(f.box) + [f.drill], [98, 76, 106, 88, 3], 'courtyard and hole at scale 2')
    rep.close(f.edge[0][1] + (f.edge[0][2],), [102, 80, 4], 'circle at scale 2')
    f = fp(transform(90, 2, 0.5), rect + circle)          # turned: the x scale runs up the board
    rep.close(f.box, [99, 74, 102, 82], 'courtyard at scale 2 by 0.5, turned by 90 degrees')
    rep.close(extents(boardgeom.shape_points(f.edge[0])), [99, 74, 101, 82], 'circle at that scale, an ellipse')
    ellipse = '(gr_ellipse%s (center 50 40) (major_radius 30) (minor_radius 12) (rotation_angle %s) %s)'
    kind, points = boardgeom.graphic(D.parse(ellipse % ('', 35, '')))
    c2 = math.cos(math.radians(35)) ** 2
    w, h = math.sqrt(900 * c2 + 144 * (1 - c2)), math.sqrt(900 * (1 - c2) + 144 * c2)
    rep.close(extents(points), [50 - w, 40 - h, 50 + w, 40 + h], 'ellipse')
    kind, points = boardgeom.graphic(D.parse(ellipse % ('_arc', 0, '(start_angle 270) (end_angle 90)')))
    rep.close(points[0] + points[-1] + extents(points), [50, 28, 50, 52, 50, 28, 80, 52], 'half an ellipse')
    for radius, sides in ((2, 12), (9, 4)):               # KiCad takes no more than half the shorter side: 3 mm
        shape = boardgeom.graphic(D.parse('(gr_rect (start 10 6) (end 2 0) (radius %d))' % radius))
        rep.close(extents(shape[1]) + (length(shape),), [2, 0, 10, 6, sides + 2 * math.pi * min(radius, 3)],
                  'rectangle with rounded corners', ROUND)
        rep.close([min(math.dist(a, b) for a, b in zip(shape[1], shape[1][1:] + shape[1][:1])) > 1e-6], [True],
                  'no point of it is there twice')
    shape = boardgeom.graphic(D.parse('(gr_poly (pts (xy 0 0) (arc (start 4 0) (mid 6 2) (end 4 4)) (xy 0 4)))'))
    rep.close(extents(shape[1]) + (length(shape),), [0, 0, 6, 4, 12 + 2 * math.pi], 'polygon with an arc', ROUND)
    teardrops = '(kicad_pcb (teardrops (curved_edges no)%sfilter_ratio 0.9) (enabled yes)))'
    rep.close([D.parse(teardrops % '') == D.parse(teardrops % '(')], [True],
              'a board of early KiCad 9, which lacks a parenthesis')


def redraw(board_file, *items):
    """Replace the board's own drawings, its outline among them, by the items."""
    with open(board_file, encoding='utf-8') as f:
        tree = D.parse(f.read())
    tree[:] = [x for x in tree if not (isinstance(x, list) and str(x[0]).startswith('gr_'))]
    with open(board_file, 'w', encoding='utf-8') as f:
        f.write(D.dump(tree) + '\n')
    board = BoardText(board_file)
    for item in items:
        board.add(item)
    board.save()
    return boardgeom.Board(board_file)


def half_ellipse(redrawn):
    """A board outline of half an ellipse and a line from its first to its last point."""
    arc = '(gr_ellipse_arc %s (start_angle 20) (end_angle 200) %s%s' % (ELLIPSE, LINE.split(' (fill')[0], EDGE)
    points = redrawn(arc).outline[0][1]
    return redrawn(arc, '(gr_line (start %.6f %.6f) (end %.6f %.6f) %s%s' % (
        points[0] + points[-1] + (LINE.split(' (fill')[0], EDGE)))


def on_the_page(tmp, rep):
    """The Mechanical page of a board with an elliptical arc in its outline shows the whole arc."""
    copy = shutil.copytree(os.path.join(os.path.dirname(HERE), 'templates', 'starter-board'), os.path.join(tmp, 'b'))
    board = half_ellipse(lambda *items: redraw(os.path.join(copy, 'starter-board.kicad_pcb'), *items))
    frontpages.build(copy, render_views=False, quiet=True)
    with open(os.path.join(copy, 'mechanical.kicad_sch'), encoding='utf-8') as f:
        page = D.parse(f.read())
    drawn = max(([(float(p[1]), float(p[2])) for p in D.find(D.first(n, 'pts'), 'xy')]
                 for n in D.find(page, 'polyline')), key=len)
    x0, y0, x1, y1 = extents(drawn)
    scale = (x1 - x0) / board.size[0]
    rep.close([len(drawn), y1 - y0], [len(board.outline[0][1]), board.size[1] * scale], 'the arc on the page', 1e-3)


def kicad(*args):
    r = subprocess.run([os.environ.get('KICAD_CLI', 'kicad-cli'), 'pcb'] + list(args), capture_output=True, text=True)
    if r.returncode:
        sys.exit('kicad-cli pcb %s failed:\n%s%s' % (' '.join(args), r.stdout, r.stderr))


def with_kicad(board_dir, tmp, rep):
    board_file = os.path.join(tmp, 'test.kicad_pcb')

    def write(*items):
        shutil.copyfile(glob.glob(os.path.join(board_dir, '*.kicad_pcb'))[0], board_file)
        return redraw(board_file, *items)

    def statistics():
        out = os.path.join(tmp, 'stats.json')
        kicad('export', 'stats', '--format', 'json', '-o', out, board_file)
        with open(out, encoding='utf-8') as f:
            data = json.load(f)
        holes = [float(h[k].split()[0]) for h in data['drill_holes'] for k in ('x_size', 'y_size')]
        return [float(data['board'][k].split()[0]) for k in ('width', 'height')] + ([max(holes)] if holes else [])

    b = write('(gr_ellipse %s %s%s' % (ELLIPSE, LINE, EDGE))
    rep.close(b.size, statistics(), 'ellipse outline', ROUND)
    rep.close(half_ellipse(write).size, statistics(), 'outline of half an ellipse and a line', ROUND)
    for scale in SCALES:
        for outline in ('rect (start -10 -8) (end 12 20)', 'circle (center 3 2) (end 14 2)',
                        'ellipse (center 3 2) (major_radius 14) (minor_radius 8) (rotation_angle 30)'):
            for hole in (pad('circle', '1 0.5', '2 2', '1.5'), pad('oval', '1 0.5 25', '3 1.5', 'oval 2.2 0.9')):
                b = write(footprint(transform(*scale), '(fp_%s %s%s' % (outline, LINE, EDGE) + hole))
                rep.close(b.size + (b.footprints[0].drill,), statistics(),
                          '%s turned by %s at scale %s by %s: outline and hole' % ((outline.split()[0],) + scale),
                          ROUND)

    items = [s for s in shapes('gr', 'Edge.Cuts').split('\n\t\t') if s]
    for n, (rot, side) in enumerate((r, s) for s in 'FB' for r in (0, 30, 115, -90, 180)):
        body = shapes('fp', side + '.CrtYd') if n % 2 else shapes('fp', 'Edge.Cuts')
        items.append(footprint(transform(rot, 1, 1).replace('100 80', '%d 80' % (40 * n)),
                               body + pad('oval', '1 0.5 25', '3 1.5', 'oval 2.2 0.9'), side, 'J%d' % n))
    ours = write(*items)
    for target in ('10.0', '9.0'):
        out = os.path.join(tmp, 'kicad%s.kicad_pcb' % target)
        kicad('downgrade', '--target', target, '--force', '-o', out, board_file)
        theirs = boardgeom.Board(out)
        # KiCad 9 and 10 have no ellipses: they get polygons, around the line of an arc, so half its width is added.
        rep.close([len(ours.outline), len(ours.footprints)], [len(theirs.outline), len(theirs.footprints)],
                  'outline shapes and footprints')
        # KiCad sorts what it writes: a shape is compared with the nearest one, a footprint by its reference.
        for s in ours.outline:
            box = extents(boardgeom.shape_points(s))
            near = min(theirs.outline, key=lambda other: max(
                abs(g - w) for g, w in zip(box, extents(boardgeom.shape_points(other)))))
            rep.close(box, extents(boardgeom.shape_points(near)), '%s rewritten for KiCad %s' % (s[0], target), 0.01)
            if s[0] != 'path':
                rep.close([length(s)], [length(near)], 'length of a %s rewritten for KiCad %s' % (s[0], target), 0.02)
        by_ref = {f.ref: f for f in theirs.footprints}
        for a in ours.footprints:
            b = by_ref[a.ref]
            rep.close([a.x, a.y, a.rot % 360, a.drill] + list(a.box), [b.x, b.y, b.rot % 360, b.drill] + list(b.box),
                      '%s rewritten for KiCad %s' % (a.ref, target), 0.01)
            rep.close([a.side == 'top'], [b.side == 'top'], 'side of ' + a.ref)


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--kicad', metavar='BOARD_DIR', help='check against KiCad 11, starting from this board')
    a = p.parse_args()
    rep = Report()
    with tempfile.TemporaryDirectory() as tmp:
        if a.kicad:
            with_kicad(a.kicad, tmp, rep)
        else:
            by_hand(rep)
            on_the_page(tmp, rep)
    print('boardgeom: %d comparisons, %d failed' % (rep.done, rep.bad))
    return 1 if rep.bad else 0


if __name__ == '__main__':
    sys.exit(main())
