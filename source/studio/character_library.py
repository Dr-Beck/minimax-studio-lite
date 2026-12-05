"""Human-named, portable character storage outside the disposable data tree."""
import re
from .storage import StudioError, read_json

NAME = 'Персонажи'


def check(root, path):
    if not path.resolve().is_relative_to(root.resolve()) or path.resolve()==root.resolve():
        raise StudioError('Папка персонажа находится вне Studio.',409)
    for part in (path,*path.parents):
        if part==root.parent: break
        if part.is_symlink() or getattr(part,'is_junction',lambda:False)():
            raise StudioError('Библиотека персонажей не должна содержать ссылки на другие папки.',409)
    return path


def find(root, pid):
    base=check(root,root/NAME)
    found=[]
    for file in base.glob('*/project.json'):
        check(root,file)
        p=read_json(file,{})
        if p.get('id')==pid and p.get('workspace')=='refmod':found.append(file.parent)
    if len(found)>1:raise StudioError('В библиотеке две копии одной карточки. Оставьте одну папку: '+pid,409)
    return found[0] if found else None


def write_info(folder, p):
    m=p['refmod']
    dimensions='неизвестен (импортированный мод)' if m.get('imported') else f"{m.get('width')} × {m.get('height')}"
    content=(f"Персонаж: {p['title']}\nСоздана карточка: {p.get('created_at','')}\n"
             f"Размер референсов: {dimensions}\n"
             f"Источников: {len(p.get('references',[]))}\nСостояние: {m.get('state')}\n"
             f"Описание: {m.get('description','')}\n\n"
             "character.safetensors — готовый мод для Studio / ComfyUI.\n"
             "character.png — превью. assets — исходники и подготовленные референсы.\n"
             "project.json и history — карточка и история, нужны Studio.\n"
             "Очистка данных Studio эту папку не удаляет. Управление — в разделе Персонажи.\n")
    (folder/'О персонаже.txt').write_text(content,encoding='utf-8')


def promote(store, p):
    with store.lock:
        source=check(store.root,store.project_dir(p['id']))
        base=check(store.root,store.root/NAME)
        if source.parent==base:return source
        if p.get('active_job_id'):return source
        name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',p['title']).strip(' .')[:70] or 'Персонаж'
        if name.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:name='Персонаж '+name
        target=check(store.root,base/name);number=2
        while target.exists():
            target=check(store.root,base/f'{name} ({number})');number+=1
        # Validate the complete move tree before moving any user data.
        for path in source.rglob('*'):check(store.root,path)
        base.mkdir(exist_ok=True)
        source.rename(target)
        write_info(target,p)
        return target


def migrate(store):
    for file in [*store.projects.glob('*/project.json'), *store.named_projects.glob('*/project.json'), *store.legacy_named_projects.glob('*/project.json')]:
        p=read_json(file,{})
        if p.get('workspace')=='refmod':promote(store,p)
