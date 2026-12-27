"""Set up local study records, preserve existing work and check the environment."""
import argparse
from pathlib import Path
import sys
import tempfile
import importlib.util
import subprocess

ROOT = Path(__file__).resolve().parent
NAMES = ('USER.md', 'MEMORY.md', 'FORMULAS.md', 'QUESTIONS.md')


def init(root=ROOT):
    created = []
    for name in NAMES:
        target = root / name
        if target.is_symlink():
            raise ValueError('Refusing linked path: ' + name)
        if target.is_file():
            continue
        template = (root / 'templates' / name).read_bytes()
        with target.open('xb') as stream:
            stream.write(template)
        created.append(name)
    return created


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Only check the environment and run tests')
    args = parser.parse_args()
    if sys.version_info < (3, 9):
        sys.exit('Use Python 3.9 or newer.')
    for fname in ('AGENTS.md', 'review.py', 'test_review.py', 'README.md'):
        if not (ROOT / fname).is_file():
            sys.exit('Missing program file: ' + fname)
    with tempfile.NamedTemporaryFile(dir=ROOT) as probe:
        probe.write(b'ok')
        probe.seek(0)
        if probe.read() != b'ok':
            sys.exit('Workspace read/write check failed')
    print('Python', sys.version.split()[0], ' | read/write OK')
    print('Optional python-docx:', 'available' if importlib.util.find_spec('docx') else 'not found')
    if (ROOT / '.review-pending.json').exists():
        sys.exit('Pending batch detected. Resolve it before initialization.')
    missing = [n for n in NAMES if not (ROOT / n).is_file()]
    if args.check:
        print('Missing records:', ', '.join(missing) or 'none')
    else:
        created = init()
        print('New blank files:', ', '.join(created) or 'none')
        if created and (len(created) < len(NAMES) or (ROOT / '.review-events.json').exists()):
            print('Existing project: blank files contain no recovered history.')
    subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-p', 'test_*.py'],
                   cwd=ROOT, check=True)
    if not missing or not args.check:
        import campus
        campus.summary() if args.check else campus.sync()
    if args.check and missing:
        sys.exit('Run initialize.py to create missing blank records.')


if __name__ == '__main__':
    main()
