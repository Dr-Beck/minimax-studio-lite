"""OpenRouter discovery with recipient-bound authentication and fixed endpoints."""
import json
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urljoin, urlsplit

from .storage import StudioError

BASE_URL = 'https://openrouter.ai/api/v1'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def get_json(path, key):
    request = urllib.request.Request(BASE_URL + path, headers={'Authorization':'Bearer '+key,'Accept':'application/json'})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
            raw=response.read(8*1024*1024+1)
            if len(raw)>8*1024*1024:raise StudioError('Ответ каталога OpenRouter слишком большой.',502)
            value=json.loads(raw)
            if not isinstance(value,dict):raise ValueError('invalid response')
            return value
    except urllib.error.HTTPError as exc:
        if exc.code == 404:raise
        message={401:'Ключ OpenRouter не принят.',403:'У ключа OpenRouter нет доступа.',429:'OpenRouter ограничил число запросов. Повторите позже.'}.get(exc.code,'OpenRouter временно недоступен. Повторите поиск.')
        raise StudioError(message,exc.code if exc.code in (401,403,429) else 502) from None
    except (urllib.error.URLError,TimeoutError,OSError,ValueError,UnicodeError):
        raise StudioError('Не удалось получить список OpenRouter. Проверьте подключение и повторите.',502) from None


def pages(first, path, key):
    rows=[];seen=set();data=first
    for _ in range(100):
        page=data.get('data')
        if not isinstance(page,list):raise StudioError('OpenRouter вернул некорректный каталог моделей.',502)
        rows.extend(page)
        links=data.get('links') or {}
        if not isinstance(links,dict):raise StudioError('OpenRouter вернул некорректные страницы каталога.',502)
        next_url=links.get('next')
        if not next_url:
            count=data.get('total_count')
            if type(count) is int and count>len(rows):raise StudioError('Каталог OpenRouter получен не полностью. Повторите поиск.',502)
            return rows
        if not isinstance(next_url,str):raise StudioError('Некорректная ссылка следующей страницы OpenRouter.',502)
        parsed=urlsplit(urljoin(BASE_URL+'/',next_url));query=parse_qs(parsed.query,keep_blank_values=True)
        if (parsed.scheme!='https' or parsed.netloc!='openrouter.ai' or parsed.path!='/api/v1'+path or parsed.fragment
                or set(query)-{'offset','limit'} or any(len(v)!=1 or not v[0].isdigit() for v in query.values())):
            raise StudioError('Некорректная ссылка следующей страницы OpenRouter.',502)
        relative=path+'?'+parsed.query
        if relative in seen:raise StudioError('OpenRouter повторил страницу каталога. Повторите поиск.',502)
        seen.add(relative)
        try:data=get_json(relative,key)
        except urllib.error.HTTPError:raise StudioError('Не удалось получить следующую страницу OpenRouter.',502) from None
    raise StudioError('Слишком много страниц OpenRouter. Повторите поиск.',502)


def models(key):
    if not isinstance(key,str) or not key.strip() or len(key)>4096 or any(ord(c)<33 or ord(c)>126 for c in key.strip()):
        raise StudioError('Введите ключ OpenRouter.')
    key=key.strip()
    try:
        data=get_json('/models/user',key)
        source='user'
        path='/models/user'
    except urllib.error.HTTPError as exc:
        if exc.code != 404:raise
        # Public catalog cannot validate a key. Verify it explicitly first.
        try:
            checked=get_json('/key',key)
            if not isinstance(checked.get('data'),dict):raise StudioError('OpenRouter не подтвердил ключ.',502)
            data=get_json('/models',key)
        except urllib.error.HTTPError:
            raise StudioError('Каталог OpenRouter недоступен. Повторите поиск.',502) from None
        source='public'
        path='/models'
    rows=pages(data,path,key)
    result=[];seen=set()
    for item in rows:
        if not isinstance(item,dict):continue
        ident=item.get('id'); arch=item.get('architecture') or {}
        if not isinstance(ident,str) or not ident or len(ident)>200 or not isinstance(arch,dict):continue
        inputs=arch.get('input_modalities'); outputs=arch.get('output_modalities')
        if not isinstance(outputs,list) or 'text' not in outputs:continue
        if not isinstance(inputs,list) or 'text' not in inputs:continue
        if ident in seen:continue
        seen.add(ident)
        name=item.get('name')
        result.append({'id':ident,'name':name if isinstance(name,str) and name else ident,'vision': 'image' in inputs,
                       'input_modalities':inputs,'output_modalities':outputs})
    return {'models':result,'source':source}
