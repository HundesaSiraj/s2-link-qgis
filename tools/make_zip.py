"""Build the plugins.qgis.org zip: dist/<package>-<version>.zip with the top folder <package>/.

    python tools/make_zip.py            # checks, then builds
    python tools/make_zip.py --check    # checks only

The build is refused if a check fails (release_checklist.md).
"""

import argparse
import configparser
import os
import re
import sys
import zipfile

PACKAGE = 's2_link'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src', PACKAGE)
DIST = os.path.join(ROOT, 'dist')
MAX_FILE = 5 * 1024 * 1024
REQUIRED = ('name', 'qgisMinimumVersion', 'description', 'about', 'version', 'author', 'email',
            'repository', 'tracker', 'homepage', 'icon')
MAX_ZIP = 25 * 1024 * 1024          # plugins.qgis.org: the package should not exceed 25 MB
# Forbidden in code shipped to plugins.qgis.org. Built from parts so this file does not flag itself.
FORBIDDEN = [
    (re.compile(r'\bsub' + r'process\b'), 'subprocess'),
    (re.compile(r'pip\s+' + 'install'), 'pip install'),
    (re.compile(r'(?<![\w.])ev' + r'al\('), 'eval('),
    (re.compile(r'Initialize\(\s*project\s*=\s*[\'"]'), 'hard-coded Earth Engine project'),
    (re.compile(r'ee-[a-z0-9-]{4,}'), 'possible hard-coded Earth Engine project id'),
]
EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')


def local_private_values():
    """Values that must NEVER be in the package: the Earth Engine project saved on THIS computer (credentials
    file and QGIS settings). They are only compared, never printed."""
    vals = set()
    cred = os.path.join(os.path.expanduser('~'), '.config', 'earthengine', 'credentials')
    try:
        import json
        with open(cred, encoding='utf-8') as f:
            v = (json.load(f) or {}).get('project')
            if v:
                vals.add(str(v))
    except (OSError, ValueError):
        pass
    ini = os.path.join(os.environ.get('APPDATA', ''), 'QGIS', 'QGIS3', 'profiles', 'default', 'QGIS', 'QGIS3.ini')
    try:
        for line in open(ini, encoding='utf-8', errors='replace'):
            if line.lower().startswith('ee_project=') or 'ee_project=' in line.lower():
                v = line.split('=', 1)[1].strip()
                if v:
                    vals.add(v)
    except OSError:
        pass
    return {v for v in vals if len(v) >= 4}


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r'\d+', v))


def check():
    errors = []
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.path.join(SRC, 'metadata.txt'), encoding='utf-8')
    md = dict(cp['general']) if cp.has_section('general') else {}
    md = {k.lower(): v for k, v in md.items()}
    for k in REQUIRED:
        if not md.get(k.lower(), '').strip():
            errors.append(f'metadata.txt: missing {k}')
    if md.get('icon') and not os.path.isfile(os.path.join(SRC, md['icon'])):
        errors.append(f'icon file not found: {md["icon"]}')
    if not os.path.isfile(os.path.join(SRC, 'LICENSE')):          # the name must be exactly LICENSE
        errors.append('no LICENSE file (named exactly LICENSE) in the package')
    if not os.path.isfile(os.path.join(SRC, 'README.md')):
        errors.append('no README.md in the package')
    meta_email = md.get('email', '').strip().lower()
    version = md.get('version', '0')
    private = local_private_values()

    for dirpath, dirnames, files in os.walk(SRC):
        if '__pycache__' in dirnames:
            errors.append(f'__pycache__ in {os.path.relpath(dirpath, ROOT)} (it is skipped in the zip)')
            dirnames.remove('__pycache__')
        for d in [d for d in dirnames if d.startswith('.')]:
            errors.append(f'hidden folder {os.path.join(os.path.relpath(dirpath, ROOT), d)} (not allowed)')
            dirnames.remove(d)
        for f in files:
            full = os.path.join(dirpath, f)
            rel = os.path.relpath(full, ROOT)
            if f in ('.bandit', '.flake8', '.secrets.baseline', 'setup.cfg', 'pyproject.toml', 'tox.ini'):
                errors.append(f'{rel}: scanner config file in the package (plugins.qgis.org blocked versions '
                              'with them; keep tool settings at the repository root)')
            if f.endswith(('.pyc', '.pyo')):
                continue
            if os.path.getsize(full) > MAX_FILE:
                errors.append(f'{rel}: larger than 5 MB')
            raw = open(full, 'rb').read()
            for v in private:
                if v.encode('utf-8') in raw:
                    errors.append(f'{rel}: contains the Earth Engine project ID saved on this computer (personal)')
            if f.endswith(('.py', '.txt', '.md', '.qml', '.ui', '.json', '.svg', '')):
                text = raw.decode('utf-8', errors='replace')
                if f.endswith('.py'):
                    for rx, label in FORBIDDEN:
                        if rx.search(text):
                            errors.append(f'{rel}: contains {label}')
                for m in EMAIL.findall(text):
                    if m.lower() != meta_email and not m.lower().endswith(('@anthropic.com', '@example.com')):
                        errors.append(f'{rel}: e-mail {m} (only the metadata e-mail is allowed)')

    if os.path.isdir(DIST):
        older = [f for f in os.listdir(DIST) if f.startswith(PACKAGE + '-') and f.endswith('.zip')]
        for f in older:
            v = f[len(PACKAGE) + 1:-4]
            if version_tuple(v) >= version_tuple(version) and v != version:
                errors.append(f'version {version} is not newer than dist/{f}')
    if version not in md.get('changelog', ''):
        errors.append(f'changelog has no line for {version}')
    return errors, version


def build(version):
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, f'{PACKAGE}-{version}.zip')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for dirpath, dirnames, files in os.walk(SRC):
            dirnames[:] = [d for d in dirnames if d != '__pycache__']
            for f in files:
                if f.endswith(('.pyc', '.pyo')):
                    continue
                full = os.path.join(dirpath, f)
                z.write(full, os.path.join(PACKAGE, os.path.relpath(full, SRC)))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true', help='run the checks only')
    args = ap.parse_args()
    errors, version = check()
    for e in errors:
        print('FAIL', e)
    if errors:
        sys.exit(f'{len(errors)} check(s) failed: no zip built.')
    print(f'All checks passed (version {version}). No personal project ID in the package.')
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.path.join(SRC, 'metadata.txt'), encoding='utf-8')
    if not args.check:
        out = build(version)
        if os.path.getsize(out) > MAX_ZIP:
            os.remove(out)
            sys.exit('The zip is larger than 25 MB: not allowed on plugins.qgis.org.')
        print(f'Built {out} ({os.path.getsize(out) / 1024:.1f} KB)')


if __name__ == '__main__':
    main()
