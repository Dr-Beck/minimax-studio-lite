"""User supplied safetensors adapters; no pickle loading or model execution."""
import json
import math
import os
import uuid
import hashlib
import re
from pathlib import Path
from .storage import StudioError, atomic_json, read_json

MAX_BYTES = 4 * 1024**3


def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Duplicate safetensors key')
        result[key]=value
    return result


def inspect(path):
    path = Path(path)
    size = path.stat().st_size
    with path.open('rb') as stream:
        length = int.from_bytes(stream.read(8), 'little')
        if not 2 <= length <= 8 * 1024**2 or length + 8 >= size:
            raise StudioError('Некорректный или незавершённый файл safetensors.')
        try:
            header = json.loads(stream.read(length),object_pairs_hook=unique_object)
        except (ValueError, UnicodeError) as error:
            raise StudioError('Некорректный заголовок safetensors.') from error
    if not isinstance(header, dict):
        raise StudioError('В файле не найдены веса LoRA. Выберите LoRA для MiniMax H3.')
    metadata = header.get('__metadata__', {})
    if not isinstance(metadata, dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in metadata.items()):
        raise StudioError('Некорректные метаданные LoRA.')
    evidence = ' '.join(str(metadata.get(k,'')) for k in ('ss_base_model_version','modelspec.architecture','base_model','model_type'))
    if foreign_model(evidence) or any(re.search(r'(^|[._])(lora_unet|lora_te\d*|double_blocks|single_blocks|input_blocks|output_blocks|down_blocks|up_blocks)([._]|$)', key, re.I)
                                    or re.search(r'blocks\.\d+\.self_attn\.[qkv]\.',key,re.I) for key in header):
        raise StudioError('Эта LoRA предназначена для другой архитектуры (Wan/SD/Flux), а не MiniMax H3.')
    widths = {'F16':2,'BF16':2,'F32':4,'F64':8}
    pairs, spans = {}, []
    for name, tensor in header.items():
        if name == '__metadata__':
            continue
        offsets = tensor.get('data_offsets') if isinstance(tensor, dict) else None
        if not isinstance(offsets, list) or len(offsets) != 2 or any(type(x) is not int for x in offsets) or not 0 <= offsets[0] < offsets[1] <= size - 8 - length:
            raise StudioError('Файл LoRA повреждён или не скачан полностью.')
        shape = tensor.get('shape'); dtype = tensor.get('dtype')
        if dtype not in widths or not isinstance(shape,list) or len(shape)>4 or any(type(x) is not int or x<=0 for x in shape) or math.prod(shape)*widths[dtype] != offsets[1]-offsets[0]:
            raise StudioError('Некорректные размеры, тип или объём тензора LoRA.')
        spans.append(offsets)
        match=re.fullmatch(r'(.+)[._]lora_(a|b|down|up)(?:\.[^.]+)?\.weight',name,re.I)
        if not match:
            if name.endswith('.alpha') and math.prod(shape)==1:continue
            raise StudioError('Поддерживаются обычные пары весов LoRA A/B или down/up; обнаружен другой тип адаптера.')
        if len(shape) not in (2,4):raise StudioError('Вес LoRA должен быть матрицей или свёрткой.')
        key,part=match[1],('down' if match[2].lower() in ('a','down') else 'up')
        pair=pairs.setdefault(key,{})
        if part in pair:raise StudioError('В LoRA повторяется одна сторона пары весов.')
        pair[part]=(shape,dtype)
    if not pairs:raise StudioError('В файле не найдены пары весов LoRA.')
    for pair in pairs.values():
        if set(pair)!={'down','up'}:raise StudioError('В LoRA отсутствует одна сторона пары A/B.')
        down,up=pair['down'],pair['up']
        if down[0][0]!=up[0][1] or down[1]!=up[1] or len(down[0])!=len(up[0]):
            raise StudioError('Ранг, тип или форма пары LoRA не совпадают.')
        if len(up[0])==4 and up[0][2:] != [1,1]:raise StudioError('Не поддерживается форма свёртки LoRA up.')
    spans.sort()
    if spans[0][0]!=0 or spans[-1][1]!=size-8-length or any(a[1]!=b[0] for a,b in zip(spans,spans[1:])):
        raise StudioError('Файл LoRA содержит пересекающиеся или неполные данные.')
    h3=any(re.search(r'blocks\.\d+\.attn\.qkv_proj$',key) and pair['down'][0][1]==5376 and pair['up'][0][0]==21504 for key,pair in pairs.items())
    return {'compatibility':'known_h3' if h3 else 'unknown','base_model':'MiniMax H3' if h3 else '',
            'tensor_count':len(spans),'pair_count':len(pairs)}


def foreign_model(value):
    return bool(re.search(r'(?i)(?:\bwan(?:2[._-]?\d|\b)|\bflux(?:\b|_)|\bsdxl(?:\b|_)|stable[-_ ]diffusion|\bsd[-_ ]?[123](?:\b|\.)|hunyuan|\bltx[-_ ])',str(value)))


def is_accelerator(name):
    from .bundled_models import TAOMATE_3STEP
    lower=Path(name.replace('\\','/')).name.lower()
    return (all(part in lower for part in ('h3','minimax','turbo')) or lower==TAOMATE_3STEP.lower())


def user_folder(root):
    root=Path(root).resolve();folder=root/'engine/models/loras/studio-user'
    for part in (folder,*folder.parents):
        if part==root:break
        if part.is_symlink() or getattr(part,'is_junction',lambda:False)():
            raise StudioError('Папка пользовательских LoRA не должна содержать ссылки.')
    if not folder.resolve().is_relative_to(root):raise StudioError('Папка LoRA выходит за пределы Studio.')
    return folder


def filename_valid(filename):
    if (not isinstance(filename,str) or not filename or any(ord(c)<32 or c in '/\\:<>"|?*\x00' for c in filename)
            or filename!=filename.strip(' .') or not filename.lower().endswith('.safetensors') or len(filename)>180
            or filename.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}):
        raise StudioError('Выберите файл LoRA .safetensors с обычным именем.')
    return filename


def install(root, stream, length, filename, cancelled=None):
    filename_valid(filename)
    if not 0 < length <= MAX_BYTES:
        raise StudioError('Размер LoRA должен быть не больше 4 ГиБ.')
    root = Path(root).resolve()
    folder = user_folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / filename
    if destination.exists():
        raise StudioError('LoRA с таким именем уже установлена. Переименуйте новый файл, чтобы сохранить обе версии.', 409)
    temporary = folder / (uuid.uuid4().hex + '.partial')
    def check_cancel():
        if cancelled and cancelled():raise StudioError('Скачивание LoRA остановлено. Файл не установлен.')
    try:
        check_cancel()
        with temporary.open('xb') as output:
            remaining = length
            while remaining:
                check_cancel()
                chunk = stream.read(min(8 * 1024**2, remaining))
                if not chunk:
                    raise StudioError('Загрузка LoRA прервана. Повторите выбор файла.')
                output.write(chunk)
                remaining -= len(chunk)
            output.flush()
            os.fsync(output.fileno())
        info=inspect(temporary)
        check_cancel()
        # Exclusive publication: never overwrite an adapter used by an old take.
        if os.name == 'nt':
            os.rename(temporary, destination)
        else:
            os.link(temporary, destination)
    except FileExistsError as error:
        raise StudioError('LoRA с таким именем уже установлена.', 409) from error
    finally:
        temporary.unlink(missing_ok=True)
    return {'name': 'studio-user/' + filename, 'bytes': length, **info}


def model_digest(path):
    """Cache packaging hashes by size and modification time, not just filename."""
    stat = path.stat()
    receipt = path.with_suffix('.model.json')
    cached = read_json(receipt, {})
    if cached.get('bytes') == stat.st_size and cached.get('mtime_ns') == stat.st_mtime_ns and len(cached.get('sha256', '')) == 64:
        return cached['sha256']
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(8 * 1024**2):
            digest.update(chunk)
    value = digest.hexdigest()
    atomic_json(receipt, {'bytes': stat.st_size, 'mtime_ns': stat.st_mtime_ns, 'sha256': value})
    return value


def validate_choices(choices):
    from .h3_models import validate_name
    if not isinstance(choices, list) or len(choices) > 8:
        raise StudioError('Можно подключить до 8 LoRA эффектов.')
    seen = set()
    for row in choices:
        if not isinstance(row, dict) or set(row) != {'name', 'strength'}:
            raise StudioError('Для каждой LoRA нужны имя файла и сила.')
        name = validate_name(row['name'])
        if not name or is_accelerator(name) or name.casefold() in seen:
            raise StudioError('Выберите разные LoRA эффектов; ускоритель настраивается отдельно.')
        strength = row['strength']
        if type(strength) not in (int, float) or not math.isfinite(strength) or not 0 <= strength <= 2:
            raise StudioError('Сила LoRA: от 0 до 2.')
        seen.add(name.casefold())
    return choices


def selected_many(root, settings):
    if 'h3_extra_loras' not in settings:
        one = selected(root, settings)
        return [one] if one else []
    return [selected(root, {**settings, 'h3_extra_lora': row['name'], 'h3_extra_lora_strength': row['strength']})
            for row in validate_choices(settings['h3_extra_loras']) if row['strength'] != 0]


def selected(root, settings):
    from .h3_models import validate_name
    from .model_paths import resolve_model
    name = validate_name(settings.get('h3_extra_lora', ''))
    strength = settings.get('h3_extra_lora_strength', 1.0)
    if type(strength) not in (int, float) or not math.isfinite(strength) or not 0 <= strength <= 2:
        raise StudioError('Сила дополнительной LoRA: от 0 до 2.')
    if not name:
        return None
    if is_accelerator(name):
        raise StudioError('Ускоритель выбирается в параметрах генерации. Для дополнительной LoRA выберите адаптер эффекта.')
    found = resolve_model(Path(root) / settings['comfy_path'], 'loras', name, studio_root=root)
    if not found or found[0].replace('\\', '/').casefold() != name.casefold():
        raise StudioError('Дополнительная LoRA не найдена. Откройте «Модели и LoRA».')
    inspect(found[1])
    return {'name': found[0].replace('\\', '/'), 'strength': strength}
