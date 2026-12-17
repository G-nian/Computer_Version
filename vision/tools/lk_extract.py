import cv2 as cv, mediapipe as mp,numpy as np,sys,json,time,hashlib
from pathlib import Path
root=Path(sys.argv[1])
cv.setNumThreads(1)
cv.setRNGSeed(17)
V=mp.tasks.vision
det=V.FaceLandmarker.create_from_options(V.FaceLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path='face_landmarker.task')))
ids=[10,151,9,8,168,6,197,195,5,4,33,263,127,356,234,454,61,146,185,78,291,375,409,308,50,101,205,187,280,330,425,411]
def flow(a,b,p):
    q,s,_=cv.calcOpticalFlowPyrLK(a,b,p,None,winSize=(15,15),maxLevel=2)
    back,t,_=cv.calcOpticalFlowPyrLK(b,a,q,None,winSize=(15,15),maxLevel=2)
    ok=(s.ravel()*t.ravel()>0)&(np.linalg.norm(back-p,axis=1)<1)
    ref=ok.copy()
    ref[16:]=False
    scale=np.linalg.norm(p[10]-p[11])
    if ref.sum()<6 or scale<20:return
    M,k=cv.estimateAffinePartial2D(p[ref],q[ref],method=cv.RANSAC,ransacReprojThreshold=1.5)
    if M is None or k.mean()<.7:return
    pred=p@M[:,:2].T+M[:,2]
    out=[]
    for src in (p,pred):
        for i in range(16,32,4):
            dy=(src-q)[i:i+4,1][ok[i:i+4]]
            if len(dy)<2:return
            out.append(float(np.median(dy)/scale))
    return out
with open('tracks.jsonl','w') as f:
    for j,path in enumerate(sorted((root/'media').glob('*.mp4'))):
        info=json.loads((root/'extracted'/(path.stem+'.json')).read_text())
        assert hashlib.sha256(path.read_bytes()).hexdigest()==info['mp4_sha256']
        cap=cv.VideoCapture(str(path))
        fps=cap.get(cv.CAP_PROP_FPS)
        prev=None
        idx=-1
        rows=[]
        for fr in info['frames']:
            target=round(fr['t_ms']*fps/1000)
            while idx<target:
                success,img=cap.read()
                idx+=1
            if not success:
                rows.append(None)
                prev=None
                continue
            gray=cv.cvtColor(img,cv.COLOR_BGR2GRAY)
            face=det.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv.cvtColor(img,cv.COLOR_BGR2RGB))).face_landmarks
            if not face:
                rows.append(None)
                prev=None
                continue
            p=np.float32([(face[0][i].x*img.shape[1],face[0][i].y*img.shape[0]) for i in ids])
            rows.append(flow(*prev[:1],gray,prev[1]) if prev else None)
            prev=(gray,p)
        cap.release()
        print(json.dumps([path.stem,rows]),file=f,flush=True)
        if j%20==0:print(j,flush=True)
det.close()
