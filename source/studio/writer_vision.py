"""Explicit known vision companions for already discovered GGUF models."""
from pathlib import Path
import re
from .storage import read_json, atomic_json, StudioError

KNOWN = [
    {'model':'Bonsai-2-27B-PQ2_0-CRACK.gguf', 'aliases':['Ternary-Bonsai-2-27B-PQ2_0.gguf'], 'repo':'prism-ml/Ternary-Bonsai-2-27B-gguf',
     'revision':'839bd57023c1558945afea70a74fa83c054f35f9',
     'name':'Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf','bytes':629246976,
     'sha256':'6807ede61d570bb86ba34b756a0fa109edc33668604de867c6ea6d8f1d631903','runtime':'prism'},
    {'model':'Qwen3.5-9B-Q4_K_M.gguf','repo':'unsloth/Qwen3.5-9B-GGUF',
     'revision':'3885219b6810b007914f3a7950a8d1b469d598a5',
     'name':'mmproj-BF16.gguf','bytes':921705024,
     'sha256':'853698ce7aa6c7ba732478bad280240969ddf7b0fcbf93900046f63903a83383'},
    {'model':'Qwen3.8-27B-UD-IQ3_S.gguf','repo':'unsloth/Qwen3.8-27B-GGUF',
     'revision':'4af51b3542f775b0a8e4b310bfb3f17e01c306c9',
     'name':'mmproj-BF16.gguf','bytes':931146432,
     'sha256':'83ee4f4f205fa514161778c41df1ea14144faa0f713510893b63c2395f5c2d53'},
    {'model':'Qwen_Qwen3.5-9B-Q4_K_M.gguf','repo':'bartowski/Qwen_Qwen3.5-9B-GGUF',
     'revision':'182be2fd6c7bc44887d88a91cb03ff009cc9f549',
     'name':'mmproj-Qwen_Qwen3.5-9B-bf16.gguf','bytes':921704896,
     'sha256':'d89c4bc142d02ed64aeed5c0a358bdead9109f21f4ada03a6b2df17a1aa94d9e'},
    {'model':'Qwen3.5-9B-Ultra-Uncensored-Heretic-Q4_K_M.gguf','repo':'llmfan46/Qwen3.5-9B-Ultra-Uncensored-Heretic-GGUF',
     'revision':'521498ff5b8f128617a32ba0fe7e40f4cda9fc97',
     'name':'Qwen3.5-9B-mmproj-BF16.gguf','bytes':921704896,
     'sha256':'d89c4bc142d02ed64aeed5c0a358bdead9109f21f4ada03a6b2df17a1aa94d9e'},
    {'model':'Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-IQ3_M.gguf','repo':'HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF',
     'revision':'993a5971fda8f30dd1b7eb2654792ba4415c7460',
     'name':'mmproj-Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-BF16.gguf','bytes':931146624,
     'sha256':'5681b690bcb8eb10cd28d62d078cb4e01521a3ea4880a3fc7d54de72de2dd142'},
]


def known(root, model):
    root=Path(root).resolve()
    path=Path(model['path']).resolve()
    name=path.name.casefold()
    matches=[x for x in KNOWN if name in [n.casefold() for n in [x['model'],*x.get('aliases',[])]]]
    if len(matches)==1:
        return matches[0]
    if matches:
        return None
    parent=path.parent
    if parent.parent != root/'models/writer' or '--' not in parent.name:
        return None
    manifest=read_json(parent/'download-manifest.json',{})
    if not isinstance(manifest,dict):return None
    repo=manifest.get('repo','')
    if not isinstance(repo,str) or not re.fullmatch(r'[\w.-]+/[\w.-]+',repo) or repo.replace('/','--').casefold()!=parent.name.casefold():
        return None
    pairs=manifest.get('projectors',{})
    selected=pairs.get(path.name) if isinstance(pairs,dict) else None
    if not isinstance(selected,str) or not re.fullmatch(r'[\w.+-]+\.gguf',selected,re.I) or not re.search(r'mmproj|projector',selected,re.I):
        return None
    files=manifest.get('files',{})
    row=files.get(selected,{}) if isinstance(files,dict) else {}
    if not isinstance(row,dict):return None
    revision=row.get('revision','');sha=row.get('sha256','');size=row.get('bytes')
    if not isinstance(revision,str) or not re.fullmatch(r'[a-f0-9]{40}',revision) or not isinstance(sha,str) or not re.fullmatch(r'[a-f0-9]{64}',sha) or type(size) is not int or size<=0:
        return None
    return {'model':path.name,'repo':repo,'revision':revision,'name':selected,'bytes':size,'sha256':sha}


def plan(root, model, kind='cuda'):
    root = Path(root).resolve()
    item = known(root, model)
    if not item:
        return None
    target = Path(root)/'models/writer/vision'/item['repo'].replace('/','--')/item['name']
    registry = read_json(Path(root)/'data/private/writer-projectors.json', {})
    record = registry.get(model['id'], {}) if isinstance(registry, dict) else {}
    attached = (record.get('sha256') == item['sha256'] and
                record.get('path') == target.relative_to(root).as_posix() and
                target.is_file() and target.stat().st_size == item['bytes'])
    original = model.get('projector','')
    projector = str(target) if attached else original if original and Path(original).is_file() else ''
    need_projector = not projector
    runtime = None
    if item.get('runtime') == 'prism':
        from .prism_runtime import plan as runtime_plan
        runtime = runtime_plan(root, kind)
    need_runtime = bool(runtime and not runtime['installed'])
    if not need_projector and not need_runtime:
        return {'projector':projector,'offer':None}
    return {'projector':projector,'offer':{'name':item['name'],'projector_bytes':item['bytes'] if need_projector else 0,
            'runtime':runtime,'runtime_kind':kind,'download_bytes':(item['bytes'] if need_projector else 0)+(runtime['download_bytes'] if need_runtime else 0),
            'need_projector':need_projector,'need_runtime':need_runtime,'repo':item['repo']}}


def install(root, model, kind, cancel, progress, stage):
    """Install verified components in Studio and bind only this model."""
    from urllib.parse import quote
    from .writer_downloads import download_model
    root = Path(root).resolve()
    item = known(root, model)
    if not item:
        raise StudioError('Для этой модели нет однозначно подтверждённого энкодера. Выберите готовую пару вручную.')
    current = plan(root, model, kind)
    offer = current['offer']
    if not offer:
        return
    total = offer['download_bytes']
    completed = 0
    if offer['need_projector']:
        target = root/'models/writer/vision'/item['repo'].replace('/','--')/item['name']
        stage('Скачиваем энкодер '+item['name'])
        download_model('https://huggingface.co/'+item['repo']+'/resolve/'+item['revision']+'/'+quote(item['name']),
                       target,item['bytes'],item['sha256'],cancel,
                       lambda n,t:progress(completed+n,total))
        if cancel.is_set():
            raise StudioError('Скачивание остановлено.')
        registry_path=root/'data/private/writer-projectors.json'
        registry=read_json(registry_path,{})
        if not isinstance(registry,dict): registry={}
        registry[model['id']]={'path':target.relative_to(root).as_posix(),'sha256':item['sha256']}
        atomic_json(registry_path,registry)
        completed += item['bytes']
    if offer['need_runtime']:
        from .prism_runtime import install as runtime_install
        stage('Скачиваем движок Prism' if offer['runtime']['download_bytes'] else 'Устанавливаем движок Prism')
        cached=offer['runtime']['bytes']-offer['runtime']['download_bytes']
        runtime_install(root,kind,cancel,lambda n,t:progress(completed+max(0,min(n-cached,total-completed)),total))
    progress(total,total)
