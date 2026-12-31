"""Set up local study records, preserve existing work and check the environment."""
import argparse
from pathlib import Path
import sys
import tempfile
import importlib.util
import subprocess

ROOT = Path(__file__).resolve().parent
NAMES = ('USER.md', 'MEMORY.md', 'FORMULAS.md', 'QUESTIONS.md')


import storage


def init(root=ROOT):
    return storage.setup(root)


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
    if args.check:
        storage.setup(ROOT, check=True)
    else:
        if (ROOT/'data/archive.json').exists():
            storage.setup(ROOT, snapshot=True)
        print('New blank files:', ', '.join(init()) or 'none')
    subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-p', 'test_*.py'],
                   cwd=ROOT, check=True)
    import campus
    campus.summary() if args.check else campus.sync()


if __name__ == '__main__':
    main()
