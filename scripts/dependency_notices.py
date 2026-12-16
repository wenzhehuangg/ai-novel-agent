"""Collect installed dependency versions/licenses without sending project data anywhere."""
import importlib.metadata
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTICE_PREFIXES = ('license', 'licence', 'copying', 'notice')


def read_notice(path):
    return '\n'.join(line.rstrip() for line in path.read_text(encoding='utf-8').splitlines()) + '\n'


packages, notices = [], []
modules = ROOT / 'frontend/node_modules'
directories = []
for child in modules.iterdir():
    if child.name.startswith('@'):
        directories.extend(child.iterdir())
    elif not child.name.startswith('.'):
        directories.append(child)
for directory in sorted(directories):
    manifest = directory / 'package.json'
    if not manifest.is_file():
        continue
    package = json.loads(manifest.read_text(encoding='utf-8'))
    packages.append({'ecosystem': 'npm', 'name': package['name'], 'version': package['version'], 'license': package.get('license', 'see package')})
    files = [p for p in directory.iterdir() if p.is_file() and p.name.lower().startswith(NOTICE_PREFIXES)]
    for path in sorted(files):
        notices.append(f"\n{'=' * 70}\n{package['name']} {package['version']} — {path.name}\n{'=' * 70}\n" + read_notice(path))
for dist in sorted(importlib.metadata.distributions(), key=lambda d: d.metadata['Name'].lower()):
    name, version = dist.metadata['Name'], dist.version
    packages.append({'ecosystem': 'python', 'name': name, 'version': version, 'license': dist.metadata.get('License-Expression') or dist.metadata.get('License', 'see distribution')})
    for path in sorted(dist.files or []):
        if len(path.parts) < 2 or not path.parts[0].endswith('.dist-info'):
            continue
        if path.parts[1] != 'licenses' and not path.name.lower().startswith(NOTICE_PREFIXES):
            continue
        file = Path(dist.locate_file(path))
        if file.is_file():
            notices.append(f"\n{'=' * 70}\n{name} {version} — {path}\n{'=' * 70}\n" + read_notice(file))
(ROOT / 'docs/DEPENDENCIES.json').write_text(json.dumps(packages, ensure_ascii=False, indent=2), encoding='utf-8')
(ROOT / 'THIRD_PARTY_NOTICES.txt').write_text('Installed dependencies: license texts and notices. Includes development tools.\n' + '\n'.join(notices), encoding='utf-8', newline='\n')
print(f'Recorded {len(packages)} installed dependencies and {len(notices)} notice files.')
