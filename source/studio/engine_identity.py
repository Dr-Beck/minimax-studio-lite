"""Separate live engine-reported CUDA identity from selected GPU settings."""
from copy import deepcopy
from datetime import datetime, timezone

def actual_engine(identity, address):
    profile=identity.get('execution_profile') or {}
    devices=profile.get('actual_devices');visible=profile.get('visible_uuids')
    pid=identity.get('pid');instance=profile.get('instance_id')
    result={'live':True,'verified':False,'observed_at':datetime.now(timezone.utc).isoformat(), 'pid':pid if type(pid) is int and pid>0 else None,
            'address':address,'instance_id':instance,'devices':[], 'roles':{},'primary':None,
            'registered_model_count':identity.get('registered_model_count') if type(identity.get('registered_model_count')) is int and identity.get('registered_model_count') >= 0 else None,
            'model_load_in_progress':'unknown'}
    if (not result['pid'] or not isinstance(instance,str) or not instance or
        not isinstance(devices,list) or not devices or not isinstance(visible,list) or len(devices)!=len(visible)):
        result['reason']='Движок не подтвердил UUID и процесс видеокарты.';return result
    if any(not isinstance(d,dict) or not isinstance(d.get('uuid'),str) or not d['uuid'].startswith('GPU-') or
           not isinstance(d.get('name'),str) or not d['name'] or type(d.get('ordinal')) is not int for d in devices):
        result['reason']='Движок вернул неполную идентификацию CUDA.';return result
    if [d['uuid'].lower() for d in devices] != [str(u).lower() for u in visible]:
        result['reason']='UUID движка не совпадают с заявленным порядком CUDA.';return result
    primary=next((d for d in devices if d['uuid'].lower()==str(profile.get('primary_uuid','')).lower()),None)
    if primary is None:
        result['reason']='Основная GPU отсутствует среди подтверждённых устройств.';return result
    result.update(verified=True,devices=deepcopy(devices),primary=deepcopy(primary))
    for role,index in (profile.get('roles') or {}).items():
        if index=='cpu':result['roles'][role]={'device':'cpu'}
        elif type(index) is int and 0<=index<len(devices):
            d=devices[index];result['roles'][role]={'uuid':d['uuid'],'name':d['name'],'logical_cuda_ordinal':d['ordinal']}
    return result

def ready_message(result):
    state=result.get('actual_engine') or {}
    if state.get('live') and state.get('verified'):
        d=state['primary']
        return 'Движок готов. Подтверждённая карта для загрузки основной модели: '+d['name']+' ('+d['uuid']+').'
    return 'Движок готов; фактическая видеокарта не подтверждена. Проверьте подключение и статус движка.'


def recorded_engine(actual):
    if not actual:return None
    saved=deepcopy(actual)
    saved['verified_at_observation']=bool(saved.get('live') and saved.get('verified'))
    saved['live']=False
    saved['verified']=False
    saved['snapshot']=True
    return saved
