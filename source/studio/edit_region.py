"""Explicit, bounded spatial edit regions in normalized source coordinates."""
import copy
import math
from .storage import StudioError

def validate(value, duration):
    if value is None:return None
    if not isinstance(value, dict) or set(value) != {'keyframes'}:
        raise StudioError('Область правки: нужен список keyframes с time и polygon.')
    rows=value['keyframes']
    if not isinstance(rows,list) or not 1 <= len(rows) <= 128:
        raise StudioError('Маска: от 1 до 128 ключевых кадров.')
    previous=-1; vertices=None
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'time','polygon'}:raise StudioError('Кадр маски: time, polygon.')
        t=row['time'];poly=row['polygon']
        if type(t) not in (int,float) or not math.isfinite(t) or not previous<t<=duration or t<0:raise StudioError('Время маски должно возрастать внутри выбранного участка.')
        if not isinstance(poly,list) or not 3<=len(poly)<=64 or (vertices is not None and len(poly)!=vertices):raise StudioError('Полигоны: одинаковое число вершин, от 3 до 64.')
        for point in poly:
            if not isinstance(point,list) or len(point)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in point):raise StudioError('Координаты маски: числа от 0 до 1.')
        area=abs(sum(poly[i][0]*poly[(i+1)%len(poly)][1]-poly[(i+1)%len(poly)][0]*poly[i][1] for i in range(len(poly))))/2
        if area<.0001:raise StudioError('Маска не имеет площади.')
        previous=t;vertices=len(poly)
    return copy.deepcopy(value)

def set_region(editor, pid, payload):
    with editor.store.lock:
        p=editor.checked(pid,payload);s=p['clip_editor']
        if any(j.get('project_id')==pid and j.get('status') in ('queued','running','cancelling') for j in editor.service.jobs.values()):raise StudioError('Дождитесь текущего задания.',409)
        if not s.get('selection'):raise StudioError('Сначала подготовьте участок.')
        s['region']=validate(payload.get('region'),s['selection']['duration'])
        s['region_selection']=s['selection']['signature']
        s.pop('prepared_prompt',None);s['agreement']=None
        editor.store.save(p,'clip_edit_region')
        return editor.view(pid)
