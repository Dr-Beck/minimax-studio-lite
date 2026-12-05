"""CPU-only robust tone matching. Reads bounded previews, never edits media."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares


def curve(p,values):
    return np.power(np.clip(values,0,1),p[0])*p[1:4]+p[4:7]


def fit_samples(frame_ids,x,y):
    train=frame_ids%2==0
    if min(int(train.sum()),int((~train).sum()))<80:
        return {'status':'skipped','reason':'Недостаточно совпадающих участков для независимой проверки цвета.'}
    identity=np.array([1,1,1,1,0,0,0],dtype=float)
    def residual(p):return np.r_[(curve(p,x[train])-y[train]).ravel(),.03*(p-identity)]
    fit=least_squares(residual,identity,bounds=([.7,.8,.8,.8,-.06,-.06,-.06],[1.4,1.2,1.2,1.2,.06,.06,.06]),loss='soft_l1',f_scale=.015)
    p=fit.x
    def metrics(mask):
        before=abs(x[mask]-y[mask])*255;after=abs(np.clip(curve(p,x[mask]),0,1)-y[mask])*255
        return {'points':int(mask.sum()),'before_mean_rgb_error':float(before.mean()),'after_mean_rgb_error':float(after.mean())}
    result={'training':metrics(train),'held_out':metrics(~train)}
    lut=np.clip(curve(p,np.repeat(np.linspace(0,1,256)[:,None],3,axis=1)),0,1)
    shift=float(abs(lut-np.linspace(0,1,256)[:,None]).max()*255)
    result['maximum_change_8bit']=shift
    before=result['held_out']['before_mean_rgb_error'];after=result['held_out']['after_mean_rgb_error']
    if before<2 or shift<1:
        return {**result,'status':'matched','reason':'Цвет уже близок к исходнику.'}
    # Reject extrapolation and corrections that do not generalize across time.
    temporal_ok=all(abs(np.clip(curve(p,x[frame_ids==i]),0,1)-y[frame_ids==i]).mean()
                    <=abs(x[frame_ids==i]-y[frame_ids==i]).mean()+.5/255 for i in np.unique(frame_ids))
    if not fit.success or after>=before*.7 or shift>24 or not temporal_ok:
        return {**result,'status':'skipped','reason':'Поправка не подтвердилась на контрольных кадрах.'}
    return {**result,'status':'corrected','parameters':p.tolist()}


def analyze(references,generated):
    if references.shape!=generated.shape or len(references)<7:
        return {'status':'skipped','reason':'Не удалось сопоставить кадры исходника и вставки.'}
    _,height,width,_=references.shape
    detector=cv2.SIFT_create(nfeatures=3500)
    pairs=[];counts=[]
    for fi,(ref,gen) in enumerate(zip(references,generated)):
        ka,da=detector.detectAndCompute(cv2.cvtColor(ref,cv2.COLOR_RGB2GRAY),None)
        kb,db=detector.detectAndCompute(cv2.cvtColor(gen,cv2.COLOR_RGB2GRAY),None)
        cells={};count=0
        matches=[] if da is None or db is None or len(db)<2 else cv2.BFMatcher().knnMatch(da,db,k=2)
        good=sorted([pair[0] for pair in matches if len(pair)==2 and pair[0].distance<.7*pair[1].distance],key=lambda m:m.distance)
        for m in good:
            xa,ya=np.rint(ka[m.queryIdx].pt).astype(int);xb,yb=np.rint(kb[m.trainIdx].pt).astype(int)
            if abs(xa-xb)>4 or abs(ya-yb)>4 or min(xa,xb,ya,yb)<6 or max(xa,xb)>=width-6 or max(ya,yb)>=height-6:continue
            cell=(min(7,xa*8//width),min(5,ya*6//height))
            if cells.get(cell,0)>=10:continue
            ra=ref[ya-5:ya+6,xa-5:xa+6].astype(float)/255
            rb=gen[yb-5:yb+6,xb-5:xb+6].astype(float)/255
            ga=ra.mean(axis=2).ravel();gb=rb.mean(axis=2).ravel()
            if min(ga.std(),gb.std())<.015 or np.corrcoef(ga,gb)[0,1]<.92:continue
            aa=ra.mean(axis=(0,1));bb=rb.mean(axis=(0,1))
            if min(aa.min(),bb.min())<.015 or max(aa.max(),bb.max())>.985:continue
            pairs.append((fi,bb,aa));cells[cell]=cells.get(cell,0)+1;count+=1
        counts.append({'frame':fi,'pairs':count,'cells_of_48':len(cells)})
    if len(pairs)<150 or min(row['cells_of_48'] for row in counts)<8:
        return {'status':'skipped','reason':'Недостаточно устойчивых общих деталей во всём участке.','samples':counts}
    result=fit_samples(np.array([p[0] for p in pairs]),np.array([p[1] for p in pairs]),np.array([p[2] for p in pairs]))
    return {**result,'samples':counts}


def main():
    folder=Path(sys.argv[1]);config=json.loads((folder/'input.json').read_text('utf8'))
    width,height=config['size'];count=config['count']
    if not 7<=count<=9 or not 16<=min(width,height)<=max(width,height)<=1024:raise ValueError('Unbounded previews')
    arrays=[np.fromfile(folder/name,dtype=np.uint8).reshape(count,height,width,3) for name in ('source.rgb','patch.rgb')]
    print(json.dumps(analyze(*arrays),ensure_ascii=True))


if __name__=='__main__':main()
