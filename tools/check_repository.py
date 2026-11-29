"""Read-only integrity/syntax/link checks; never import board applications."""
from pathlib import Path
import hashlib
import json
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
errors=[]
manifest=json.loads((ROOT/'provenance/source-manifest.json').read_text())
editions=json.loads((ROOT/'provenance/published-source.json').read_text())
published=editions['files']
originals={item['path']:item['sha256'] for item in manifest['files']}
if not published.keys() <= originals.keys():
    errors.append('Published source list contains an unknown original path.')
for path, original_sha in originals.items():
    p=ROOT/path
    expected=published.get(path, original_sha)
    if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()!=expected:
        errors.append('Source integrity mismatch: '+path)

# Full-history check: compare the original bytes of revised files to the
# unmodified source manifest. The default check also works in source archives.
if '--verify-source-tree' in sys.argv[1:]:
    tree=editions['source_tree']
    result=subprocess.run(['git','cat-file','-t',tree],cwd=ROOT,capture_output=True)
    if result.returncode or result.stdout.strip()!=b'tree':
        errors.append('Original Git tree unavailable. Run the source-tree check in a full-history clone.')
    else:
        for path in published.keys() & originals.keys():
            blob=subprocess.run(['git','cat-file','blob',tree+':'+path],cwd=ROOT,capture_output=True)
            if blob.returncode or hashlib.sha256(blob.stdout).hexdigest()!=originals[path]:
                errors.append('Original snapshot integrity mismatch: '+path)
python_count=0
for p in ROOT.rglob('*.py'):
    if '.git' in p.parts:continue
    python_count+=1
    try:compile(p.read_text(encoding='utf-8'),str(p),'exec')
    except Exception as exc:errors.append(str(exc))
for p in ROOT.rglob('*.json'):
    try:json.loads(p.read_text(encoding='utf-8'))
    except Exception as exc:errors.append(f'{p.relative_to(ROOT)}: {exc}')
for p in ROOT.rglob('*.md'):
    for target in re.findall(r'\]\(([^\s)]+)\)',p.read_text()):
        if '://' in target or target.startswith('#'):continue
        local=target.split('#',1)[0]
        if local and not (p.parent/local).exists():
            errors.append(f'Broken link in {p.relative_to(ROOT)}: {target}')
for p in ROOT.rglob('*'):
    if not p.is_file() or '.git' in p.parts:continue
    if p.suffix.lower() in {'.hef','.har','.pth','.pt','.bin','.elf','.xe71','.whl','.mp4','.jpg','.jpeg','.png','.npy'}:
        errors.append('Unexpected binary/personal asset: '+str(p.relative_to(ROOT)))
if errors:
    print('\n'.join(errors));sys.exit(1)
print(f'PASS: {len(originals)} source paths ({len(published)} published revisions), {python_count} Python files, JSON and local document links.')
if '--verify-source-tree' in sys.argv[1:]:
    print('PASS: original bytes of all published revisions match the source manifest.')
print('No board inference, firmware build or model accuracy test was performed by this check.')
