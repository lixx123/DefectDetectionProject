from pathlib import Path
import json

project = Path(SPECPATH).resolve().parents[1]
algorithm = project / 'algorithm'
data = []
for dirname in ('src', 'config', 'scripts/h3_b151'):
    base = algorithm / dirname
    for path in sorted(base.rglob('*')):
        if path.is_file() and path.suffix in {'.py', '.json'}:
            data.append((str(path), (Path('algorithm') / path.relative_to(algorithm).parent).as_posix()))

hidden = json.loads((project / 'software/packaging/engine_hidden_imports.json').read_text(encoding='utf-8'))['hiddenimports']
a = Analysis([str(project / 'software/packaging/h3_engine_runner.py')],
             datas=data, hiddenimports=hidden,
             hooksconfig={'matplotlib': {'backends': ['Agg']}},
             excludes=['pytest', 'IPython', 'tkinter', 'PySide6', 'PyQt5', 'PyQt6'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='h3_engine',
          console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name='h3_engine')
