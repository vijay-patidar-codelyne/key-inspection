"""Controlled 2-D visual comparison; not a key decoder or a functional lock test."""
import os
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
import base64, io, re, shutil, hashlib, threading
from collections import OrderedDict
from concurrent.futures import Future
import cv2
import numpy as np
from PIL import Image, ImageOps
import pytesseract

Image.MAX_IMAGE_PIXELS = 24_000_000
MAX_IMAGE = 5_000_000

def decode(data):
    if not isinstance(data,str) or len(data)>MAX_IMAGE*2: raise ValueError('Image exceeds 5 MB limit')
    try:
        raw=base64.b64decode(data.split(',',1)[-1],validate=True)
        if len(raw)>MAX_IMAGE: raise ValueError('Image exceeds 5 MB limit')
        with Image.open(io.BytesIO(raw)) as im:
            if im.width*im.height>24_000_000: raise ValueError('Image too large')
            im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((2400,2400))
            arr=cv2.cvtColor(np.array(im),cv2.COLOR_RGB2BGR)
        if min(arr.shape[:2])<160: raise ValueError('Image is too small (minimum 160 px)')
        return arr
    except Exception as e: raise ValueError('Invalid or unsupported image: '+str(e)) from e

def encode(a):
    ok,b=cv2.imencode('.jpg',a,[cv2.IMWRITE_JPEG_QUALITY,92]); return b.tobytes()

def fingerprint(a): return hashlib.sha256(a.tobytes()).hexdigest()

_cache_lock=threading.Lock()
_ocr_cache=OrderedDict(); _profile_cache=OrderedDict()
_ocr_flight={}; _profile_flight={}
_TESS_VER=None
_OCR_ALGO=('psm11','whitelist-AZ09-','clahe-2.0-8x8','upscale2-if-width-lt-1000','otsu','timeout-6','ambiguity-65-8')
def _tess_version():
    global _TESS_VER
    if _TESS_VER is None:
        try: _TESS_VER=str(pytesseract.get_tesseract_version())
        except Exception: _TESS_VER='unknown'
    return _TESS_VER
def _lookup(cache,key):
    if key not in cache: return None
    cache.move_to_end(key); return cache[key]
def _store(cache,key,value,limit):
    cache[key]=value; cache.move_to_end(key)
    while len(cache)>limit: cache.popitem(last=False)
def _cached(cache,flight,key,limit,compute,copy,cacheable):
    # One computation per distinct photo. Waiters share that result; a new photo still runs the full algorithm.
    with _cache_lock:
        hit=_lookup(cache,key)
        if hit is not None: return copy(hit)
        fut=flight.get(key)
        if fut is None:
            fut=Future(); flight[key]=fut; owner=True
        else: owner=False
    if not owner: return copy(fut.result())
    try: value=compute()
    except BaseException as exc:
        fut.set_exception(exc)
        with _cache_lock:
            if flight.get(key) is fut: flight.pop(key,None)
        raise
    with _cache_lock:
        if cacheable(value): _store(cache,key,value,limit)
        if flight.get(key) is fut: flight.pop(key,None)
    fut.set_result(value); return copy(value)
def _copy_profile(pair):
    mask,quality=pair
    return (None if mask is None else mask.copy(), dict(quality))
def profile(a):
    digest=hashlib.sha256(a.tobytes()).hexdigest()
    return _cached(_profile_cache,_profile_flight,('profile.v1',digest),32,lambda: _profile(a),_copy_profile,lambda v: True)
def _profile(a):
    # Bright metal against matte dark background. The largest object must be centered and isolated.
    g=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY)
    h,w=g.shape
    blur=round(float(cv2.Laplacian(g,cv2.CV_64F).var()),1)
    smooth=cv2.GaussianBlur(g,(3,3),0)
    _,bw=cv2.threshold(smooth,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
    bw=cv2.morphologyEx(bw,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    contours,_=cv2.findContours(bw,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    if not contours: return None,{'ok':False,'reason':'No isolated bright object found','blur':blur}
    contours=sorted(contours,key=cv2.contourArea,reverse=True); c=contours[0]
    x,y,bw_,bh=cv2.boundingRect(c); area=cv2.contourArea(c)/(h*w)
    issues=[]
    if x<4 or y<4 or x+bw_>w-4 or y+bh>h-4: issues.append('Object touches frame edge')
    if not .035<area<.7 or bw_<220 or bw_/max(bh,1)<1.25: issues.append('Place one horizontal key, head left, filling the guide')
    if len(contours)>1 and cv2.contourArea(contours[1])>cv2.contourArea(c)*.12: issues.append('Multiple bright objects or reflections')
    if blur<12: issues.append('Image appears blurred')
    if issues: return None,{'ok':False,'reason':'; '.join(issues),'blur':blur}
    mask=np.zeros_like(g); cv2.drawContours(mask,[c],-1,255,-1)
    crop=mask[y:y+bh,x:x+bw_]; nh=max(1,round(bh*600/bw_))
    if nh>480: return None,{'ok':False,'reason':'Key is not horizontal','blur':blur}
    normalized=cv2.resize(crop,(600,nh),interpolation=cv2.INTER_NEAREST)
    canvas=np.zeros((480,600),np.uint8); top=(480-nh)//2; canvas[top:top+nh]=normalized
    return canvas,{'ok':True,'reason':'Isolated 2-D silhouette','blur':blur,'aspect':round(bw_/bh,4),'width_px':bw_}

def similarity(m1,m2):
    # Compare blade region and whole object separately, no bitting extraction or key geometry export.
    def iou(a,b):
        a=a>0;b=b>0; union=np.count_nonzero(a|b)
        return np.count_nonzero(a&b)/union if union else 0.
    return round(100*min(iou(m1,m2),iou(m1[:,240:],m2[:,240:])),2)

def read_number(a):
    if not shutil.which('tesseract') and pytesseract.pytesseract.tesseract_cmd=='tesseract': return {'number':'','confidence':0,'reason':'Tesseract OCR is not installed'}
    digest=hashlib.sha256(a.tobytes()).hexdigest()
    key=(digest,_tess_version(),_OCR_ALGO)
    stable=lambda v: v.get('reason') not in ('OCR unavailable or timed out','Tesseract OCR is not installed')
    return _cached(_ocr_cache,_ocr_flight,key,64,lambda: _read_number(a),dict,stable)
def _read_number(a):
    g=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY); g=cv2.createCLAHE(2.0,(8,8)).apply(g)
    if g.shape[1]<1000: g=cv2.resize(g,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
    candidates=[]
    try:
        for img in (g,cv2.threshold(g,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]):
            d=pytesseract.image_to_data(img,config='--psm 11 -c tessedit_char_whitelist=0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-',output_type=pytesseract.Output.DICT,timeout=6)
            for t,c in zip(d['text'],d['conf']):
                t=str(t).strip().upper(); c=float(c)
                if re.fullmatch(r'[A-Z0-9-]{2,24}',t) and any(ch.isdigit() for ch in t) and c>=0: candidates.append((t,c))
        if not candidates: return {'number':'','confidence':0,'reason':'No readable number; use a close-up'}
        candidates.sort(key=lambda x:x[1],reverse=True); t,c=candidates[0]
        if any(other!=t and conf>=max(65,c-8) for other,conf in candidates): return {'number':'','confidence':0,'reason':'Ambiguous OCR; take a number-only close-up'}
        return {'number':t,'confidence':round(c,1),'reason':'OCR candidate; verify against marking'}
    except Exception as e: return {'number':'','confidence':0,'reason':'OCR unavailable or timed out'}
