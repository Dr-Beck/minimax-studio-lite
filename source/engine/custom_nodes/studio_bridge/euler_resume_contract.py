"""Identity envelope for the Studio partial sampler recovery path.

It hashes exactly what a caller supplies. It cannot discover hidden model
patches, RNG owners, dynamic loaders, aliases or arbitrary node side effects.
Callers must assess whether the supplied inputs cover the intended guarantee.
"""
import hashlib
import json
from pathlib import Path


def _digest_file(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(4*1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()


def candidate_identity(*, graph, model_files=None, model_digests=None, runtime_files, execution):
    if not isinstance(graph,dict) or not graph or not (model_files or model_digests) or not runtime_files:
        raise ValueError('Graph, model files and renderer code are required')
    if not isinstance(execution,dict) or not execution:
        raise ValueError('Execution environment is required')
    # Callers must provide stable role keys; names, graph and config may contain
    # sensitive information, so only their digest is returned or persisted.
    manifest={'version':1,'graph':graph,'execution':execution,
              'models':dict(sorted(model_digests.items())) if model_digests is not None else {role:_digest_file(path) for role,path in sorted(model_files.items())},
              'renderer':{role:_digest_file(path) for role,path in sorted(runtime_files.items())}}
    return hashlib.sha256(json.dumps(manifest,sort_keys=True,ensure_ascii=False,
                                     separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()
