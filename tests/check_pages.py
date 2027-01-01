"""Check that what the scripts draw stays clear of everything else on its page. No KiCad needed.

usage: python3 tests/check_pages.py

The Mechanical page: a board with twelve copper layers and fifteen holes and connectors gets a table with all of them, a
stackup table that ends above the title block, and names that lie clear of the lines around them. A table's row is as
high as the value of the text variable in it needs. An architecture drawing with a line class of the board's own. And
schdraw.py's lint: a sheet for each overlap that it finds, and the same sheet without that overlap, which gives no
warning.
Exits 1 on any difference.
"""
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(ROOT, 'repo-files', 'tools')]
import archdiagram  # noqa: E402
import frontpages as F  # noqa: E402
import schdraw as D  # noqa: E402
from check_boardgeom import footprint, pad  # noqa: E402
from make_fixture import BoardText  # noqa: E402

COPPER = 12
HOLES = [(3, 3), (47, 3), (3, 47), (47, 47), (25, 25)]
CONNECTORS = [  # reference, side, middle and size of the frame around its pads, from the board's top left corner
    ('J1', 'F', 8, 12, 4, 14), ('J2', 'F', 42, 12, 4, 14), ('J3', 'F', 25, 8, 16, 5), ('J4', 'B', 25, 9, 20, 9),
    ('J5', 'F', 12, 30, 3, 3), ('J6', 'B', 12, 32, 12, 12), ('J7', 'F', 38, 32, 1.5, 1.5), ('J8', 'F', 25, 40, 20, 4),
    ('J9', 'F', 25, 47, 12, 3), ('J10', 'B', 40, 40, 9, 5)]


class Report:
    def __init__(self):
        self.bad = 0

    def check(self, ok, what, found=''):
        print('%-5s%s' % ('ok' if ok else 'FAIL', what))
        if not ok and found:
            print('     %s' % str(found)[:400])
        self.bad += not ok


# ---------------------------------------------------------------------------------------------------------------
# the Mechanical page

def stackup():
    rows = [('F.Mask', 'Top Solder Mask', 0.01, None)]
    for i in range(COPPER):
        name = {0: 'F.Cu', COPPER - 1: 'B.Cu'}.get(i, 'In%d.Cu' % i)
        rows.append((name, 'copper', 0.035 if i in (0, COPPER - 1) else 0.0152, None))
        if i < COPPER - 1:
            rows.append(('dielectric %d' % (i + 1), 'prepreg' if i % 2 == 0 else 'core', 0.1, 'FR4'))
    rows.append(('B.Mask', 'Bottom Solder Mask', 0.01, None))
    return '\t\t(stackup\n%s\t\t\t(copper_finish "ENIG")\n\t\t)\n' % ''.join(
        '\t\t\t(layer "%s" (type "%s") (thickness %s)%s)\n' % (n, k, t, ' (material "%s")' % m if m else '')
        for n, k, t, m in rows)


def fixture(tmp):
    """The starter board with a tall stackup, five mounting holes and ten connectors on both sides."""
    folder = shutil.copytree(os.path.join(ROOT, 'templates', 'starter-board'), os.path.join(tmp, 'starter-board'))
    path = os.path.join(folder, 'starter-board.kicad_pcb')
    with open(path, encoding='utf-8') as f:
        text = f.read()
    text, n = re.subn(r'\t\t\(stackup\n.*?\n\t\t\)\n', lambda m: stackup(), text, count=1, flags=re.S)
    assert n == 1, 'the starter board has no stackup'
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    board = BoardText(path)
    for k, (x, y) in enumerate(HOLES, 1):
        board.add(footprint('(at %s %s)' % (100 + x, 100 + y), pad('circle', '0 0', '3.2 3.2', '3.2'), 'F', 'H%d' % k))
    for ref, side, x, y, w, h in CONNECTORS:
        corners = ''.join(pad('rect', '%s %s' % (sx * (w - 1) / 2, sy * (h - 1) / 2), '1 1', '0.5')
                          for sx in (-1, 1) for sy in (-1, 1))
        board.add(footprint('(at %s %s)' % (100 + x, 100 + y), corners, side, ref))
    board.save()
    return folder


def nodes_of(items, kind):
    return [x for x in items if str(x[0]) == kind]


def check_mechanical(tmp, rep):
    prj = F.Project(fixture(tmp))
    with open(prj.path('frontpages.json'), encoding='utf-8') as f:
        content = json.load(f)                                     # with five ordering notes above the stackup
    items = F.mechanical(prj, content)
    refs = ['H%d' % (k + 1) for k in range(len(HOLES))] + [c[0] for c in CONNECTORS]
    pg = F.Page(prj.scope(prj.path(F.COMPANIONS[1][2])))
    names = {pg.uid('%s:%s:ref' % ('hole' if r[0] == 'H' else 'part', r)): r for r in refs}
    texts = nodes_of(items, 'text')
    in_table = [c[1] for t in nodes_of(items, 'table') for c in D.find(D.first(t, 'cells'), 'table_cell')]
    rep.check(not prj.notes and all(in_table.count(r) == 1 for r in refs),
              'Mechanical page: the table lists all %d holes and connectors' % len(refs), prj.notes)
    layers = [x for x in in_table if re.fullmatch(r'(F|B|In\d+)\.(Cu|Mask)|dielectric \d+', x)]
    rep.check(len(layers) == 2 * COPPER + 1, 'the stackup table has all %d rows' % (2 * COPPER + 1), layers)

    tree = [D.Sym('kicad_sch'), D.S('lib_symbols')]                 # as somebody else's items: extents() measures those
    for x in items:
        x = [D.S('uuid', 'x') if isinstance(y, list) and y[0] == 'uuid' else y for y in x]
        tree.append(x)
    cells = []
    for c in (c for t in nodes_of(items, 'table') for c in D.find(D.first(t, 'cells'), 'table_cell')):
        (x, y), (w, h) = ([float(v) for v in D.first(c, k)[1:3]] for k in ('at', 'size'))
        cells.append(('table row %s' % c[1], (x, y, x + w, y + h)))
    over = F.off_page(F.extents(tree) + cells, 'A4')
    rep.check(not over, 'nothing on it reaches into the title block or past the border', over)

    lines = []
    for x in nodes_of(items, 'polyline'):
        lines.append([(float(p[1]), float(p[2])) for p in D.find(D.first(x, 'pts'), 'xy')])
    for x in nodes_of(items, 'rectangle'):
        (x0, y0), (x1, y1) = ((float(v) for v in D.first(x, k)[1:3]) for k in ('start', 'end'))
        lines.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
    boxes = {}
    for x in texts:
        if F.uuid_of(x) in names:
            h, v, size, bold = F._justify(x)
            at = D.first(x, 'at')
            boxes[names[F.uuid_of(x)]] = D.text_box(x[1], float(at[1]), float(at[2]), size, h, v, 0, bold)
    crossed = [r for r, b in boxes.items() if any(F.crosses(line, b) for line in lines)]
    rep.check(len(boxes) == len(refs) and not crossed, 'each name on the outline is clear of the lines around it',
              crossed)
    pairs = [(r, q) for r in boxes for q in boxes if r < q and boxes[r][0] < boxes[q][2] and boxes[q][0] < boxes[r][2]
             and boxes[r][1] < boxes[q][3] and boxes[q][1] < boxes[r][3]]
    rep.check(not pairs, 'and of the other names', pairs)


def check_rows(rep):
    long, short = 'JLCPCB 12 layer, vias in BGA pads', 'PCBWay'
    for fab, lines in ((long, 2), (short, 1)):
        texts, heights = F.Page('x', {'FAB': fab}).cells((22.0, 30.0), [['${FAB}', 'fab']])
        rep.check(texts == [['${FAB}', 'fab']] and abs(heights[0] - (3.81 + 1.27 * 1.62 * (lines - 1))) < 0.02,
                  'a table\'s row with ${FAB} = "%s" has room for %d line%s' % (fab, lines, '' if lines == 1 else 's'),
                  (texts, heights))
    texts, _ = F.Page('x', {}).cells((22.0,), [[long]])
    rep.check('\n' in texts[0][0] and texts[0][0].replace('\n', ' ') == long, 'a plain text is wrapped by the script')


def check_line_class(rep):
    d = archdiagram.Diagram('x', 'Test', 200, 100)
    d.line_class('lvds', 'rgb(1, 100, 160)', 'LVDS: pairs')
    a, b = d.block('A', 10, 10, 40, 'Source'), d.block('B', 100, 10, 40, 'Sink')
    d.line('lvds', [a.R(), b.L()], label={'s': 'OUT', 'at': 'above'})
    d.legend(10, 40, 80)
    svg = d.render()
    rep.check(not d.issues and svg.count('#0164A0') >= 4 and 'LVDS: pairs' in svg and 'lvds' not in archdiagram.LINES,
              'an architecture drawing takes a line class of the board\'s own, with its colour and a line in the '
              'legend', d.issues or svg.count('#0164A0'))


# ---------------------------------------------------------------------------------------------------------------
# the lint

def symbol(name, body, pins, power=False):
    """A library symbol. body: its lines, each a list of points; pins: (number, x, y, angle), 1.27 mm long, 0 on a power
    symbol. Library frame: y up."""
    text = '(effects (font (size 1.27 1.27)))'
    lines = ''.join('(polyline (pts %s) (stroke (width 0) (type default)) (fill (type none)))'
                    % ' '.join('(xy %s %s)' % p for p in line) for line in body)
    ends = ''.join('(pin passive line (at %s %s %s) (length %s) (name "%s" %s) (number "%s" %s))'
                   % (x, y, a, 0 if power else 1.27, n, text, n, text) for n, x, y, a in pins)
    return ('(symbol "%s" %s (in_bom yes) (on_board yes) (property "Reference" "%s" (at 0 0 0) %s) '
            '(property "Value" "%s" (at 0 0 0) %s) (symbol "%s_0_1" %s) (symbol "%s_1_1" %s))'
            % (name, '(power)' if power else '', '#PWR' if power else 'U', text, name, text, name, lines, name, ends))


def libraries(tmp):
    """Two small libraries in place of KiCad's: power, and one with a resistor, an LED and a chip with stacked pins."""
    box = [(-1.27, 2.54), (1.27, 2.54), (1.27, -2.54), (-1.27, -2.54), (-1.27, 2.54)]
    ends = [('1', 0, 3.81, 270), ('2', 0, -3.81, 90)]
    chip = [(-5.08, 5.08), (5.08, 5.08), (5.08, -5.08), (-5.08, -5.08), (-5.08, 5.08)]
    libs = {
        'power': [symbol('GND', [[(0, 0), (0, -1.27), (1.27, -1.27), (0, -2.54), (-1.27, -1.27), (0, -1.27)]],
                         [('1', 0, 0, 270)], True),
                  symbol('+5V', [[(-0.762, 1.27), (0, 2.54)], [(0, 2.54), (0.762, 1.27)], [(0, 0), (0, 2.54)]],
                         [('1', 0, 0, 90)], True)],
        'Test': [symbol('R', [box], ends),
                 symbol('LED', [box, [(-1.27, -2.0), (-3.0, -5.6)]], ends),        # its arrow ends below the lower pin
                 symbol('Chip', [chip], [('1', -6.35, 0, 0), ('2', -6.35, 0, 0), ('3', 6.35, 0, 180)])]}
    os.makedirs(os.path.join(tmp, 'symbols'))
    for name, symbols in libs.items():
        with open(os.path.join(tmp, 'symbols', name + '.kicad_sym'), 'w', encoding='utf-8') as f:
            f.write('(kicad_symbol_lib (version 20241209) (generator "x") %s)\n' % ' '.join(symbols))
    D.SHARE = tmp


def label_at_ground(sh, bad):
    """A label whose text runs over the ground symbol of the next wire."""
    sh.wire((40.64, 50.8), (50.8, 50.8))
    sh.power('GND', (50.8, 50.8))
    sh.label('SENSE', (40.64, 50.8), 'left')
    x, y = 44.45 if bad else 55.88, 54.61
    sh.wire((x, y), (71.12, y))
    sh.label('ENABLE', (x, y))
    sh.label('ENABLE', (71.12, y))


def wire_at_ground(sh, bad):
    """A wire that passes the tip of a ground symbol, as if it were joined to it."""
    sh.wire((40.64, 50.8), (50.8, 50.8))
    sh.power('GND', (50.8, 50.8))
    sh.label('SENSE', (40.64, 50.8), 'left')
    y = 53.34 if bad else 55.88
    sh.wire((35.56, y), (71.12, y))
    sh.label('RESET', (35.56, y), 'left')
    sh.label('RESET', (71.12, y))


def text_at_frame(sh, bad):
    """A note that runs over the frame of its block."""
    sh.block(30.48, 30.48, 101.6, 76.2, 'SUPPLY')
    sh.note('A note about the supply.', 86.36 if bad else 40.64, 60.96)


def wire_at_led(sh, bad):
    """A wire straight down from an LED, beside its arrow, which ends lower than its pin; and one through a resistor."""
    sh.add_symbol('D1', 'Test:LED')
    d = sh.place('D1', 50.8, 50.8)
    x, y = d.pin('2')
    sh.wire((x, y), (x, y + 5.08))
    sh.label('LED_K', (x, y + 5.08))
    sh.wire(d.pin('1'), (x, y - 12.7))
    sh.label('LED_A', (x, y - 12.7))
    if bad:
        sh.add_symbol('R1', 'Test:R')
        r = sh.place('R1', 76.2, 50.8)
        for n, dy in (('1', -5.08), ('2', 5.08)):
            px, py = r.pin(n)
            sh.wire((px, py), (px, py + dy))
            sh.label('END_' + n, (px, py + dy))
        sh.wire((68.58, 50.8), (86.36, 50.8))
        sh.label('OTHER', (68.58, 50.8), 'left')
        sh.label('OTHER', (86.36, 50.8))


def stacked_pins(sh, bad):
    """Two pins on one point count as one: a wire past them is no four-way junction. Four wires at a point are one."""
    sh.add_symbol('U1', 'Test:Chip')
    u = sh.place('U1', 60.96, 50.8)
    x, y = u.pin('1')
    sh.wire((x, y - 10.16), (x, y + 10.16))
    sh.label('VDD', (x, y - 10.16))
    sh.label('VDD', (x, y + 10.16))
    if bad:
        sh.wire((x - 7.62, y), (x, y))
        sh.label('VDD', (x - 7.62, y), 'left')
    px, py = u.pin('3')
    sh.wire((px, py), (px + 5.08, py))
    sh.label('OUT', (px + 5.08, py))


def check_lint(tmp, rep):
    libraries(tmp)
    for draw, what in ((label_at_ground, 'text over a power symbol'), (wire_at_ground, 'wire at a power symbol'),
                       (text_at_frame, 'text over the frame of a block'), (wire_at_led, 'wire through a symbol'),
                       (stacked_pins, 'four-way junction')):
        warnings = []
        for bad in (True, False):
            folder = os.path.join(tmp, '%s-%d' % (draw.__name__, bad))
            os.mkdir(folder)
            sh = D.Sheet.new(os.path.join(folder, 'x.kicad_sch'), '00000000-0000-4000-8000-000000000001', 'x', '/0/1',
                             lib_dir=tmp)
            draw(sh, bad)
            warnings.append(sh.save(quiet=True))
        rep.check([w.split(':')[0].split(' at (')[0] for w in warnings[0]] == [what] and not warnings[1],
                  'lint: "%s" where there is one, and only there' % what, warnings)


def main():
    rep = Report()
    with tempfile.TemporaryDirectory() as tmp:
        check_mechanical(tmp, rep)
        check_rows(rep)
        check_line_class(rep)
        check_lint(tmp, rep)
    sys.exit(1 if rep.bad else 0)


if __name__ == '__main__':
    main()
