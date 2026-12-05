"""Decode the owned llama.cpp OpenAI SSE stream without applying incomplete output."""
import json
from .storage import StudioError
from .writer_reasoning import repeated_output


def read_stream(response):
    chunks={'content': [], 'reasoning_content': []}
    tails={'content':'', 'reasoning_content':''}
    checked={'content':0, 'reasoning_content':0}
    usage=None; finish=None; timings=None; done=False; speech_seen=False
    def result(reason):
        return {'choices':[{'finish_reason':reason,'message':{k:''.join(v) for k,v in chunks.items()}}],
                **({'usage':usage} if isinstance(usage,dict) else {}),
                **({'timings':timings} if isinstance(timings,dict) else {})}
    for raw in response:
        if len(raw)>1024*1024: raise StudioError('Слишком большое событие потока сценариста.',502)
        line=raw.decode('utf-8').strip()
        if not line or line.startswith(':') or not line.startswith('data:'): continue
        data=line[5:].strip()
        if data=='[DONE]': done=True;break
        event=json.loads(data)
        if not isinstance(event,dict): raise StudioError('Некорректный ответ потока сценариста.',502)
        if event.get('error'): raise StudioError('Движок сценариста сообщил об ошибке потока.',502)
        if isinstance(event.get('usage'),dict): usage=event['usage']
        if isinstance(event.get('timings'),dict): timings=event['timings']
        for choice in event.get('choices') or []:
            if choice.get('index',0)!=0: continue
            delta=choice.get('delta') or {}
            for key in chunks:
                value=delta.get(key)
                if not isinstance(value,str): continue
                chunks[key].append(value)
                tails[key]=(tails[key]+value)[-8192:]
                if key == 'content' and '<d>' in tails[key].lower(): speech_seen=True
                checked[key]+=len(value)
                if checked[key]>=1024:
                    checked[key]=0
                    # Speech can intentionally repeat verbatim; never stop a
                    # content stream containing the H3 dialogue markers.
                    if key == 'content' and speech_seen:
                        continue
                    if repeated_output(tails[key]): return result('studio_cycle')
            if choice.get('finish_reason') is not None: finish=choice['finish_reason']
    if not done or finish is None:
        raise StudioError('Поток сценариста завершился без подтверждённого конца ответа.',502)
    return result(finish)
