from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from datetime import datetime, timezone, timedelta
import os, sqlite3, hashlib, hmac, secrets, json, csv, io, re, time
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np
from vision import decode, encode, fingerprint, profile, similarity, read_number
from demo import sample, closeup, data as demo_data

ROOT=Path(__file__).resolve().parent
DATA=Path(os.getenv('KEYINSPECT_DATA',str(ROOT/'data'))).resolve(); DATA.mkdir(parents=True,exist_ok=True)
DB=DATA/'keyinspect.sqlite3'; EVIDENCE=DATA/'evidence'; EVIDENCE.mkdir(exist_ok=True)
SECURE=os.getenv('KEYINSPECT_SECURE_COOKIE','0')=='1'
PASS_SCORE=float(os.getenv('KEYINSPECT_PASS_SCORE','98.5')); FAIL_SCORE=float(os.getenv('KEYINSPECT_FAIL_SCORE','95.0')); OCR_MIN=float(os.getenv('KEYINSPECT_OCR_MIN','75'))
if not 0<FAIL_SCORE<PASS_SCORE<=100 or not 0<=OCR_MIN<=100: raise RuntimeError('Invalid inspection thresholds')

def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=20); c.row_factory=sqlite3.Row
    try:
        yield c; c.commit()
    finally: c.close()

def hashpw(p,s=None):
    s=s or secrets.token_hex(16); return s+'$'+hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(s),300000).hex()
def verify(p,h): return hmac.compare_digest(hashpw(p,h.split('$')[0]),h)
def tokenhash(t): return hashlib.sha256(t.encode()).hexdigest()

def sees_all(u): return u['role'] in ('admin','qhead')
def parse_bootstrap():
    raw=os.getenv('KEYINSPECT_BOOTSTRAP_USERS','').strip()
    if not raw: return []
    out=[]
    for part in raw.split(';'):
        part=part.strip()
        if not part: continue
        bits=part.split('|')
        if len(bits)!=4: raise RuntimeError('KEYINSPECT_BOOTSTRAP_USERS entries must be username|password|name|role')
        username,pw,name,role=(x.strip() for x in bits); username=username.lower()
        if role not in ('admin','qhead','operator'): raise RuntimeError('Invalid bootstrap role: '+role)
        if not re.fullmatch(r'[a-z0-9_.-]{3,40}',username) or not 1<=len(name)<=80 or not 1<=len(pw)<=256: raise RuntimeError('Invalid bootstrap user: '+username)
        out.append((username,name,role,pw))
    return out
def write_creds(pairs):
    f=DATA/'initial_credentials.txt'; f.write_text('\n'.join(f'{u}: {p}' for u,p in pairs)+'\n')
    try: os.chmod(f,0o600)
    except OSError: pass
    print(f'Initial credentials saved to {f}',flush=True)
def init():
    with db() as c:
        c.executescript('''PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,name TEXT NOT NULL,role TEXT NOT NULL,password TEXT NOT NULL,active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER,expires REAL);
        CREATE TABLE IF NOT EXISTS inspections(id TEXT PRIMARY KEY,created TEXT,operator_id INTEGER,operator_name TEXT,batch TEXT,line TEXT,status TEXT,demo INTEGER,details TEXT);
        CREATE TABLE IF NOT EXISTS masters(number TEXT PRIMARY KEY,file TEXT,approved_by TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,created TEXT,actor TEXT,action TEXT,detail TEXT);''')
        spec=parse_bootstrap()
        if spec:
            for username,name,role,pw in spec:
                if c.execute('SELECT id FROM users WHERE username=?',(username,)).fetchone():
                    c.execute('UPDATE users SET name=?,role=?,password=?,active=1 WHERE username=?',(name,role,hashpw(pw),username))
                    c.execute('DELETE FROM sessions WHERE user_id=(SELECT id FROM users WHERE username=?)',(username,))
                else:
                    c.execute('INSERT INTO users(username,name,role,password) VALUES(?,?,?,?)',(username,name,role,hashpw(pw)))
            write_creds([(u,p) for u,_,_,p in spec])
        elif c.execute('SELECT count(*) FROM users').fetchone()[0]==0:
            creds=[]
            for username,name,role in [('admin','Quality Administrator','admin'),('operator1','Operator 1','operator'),('operator2','Operator 2','operator'),('operator3','Operator 3','operator')]:
                pw=secrets.token_urlsafe(12); c.execute('INSERT INTO users(username,name,role,password) VALUES(?,?,?,?)',(username,name,role,hashpw(pw))); creds.append((username,pw))
            write_creds(creds)
@asynccontextmanager
async def life(app): init(); yield
app=FastAPI(title='KeyInspect AI',version='1.0.0',lifespan=life,docs_url=None,redoc_url=None)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
@app.middleware('http')
async def guard(req,call):
    if req.method in ('POST','PUT','DELETE','PATCH'):
        if req.headers.get('x-keyinspect')!='1': return JSONResponse({'detail':'Missing request header'},403)
        origin=req.headers.get('origin'); host=req.headers.get('host','')
        if origin and origin not in ('http://'+host,'https://'+host): return JSONResponse({'detail':'Cross-origin request denied'},403)
        try: size=int(req.headers.get('content-length','0'))
        except ValueError: return JSONResponse({'detail':'Invalid content length'},400)
        if size>48_000_000: return JSONResponse({'detail':'Request too large'},413)
    resp=await call(req); resp.headers['X-Content-Type-Options']='nosniff'; resp.headers['Referrer-Policy']='no-referrer'; resp.headers['Permissions-Policy']='camera=(self), microphone=()'; resp.headers['X-Frame-Options']='DENY'
    if req.url.path.startswith('/api'): resp.headers['Cache-Control']='no-store'
    return resp
@app.get('/')
def index(): return FileResponse(ROOT/'static/index.html')

def user(req:Request):
    t=req.cookies.get('ki_session','')
    with db() as c: r=c.execute('SELECT u.id,u.username,u.name,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>? AND u.active=1',(tokenhash(t),time.time())).fetchone()
    if not r: raise HTTPException(401,'Please sign in')
    return dict(r)
def admin(u=Depends(user)):
    if u['role']!='admin': raise HTTPException(403,'Administrator only')
    return u

def audit(c,u,a,d): c.execute('INSERT INTO audit(created,actor,action,detail) VALUES(?,?,?,?)',(now(),u['username'],a,d))
_attempts={}
@app.post('/api/login')
def login(body:dict,req:Request):
    username=str(body.get('username','')).strip().lower(); pw=str(body.get('password','')); ip=req.client.host if req.client else 'unknown'; key=(ip,username)
    ts=time.time(); _attempts[key]=[x for x in _attempts.get(key,[]) if ts-x<300]
    if len(_attempts[key])>=8: raise HTTPException(429,'Too many attempts; try again in five minutes')
    with db() as c:
        r=c.execute('SELECT * FROM users WHERE username=? AND active=1',(username,)).fetchone()
        if not r or len(pw)>256 or not verify(pw,r['password']): _attempts[key].append(ts); raise HTTPException(401,'Invalid username or password')
        t=secrets.token_urlsafe(32); c.execute('DELETE FROM sessions WHERE expires<?',(ts,)); c.execute('INSERT INTO sessions VALUES(?,?,?)',(tokenhash(t),r['id'],ts+12*3600)); audit(c,r,'LOGIN','')
    _attempts.pop(key,None); resp=JSONResponse({k:r[k] for k in ('id','username','name','role')}); resp.set_cookie('ki_session',t,httponly=True,secure=SECURE,samesite='strict',max_age=43200); return resp
@app.post('/api/logout')
def logout(req:Request,u=Depends(user)):
    with db() as c: c.execute('DELETE FROM sessions WHERE token=?',(tokenhash(req.cookies.get('ki_session','')),))
    resp=JSONResponse({'ok':True}); resp.delete_cookie('ki_session'); return resp
@app.get('/api/me')
def me(u=Depends(user)): return u
@app.post('/api/password')
def password(body:dict,u=Depends(user)):
    p=str(body.get('password','')); old=str(body.get('old',''))
    if not 10<=len(p)<=128: raise HTTPException(400,'Password must be 10–128 characters')
    with db() as c:
        r=c.execute('SELECT password FROM users WHERE id=?',(u['id'],)).fetchone()
        if not verify(old,r['password']): raise HTTPException(400,'Current password is incorrect')
        c.execute('UPDATE users SET password=? WHERE id=?',(hashpw(p),u['id'])); c.execute('DELETE FROM sessions WHERE user_id=?',(u['id'],)); audit(c,u,'PASSWORD_CHANGED','')
    return {'ok':True}
@app.get('/api/users')
def users(u=Depends(admin)):
    with db() as c: return [dict(r) for r in c.execute('SELECT id,username,name,role,active FROM users ORDER BY id')]
@app.post('/api/users')
def add_user(b:dict,u=Depends(admin)):
    username=str(b.get('username','')).strip().lower(); name=str(b.get('name','')).strip(); pw=str(b.get('password',''))
    if not re.fullmatch(r'[a-z0-9_.-]{3,40}',username) or not 1<=len(name)<=80 or not 10<=len(pw)<=128: raise HTTPException(400,'Username 3–40 characters, name required, password 10–128 characters')
    try:
        with db() as c: c.execute('INSERT INTO users(username,name,role,password) VALUES(?,?,?,?)',(username,name,'operator',hashpw(pw))); audit(c,u,'OPERATOR_CREATED',username)
    except sqlite3.IntegrityError: raise HTTPException(409,'Username already exists')
    return {'ok':True}
@app.post('/api/users/{uid}')
def update_user(uid:int,b:dict,u=Depends(admin)):
    with db() as c:
        r=c.execute('SELECT * FROM users WHERE id=? AND role="operator"',(uid,)).fetchone()
        if not r: raise HTTPException(404,'Operator not found')
        name=str(b.get('name',r['name'])).strip(); p=str(b.get('password','')); active=int(bool(b.get('active',r['active'])))
        if not 1<=len(name)<=80 or p and not 10<=len(p)<=128: raise HTTPException(400,'Invalid name or password length')
        c.execute('UPDATE users SET name=?,active=?,password=? WHERE id=?',(name,active,hashpw(p) if p else r['password'],uid))
        if p or not active:c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
        audit(c,u,'OPERATOR_UPDATED',r['username'])
    return {'ok':True}

def number(v):
    s=str(v or '').strip().upper()
    if s and not re.fullmatch(r'[A-Z0-9-]{2,24}',s): raise HTTPException(400,'Numbers must be 2–24 letters/digits/hyphens')
    return s

def image(v):
    try:return decode(v)
    except ValueError as e:raise HTTPException(400,str(e))
def image_payload(v):
    if not isinstance(v,str): return ''
    return v.split(',',1)[-1]
@app.get('/api/masters')
def masters(u=Depends(admin)):
    with db() as c:return [dict(r) for r in c.execute('SELECT number,approved_by,created FROM masters ORDER BY created DESC')]
@app.post('/api/masters')
def master(b:dict,u=Depends(admin)):
    n=number(b.get('number')); a=image(b.get('image'))
    if not n or not b.get('approved'):raise HTTPException(400,'Number and physical approval confirmation required')
    m,q=profile(a)
    if m is None:raise HTTPException(400,q['reason'])
    ident=secrets.token_hex(12)+'.png'; cv2.imwrite(str(EVIDENCE/ident),m)
    with db() as c:
        c.execute('INSERT INTO masters VALUES(?,?,?,?) ON CONFLICT(number) DO UPDATE SET file=excluded.file,approved_by=excluded.approved_by,created=excluded.created',(n,ident,u['name'],now()));audit(c,u,'MASTER_APPROVED',n)
    return {'ok':True}
@app.get('/api/demo/{case}')
def demo(case:str,u=Depends(user)):
    if case not in ('pass','profile','number','missing'):raise HTTPException(404,'Unknown sample')
    slots={}
    for i,k in enumerate(('lock','key1','key2','key3')):
        if case=='missing' and k=='key3':slots[k]={'missing':True};continue
        n='76422' if case=='number' and k=='key3' else '76421'; a=sample('lock' if k=='lock' else 'key',case=='profile' and k=='key3',n,i); slots[k]={'image':demo_data(a),'number_image':demo_data(closeup(n)),'number':'','missing':False}
    return {'slots':slots,'case':case}

def save_evidence(ident,k,a):
    name=f'{ident}-{k}.jpg'; (EVIDENCE/name).write_bytes(encode(a));return name

def analyze(b,u):
    slots=b.get('slots',{}); demo=bool(b.get('demo')); ident=secrets.token_hex(10); info={}; masks={}; photos={}; hashes=[]; fails=[]; reviews=[]
    if not isinstance(slots,dict):raise HTTPException(400,'Invalid slots')
    for k in ('lock','key1','key2','key3'):
        s=slots.get(k,{})
        if not isinstance(s,dict):raise HTTPException(400,'Invalid capture')
        if s.get('missing'):
            fails.append(k+' marked missing');info[k]={'missing':True};continue
        if not s.get('image'):
            reviews.append(k+' not captured');info[k]={'missing':False,'captured':False};continue
        a=image(s['image']); ph=fingerprint(a)
        if ph in hashes:reviews.append('Duplicate photo detected: '+k)
        hashes.append(ph); photos[k]=a
        src=s.get('number_image')
        if src and image_payload(src)==image_payload(s.get('image')): close=a
        else: close=image(src) if src else a
        if src: photos[k+'-number']=close
        manual=number(s.get('number')); info[k]={'captured':True,'missing':False,'manual':manual,'ocr_pending':True}
        if k!='lock':
            m,q=profile(a);info[k]['quality']=q
            if m is None:reviews.append(k+': '+q['reason'])
            else:masks[k]=m
        info[k]['_close']=close
    # Parallel OCR, on actual image pixels.
    ks=[k for k in info if '_close' in info[k]]
    with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(read_number,[info[k].pop('_close') for k in ks]))
    for k,o in zip(ks,results):
        d=info[k]; d.pop('ocr_pending',None);d['ocr']=o; d['number']=d['manual'] or o['number'];d['source']='manual' if d['manual'] else 'ocr'
        if d['manual'] and (d['manual']!=o['number'] or o['confidence']<OCR_MIN):reviews.append(k+': manual number requires QA review')
        elif not o['number'] or o['confidence']<OCR_MIN:reviews.append(k+': OCR unclear')
    ln=info['lock'].get('number',''); nr=[]
    for k in ('key1','key2','key3'):
        kn=info[k].get('number',''); state='REVIEW'
        if ln and kn:
            state='MATCH' if ln==kn else 'MISMATCH'
            if state=='MISMATCH':
                # A conflict between uncertain numbers is a review, never an automatic confirmed mismatch.
                credible=all(info[x].get('ocr',{}).get('confidence',0)>=OCR_MIN and (not info[x].get('manual') or info[x]['manual']==info[x]['ocr']['number']) for x in ('lock',k))
                (fails if credible else reviews).append(k+' number differs from lock')
        nr.append({'key':k,'state':state})
    comparisons=[]
    def compare(a,b,label):
        if a is None or b is None: comparisons.append({'pair':label,'score':None,'state':'REVIEW'});return
        score=similarity(a,b); state='MATCH' if score>=PASS_SCORE else 'MISMATCH' if score<FAIL_SCORE else 'REVIEW'
        comparisons.append({'pair':label,'score':score,'state':state})
        if state=='MISMATCH':fails.append(label+' visible profile mismatch')
        elif state=='REVIEW':reviews.append(label+' borderline profile similarity')
    for a,bk in (('key1','key2'),('key1','key3'),('key2','key3')):compare(masks.get(a),masks.get(bk),a+' / '+bk)
    master_info=None; ref=None
    if demo and ln=='76421':ref,_=profile(sample());master_info={'number':ln,'approved_by':'Synthetic demo only','created':'DEMO'}
    elif ln:
        with db() as c: r=c.execute('SELECT * FROM masters WHERE number=?',(ln,)).fetchone()
        if r: ref=cv2.imread(str(EVIDENCE/r['file']),cv2.IMREAD_GRAYSCALE);master_info={k:r[k] for k in ('number','approved_by','created')}
    if ref is None:reviews.append('No approved master reference for the lock number')
    else:
        for k in ('key1','key2','key3'):compare(masks.get(k),ref,k+' / master')
    functional=str(b.get('functional','not_tested'))
    if functional not in ('not_tested','pass','fail'):raise HTTPException(400,'Invalid functional status')
    if functional=='fail':fails.append('Operator reported functional test failure')
    # PASS means visual checks only. Functional test is a separate operator assertion.
    status='FAIL' if fails else 'REVIEW' if reviews else 'PASS'
    batch=str(b.get('batch','')).strip()[:100]; line=str(b.get('line','')).strip()[:80]
    if not batch:raise HTTPException(400,'Batch or lot ID is required')
    created=now(); details={'slots':info,'number_checks':nr,'comparisons':comparisons,'master':master_info,'fail_reasons':fails,'review_reasons':reviews,'functional':functional,'thresholds':{'pass':PASS_SCORE,'fail':FAIL_SCORE,'ocr':OCR_MIN},'evidence':{},'version':'1.0.0'}
    # Store originals privately for traceability; no public evidence folder or geometry exports.
    for k,a in photos.items():details['evidence'][k]=save_evidence(ident,k,a)
    row={'id':ident,'created':created,'operator_id':u['id'],'operator_name':u['name'],'batch':batch,'line':line,'status':status,'demo':int(demo),'details':details}
    with db() as c:
        c.execute('INSERT INTO inspections VALUES(?,?,?,?,?,?,?,?,?)',(ident,created,u['id'],u['name'],batch,line,status,int(demo),json.dumps(details)));audit(c,u,'INSPECTION',ident+' '+status)
    return row
@app.post('/api/inspect')
def inspect(b:dict,u=Depends(user)):return analyze(b,u)

def unpack(r):
    d=dict(r);d['details']=json.loads(d['details']);return d
@app.get('/api/history')
def history(demo:int=0,u=Depends(user)):
    with db() as c:
        q='SELECT * FROM inspections WHERE demo=?';p=[int(bool(demo))]
        if not sees_all(u):q+=' AND operator_id=?';p.append(u['id'])
        return [unpack(r) for r in c.execute(q+' ORDER BY created DESC LIMIT 1000',p)]
def getrow(ident,u):
    with db() as c:r=c.execute('SELECT * FROM inspections WHERE id=?',(ident,)).fetchone()
    if not r or (not sees_all(u) and r['operator_id']!=u['id']):raise HTTPException(404,'Inspection not found')
    return unpack(r)
@app.get('/api/inspection/{ident}')
def detail(ident:str,u=Depends(user)):return getrow(ident,u)
@app.get('/api/evidence/{ident}/{slot}')
def evidence(ident:str,slot:str,u=Depends(user)):
    r=getrow(ident,u);name=r['details']['evidence'].get(slot)
    if not name:raise HTTPException(404,'Evidence not found')
    return FileResponse(EVIDENCE/name,media_type='image/jpeg')
@app.get('/api/report.csv')
def report(demo:int=0,u=Depends(user)):
    rows=history(demo,u);out=io.StringIO();w=csv.writer(out);w.writerow(['Inspection ID','UTC time','Operator','Batch','Line','Visual decision','Lock number','Key 1','Key 2','Key 3','Functional test','Fail reasons','Review reasons','Demo'])
    def safe(v):
        s=str(v or '');return "'"+s if s.lstrip().startswith(('=','+','-','@','\t','\r')) else s
    for r in rows:
        d=r['details'];w.writerow([safe(x) for x in [r['id'],r['created'],r['operator_name'],r['batch'],r['line'],r['status'],*[d['slots'].get(k,{}).get('number','') for k in ('lock','key1','key2','key3')],d['functional'],'; '.join(d['fail_reasons']),'; '.join(d['review_reasons']),r['demo']]])
    return StreamingResponse(iter(['\ufeff'+out.getvalue()]),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename=keyinspect-report.csv'})
@app.get('/api/health')
def health(u=Depends(user)):
    import shutil
    return {'ocr':bool(shutil.which('tesseract')),'pass_score':PASS_SCORE,'fail_score':FAIL_SCORE,'ocr_min':OCR_MIN,'version':'1.0.0'}
