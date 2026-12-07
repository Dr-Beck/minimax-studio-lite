"""Bounded GGUF metadata inspection. Does not map tensors or load a model."""
import hashlib
import mmap
import os
import re
import struct
from pathlib import Path

from .storage import StudioError, read_json


def metadata(path, *, tensor_types=False):
    # Map just the bounded header. Calling tell() on the Windows file for
    # every vocabulary item otherwise makes large local libraries very slow.
    limit=min(Path(path).stat().st_size,32*1024**2)
    if not limit:raise ValueError('Empty GGUF')
    with Path(path).open('rb') as stream, mmap.mmap(stream.fileno(),limit,access=mmap.ACCESS_READ) as f:
        def read(n):
            if n < 0 or f.tell() + n > 32 * 1024**2:
                raise ValueError('GGUF metadata exceeds limit')
            data = f.read(n)
            if len(data) != n:
                raise ValueError('Truncated GGUF')
            return data
        def number(fmt):
            return struct.unpack('<' + fmt, read(struct.calcsize(fmt)))[0]
        def string():
            return read(number('Q')).decode('utf-8')
        formats = {0:'B', 1:'b', 2:'H', 3:'h', 4:'I', 5:'i', 6:'f', 7:'?', 10:'Q', 11:'q', 12:'d'}
        def value(kind, keep=True, depth=0):
            if depth > 3:
                raise ValueError('Nested GGUF arrays')
            if kind == 8:
                text = string()
                return text if keep else None
            if kind == 9:
                subtype, count = number('I'), number('Q')
                if count > 2000000:
                    raise ValueError('GGUF array exceeds limit')
                if subtype in formats:
                    read(count * struct.calcsize(formats[subtype]))
                elif subtype==8:
                    offset=f.tell()
                    for _ in range(count):
                        if offset+8>limit:raise ValueError('Truncated GGUF array')
                        offset+=8+struct.unpack_from('<Q',f,offset)[0]
                    if offset>limit:raise ValueError('Truncated GGUF array')
                    f.seek(offset)
                else:
                    for _ in range(count):
                        value(subtype, False, depth + 1)
                return None
            if kind not in formats:
                raise ValueError('Unknown GGUF metadata type')
            return number(formats[kind])
        if read(4) != b'GGUF' or number('I') not in (2, 3):
            raise ValueError('Not a GGUF v2/v3')
        tensors = number('Q')  # only bounded descriptors are read, never tensor bytes
        if tensors > 2000000:
            raise ValueError('GGUF tensor count exceeds limit')
        count = number('Q')
        if count > 10000:
            raise ValueError('GGUF metadata count exceeds limit')
        result = {}
        for _ in range(count):
            key, kind = string(), number('I')
            keep = key in ('general.architecture', 'general.name', 'tokenizer.chat_template') or any(x in key for x in ('nextn', 'mtp', 'context_length'))
            val = value(kind, keep)
            if keep:
                result[key] = val
        if tensor_types:
            types = set()
            for _ in range(tensors):
                string()
                dimensions = number('I')
                if dimensions > 4:
                    raise ValueError('GGUF tensor dimensions exceed limit')
                for _ in range(dimensions): number('Q')
                types.add(number('I'))
                number('Q')  # byte offset
            result['_tensor_types'] = types
        return result


def prism_tensor_types(path):
    """Inspect all sibling shards; a missing or damaged shard is an input error."""
    path = Path(path)
    match = re.search(r'-(\d{5})-of-(\d{5})\.gguf$', path.name, re.I)
    shards = [path]
    if match:
        total = int(match.group(2))
        if not 1 <= total <= 1000:
            raise ValueError('Некорректное число частей GGUF.')
        shards = [path.with_name(path.name[:match.start()] + f'-{i:05d}-of-{total:05d}.gguf') for i in range(1,total+1)]
    types = set()
    for shard in shards:
        try:
            types.update(metadata(shard, tensor_types=True)['_tensor_types'])
        except (OSError, ValueError, UnicodeError, struct.error) as exc:
            raise StudioError('Не удалось прочитать заголовок части GGUF «'+shard.name+'». Проверьте файл и все части модели.',409) from exc
    return types


def model_id(path, portable_root=None):
    path=Path(path).resolve()
    location=str(path)
    if portable_root and path.is_relative_to(Path(portable_root).resolve()/'models/writer'):
        location='studio:'+path.relative_to(Path(portable_root).resolve()).as_posix()
    return hashlib.sha256(location.casefold().encode()).hexdigest()[:24]


def repo_projector(model, projectors, portable_root):
    """Use explicit download pairs, then exact catalog pairs in Studio's repo folder."""
    if not portable_root:
        return False, None
    parent=model.parent.resolve()
    root=(Path(portable_root).resolve()/'models/writer')
    if parent.parent != root or '--' not in parent.name:
        return False, None
    manifest=read_json(parent/'download-manifest.json',{})
    repo=manifest.get('repo', '')
    if not isinstance(repo,str) or repo.replace('/','--').casefold()!=parent.name.casefold():
        return False, None
    pairs=manifest.get('projectors',{})
    if isinstance(pairs,dict) and model.name in pairs:
        chosen=pairs[model.name]
        return True, next((p for p in projectors if p.name==chosen and not p.is_symlink()),None)
    from .writer_catalog import PRESETS, LEGACY_PAIRS
    exact=[p['projector'] for p in PRESETS + LEGACY_PAIRS if p['repo'].casefold()==repo.casefold() and p['file']==model.name]
    if len(exact)==1:
        return True, next((p for p in projectors if p.name==exact[0] and not p.is_symlink()),None)
    # Legacy downloads: only a single recorded vision GGUF in this repo folder.
    recorded=manifest.get('files',{})
    candidates=[p for p in projectors if p.name in recorded and not p.is_symlink()]
    if len(candidates)==1:
        try:
            if metadata(candidates[0]).get('general.architecture')=='clip':
                return True,candidates[0]
        except (OSError,ValueError,UnicodeError,struct.error):
            pass
    return True,None


def inventory(roots, cache=None, portable_root=None):
    cache = cache if cache is not None else {}
    result, seen = [], set()
    for base in roots:
        base = Path(base).expanduser().resolve()
        if not base.is_dir():
            continue
        visited = 0
        for folder, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = [d for d in sorted(dirs) if not d.startswith('.') and not (Path(folder)/d).is_symlink()
                       and not getattr(Path(folder)/d, 'is_junction', lambda:False)()]
            if len(Path(folder).relative_to(base).parts) >= 3:
                dirs[:] = []
            for name in sorted(files):
                visited += 1
                if visited > 10000 or len(result) >= 200:
                    return result
                p = Path(folder)/name
                if p.suffix.lower() != '.gguf' or p.is_symlink() or any(x in name.lower() for x in ('mmproj', 'projector', 'fastmtp', 'embedding')):
                    continue
                if re.search(r'-\d{5}-of-\d{5}\.gguf$', name) and not re.search(r'-00001-of-\d{5}\.gguf$', name):
                    continue
                resolved = str(p.resolve()).casefold()
                if resolved in seen:
                    continue
                seen.add(resolved)
                try:stat = p.stat()
                except OSError:continue
                key = (resolved, stat.st_size, stat.st_mtime_ns)
                try:
                    info = cache.get(key)
                    if info is None:
                        info = metadata(p)
                        cache[key] = info
                    arch = info.get('general.architecture', '')
                    if arch in ('clip', 'vision', 'bert', 'nomic-bert'):
                        continue
                    projectors = [Path(folder)/n for n in files if n.lower().endswith('.gguf') and ('mmproj' in n.lower() or 'projector' in n.lower())]
                    family = re.search(r'(qwen[\d.]+-\d+b)', name.lower())
                    matching = [x for x in projectors if family and family.group(1) in x.name.lower()]
                    projector = matching[0] if len(matching) == 1 else None
                    bound, choice = repo_projector(p, projectors, portable_root)
                    if bound: projector=choice
                    mtp = any(isinstance(v, (int,float)) and v > 0 for k,v in info.items() if 'nextn' in k or 'mtp' in k)
                    result.append({'id':model_id(p,portable_root), 'name':name.removesuffix('.gguf'), 'path':str(p.resolve()),
                                   'bytes':stat.st_size, 'mtime_ns':stat.st_mtime_ns, 'architecture':arch, 'vision':bool(projector),
                                   'projector':str(projector.resolve()) if projector else '', 'mtp':mtp,
                                   'reasoning':'enable_thinking' in info.get('tokenizer.chat_template',''),
                                   'reasoning_effort':'reasoning_effort' in info.get('tokenizer.chat_template',''),
                                   'context_max':info.get(arch+'.context_length', 0)})
                except (OSError, ValueError, UnicodeError, struct.error):
                    continue
    return result


def validate_settings(settings):
    from .writer_runtime import variant_info
    if settings.get('builtin_runtime', 'auto') != 'auto':
        variant_info(settings.get('builtin_runtime'))
    if settings.get('builtin_kv_cache', 'q8_0') not in ('q4_0', 'q8_0', 'f16'):
        raise StudioError('Выберите 4-, 8- или 16-битный KV-кеш.')
    from .writer_reasoning import LEVELS
    for key in ('builtin_reasoning_budget', 'builtin_prompt_reasoning_budget'):
        budget = settings.get(key, settings.get('builtin_reasoning_budget', 1000))
        if type(budget) is not int or not -1 <= budget <= 2147483647:
            raise StudioError('Бюджет размышлений: целое число токенов, 0 — сразу ответ, -1 — без ограничения.')
    if settings.get('builtin_reasoning_effort', 'low') not in LEVELS or settings.get('local_reasoning_effort', 'low') not in ('none', *LEVELS):
        raise StudioError('Выберите уровень рассуждений: Low, Medium или Xhigh.')
    for field in ('builtin_reasoning', 'builtin_keep_loaded'):
        if type(settings[field]) is not bool:
            raise StudioError('Некорректная настройка локального сценариста.')
    if not isinstance(settings['builtin_model'], str) or (settings['builtin_model'] and not re.fullmatch(r'[a-f0-9]{24}', settings['builtin_model'])):
        raise StudioError('Выберите локальную модель из списка.')
    if settings['builtin_devices'] not in ('auto', 'cpu'):
        devices = settings['builtin_devices']
        if not isinstance(devices, list) or not 1 <= len(devices) <= 8 or any(not isinstance(x,str) or not re.fullmatch(r'GPU-[a-fA-F0-9-]{36}',x) for x in devices) or len(set(devices)) != len(devices):
            raise StudioError('Выберите видеокарты для сценариста.')
    if type(settings.get('builtin_context_auto', False)) is not bool:
        raise StudioError('Некорректный автоматический режим контекста.')
    if type(settings['builtin_context']) is not int or not 1024 <= settings['builtin_context'] <= 2147483647:
        raise StudioError('Выберите размер контекста локального сценариста.')
