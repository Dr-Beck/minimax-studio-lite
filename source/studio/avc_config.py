"""Keep camera and replacement parameter sets under distinct AVC IDs.

An avc1 sample entry can carry multiple SPS/PPS records. Source packets keep
their original references; x264 encodes the island with an unused sps-id.
"""
from .storage import StudioError


def _bits(nal):
    raw=bytearray();zeros=0
    for value in nal[1:]:
        if zeros==2 and value==3:
            zeros=0;continue
        raw.append(value);zeros=zeros+1 if value==0 else 0
    return ''.join(f'{v:08b}' for v in raw)


def ids(nal):
    bits=_bits(nal);cursor=24 if nal[0]&31==7 else 0
    def ue():
        nonlocal cursor
        count=0
        while bits[cursor]=='0':
            cursor+=1;count+=1
            if count>31:raise ValueError('Invalid AVC ID')
        cursor+=1
        value=(1<<count)-1+(int(bits[cursor:cursor+count],2) if count else 0)
        cursor+=count
        return value
    first=ue()
    return (first,) if nal[0]&31==7 else (first,ue())


def split(data):
    try:
        if len(data)<7 or data[0]!=1:raise ValueError('AVC configuration missing')
        pos=6
        def array(count,kind):
            nonlocal pos
            result={}
            for _ in range(count):
                size=int.from_bytes(data[pos:pos+2],'big');pos+=2
                nal=data[pos:pos+size];pos+=size
                if not size or len(nal)!=size or nal[0]&31!=kind:raise ValueError('Invalid AVC record')
                key=ids(nal)[0]
                if key in result and result[key]!=nal:raise ValueError('Conflicting AVC IDs')
                result[key]=nal
            return result
        sps=array(data[5]&31,7)
        count=data[pos];pos+=1
        pps=array(count,8)
        if not sps or not pps or any(ids(n)[1] not in sps for n in pps.values()):
            raise ValueError('Missing SPS/PPS')
        return sps,pps,data[pos:]
    except (IndexError,ValueError) as exc:
        raise StudioError('Не удалось безопасно прочитать параметры H.264.',409) from exc


def encoder_config(data):
    sps,pps,_=split(data)
    profile={66:'baseline',77:'main',100:'high'}.get(data[1])
    free=next((n for n in range(32) if n not in sps and n not in pps),None)
    if not profile or free is None:
        raise StudioError('У H.264 нет свободного набора параметров для независимой вставки.',409)
    return {'sps_id':free,'profile':profile,'level':f'{data[3]//10}.{data[3]%10}'}


def merge(source,island):
    if source==island:return source
    ss,sp,tail=split(source);ns,np,_=split(island)
    if source[1]!=island[1] or source[4]!=island[4]:
        raise StudioError('Профиль H.264-вставки не совпадает с исходником.',409)
    for old,new in ((ss,ns),(sp,np)):
        if any(k in old and old[k]!=v for k,v in new.items()):
            raise StudioError('H.264-вставка перезаписывает параметры исходных кадров.',409)
        old.update(new)
    if len(ss)>31 or len(sp)>255:raise StudioError('Слишком много наборов параметров H.264.',409)
    def pack(values):return b''.join(len(n).to_bytes(2,'big')+n for n in values.values())
    header=bytearray(source[:5]);header[3]=max(source[3],island[3])
    return bytes(header)+bytes([0xe0|len(ss)])+pack(ss)+bytes([len(sp)])+pack(sp)+tail
