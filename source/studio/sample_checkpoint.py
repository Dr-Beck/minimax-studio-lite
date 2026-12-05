"""Cheap structural validation of a saved safetensors checkpoint, without torch."""
import json
import struct

def inspect_checkpoint(path):
    try:
        size=path.stat().st_size
        with path.open('rb') as stream:
            raw=stream.read(8)
            if len(raw)!=8:return False
            length=struct.unpack('<Q',raw)[0]
            if not 2 <= length <= min(size-8, 1024*1024):return False
            header=json.loads(stream.read(length))
        metadata=header.get('__metadata__',{})
        if metadata.get('format')!='studio_sample_recovery_v1' or int(metadata['trim_frames'])<0:return False
        offsets=[]
        for name in ('video','audio'):
            row=header[name]; start,end=row['data_offsets']
            if type(start) is not int or type(end) is not int or not 0<=start<end<=size-8-length:return False
            if not isinstance(row['dtype'],str) or not isinstance(row['shape'],list) or not row['shape'] or any(type(n) is not int or n<=0 for n in row['shape']):return False
            offsets.append((start,end))
        offsets.sort()
        return offsets[0][0]==0 and offsets[0][1]==offsets[1][0] and offsets[1][1]==size-8-length
    except (OSError, ValueError, TypeError, KeyError, OverflowError, json.JSONDecodeError, struct.error):
        return False
