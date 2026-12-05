"""Read completed videos and maintain an explicitly created Explorer view."""
import base64
import json
import logging
import os
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .storage import StudioError, atomic_json, contained, read_json

FOLDER = 'Готовые видео'
INDEX = 'runtime/results-gallery-index.json'
ID = re.compile(r'^[\w-]+$')
LEGACY = re.compile(r'^(.+) — (?:фильм )?([0-9a-f]{8})\.mp4$', re.IGNORECASE)


def _row(project, folder, kind, item_id, path, *, take_id=None, export_id=None, scene_index=None, title=None):
    if not ID.fullmatch(str(item_id)) or not path.is_file() or path.is_symlink():
        return None
    stat = path.stat()
    stamp = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()
    project_id = project['id']
    relative = path.relative_to(folder).as_posix()
    url = f'/media/{project_id}/{relative}'
    labels = {'take': 'Дубль', 'clip': 'Правка', 'film': 'Фильм', 'processed': 'Обработанное видео', 'seam': 'Вариант перехода'}
    project_title = str(project.get('title') or 'Без названия')
    return {'id': f'{project_id}:{kind}:{item_id}', 'kind': kind, 'project_id': project_id,
            'project_title': project_title, 'scene_index': scene_index, 'take_id': take_id,
            'export_id': export_id, 'title': title or f'{project_title} · {labels[kind]}', 'created_at': stamp,
            'url': url, 'download_url': url, '_source': path, '_identity': (stat.st_dev, stat.st_ino)}


def project_videos(store, project, folder=None):
    if project.get('trashed_at') or project.get('workspace') in ('audio', 'refmod'):
        return []
    pid = project.get('id', '')
    if not ID.fullmatch(str(pid)):
        return []
    folder = folder or store.project_dir(pid)
    rows = []
    for scene in project.get('scenes', []):
        for number, take in enumerate(scene.get('takes', []), 1):
            tid = take.get('id', '')
            if take.get('status') != 'completed' or not ID.fullmatch(str(tid)):
                continue
            take_folder = contained(folder, f'takes/{tid}')
            names = ('full-video.mp4',) if project.get('workspace') == 'clip_edit' else ('full-video.mp4', 'composite.mp4', 'video.mp4')
            source = next((take_folder/name for name in names if (take_folder/name).is_file()), None)
            if source:
                clip = project.get('workspace') == 'clip_edit'
                scene_name = scene.get('title') or f'Сцена {int(scene.get("index", 0))+1}'
                title = f'{project.get("title") or "Без названия"} · '+(f'правка {number}' if clip else f'{scene_name} · вариант {number}')
                row = _row(project, folder, 'clip' if clip else 'take', tid, source, take_id=tid, scene_index=scene.get('index'), title=title)
                if row: rows.append(row)
    for number, export in enumerate(project.get('exports', []), 1):
        eid = export.get('id', '')
        if ID.fullmatch(str(eid)):
            row = _row(project, folder, 'film', eid, contained(folder, f'exports/{eid}.mp4'), export_id=eid, title=f'{project.get("title") or "Без названия"} · фильм {number}')
            if row: rows.append(row)
    return rows


def job_videos(store, project, job, folder=None):
    if project.get('trashed_at') or job.get('status') != 'completed':
        return []
    rows = []
    for key, kind in (('rtx_result', 'processed'), ('seam_result', 'seam')):
        result = job.get(key)
        if not isinstance(result, dict): continue
        url = result.get('url', '')
        match = re.fullmatch(r'/media/([\w-]+)/exports/([\w-]+)\.mp4', url)
        if not match or match[1] != project.get('id'): continue
        folder = folder or store.project_dir(match[1])
        path = contained(folder, f'exports/{match[2]}.mp4')
        row = _row(project, folder, kind, match[2], path, take_id=result.get('source_take_id'), export_id=match[2])
        if row: rows.append(row)
    return rows


def collect(store):
    projects, folders, hidden = {}, {}, set()
    from .character_library import NAME
    paths = [*store.projects.glob('*/project.json'), *store.named_projects.glob('*/project.json'),
             *store.legacy_named_projects.glob('*/project.json'), *(store.root/NAME).glob('*/project.json')]
    for path in paths:
        try:
            folder=path.parent
            if folder.is_symlink() or folder.is_junction() or not folder.resolve().is_relative_to(store.root): continue
            project=read_json(path, {})
            pid=project.get('id','')
            if not ID.fullmatch(str(pid)) or pid in projects: continue
            for scene in project.get('scenes', []):
                for take in scene.get('takes', []):
                    if project.get('trashed_at'): hidden.add(str(take.get('id',''))[:8])
            for export in project.get('exports', []):
                if project.get('trashed_at'): hidden.add(str(export.get('id',''))[:8])
            if not project.get('trashed_at'): projects[pid]=project;folders[pid]=folder
        except (StudioError, OSError, KeyError, TypeError, ValueError, AttributeError):
            continue
    rows = []
    for pid, project in projects.items():
        try: rows.extend(project_videos(store, project, folders[pid]))
        except (OSError, StudioError, ValueError, TypeError, KeyError):
            logging.warning('Could not enumerate videos for project %s', pid)
    for file in (store.data/'jobs').glob('*.json'):
        try:
            job = read_json(file, {})
            project = projects.get(job.get('project_id'))
            if project: rows.extend(job_videos(store, project, job, folders[project['id']]))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    known = {str(row.get('take_id') or row.get('export_id') or '')[:8] for row in rows} | hidden
    output=store.root/'Output'
    if output.is_dir() and not output.is_symlink() and not output.is_junction():
        for path in output.glob('*.mp4'):
            try:
                match=LEGACY.fullmatch(path.name)
                if not match or match[2] in known or path.is_symlink() or not path.is_file(): continue
                info=path.stat();token=base64.urlsafe_b64encode(path.name.encode('utf-8')).decode('ascii').rstrip('=')
            except OSError: continue
            url='/api/results/legacy/'+token
            rows.append({'id':'legacy:'+token,'kind':'legacy','project_id':None,'project_title':match[1],
                         'scene_index':None,'take_id':None,'export_id':None,'title':path.stem,
                         'created_at':datetime.fromtimestamp(info.st_mtime,timezone.utc).isoformat(),
                         'url':url,'download_url':url,'_source':path,'_identity':(info.st_dev,info.st_ino)})
    rows.sort(key=lambda row: row['created_at'], reverse=True)
    unique, seen = [], set()
    for row in rows:
        if row['_identity'] not in seen:
            seen.add(row['_identity']); unique.append(row)
    return unique


def list_videos(store):
    return {'videos': [{k: v for k, v in row.items() if not k.startswith('_')} for row in collect(store)]}


def legacy_path(store, token):
    try:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,1000}', token): raise ValueError()
        name=base64.urlsafe_b64decode(token+'='*(-len(token)%4)).decode('utf-8')
        if Path(name).name != name or not LEGACY.fullmatch(name): raise ValueError()
        output=store.root/'Output';path=output/name
        if output.is_symlink() or output.is_junction() or path.is_symlink() or not path.is_file(): raise ValueError()
        return path
    except (ValueError, UnicodeError, OSError):
        raise StudioError('Видео не найдено.',404)


def _shortcut(source, target, root):
    env = dict(os.environ, MINIMAX_RESULT_SHORTCUT=json.dumps({'source':str(source), 'target':str(target)}))
    try:
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-STA', '-File',
                        str(Path(__file__).with_name('results_shortcut.ps1'))], env=env, check=True,
                       capture_output=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise StudioError('Не удалось создать ссылку на видео. Исходный ролик сохранён.') from exc


def _shortcut_matches(path, source):
    env = dict(os.environ, MINIMAX_RESULT_SHORTCUT=json.dumps({'inspect':str(path)}))
    try:
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-STA','-File',
                               str(Path(__file__).with_name('results_shortcut.ps1'))],env=env,check=True,
                              capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return os.path.normcase(os.path.normpath(result.stdout.decode('utf-8'))) == os.path.normcase(os.path.normpath(str(source)))
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return False


def _folder(store, saved):
    output = store.root/'Output'
    if output.is_symlink() or output.is_junction(): raise StudioError('Папка Output заменена ссылкой.', 409)
    output.mkdir(exist_ok=True)
    name = saved.get('folder') if isinstance(saved, dict) else None
    if not isinstance(name,str) or not re.fullmatch(re.escape(FOLDER)+r'(?: \([2-9][0-9]*\))?',name):
        name=FOLDER;number=2
        while (output/name).exists() or (output/name).is_symlink():
            name=f'{FOLDER} ({number})';number+=1
    folder = output/name
    if folder.is_symlink() or folder.is_junction() or (folder.exists() and not folder.is_dir()) or (folder/'project.json').exists():
        raise StudioError('Папка готовых видео изменилась. Откройте её снова после проверки расположения.', 409)
    folder.mkdir(exist_ok=True)
    return folder


def _safe_name(row):
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', row['title'])
    title = ' '.join(title.split()).strip(' .')[:100] or 'Видео'
    return title


def _remove_managed(folder, entry):
    name = entry.get('name', '')
    if not name or Path(name).name != name: return
    path = folder/name
    if path.is_symlink() or not path.is_file(): return
    info = path.stat()
    identity = entry.get('identity') or (entry.get('source_identity') if entry.get('pending') and path.suffix.lower()=='.mp4' else None)
    if [info.st_dev, info.st_ino] == identity and (path.suffix.lower()!='.lnk' or info.st_mtime_ns == entry.get('link_mtime_ns')):
        path.unlink()


def _sync(store, rows, *, project_id=None, keep_others=False, remove_jobs=False):
    index_path = store.root/INDEX
    saved = read_json(index_path, {})
    folder = _folder(store, saved)
    entries = saved.get('entries', {}) if isinstance(saved, dict) else {}
    if not isinstance(entries, dict): entries = {}
    def save_index(): atomic_json(index_path, {'version':1,'folder':folder.name,'entries':entries})
    save_index()
    desired = {row['id']: row for row in rows}
    if keep_others:
        obsolete = set()
    elif project_id is None:
        obsolete = set(entries)-set(desired)
    else:
        # Other jobs belonging to a live project are retained until full reconciliation.
        obsolete = {key for key, value in entries.items() if value.get('project_id') == project_id and
                    key not in desired and (value.get('kind') in ('take','clip','film') or remove_jobs)}
    for key in obsolete:
        _remove_managed(folder, entries.pop(key))
    for key, row in desired.items():
        existing = entries.get(key)
        if existing:
            name=existing.get('name', '')
            path = folder/name if name and Path(name).name==name else folder
            try:
                info=path.stat()
                if (not path.is_symlink() and [info.st_dev,info.st_ino]==existing.get('identity') and
                        list(row['_identity'])==existing.get('source_identity') and
                        (path.suffix.lower()!='.lnk' or info.st_mtime_ns==existing.get('link_mtime_ns') and existing.get('source_path')==str(row['_source']))):
                    continue
                if (not path.is_symlink() and path.is_file() and existing.get('pending') and
                        list(row['_identity'])==existing.get('source_identity') and
                        (path.suffix.lower()=='.mp4' and path.samefile(row['_source']) or
                         path.suffix.lower()=='.lnk' and _shortcut_matches(path,row['_source']))):
                    existing.update(identity=[info.st_dev,info.st_ino],pending=False,link_mtime_ns=info.st_mtime_ns,source_path=str(row['_source']));save_index();continue
            except OSError: pass
            _remove_managed(folder, existing);entries.pop(key, None)
        stem = _safe_name(row); number = 1
        while True:
            suffix = '' if number == 1 else f' ({number})'
            path = folder/(stem+suffix+'.mp4')
            if path.exists() or path.is_symlink(): number+=1;continue
            entries[key]={'name':path.name,'source_identity':list(row['_identity']),
                          'project_id':row['project_id'],'kind':row['kind'],'pending':True}
            save_index()
            try:
                os.link(row['_source'], path)
                break
            except FileExistsError:
                number += 1; continue
            except OSError:
                path = folder/(stem+suffix+'.lnk')
                if path.exists(): number += 1; continue
                entries[key]['name']=path.name;save_index()
                temporary_dir=store.root/'runtime'/'tmp';temporary_dir.mkdir(parents=True,exist_ok=True)
                temporary = temporary_dir/('result-'+uuid.uuid4().hex+'.lnk')
                try:
                    _shortcut(row['_source'], temporary, store.root)
                    os.rename(temporary, path)
                except FileExistsError:
                    number += 1; continue
                finally:
                    temporary.unlink(missing_ok=True)
                break
        info=path.stat()
        entries[key]={'name':path.name,'identity':[info.st_dev,info.st_ino], 'source_identity':list(row['_identity']),
                      'source_path':str(row['_source']),'link_mtime_ns':info.st_mtime_ns if path.suffix.lower()=='.lnk' else None,
                      'project_id':row['project_id'],'kind':row['kind']}
        save_index()
    save_index()
    return folder


def prepare_folder(store):
    with store.lock:
        return _sync(store, collect(store))


def open_gallery(store):
    from .shell_open import open_path
    return open_path(prepare_folder(store), root=store.root)


def sync_project_if_enabled(store, project):
    if not (store.root/INDEX).is_file(): return
    try:
        _sync(store, project_videos(store, project), project_id=project['id'], remove_jobs=bool(project.get('trashed_at')))
    except (OSError, StudioError, ValueError, TypeError) as exc:
        logging.warning('Could not update video folder: %s', exc)


def sync_job_if_enabled(store, project, job):
    if not (store.root/INDEX).is_file(): return
    try:
        rows = job_videos(store, project, job)
        if rows:
            _sync(store, rows, keep_others=True)
    except (OSError, StudioError, ValueError, TypeError) as exc:
        logging.warning('Could not update video folder: %s', exc)
