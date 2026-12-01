"""Stage a relocatable local Python/PyTorch runtime for the offline installer.

Build-time tool only: the source installation is read, never changed. The
result contains no game files or Silero models and is not a release package.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil


def stage(base: Path, venv: Path, destination: Path) -> None:
    if destination.exists():
        raise ValueError(f'refusing to overwrite {destination}')
    if not (base / 'python312.dll').is_file() or not (venv / 'Lib/site-packages/torch').is_dir():
        raise ValueError('expected Python 3.12 base and CPU PyTorch venv')
    destination.mkdir(parents=True)
    for name in ('python.exe', 'pythonw.exe', 'python3.dll', 'python312.dll',
                 'vcruntime140.dll', 'vcruntime140_1.dll', 'LICENSE.txt'):
        source = base / name
        if source.is_file():
            shutil.copy2(source, destination / name)
    shutil.copytree(base / 'DLLs', destination / 'DLLs')
    shutil.copytree(base / 'Lib', destination / 'Lib',
                    ignore=lambda directory, names:
                    {'site-packages'} if Path(directory) == base / 'Lib' else set())
    shutil.copytree(venv / 'Lib/site-packages', destination / 'Lib/site-packages')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--venv', type=Path, required=True)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    stage(args.base.resolve(), args.venv.resolve(), args.output.resolve())
    print(args.output.resolve())


if __name__ == '__main__':
    main()
