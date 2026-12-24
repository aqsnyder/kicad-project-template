"""Check that `fab.py check` tells rules that KiCad loaded from rules it did not, on a board with more violations of a
type than the 199 that KiCad reports: of several types, as they are and with each type ignored, and with a failing
assertion of the board's own.

usage: python3 tests/check_canary.py BOARD_DIR
BOARD_DIR is a 2-layer board made by new-board; it is not changed. Needs kicad-cli. Exits 1 on any difference.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

from make_fixture import BoardText

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE = 'pcbway-standard'
MANY = 250
COUNTED = {'items_not_allowed', 'track_width', 'annular_width'}
IGNORED = dict.fromkeys(sorted(COUNTED) + ['via_diameter', 'text_height', 'assertion_failure'], 'ignore')
OWN = ('\n(rule "own"\n\t(severity %s)\n\t(constraint assertion "A.Width > 1mm")\n'
       '\t(condition "A.Type == \'Track\'"))\n')
CASES = [                                       # what, the board's own rule, its severities, what check counts
    ('as it is', '', {}, COUNTED),
    ('each type ignored', '', IGNORED, set()),
    ('own assertion, an error', OWN % 'error', {}, COUNTED | {'assertion_failure'}),
] + [('own assertion, severity ' + s, OWN % s, {}, COUNTED) for s in ('warning', 'ignore', 'exclusion')]
BROKEN = '\n(rule "typo"\n\t(constraint nonsense (min 1mm)))\n'


def crowd(board_file):
    """Adds a rule area that forbids tracks and vias, and in it many tracks, vias and texts that are too small."""
    b = BoardText(board_file)
    b.add('(zone (layers "F.Cu" "B.Cu") %(uuid)s (hatch edge 0.5) (connect_pads (clearance 0)) (min_thickness 0.25)\n'
          '\t\t(keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour allowed)\n'
          '\t\t(footprints allowed)) (polygon (pts (xy 101 101) (xy 149 101) (xy 149 149) (xy 101 149))))')
    for i in range(MANY):
        x, y = 102 + 1.8 * (i % 25), 102 + 4.5 * (i // 25)
        b.track('A', x, y, x + 0.8, y, 0.1)
        b.add('(via (at %.1f %.1f) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") %s %%(uuid)s)'
              % (x, y + 1.5, b.net('A')))
        b.add('(gr_text "x" (at %.1f %.1f 0) (layer "F.SilkS") %%(uuid)s\n'
              '\t\t(effects (font (size 0.3 0.3) (thickness 0.05))))' % (x, y + 3))
    b.save()


def check(board, fabs):
    """What fab.py check says of the board with the one profile in the folder fabs, and its exit status."""
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'repo-files', 'fab.py'), '--fabs', fabs, 'check', board,
                        '--json'], capture_output=True, text=True)
    if r.returncode not in (0, 1):
        sys.exit(r.stdout + r.stderr)
    return next(iter(json.loads(r.stdout).values()))['fabs'][PROFILE], r.returncode


def main():
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        fabs, board = os.path.join(tmp, 'fabs'), shutil.copytree(sys.argv[1], os.path.join(tmp, 'crowded'))
        os.mkdir(fabs)
        shutil.copy(os.path.join(ROOT, 'fabs', PROFILE + '.kicad_dru'), fabs)
        crowd(glob.glob(os.path.join(board, '*.kicad_pcb'))[0])
        pro, dru = (glob.glob(os.path.join(board, '*.kicad_' + k))[0] for k in ('pro', 'dru'))
        with open(pro, encoding='utf-8') as f:
            settings = json.load(f)
        with open(dru, encoding='utf-8') as f:
            rules = f.read()
        for what, own, severities, want in CASES:
            settings['board']['design_settings']['rule_severities'] = severities
            with open(pro, 'w', encoding='utf-8') as f:
                json.dump(settings, f, indent=2)
            for broken in (False, True):
                with open(dru, 'w', encoding='utf-8') as f:
                    f.write(rules + own + (BROKEN if broken else ''))
                row, status = check(board, fabs)
                ok = row['rules_loaded'] == (not broken) and status == int(broken)
                if not broken:                  # KiCad 9 and 10 report small vias even when the board ignores them
                    ok = ok and set(row['types']) - {'via_diameter'} == want and all(
                        n >= 198 for n in row['types'].values())
                bad += not ok
                print('%-5s%s%s: rules %s, exit %d, %s' % (
                    'ok' if ok else 'FAIL', what, ', and a rule KiCad cannot read' if broken else '',
                    'loaded' if row['rules_loaded'] else 'not loaded', status, row['types']))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
