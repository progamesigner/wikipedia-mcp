import os
import re
import subprocess
import tomllib
from pathlib import Path

ref = os.environ['GITHUB_REF']
sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
if sha != os.environ['GITHUB_SHA']:
    raise SystemExit('Checkout does not match the pushed commit')

image = 'ghcr.io/' + os.environ['GITHUB_REPOSITORY'].lower()

if ref.startswith('refs/heads/'):
    tags = ['sha-' + sha[:7]]
else:
    remote = subprocess.check_output(['git', 'ls-remote', 'origin', 'refs/tags/v*'], text=True)
    refs = {name: oid for oid, name in (line.split() for line in remote.splitlines())}
    # Annotated tags have a separate peeled commit in ls-remote.
    if not ref.startswith('refs/tags/v') or refs.get(ref + '^{}', refs.get(ref)) != sha:
        raise SystemExit('Tag missing or no longer points to the checked commit')

    version = ref.removeprefix('refs/tags/v')
    number = r'(?:0|[1-9][0-9]*)'
    stable = rf'{number}\.{number}\.{number}'
    preview = rf'(?:-?(?:a|b|alpha|beta|rc)\.?{number}|\.dev{number})'
    if len(version) > 127 or not re.fullmatch(rf'{stable}({preview})?', version):
        raise SystemExit('Expected vMAJOR.MINOR.PATCH with an optional Python prerelease')
    project = tomllib.loads(Path('pyproject.toml').read_text())['project']
    if version != project['version']:
        raise SystemExit('Tag does not match pyproject.toml')
    tags = [version]
    prerelease = not re.fullmatch(stable, version)
    if not prerelease:
        current = tuple(map(int, version.split('.')))
        versions = [
            tuple(map(int, name.removeprefix('refs/tags/v').split('.')))
            for name in refs
            if re.fullmatch(rf'refs/tags/v{stable}', name)
        ]
        if current == max(versions):
            tags.append('latest')
    print(f'prerelease={str(prerelease).lower()}')
    print('latest=true' if 'latest' in tags else 'latest=false')

print('tags=' + ','.join(f'{image}:{tag}' for tag in tags))
