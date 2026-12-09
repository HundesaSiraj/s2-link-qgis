"""Install the plugin into QGIS by COPY (never a link) and zip a backup of the source.

    python tools/deploy.py                 # default QGIS profile
    python tools/deploy.py --dst <dir>     # another plugins folder or profile

Why copy: uninstalling a linked plugin from the Plugin Manager deletes the source tree.
"""

import argparse
import datetime as dt
import os
import shutil
import sys
import zipfile

PACKAGE = 's2_link'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src', PACKAGE)
BACKUPS = os.path.join(ROOT, 'backups')
KEEP_BACKUPS = 30
IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo')


def default_plugins_dir():
    appdata = os.environ.get('APPDATA') or os.path.expanduser('~/.local/share')
    return os.path.join(appdata, 'QGIS', 'QGIS3', 'profiles', 'default', 'python', 'plugins')


def is_link(path):
    """True for a symlink or a Windows junction (or anything that resolves elsewhere)."""
    if os.path.islink(path):
        return True
    if hasattr(os.path, 'isjunction') and os.path.isjunction(path):
        return True
    if os.path.exists(path):
        return os.path.normcase(os.path.realpath(path)) != os.path.normcase(os.path.abspath(path))
    return False


def backup_source():
    os.makedirs(BACKUPS, exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S')
    out = os.path.join(BACKUPS, f'{PACKAGE}_src_{stamp}.zip')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for base in ('src', 'tools', 'docs', '_recap'):
            top = os.path.join(ROOT, base)
            for dirpath, dirnames, files in os.walk(top):
                dirnames[:] = [d for d in dirnames if d != '__pycache__']
                for f in files:
                    if f.endswith(('.pyc', '.pyo')):
                        continue
                    full = os.path.join(dirpath, f)
                    z.write(full, os.path.relpath(full, ROOT))
        for f in ('CLAUDE.md', 'README.md'):
            if os.path.exists(os.path.join(ROOT, f)):
                z.write(os.path.join(ROOT, f), f)
    old = sorted(f for f in os.listdir(BACKUPS) if f.startswith(PACKAGE + '_src_') and f.endswith('.zip'))
    for f in old[:-KEEP_BACKUPS]:
        os.remove(os.path.join(BACKUPS, f))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dst', help='QGIS plugins folder (default: the default profile)')
    args = ap.parse_args()

    if not os.path.isfile(os.path.join(SRC, 'metadata.txt')):
        sys.exit(f'Source not found: {SRC}')
    plugins_dir = os.path.abspath(args.dst or default_plugins_dir())
    if not os.path.isdir(plugins_dir):
        sys.exit(f'QGIS plugins folder not found: {plugins_dir}')
    target = os.path.join(plugins_dir, PACKAGE)

    if is_link(plugins_dir) or is_link(target):
        sys.exit(f'REFUSED: {target} is a symlink/junction. Remove the link by hand (not via the Plugin Manager), '
                 'then deploy again.')
    if os.path.normcase(os.path.realpath(target)).startswith(os.path.normcase(os.path.realpath(SRC))):
        sys.exit('REFUSED: the target is inside the source tree.')

    backup = backup_source()
    print(f'Backup: {backup}')

    if os.path.isdir(target):
        shutil.rmtree(target)
    shutil.copytree(SRC, target, ignore=IGNORE)
    n = sum(len(f) for _, _, f in os.walk(target))
    print(f'Copied {n} files -> {target}')
    print('In QGIS (Python console):  import qgis.utils; qgis.utils.reloadPlugin(%r)' % PACKAGE)
    print('First time: restart QGIS (or Plugins > Manage and Install > Installed) and tick "S2 Link".')


if __name__ == '__main__':
    main()
