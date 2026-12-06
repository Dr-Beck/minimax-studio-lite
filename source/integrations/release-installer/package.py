"""Package a sanitized Lite kit into GitHub Release assets. Never uploads."""
import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

ROOT = Path(__file__).resolve().parents[2]
MAX_PART = 1900 * 1024 * 1024
LICENSE_SIDECARS = {
    'integrations/release/licenses/MiniMax-H3-Community-LICENSE.txt': 'MiniMax-H3-Community-LICENSE.txt',
    'integrations/release/licenses/MiniMax-H3-NOTICE.txt': 'NOTICE',
}

class Parts:
    def __init__(self, directory, limit, prefix='lite'):
        self.prefix = prefix
        self.directory, self.limit, self.offset = directory, limit, 0
        self.files, self.file, self.size, self.hash = [], None, 0, None
    def writable(self): return True
    def seekable(self): return False
    def tell(self): return self.offset
    def flush(self):
        if self.file: self.file.flush()
    def finish_part(self):
        if self.file:
            self.file.close()
            self.files.append(dict(name=self.name, bytes=self.size, sha256=self.hash.hexdigest()))
            self.file = None
    def write(self, data):
        view = memoryview(data)
        while view:
            if self.file is None:
                self.name = self.prefix + '.zip.part%04d' % (len(self.files) + 1)
                self.file = (self.directory / self.name).open('xb')
                self.size, self.hash = 0, hashlib.sha256()
            block = view[:self.limit-self.size]
            self.file.write(block); self.hash.update(block)
            n = len(block); self.size += n; self.offset += n; view = view[n:]
            if self.size == self.limit: self.finish_part()
        return len(data)
    def close(self): self.finish_part()


def compile_installer(out, url, wizard=None):
    manifest_hash = hashlib.sha256((out/'manifest.json').read_bytes()).hexdigest()
    config = out/'installer-url.txt'; config.write_text(url + '\n' + manifest_hash, encoding='ascii')
    compiler = Path(r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe')
    src = Path(__file__).with_name('Installer.cs')
    root = src.parents[2].parent
    docs = [root/'LICENSE',root/'NOTICE',root/'MiniMax-H3-Community-LICENSE.txt']
    docs += [root/'licenses'/n for n in ('NVIDIA_RTX_Video_SDK_License.pdf','COMPONENTS.txt','SOURCE.txt','Enhancer-MIT-LICENSE.txt')]
    docs.append(src.parents[2]/'frontend/maxine-licenses/NVIDIA-Software-License-Agreement-2025.05.05.pdf')
    resources = ['/resource:'+str(p)+','+p.name for p in docs]
    resources.append('/resource:'+str(out/'manifest.json')+',release-manifest.json')
    if wizard is not None:
        resources.append('/resource:'+str(wizard)+',wizard.zip')
    companion = out/'manifest-cu128.json'
    if companion.is_file():
        import cuda_base
        profile = json.loads(companion.read_bytes())
        if (wizard is None or profile.get('cuda_base') != 'cu128' or
                profile.get('parent_manifest_sha256') != manifest_hash):
            raise ValueError('The CUDA 12.8 profile must use this same base and an application overlay')
        alternate = out/'wizard-cu128.zip'
        cuda_base.overlay(wizard, profile, alternate)
        resources.extend(['/resource:'+str(companion)+',manifest-cu128.json',
                          '/resource:'+str(alternate)+',wizard-cu128.zip'])
    artwork = src.parents[2] / 'frontend'
    for name in ('kawaii.png', 'kawaii-folder.png', 'kawaii-finish.png'):
        resources.append('/resource:'+str(src.with_name(name))+','+name)
    resources.extend(['/win32manifest:'+str(src.with_name('Setup.manifest')),
                      '/win32icon:'+str(artwork/'favicon.ico'),
                      '/resource:'+str(artwork/'studio-icon.png')+',studio-icon.png'])
    subprocess.run([str(compiler), '/nologo', '/codepage:65001', '/target:winexe', '/platform:anycpu', '/optimize+',
                    '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll', '/reference:System.Web.Extensions.dll',
                    '/reference:System.IO.Compression.dll', '/reference:System.IO.Compression.FileSystem.dll',
                    '/resource:'+str(config)+',installer-url.txt', '/out:'+str(out/'MiniMax-Studio-Setup.exe'), str(src), *[str(src.with_name(n)) for n in ('ComponentTerms.cs', 'Transfer.cs', 'NetworkPath.cs', 'Resume.cs', 'WizardUpdate.cs', 'CudaBase.cs')], *resources], check=True)
    config.unlink()


def package(kit, out, repo, tag, part_bytes=MAX_PART, allow_test_kit=False):
    if bool(repo) != bool(tag): raise ValueError('Specify both repo and tag, or neither for offline distribution')
    if repo and not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo): raise ValueError('repo must be OWNER/REPO')
    if tag and not re.fullmatch(r'[A-Za-z0-9_.-]+', tag): raise ValueError('tag must contain only letters, digits, dot, underscore or hyphen')
    if not 0 < part_bytes < 2 * 1024**3: raise ValueError('part size must be below 2 GiB')
    build_bytes = (kit/'BUILD.json').read_bytes()
    metadata_bytes = (kit/'bundle-manifest.json').read_bytes()
    build = json.loads(build_bytes.decode('utf-8-sig'))
    metadata = json.loads(metadata_bytes.decode('utf-8-sig'))
    if build.get('edition') != 'lite' or metadata.get('schema') != 1 or metadata.get('includes_models') is not False or metadata.get('public_sanitized') is not True:
        raise ValueError('Lite must have a sanitized, model-free manifest')
    if not allow_test_kit and (build.get('mode') != 'from-full' or not build.get('source_commit')):
        raise ValueError('Build Lite from the verified Full release before packaging')
    rows = metadata['files']
    if len(rows) != build['files_in_manifest']: raise ValueError('Manifest file count differs from BUILD.json')
    sys_path = str(ROOT)
    import sys
    if sys_path not in sys.path: sys.path.insert(0, sys_path)
    from studio.folder_distribution import PRIVATE_DISTRIBUTION
    if not allow_test_kit:
        from studio.distribution_layout import destination
        from studio.verify_lite_release import verify
        # A publisher can keep its clean pair separate from the working installs.
        # When --kit names a standard Lite folder, verify against its sibling Full.
        release_root = ROOT
        if kit.parts[-3:] == ('Сборки', 'lite', 'MiniMax Studio'):
            release_root = kit.parents[2]
        verify(destination(release_root, 'full'), kit, hash_lite=False)
    forbidden = tuple(p.casefold().rstrip('/') for p in PRIVATE_DISTRIBUTION) + ('runtime/events',)
    paths = set()
    for row in rows:
        name = row['path']; key = name.casefold()
        if (not name or PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive or '\\' in name
            or any(part in ('', '.', '..') for part in name.split('/')) or key in paths
            or key in ('build.json', 'bundle-manifest.json')
            or any(key == x or key.startswith(x + '/') for x in forbidden)
            or not re.fullmatch(r'[0-9a-f]{64}', row['sha256']) or type(row['bytes']) is not int or row['bytes'] < 0):
            raise ValueError('Unsafe or duplicate manifest entry: ' + name)
        paths.add(key)
    # These are release artifacts, not installer-authored summaries. Take
    # exactly the bytes from the verified Lite and require manifest coverage.
    by_name = {row['path']: row for row in rows}
    sidecars = {}
    for source_name, output_name in LICENSE_SIDECARS.items():
        row = by_name.get(source_name)
        if row is None:
            raise ValueError('Required license is absent from the Lite manifest: ' + source_name)
        source = kit.joinpath(*PurePosixPath(source_name).parts)
        resolved = source.resolve(strict=True)
        if kit not in resolved.parents or not resolved.is_file():
            raise ValueError('Unsafe license source: ' + source_name)
        content = source.read_bytes()
        if len(content) != row['bytes'] or hashlib.sha256(content).hexdigest() != row['sha256']:
            raise ValueError('License does not match the Lite manifest: ' + source_name)
        sidecars[output_name] = content
    version = build.get('version')
    if not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+', version): raise ValueError('Invalid build version')
    if out == kit or kit in out.parents: raise ValueError('Output must be outside the kit')
    if out.exists(): raise ValueError('Output exists; choose a new empty release directory')
    out.mkdir(parents=True)
    parts = Parts(out, part_bytes)
    try:
        with zipfile.ZipFile(parts, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
            for row in rows:
                path = kit.joinpath(*PurePosixPath(row['path']).parts)
                resolved = path.resolve(strict=True)
                if kit not in resolved.parents or not resolved.is_file(): raise ValueError('Unsafe source path: ' + row['path'])
                before = path.stat(); h = hashlib.sha256(); size = 0
                with path.open('rb') as src, archive.open(row['path'], 'w', force_zip64=True) as dst:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk: break
                        dst.write(chunk); h.update(chunk); size += len(chunk)
                after = path.stat()
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or size != row['bytes'] or h.hexdigest() != row['sha256']:
                    raise ValueError('File does not match manifest: ' + row['path'])
            # Preserve declared empty directories and all model categories.
            directories = set(metadata.get('directories', []))
            for root_name in ('engine/models', 'MiniMaxRuntime/ComfyUI/models'):
                root = kit.joinpath(*root_name.split('/'))
                if root.is_dir():
                    directories.update(d.relative_to(kit).as_posix() for d in [root, *root.rglob('*')] if d.is_dir())
            seen_dirs = set()
            for name in sorted(directories):
                if (not isinstance(name, str) or not name or PurePosixPath(name).is_absolute()
                    or PureWindowsPath(name).drive or '\\' in name
                    or any(part in ('', '.', '..') for part in name.split('/'))
                    or name.casefold() in seen_dirs or name.casefold() in paths):
                    raise ValueError('Unsafe or duplicate manifest directory: ' + str(name))
                seen_dirs.add(name.casefold())
                directory = kit.joinpath(*name.split('/'))
                resolved = directory.resolve(strict=True)
                if kit not in resolved.parents or not resolved.is_dir(): raise ValueError('Unsafe directory: ' + name)
                archive.writestr(name + '/', b'')
            archive.writestr('BUILD.json', build_bytes)
            archive.writestr('bundle-manifest.json', metadata_bytes)
        parts.close()
        for name, content in sidecars.items():
            with (out/name).open('xb') as handle:
                handle.write(content)
        manifest = {'format': 1, 'version': version, 'source_commit': build.get('source_commit'), 'parts': parts.files}
        (out/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        url = ('https://github.com/%s/releases/download/%s/manifest.json' % (repo, tag)) if repo else 'LOCAL'
        compile_installer(out, url)
        print(json.dumps({'output': str(out), 'manifest_url': url, 'parts': len(parts.files)}, ensure_ascii=False))
    finally: parts.close()

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kit', type=Path, default=ROOT/'Сборки/lite/MiniMax Studio')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--repo', help='GitHub OWNER/REPO; omit with --tag for offline media')
    p.add_argument('--tag', help='GitHub Release tag')
    args = p.parse_args()
    package(args.kit.resolve(), args.out.resolve(), args.repo, args.tag)
