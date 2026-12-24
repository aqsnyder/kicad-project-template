"""Check the file formats: the starter board is in KiCad 9's, new-board brings a board to the installed KiCad's, and
schdraw.py draws a sheet in the format of the project it is for.

usage:
  python3 tests/check_formats.py                     the starter board, and new-board where kicad-cli is missing or
                                                     cannot upgrade a file; no KiCad needed
  python3 tests/check_formats.py --kicad BOARD_DIR   with this machine's KiCad (9, 10 or 11): the starter board as
                                                     that KiCad reads and writes it, the format of BOARD_DIR, which
                                                     new-board made with it, and a sheet drawn for each of the two
Exits 1 on any difference.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STARTER = os.path.join(ROOT, 'templates', 'starter-board')
sys.path[:0] = [os.path.join(ROOT, 'repo-files', 'tools'), os.path.join(ROOT, 'scripts')]
import kicad_template  # noqa: E402
import schdraw as D  # noqa: E402

FORMAT = {9: ('20250114', '20241229'), 10: ('20260306', '20260206'), 11: ('20261130', '20261031')}     # sheet, board


class Report:
    def __init__(self):
        self.bad = 0

    def check(self, ok, what):
        print('%-5s%s' % ('ok' if ok else 'FAIL', what))
        self.bad += not ok


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def kicad_files(board_dir):
    return sorted(glob.glob(os.path.join(board_dir, '*.kicad_sch')) + glob.glob(os.path.join(board_dir, '*.kicad_pcb')))


def major_of(board_dir):
    """The KiCad whose format every sheet and the board file have, or None when they differ."""
    found = set()
    for path in kicad_files(board_dir):
        v = re.search(r'\(version (\d+)\)', read(path)).group(1)
        found.add(next((k for k, f in FORMAT.items() if f[path.endswith('.kicad_pcb')] == v), v))
    return found.pop() if len(found) == 1 else None


def same_text(a, b):
    """The same file, whatever KiCad's exact version."""
    return re.sub(r'\(generator_version "[^"]*"\)', '', a) == re.sub(r'\(generator_version "[^"]*"\)', '', b)


# ---------------------------------------------------------------------------------------------------------------
# no KiCad

def check_starter(rep):
    rep.check(major_of(STARTER) == 9, 'the starter board\'s files have KiCad 9\'s version numbers')
    for path in glob.glob(os.path.join(STARTER, '*.kicad_sch')):
        tree = D.parse(read(path))
        rep.check(D.dump(D.in_format(tree, D.version_of(tree))) + '\n' == read(path),
                  '%s has only what KiCad 9 knows, as KiCad 9 writes it' % os.path.basename(path))


def check_in_format(rep):
    """A library symbol with everything KiCad 9 does not know, and a placed one: what KiCad 9 gets to read."""
    new = """(lib_symbols (symbol "x" (power global) (body_styles demorgan) (in_bom yes) (in_pos_files no)
        (duplicate_pin_numbers_are_jumpers no) (jumper_pin_groups ("1" "2"))
        (property "Value" "x" (at 0 0 0) (show_name yes) (do_not_autoplace yes) (hide yes) (effects (font (size 1 1))))
        (symbol "x_0_1" (rectangle (start 0 0) (end 1 1) (radius 0.2) (fill (type none))))))
        (symbol (lib_id "x") (body_style 1) (in_bom yes) (in_pos_files yes)
        (property "Value" "x" (at 0 0 0) (show_name no) (do_not_autoplace yes) (effects (font (size 1 1)))))"""
    old = """(lib_symbols (symbol "x" (power) (in_bom yes)
        (property "Value" "x" (at 0 0 0) (show_name) (do_not_autoplace) (effects (font (size 1 1)) (hide yes)))
        (symbol "x_0_1" (rectangle (start 0 0) (end 1 1) (fill (type none))))))
        (symbol (lib_id "x") (in_bom yes)
        (property "Value" "x" (at 0 0 0) (do_not_autoplace yes) (effects (font (size 1 1)))))"""
    new, old = D.parse('(kicad_sch %s)' % new), D.parse('(kicad_sch %s)' % old)
    rep.check(D.dump(D.in_format(new, 20250114)) == D.dump(old), 'a symbol of KiCad 10\'s libraries for KiCad 9')
    rep.check(D.in_format(old, 20250114) == old, 'and one in KiCad 9\'s form stays as it is')
    rep.check(D.in_format(new, 20260306) is new, 'and so does one for KiCad 10')


def check_new_board(tmp, rep):
    """new-board with no kicad-cli, also from a branded template saved in KiCad 10, and its upgrade step with a KiCad 10
    that fails on the last file, the board."""
    env = {k: v for k, v in os.environ.items() if k != 'KICAD_CLI'}

    def new_board(root, dest):
        return subprocess.run([sys.executable, os.path.join(root, 'scripts', 'kicad_template.py'), 'new-board', dest],
                              capture_output=True, text=True, env=dict(env, PATH=tmp))

    branded = shutil.copytree(ROOT, os.path.join(tmp, 'branded'), ignore=shutil.ignore_patterns('.git'))
    for path in kicad_files(os.path.join(branded, 'templates', 'starter-board')):
        text = read(path).replace('(generator_version "9.0")', '(generator_version "10.0")')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
    r = new_board(branded, os.path.join(tmp, 'hw', 'branded'))
    rep.check(r.returncode == 0 and "files in KiCad 10's format, which later" in r.stdout,
              'new-board without kicad-cli says when the template was saved in KiCad 10')
    dest = os.path.join(tmp, 'hw', 'main-board')
    r = new_board(ROOT, dest)
    rep.check(r.returncode == 0 and "files in KiCad 9's format, which later" in r.stdout,
              'and that it kept KiCad 9\'s format for a board from the template as it is')
    print(r.stdout + r.stderr.rstrip())
    rep.check(major_of(dest) == 9, 'and every file is in it')
    before = [read(p) for p in kicad_files(dest)]
    os.environ['KICAD_CLI'] = os.path.join(tmp, 'kicad-cli')
    with open(os.environ['KICAD_CLI'], 'w', encoding='utf-8') as f:
        f.write('#!/bin/sh\n[ "$1" = version ] && echo 10.0.9 && exit 0\n'
                'for last; do :; done\necho spoiled > "$last"\n[ "$1" = sch ]\n')
    os.chmod(os.environ['KICAD_CLI'], 0o755)
    note = kicad_template.installed_format(dest, 'main-board')
    rep.check('could not upgrade main-board.kicad_pcb' in note and before == [read(p) for p in kicad_files(dest)],
              'an upgrade that fails part way changes no file: %s' % note)


# ---------------------------------------------------------------------------------------------------------------
# with KiCad

def kicad(*args):
    r = subprocess.run([os.environ.get('KICAD_CLI', 'kicad-cli')] + list(args), capture_output=True, text=True)
    if r.returncode:
        sys.exit('kicad-cli %s failed:\n%s%s' % (' '.join(args), r.stdout, r.stderr))
    return r.stdout.strip()


def upgrade(board_dir):
    """Save every file as this KiCad does (KiCad 10 and 11)."""
    for path in kicad_files(board_dir):
        kicad('pcb' if path.endswith('.kicad_pcb') else 'sch', 'upgrade', '--force', path)


def check_starter_with(major, tmp, rep):
    """KiCad's own files are the measure: KiCad 9 saves the board file, and KiCad 11 writes the sheets for KiCad 9.
    kicad-cli 9 has no command that saves a sheet, and KiCad 10 cannot write KiCad 9's format."""
    copy = shutil.copytree(STARTER, os.path.join(tmp, 'starter-board'))
    written = []
    if major == 9:
        import pcbnew
        written = [os.path.join(copy, 'starter-board.kicad_pcb')]
        pcbnew.SaveBoard(written[0], pcbnew.LoadBoard(written[0]))
    elif major == 11:
        upgrade(copy)
        out = os.path.join(tmp, 'for-9')
        kicad('sch', 'downgrade', '--target', '9.0', '-o', out, os.path.join(copy, 'starter-board.kicad_sch'))
        written = sorted(glob.glob(os.path.join(out, '**', '*.kicad_sch'), recursive=True))
        rep.check(len(written) == 4, 'KiCad 11 wrote the starter board\'s four sheets for KiCad 9')
    for path in written:
        name = os.path.basename(path)
        rep.check(same_text(read(path), read(os.path.join(STARTER, name))),
                  '%s is as KiCad %d writes it for KiCad 9' % (name, major))


def draw(sheet):
    """A few parts, the way a sheet's script draws them."""
    r = sheet.place('R1', 101.6, 76.2)
    c = sheet.place('C1', 127.0, 76.2)
    u = sheet.place('U1', 190.5, 76.2)
    for pin in ('1', '2', '3'):
        sheet.nc(u.pin(pin))
    sheet.power('+3V3', r.pin('1'))
    sheet.wire(r.pin('2'), (101.6, 88.9), (127.0, 88.9), c.pin('2'))
    sheet.label('SENSE', (114.3, 88.9))
    sheet.power('GND', c.pin('1'), direction='up')
    sheet.block(80, 50, 150, 110, 'DIVIDER', 'drawn by schdraw')
    sheet.callout('Fit after bring-up', 80, 115, 40, 10, 'bringup')
    sheet.save(quiet=True)


def check_drawn(board_dir, major, tmp, rep):
    """Draw a sheet of the project from nothing, and have KiCad read it."""
    name = os.path.basename(glob.glob(os.path.join(board_dir, '*.kicad_pro'))[0])[:-len('.kicad_pro')]
    copy = shutil.copytree(board_dir, os.path.join(tmp, 'drawn-%s' % name))
    had = major_of(copy)
    root_file, path = os.path.join(copy, name + '.kicad_sch'), os.path.join(copy, 'mechanical.kicad_sch')
    root = D.parse(read(root_file))
    box = next(s for s in D.find(root, 'sheet') if any(p[2] == 'mechanical.kicad_sch' for p in D.find(s, 'property')))
    uuid = D.first(D.parse(read(path)), 'uuid')[1]
    os.remove(path)
    sheet = D.Sheet.new(path, uuid, name, '/%s/%s' % (D.first(root, 'uuid')[1], D.first(box, 'uuid')[1]),
                        page=3)
    sheet.add_symbol('R1', 'Device:R', '10k', 'Resistor_SMD:R_0402_1005Metric', {'MPN': 'X'})
    sheet.add_symbol('C1', 'Device:C', '100n', dnp=True)
    sheet.add_symbol('U1', '74xx:74HC00', '74HC00')      # it has two body styles
    draw(sheet)
    first_drawn = read(path)
    rep.check(major_of(copy) == had, 'a sheet drawn for %s is in the project\'s format, KiCad %s\'s' % (name, had))

    def nets():
        out = os.path.join(tmp, 'net.xml')
        kicad('sch', 'export', 'netlist', '--format', 'kicadxml', '-o', out, root_file)
        return {tuple(sorted(n.get('ref') + '.' + n.get('pin') for n in net.findall('node'))): net.get('name')
                for net in ET.parse(out).iter('net')}

    want = {('R1.1',): '+3V3', ('C1.1',): 'GND', ('C1.2', 'R1.2'): '/Mechanical/SENSE'}
    want.update({('U1.%d' % n,): 'unconnected-(U1-Pad%d)' % n for n in (1, 2, 3)})
    rep.check(nets() == want, 'KiCad %d reads it: %s' % (major, nets()))
    if major >= 10:                                      # KiCad 9 has no command that saves a sheet
        upgrade(copy)
        saved = read(path)
        draw(D.Sheet.load(path))
        rep.check(major_of(copy) == major and nets() == want, 'drawn again after KiCad saved it, it reads the same')
        kicad('sch', 'upgrade', '--force', path)
        rep.check(read(path) == saved, 'and KiCad saves that as the file it saved before')
    if (had, major) == (9, 11):
        out = os.path.join(tmp, 'drawn-for-9')
        kicad('sch', 'downgrade', '--target', '9.0', '-o', out, root_file)
        theirs = read(glob.glob(os.path.join(out, '**', 'mechanical.kicad_sch'), recursive=True)[0])
        # KiCad adds what the script leaves out, such as the pins of U1's other units, and drops an empty title.
        extra = set(first_drawn.split('\n')) - set(theirs.split('\n')) - {
            '\t(generator_version "9.0")', '\t\t(title "")', '\t(embedded_fonts no)'}
        rep.check(not extra, 'and it has no line that KiCad 11 does not write for KiCad 9 %s' % (sorted(extra) or ''))


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--kicad', metavar='BOARD_DIR', help='check with this machine\'s KiCad, and this board of it')
    a = p.parse_args()
    rep = Report()
    with tempfile.TemporaryDirectory() as tmp:
        if a.kicad:
            major = int(kicad('version').split('.')[0])
            rep.check(major_of(a.kicad) == major, 'new-board on KiCad %d made files in its format' % major)
            check_starter_with(major, tmp, rep)
            for board_dir in (a.kicad, STARTER):
                check_drawn(os.path.abspath(board_dir), major, tmp, rep)
        else:
            check_starter(rep)
            check_in_format(rep)
            check_new_board(tmp, rep)
    return 1 if rep.bad else 0


if __name__ == '__main__':
    sys.exit(main())
