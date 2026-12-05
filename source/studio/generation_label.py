"""Human-readable mode from the frozen native input contract."""
def describe(config):
    contract=(config.get('render_spec') or {}).get('input_contract') or {}
    mode=contract.get('h3_mode')
    names={'i2va':'С первого кадра','l2va':'С последнего кадра','fl2va':'Первый + последний кадр',
           'ref2va':'Мультиреференс','t2va':'Текст → видео'}
    labels=contract.get('labels',[])
    counts={kind:len(contract.get(key,[])) for kind,key in (('изображений','pictures'),('видео','videos'),('аудио','audios'))}
    roles=[{'label':r.get('label'),'role':r.get('role') or r.get('purpose') or r.get('kind'),'asset_id':r.get('asset_id') or r.get('id')} for r in labels]
    text='Режим: '+names.get(mode,config.get('generation_mode','Генерация'))+(f' ({mode})' if mode else '')
    if any(counts.values()):text+=' · '+', '.join(f'{k}: {v}' for k,v in counts.items() if v)
    return {'text':text,'h3_mode':mode,'counts':counts,'references':roles}
