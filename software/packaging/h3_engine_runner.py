"""Independent executable entry for the current H3 RAW detector."""
import os
from pathlib import Path
import runpy
import sys


def main():
    root = Path(sys._MEIPASS) / 'algorithm'
    entry = root / 'scripts/h3_b151/staging_entry.py'
    sys.dont_write_bytecode = True
    os.environ.setdefault('MPLBACKEND', 'Agg')
    sys.path[:0] = [str(root), str(entry.parent)]
    sys.argv[0] = str(entry)
    runpy.run_path(str(entry), run_name='__main__')


if __name__ == '__main__':
    # Dispatch PyInstaller worker arguments before entering the RAW CLI.
    import multiprocessing
    multiprocessing.freeze_support()
    sys._h3_spawn_ready = True
    main()
