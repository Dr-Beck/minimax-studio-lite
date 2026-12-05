"""Named, versioned writer runtimes shared by UI, server and distribution builds."""
from pathlib import Path

from .storage import StudioError, read_json

STANDARD_RELEASE = 'b12177'
PATCHED_RELEASE = 'b11644-feveromo-sm86-20261107'
VARIANTS = {
    'standard': {'id': 'standard', 'label': 'Официальный llama.cpp',
                 'release': STANDARD_RELEASE, 'directory': STANDARD_RELEASE,
                 'description': 'Штатная сборка для процессора и видеокарт.'},
    'cuda_mtp': {'id': 'cuda_mtp', 'label': 'CUDA с патчами MTP',
                 'release': PATCHED_RELEASE, 'directory': 'cuda-mtp-20261107',
                 'description': 'Проверена на RTX 3090 и 4090 с Qwen 27B. Обычный MTP2; CUDA 13.1. Совместимость с другой видеокартой можно проверить загрузкой модели.'},
    'prism': {'id':'prism', 'label':'Prism llama.cpp', 'release':'prism-b12232-f702476',
              'directory':'prism-b12232-f702476', 'description':'Для GGUF с весами PQ2_0 или PTQ1_0.'},
}


def variant_info(variant):
    if not isinstance(variant, str) or variant not in VARIANTS:
        raise StudioError('Выберите официальный движок или CUDA с патчами MTP.')
    return VARIANTS[variant]


def runtime_directory(root, kind, variant='standard'):
    info = variant_info(variant)
    if kind not in ('cpu', 'cuda'):
        raise StudioError('Неизвестный вариант устройства сценариста.')
    base = Path(root) / 'runtime/bin/local-writer' / info['directory']
    # The static CUDA build includes its CPU backend as well.
    return base / kind if variant in ('standard', 'prism') else base


def installed(root, kind, variant='standard'):
    if variant == 'prism':
        from .prism_runtime import installed as prism_installed
        return prism_installed(root,kind)
    path = runtime_directory(root, kind, variant)
    return ((path / 'llama-server.exe').is_file() and
            read_json(path / 'BUILD.json', {}).get('release') == variant_info(variant)['release'])


def catalog(root):
    choices = [{**{k: v for k, v in info.items() if k != 'directory'},
             'available': {kind: installed(root, kind, key) for kind in ('cpu', 'cuda')}}
            for key, info in VARIANTS.items()]
    return [{'id':'auto','label':'Авто · CUDA MTP → llama.cpp',
             'description':'На GPU сначала CUDA с патчами MTP; при ошибке запуска — официальный llama.cpp. На CPU сразу официальный.',
             'available':{'cpu':installed(root,'cpu','standard'), 'cuda':installed(root,'cuda','standard') or installed(root,'cuda','cuda_mtp')}}, *choices]


def distribution_entries(code_root, resource_root):
    """Publisher-prepared runtimes take precedence over an older daily Full."""
    entries = {}
    for variant in VARIANTS:
        for kind in (('cpu', 'cuda') if variant in ('standard', 'prism') else ('cuda',)):
            for root in dict.fromkeys((Path(code_root), Path(resource_root))):
                if not installed(root, kind, variant):
                    continue
                base = runtime_directory(root, kind, variant)
                for source in base.rglob('*'):
                    if not source.is_file():
                        continue
                    if source.is_symlink() or not source.resolve().is_relative_to(base.resolve()):
                        raise ValueError('Unexpected writer runtime link: ' + str(source))
                    if any(part.startswith('.') for part in source.relative_to(base).parts):
                        continue
                    entries[source.relative_to(root).as_posix()] = source
                break
    return [(source, name) for name, source in sorted(entries.items())]
