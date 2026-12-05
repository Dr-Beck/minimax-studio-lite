"""Same-origin RefMod routes; no arbitrary filesystem paths accepted."""
import email.parser
import email.policy
import re
from . import refmods as lib
from .storage import StudioError

def route(h,path,method):
    service=h.service
    if path=='/api/refmods-library/open' and method=='POST':
        from .character_library import NAME, check
        from .shell_open import open_path
        h.json_body()
        folder=check(service.store.root,service.store.root/NAME);folder.mkdir(exist_ok=True)
        h.send_json(open_path(folder, root=service.store.root));return True
    if path=='/api/refmod-templates' and method=='GET':
        h.send_json({'appearance':lib.APPEARANCE_TEMPLATE,'details':lib.DETAILS_TEMPLATE});return True
    if path=='/api/refmods-guide' and method=='GET':
        h.file(service.store.root/'integrations/refmods/README.md');return True
    if path in ('/characters.html','/characters.js','/characters.css','/scene-characters.js','/refmod-size.js') and method=='GET':
        h.file(service.store.root/'frontend'/path[1:]); return True
    match=re.fullmatch(r'/api/projects/([\w-]+)/scenes/(\d+)/refmods',path)
    if match and method=='POST':
        h.send_json(lib.select(service,match[1],int(match[2]),h.json_body())); return True
    if path in ('/api/refmods','/api/refmods-trash'):
        if method=='GET':
            rows=[lib.public_card(service,lib.card(service.store,p['id'])) for p in service.store.list(trashed=path=='/api/refmods-trash') if p.get('workspace')=='refmod']
            h.send_json({'characters':rows}); return True
        if method=='POST' and path=='/api/refmods':
            h.send_json(lib.create(service,h.json_body()),201); return True
    match=re.fullmatch(r'/api/refmods/([\w-]+)(?:/(sources|import|remove|run|resize|preview|download|open-folder|trash|restore|delete))?',path)
    if not match:return False
    pid,action=match.groups(); p=lib.card(service.store,pid)
    if method=='POST' and action in ('open-folder','trash','restore','delete'):
        from .refmod_management import manage
        h.send_json(manage(service,pid,action,h.json_body())); return True
    if method=='GET' and action in ('preview','download'):
        h.file(service.store.project_dir(pid)/('character.png' if action=='preview' else 'character.safetensors'),media=True); return True
    if method=='GET' and not action:
        h.send_json(lib.public_card(service,p)); return True
    if method=='POST' and action in ('sources','import'):
        if not h.headers.get('Origin') or h.headers.get_content_type()!='multipart/form-data':
            raise StudioError('Загружайте файлы из Studio.',403)
        size=h.body_length(2*lib.MAX_FILE+65536)
        envelope=('Content-Type: '+h.headers['Content-Type']+'\r\nMIME-Version: 1.0\r\n\r\n').encode('ascii')
        parsed=email.parser.BytesParser(policy=email.policy.default).parsebytes(envelope+h.rfile.read(size))
        if not parsed.is_multipart() or parsed.defects:raise StudioError('Некорректная загрузка.')
        fields={}; files={}; seen=set()
        for part in parsed.iter_parts():
            key=part.get_param('name',header='content-disposition')
            if key not in ('file','original_file','input_id','original_input_id','revision','crop','start','frames') or key in seen or part.is_multipart() or part.defects:
                raise StudioError('Некорректные поля загрузки.')
            seen.add(key); value=part.get_payload(decode=True)
            if key in ('file','original_file'):
                if len(value)>lib.MAX_FILE:raise StudioError('Файл больше 256 МиБ.',413)
                files[key]=(part.get_filename() or 'source.png',value)
            else:
                if len(value)>65536:raise StudioError('Слишком большое поле.')
                fields[key]=value.decode('utf-8')
        from .input_library import InputAsset
        for field, target in (('input_id', 'file'), ('original_input_id', 'original_file')):
            if fields.get(field):
                if action == 'import' and field == 'input_id':
                    raise StudioError('Input содержит медиа; выберите готовый RefMod .safetensors.')
                if target in files:
                    raise StudioError('Выберите файл или запись Input, не оба сразу.')
                source = InputAsset(service.store, fields[field])
                files[target] = (source.row['name'], source)
        h.send_json((lib.import_mod if action=='import' else lib.upload)(service,pid,fields,files),201); return True
    if method=='POST' and action in ('run','remove','resize'):
        handler={'run':lib.run,'remove':lib.remove,'resize':lib.resize}[action]
        h.send_json(handler(service,pid,h.json_body()),202 if action=='run' else 200); return True
    return False
