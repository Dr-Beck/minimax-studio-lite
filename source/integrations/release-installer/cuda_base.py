"""Build the CUDA 12.8 download profile from the pinned, sanitized 1.164 parts."""
import bisect
import hashlib
import io
import json
from pathlib import Path
import shutil
import zipfile

from wizard_overlay import BASE, encode, sha

MANIFEST = 'manifest-cu128.json'
MARKER = 'MiniMaxRuntime/studio-cu128-base.json'
MARK = encode(dict(schema=1, cuda='12.8'))
SITE = 'minimaxruntime/python_embeded/lib/site-packages/'
REMOVE = {'torch', 'torchgen', 'functorch', 'torchvision', 'torchaudio',
          'sageattention', 'triton', 'triton_windows', '~omfy_kitchen'}
METADATA = ('bundle-manifest.json', 'BUILD.json')


def omit(name):
    path = name.casefold().rstrip('/')
    if path.startswith(SITE):
        module = path[len(SITE):].split('/')[0]
        if module.endswith('.dist-info'):
            module = module.split('-')[0]
        return (module in REMOVE or
                path.startswith(SITE+'comfy_kitchen/backends/cuda/') and path.endswith('.pyd'))
    return (path.startswith('runtime/bin/local-writer/cuda-mtp-20261107/') or
            path in ('runtime/bin/local-writer/cuda-mtp-20261107',
                     'minimaxruntime/python_embeded/scripts/torchrun.exe',
                     'minimaxruntime/python_embeded/scripts/torchfrtrace.exe'))


def metadata(raw):
    build = json.loads(raw['BUILD.json'])
    inventory = json.loads(raw['bundle-manifest.json'])
    rows = [r for r in inventory['files'] if not omit(r['path'])]
    if not build.get('public_sanitized') or build.get('edition') != 'lite' or inventory.get('includes_models') is not False:
        raise ValueError('Expected a sanitized Lite base')
    if any(r['path'] == MARKER or r['path'].lower().endswith(('_13.dll', '_130.dll')) for r in rows):
        raise ValueError('Unexpected base profile or CUDA 13 dependency')
    rows.append(dict(path=MARKER, bytes=len(MARK), sha256=sha(MARK)))
    inventory.update(files=rows, directories=[n for n in inventory['directories'] if not omit(n)])
    build.update(files_in_manifest=len(rows), files_verified=len(rows), bytes=sum(r['bytes'] for r in rows),
                 cuda_base='cu128', updated=[n for n in build['updated'] if not omit(n)]+[MARKER])
    build['local_overlay_sha256'] = {n:h for n,h in build['local_overlay_sha256'].items() if not omit(n)}
    build['local_overlay_sha256'][MARKER] = sha(MARK)
    return {'bundle-manifest.json':encode(inventory), 'BUILD.json':encode(build)}


class Reader(io.RawIOBase):
    """Seek across split ZIP files, checking their pinned digests before use."""
    def __init__(self, directory, parts, prefix):
        self.offset, self.ends, self.handles = 0, [], []
        try:
            for i, part in enumerate(parts, 1):
                if part['name'] != f'{prefix}.zip.part{i:04d}':
                    raise ValueError('Incorrect part name or order')
                stream = (directory/part['name']).open('rb')
                self.handles.append(stream)
                digest = hashlib.sha256()
                for block in iter(lambda: stream.read(4*1024**2), b''):
                    digest.update(block)
                if stream.tell() != part['bytes'] or digest.hexdigest() != part['sha256']:
                    raise ValueError('Rebuild or restore '+part['name'])
                self.ends.append((self.ends[-1] if self.ends else 0)+stream.tell())
        except BaseException:
            self.close()
            raise

    def close(self):
        for handle in self.handles:
            handle.close()
        super().close()

    def seekable(self): return True
    def tell(self): return self.offset

    def seek(self, offset, whence=0):
        pos = (0, self.offset, self.ends[-1])[whence]+offset
        if pos < 0:
            raise OSError('Negative seek position')
        self.offset = pos
        return pos

    def read(self, size=-1):
        if size < 0:
            size = self.ends[-1]-self.offset
        blocks = []
        while size > 0 and self.offset < self.ends[-1]:
            i = bisect.bisect_right(self.ends, self.offset)
            f = self.handles[i]
            f.seek(self.offset-(self.ends[i-1] if i else 0))
            data = f.read(min(size, self.ends[i]-self.offset))
            if not data:
                raise OSError('Short ZIP part')
            blocks.append(data)
            self.offset += len(data)
            size -= len(data)
        return b''.join(blocks)


def verify(z, records):
    inventory = json.loads(records['bundle-manifest.json'])
    rows = {r['path']:r for r in inventory['files']}
    if len(rows) != len(inventory['files']) or len(z.namelist()) != len(set(z.namelist())):
        raise ValueError('Duplicate inventory entry')
    if {x.filename for x in z.infolist() if not x.is_dir()} != set(rows)|set(METADATA):
        raise ValueError('Incomplete archive inventory')
    for n in METADATA:
        if z.read(n) != records[n]:
            raise ValueError('Rebuild metadata '+n)
    for n, row in rows.items():
        with z.open(n) as f:
            digest = hashlib.sha256()
            for block in iter(lambda:f.read(4*1024**2), b''):
                digest.update(block)
            if digest.hexdigest() != row['sha256'] or f.tell() != row['bytes']:
                raise ValueError('Rebuild mismatched archive entry '+n)


def build(original, out):
    from package import Parts, MAX_PART
    source = (original/'manifest.json').read_bytes()
    manifest = json.loads(source)
    out.mkdir(exist_ok=True, parents=True)
    if (out/MANIFEST).exists() or list(out.glob('lite-cu128.zip.part*')):
        raise ValueError('Choose a clean destination for the new parts')
    parts = Parts(out, MAX_PART, 'lite-cu128')
    with Reader(original, manifest['parts'], 'lite') as stream, zipfile.ZipFile(stream) as z:
        raw = {n:z.read(n) for n in METADATA}
        if {n:sha(b) for n,b in raw.items()} != BASE:
            raise ValueError('Expected the original verified Lite metadata')
        records = metadata(raw)
        try:
            with zipfile.ZipFile(parts, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as dest:
                for item in z.infolist():
                    n = item.filename
                    if n in METADATA or omit(n):
                        continue
                    if item.is_dir():
                        dest.writestr(n, b'')
                    else:
                        with z.open(item) as src, dest.open(n,'w',force_zip64=True) as dst:
                            shutil.copyfileobj(src,dst,1024**2)
                dest.writestr(MARKER,MARK)
                for n,b in records.items():
                    dest.writestr(n,b)
        finally:
            parts.close()
    with Reader(out,parts.files,'lite-cu128') as stream, zipfile.ZipFile(stream) as z:
        verify(z,records)
    manifest.update(parts=parts.files, cuda_base='cu128', parent_manifest_sha256=sha(source),
                    base_metadata={n:sha(b) for n,b in records.items()})
    (out/MANIFEST).write_bytes(encode(manifest))
    print(MANIFEST, manifest['parts'], flush=True)


def overlay(regular, companion, output):
    """Share application bytes and patch history, specialize only the inventory."""
    with zipfile.ZipFile(regular) as source, zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as dest:
        edited = metadata({n:source.read(n) for n in METADATA})
        lines = []
        for line in source.read('index').decode().splitlines():
            name, before, after = line.rsplit(' ',2)
            if name in edited:
                before = companion['base_metadata'][name]
                after = sha(edited[name])
            lines.append(f'{name} {before} {after}\n')
        dest.writestr('index',''.join(lines))
        for name in source.namelist():
            if name != 'index':
                dest.writestr(name,edited[name] if name in edited else source.read(name))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original',type=Path)
    parser.add_argument('out',type=Path)
    args = parser.parse_args()
    build(args.original,args.out)
