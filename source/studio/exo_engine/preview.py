"""Show only projected pixels for inspecting motion before the slow H3 pass."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup

from pathlib import Path
import os
import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

STAGE=Path(__file__).resolve().parent
def run(stage=STAGE,output=None):
    output=output or (stage/'ui'/'projection.mp4')
    temp=output.with_name(f'projection.{os.getpid()}.part.mp4')
    font=ImageFont.truetype(str(Path(os.environ["WINDIR"])/'Fonts'/'segoeui.ttf'),19)
    with av.open(str(stage/'renders'/'prior.mp4')) as input_file, av.open(str(temp),'w',format='mp4',options={'movflags':'+faststart','movie_timescale':'15360'}) as target:
        st=target.add_stream('libx264', rate=30)
        prior=input_file.streams.video[0]
        st.width,st.height=prior.width,prior.height
        yy,xx=np.mgrid[:prior.height,:prior.width]
        neutral=np.empty((prior.height,prior.width,3),np.uint8)
        neutral[:]=[39,37,48]
        neutral[(yy+xx)%16<2]=[52,50,62]
        st.pix_fmt='yuv420p'
        st.options={'crf':'17','threads':'3','preset':'fast'}
        for i,frame in enumerate(input_file.decode(video=0)):
            if abs(frame.time-i/30)>.0001: raise ValueError('Unexpected PTS')
            rgb=frame.to_ndarray(format='rgb24')
            r,g,b=rgb.astype(np.int16).transpose(2,0,1)
            unknown=(np.minimum(r,b)-g>28) & (np.abs(r-b)<105)
            rgb[unknown]=neutral[unknown]
            img=Image.fromarray(rgb)
            draw=ImageDraw.Draw(img,'RGBA')
            draw.rounded_rectangle((14,14,300,54),14,fill=(20,18,30,224))
            draw.text((28,32),'Штриховка — нет данных',font=font,fill='white',anchor='lm')
            f=av.VideoFrame.from_image(img)
            f.pts=i
            for packet in st.encode(f):target.mux(packet)
        for packet in st.encode():target.mux(packet)
    with av.open(str(temp)) as c:
        if sum(1 for _ in c.decode(video=0))!=56:raise ValueError('Incomplete preview')
    temp.replace(output)
    print('Saved a separate 56-frame projection preview. Model guides unchanged.')

if __name__=='__main__':run()
