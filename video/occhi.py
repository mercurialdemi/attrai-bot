"""Pulizia occhi dello scheletro nei video (prova del 01/12): orbite sempre vuote, fotogramma per fotogramma.
Per lo Studio Video; per ora non usato dal bot."""
import cv2,numpy as np
from scipy import ndimage as nd
def _bone(im):
    b,g,r=[im[...,i].astype(int) for i in range(3)]
    s=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)[...,1]
    m=((r>140)&(g>110)&(b>70)&(r-b<120)&(s<140)).astype(np.uint8)
    return cv2.morphologyEx(m,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
def skull(im):
    bone=_bone(im); n,lab,st,cen=cv2.connectedComponentsWithStats(bone)
    c=[i for i in range(1,n) if st[i,4]>0.004*im.size/3 and cen[i][1]<im.shape[0]*0.5]
    if not c: return None
    k=max(c,key=lambda i:st[i,4])
    pts=cv2.findNonZero((lab==k).astype(np.uint8)); hull=np.zeros(bone.shape,np.uint8)
    cv2.fillConvexPoly(hull,cv2.convexHull(pts),1)
    return st[k,:4],hull
def pulisci(im,dbg=False):
    r=skull(im)
    if r is None: return im,0
    (x,y,w,h),hull=r
    v=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)[...,2]
    zona=np.zeros_like(hull); zona[y:y+int(h*0.6),x:x+w]=1; zona&=hull
    dark=(v<90)&(zona>0)
    holes=nd.binary_fill_holes(dark)&~dark&(zona>0)
    n,lab,st,_=cv2.connectedComponentsWithStats(holes.astype(np.uint8))
    eye=np.zeros(holes.shape,bool)
    for i in range(1,n):
        a=st[i,4]
        comp=lab==i
        # un occhio vero ha il bianco: almeno il 15% dei suoi pixel chiaro e poco colorato
        bianco=((v[comp]>140)&(cv2.cvtColor(im,cv2.COLOR_BGR2HSV)[...,1][comp]<110)).mean() if a else 0
        if (w*h)*0.0008<a<(w*h)*0.04 and bianco>0.15: eye|=comp
    # tutto l'occhio: ellisse attorno a ogni pezzo trovato (bianco + iride + parte non chiusa), ma mai sull'osso
    bm=_bone(im); nb,lb,sb,_=cv2.connectedComponentsWithStats(bm)
    bone=np.isin(lb,[i for i in range(1,nb) if sb[i,4]>(w*h)*0.03])   # solo l'osso vero, non il bianco dell'occhio
    tot=np.zeros(eye.shape,np.uint8)
    for i in range(1,n):
        if not ((lab==i)&eye).any(): continue  # solo i pezzi già riconosciuti come occhio
        pts=cv2.findNonZero((lab==i).astype(np.uint8))
        if len(pts)>=5:
            (cx,cy),(a,b),ang=cv2.fitEllipse(pts)
            cv2.ellipse(tot,((cx,cy),(max(a,b*0.6)*1.5,max(b,a*0.6)*1.5),ang),1,-1)
        else:
            tot[lab==i]=1
    eye=((tot>0)&~bone&(hull>0))|eye
    if eye.any():   # allarga dentro l'orbita (mai sull'osso) per prendere anche i bordi dell'occhio rimasti fuori
        kk=max(3,int(w*0.06))|1
        eye=(cv2.dilate(eye.astype(np.uint8),cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(kk,kk)))>0)&~bone&(zona>0)
        # riflessi e angoli bianchi rimasti vicino all'occhio
        k2=max(5,int(w*0.14))|1
        vicino=cv2.dilate(eye.astype(np.uint8),cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k2,k2)))>0
        sat=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)[...,1]
        chiaro=(v>140)&(sat<75)&~bone&(zona>0)&vicino
        nc,lc,sc,_=cv2.connectedComponentsWithStats(chiaro.astype(np.uint8))
        for i in range(1,nc):
            if sc[i,4]<(w*h)*0.01: eye|=cv2.dilate((lc==i).astype(np.uint8),np.ones((3,3),np.uint8))>0
        # pezzetti di occhio staccati (es. angolo rosa): piccoli, chiari e che non toccano l'osso
        resto=(v>95)&~bone&(zona>0)&vicino&~eye
        nr,lr,sr,_=cv2.connectedComponentsWithStats(resto.astype(np.uint8))
        for i in range(1,nr):
            if sr[i,4]<(w*h)*0.004:
                c=cv2.dilate((lr==i).astype(np.uint8),np.ones((7,7),np.uint8))>0
                if not (c&bone).any(): eye|=c
    nn=int(eye.sum())
    if dbg:
        d=im.copy(); d[eye]=(0,255,0); return d,nn
    if nn:
        mm=cv2.dilate(eye.astype(np.uint8)*255,np.ones((5,5),np.uint8))
        mm=cv2.GaussianBlur(mm,(0,0),1.6).astype(np.float32)[...,None]/255
        ring=cv2.dilate(mm[...,0],np.ones((9,9)))>0.05
        col=np.median(im[ring&dark],axis=0) if (ring&dark).any() else np.array([12,10,10])
        im[:]=(im*(1-mm)+col*mm).clip(0,255).astype(np.uint8)
    return im,nn
if __name__=='__main__':
    import sys
    im=cv2.imread(sys.argv[1]); d,n=pulisci(im.copy(),True); print(n)
    o,_=pulisci(im.copy())
    cv2.imwrite(sys.argv[2]+'.png',np.hstack([im[180:480,220:480],d[180:480,220:480],o[180:480,220:480]]))
