"""Local RefMod files, reversible library trash and guarded permanent removal."""
from datetime import datetime, timezone
import json
import os
import shutil

from .storage import StudioError, identifier, read_json


def folder(service, pid):
    path = service.store.project_dir(identifier(pid))
    root = service.store.root
    if not path.resolve().is_relative_to(root) or path.resolve() == root:
        raise StudioError('Папка персонажа находится за пределами Studio.', 409)
    for part in (path, *path.parents):
        if part == root.parent: break
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            raise StudioError('Вместо папки персонажа обнаружена ссылка.', 409)
    return path


def details(service, p):
    directory = folder(service, p['id'])
    file = directory/'character.safetensors'
    if file.is_symlink(): raise StudioError('Файл мода заменён ссылкой.', 409)
    exists = file.is_file()
    stat = file.stat() if exists else None
    return {'created_at':p.get('created_at'), 'updated_at':p.get('updated_at'),
            'trashed_at':p.get('trashed_at'), 'folder_path':str(directory), 'file_path':str(file),
            'file_exists':exists, 'file_bytes':stat.st_size if stat else None,
            'file_saved_at':datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat() if stat else None,
            'source_count':len(p.get('references', [])),
            'source_kind':('imported' if p['refmod'].get('imported') else
                           'video' if any(a.get('kind')=='video' for a in p.get('references',[])) else 'image')}


def usage(service, pid):
    def contains(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in ('refmods','refmod_cast') and isinstance(child,list) and any(isinstance(r,dict) and r.get('id')==pid for r in child):
                    return True
                if contains(child): return True
        elif isinstance(value,list):
            return any(contains(v) for v in value)
        return False
    found=[]
    for base in [*service.store.projects.iterdir(), *service.store.named_projects.glob("*")]:
        if not base.is_dir() or read_json(base/'project.json',{}).get('id')==pid: continue
        # Preserve saved takes and history as well as current assignments.
        paths=[base/'project.json', *base.glob('takes/**/*.json'), *base.glob('history/*.json')]
        for path in paths:
            if not path.is_file(): continue
            if not any(path.resolve().is_relative_to(root.resolve()) for root in (service.store.projects, service.store.named_projects)):
                raise StudioError('Нельзя проверить связи: файл проекта находится вне Studio.',409)
            try: data=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError):
                raise StudioError('Не удалось проверить связи с проектом '+base.name+'. Удаление остановлено.',409) from None
            if contains(data):
                project=read_json(base/'project.json')
                found.append({'id':project['id'],'title':project.get('title',base.name)})
                break
    return found


def manage(service, pid, action, data):
    from .refmods import card, public_card
    if action=='open-folder':
        from .shell_open import open_path
        with service.store.lock:
            card(service.store,pid)
            directory=folder(service,pid)
        return open_path(directory, root=service.store.root)
    with service.store.lock:
        p=card(service.store,pid)
        directory=folder(service,pid)
        if type(data.get('revision')) is not int or data['revision']!=p['revision']:
            raise StudioError('Карточка изменилась. Обновите библиотеку и повторите.',409)
        if p.get('active_job_id') or any(j.get('project_id')==pid and j.get('status') in ('queued','running','cancelling') for j in service.jobs.values()):
            raise StudioError('Сначала дождитесь завершения создания мода или отмените задание.',409)
        if action in ('trash','restore'):
            from .project_recovery_cleanup import set_trashed
            set_trashed(service,pid,p['revision'],action=='trash')
            return public_card(service,card(service.store,pid))
        if action!='delete' or data.get('confirmed') is not True or not p.get('trashed_at'):
            raise StudioError('Окончательное удаление требует подтверждения и переноса в корзину.',409)
        references=usage(service,pid)
        if references:
            raise StudioError('Мод используется в проектах или сохранённых версиях: '+', '.join(p['title'] for p in references)+'. Он остаётся в корзине; файлы не удалены.',409)
        if any(j.get('status') in ('queued','running','cancelling') for j in service.jobs.values()):
            raise StudioError('Дождитесь завершения заданий Studio перед окончательным удалением.',409)
        # Verify every recursive delete target remains within this exact card.
        for path in directory.rglob('*'):
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)() or not path.resolve().is_relative_to(directory.resolve()):
                raise StudioError('В папке есть ссылка. Автоматическое удаление остановлено.',409)
        shutil.rmtree(directory)
        return {'id':pid,'deleted':True}
