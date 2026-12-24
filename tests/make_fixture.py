"""Add known fab-limit violations to a board made from the template, for the self-test.

usage: python3 tests/make_fixture.py BOARD_DIR [--copper-layers N]

The board keeps the template's net classes (Default clearance 0.2 mm) and gets N copper layers (default 2). Added:
  A/B   two 0.2 mm tracks 0.17 mm apart        -> net class clearance error under every fab
  C     a 0.12 mm track                        -> below PCBWay's 0.15 mm, fine for JLCPCB
  D     a track 0.22 mm from the board edge    -> below PCBWay's 0.25 mm, fine for JLCPCB
  E     a 0.15 mm via, 0.45 mm across          -> hole below every profile's 0.2 mm; diameter below PCBWay's 0.5 mm
  FIX1  a plated pad, 0.8 mm hole, 1.1 mm      -> 0.15 mm ring: below JLCPCB 1-2 layer's 0.18 mm only
        a 0.4 mm NPTH hole                     -> below JLCPCB's 0.5 mm NPTH minimum only

The items are written into the board file as text, the same way for KiCad 9, 10 and 11: KiCad 11 has no pcbnew
module. BoardText is also what check_netclasses.py puts its sample nets on a board with.
"""
import argparse
import glob
import os
import re
import uuid


class BoardText:
    """A .kicad_pcb file that gets items added in the file's own version."""

    def __init__(self, path):
        self.path = path
        with open(path, encoding='utf-8') as f:
            self.text = f.read().replace('\r\n', '\n').rstrip()
        assert self.text.startswith('(kicad_pcb') and self.text.endswith(')'), path
        # Up to KiCad 9 a board numbers its nets in a table; later formats name the net at each item.
        self.net_table = int(re.search(r'\(version (\d+)\)', self.text).group(1)) <= 20241229
        self.nets, self.items = [], []

    def net(self, name):
        if name not in self.nets:
            self.nets.append(name)
        return '(net %d)' % (self.nets.index(name) + 1) if self.net_table else '(net "%s")' % name

    def add(self, item):
        """item: the text of one item, with %(uuid)s where a uuid goes."""
        self.items.append(re.sub(r'%\(uuid\)s', lambda m: '(uuid "%s")' % uuid.uuid4(), item))

    def track(self, net, x1, y1, x2, y2, w):
        self.add('(segment (start %s %s) (end %s %s) (width %s) (layer "F.Cu") %s %%(uuid)s)'
                 % (x1, y1, x2, y2, w, self.net(net)))

    def set_copper_layers(self, n):
        """Changes the board's layer list, which DRC and fab.py read. The physical stackup keeps its two copper
        layers: DRC does not use it."""
        front = '\t\t(0 "F.Cu" signal)\n'
        assert self.text.count(front) == 1 and '"In1.Cu"' not in self.text and n % 2 == 0, self.path
        self.text = self.text.replace(front, front + ''.join(
            '\t\t(%d "In%d.Cu" signal)\n' % (2 * i + 2, i) for i in range(1, n - 1)))

    def save(self):
        t = self.text[:-1].rstrip('\n') + '\n'
        if self.net_table and self.nets:
            assert t.count('\t(net 0 "")\n') == 1, '%s has nets already' % self.path
            t = t.replace('\t(net 0 "")\n', '\t(net 0 "")\n' + ''.join(
                '\t(net %d "%s")\n' % (i, n) for i, n in enumerate(self.nets, 1)))
        with open(self.path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(t + ''.join('\t%s\n' % x for x in self.items) + ')\n')


FIX1 = '''(footprint "" (layer "F.Cu") %(uuid)s (at 140 130)
\t\t(property "Reference" "FIX1" (at 0 0 0) (layer "F.SilkS") %(uuid)s
\t\t\t(effects (font (size 1 1) (thickness 0.15))))
\t\t(property "Value" "fixture" (at 0 0 0) (layer "F.Fab") %(uuid)s
\t\t\t(effects (font (size 1 1) (thickness 0.15))))
\t\t(pad "1" thru_hole circle (at 0 -5) (size 1.1 1.1) (drill 0.8) (layers "*.Cu" "*.Mask") %(uuid)s)
\t\t(pad "" np_thru_hole circle (at 0 10) (size 0.4 0.4) (drill 0.4) (layers "*.Cu" "*.Mask") %(uuid)s)
\t)'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('board_dir')
    ap.add_argument('--copper-layers', type=int, default=2)
    a = ap.parse_args()
    b = BoardText(glob.glob(os.path.join(a.board_dir, '*.kicad_pcb'))[0])
    b.set_copper_layers(a.copper_layers)
    b.track('A', 110, 120, 130, 120, 0.2)
    b.track('B', 110, 120.37, 130, 120.37, 0.2)
    b.track('C', 110, 130, 130, 130, 0.12)
    b.track('D', 100.32, 105, 100.32, 115, 0.2)
    b.add('(via (at 140 110) (size 0.45) (drill 0.15) (layers "F.Cu" "B.Cu") %s %%(uuid)s)' % b.net('E'))
    b.add(FIX1)
    b.save()
    print('fixture written to %s (%d copper layers)' % (b.path, a.copper_layers))


if __name__ == '__main__':
    main()
