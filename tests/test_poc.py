import os,tempfile,pathlib
os.environ['KEYINSPECT_DATA']=tempfile.mkdtemp(prefix='keyinspect-test-')
from fastapi.testclient import TestClient
from app import app,DATA
from vision import profile, similarity
from demo import sample, data
H={'X-KeyInspect':'1'}
def test_vision():
    a,q=profile(sample());b,_=profile(sample());c,_=profile(sample(bad=True));assert q['ok'];assert similarity(a,b)==100;assert similarity(a,c)<95

def test_workflow():
    with TestClient(app) as c:
        creds=dict(x.split(': ',1) for x in (DATA/'initial_credentials.txt').read_text().splitlines())
        assert c.get('/api/history').status_code==401
        assert c.post('/api/login',json={'username':'operator1','password':creds['operator1']},headers=H).status_code==200
        assert c.get('/api/users').status_code==403
        ids=[]
        for case,expected in [('pass','PASS'),('profile','FAIL'),('number','FAIL'),('missing','FAIL')]:
            s=c.get('/api/demo/'+case).json()['slots']; r=c.post('/api/inspect',headers=H,json={'slots':s,'batch':'TEST-'+case,'demo':True}); assert r.status_code==200,r.text; j=r.json(); print(case,j['status'],j['details']['fail_reasons'],j['details']['review_reasons']);assert j['status']==expected;ids.append(j['id']);assert j['operator_name']=='Operator 1'
        assert len(c.get('/api/history?demo=1').json())==4
        assert c.get('/api/history').json()==[]
        assert c.get('/api/evidence/'+ids[0]+'/key1').status_code==200
        assert 'TEST-pass' in c.get('/api/report.csv?demo=1').text
        c.post('/api/logout',json={},headers=H)
        c.post('/api/login',json={'username':'operator2','password':creds['operator2']},headers=H)
        assert c.get('/api/inspection/'+ids[0]).status_code==404
        c.post('/api/logout',json={},headers=H)
        c.post('/api/login',json={'username':'admin','password':creds['admin']},headers=H)
        assert len(c.get('/api/history?demo=1').json())==4
        s=c.get('/api/demo/pass').json()['slots']
        r=c.post('/api/inspect',headers=H,json={'slots':s,'batch':'TEST-no-master','demo':False});assert r.json()['status']=='REVIEW'
        assert c.post('/api/masters',headers=H,json={'number':'76421','image':data(sample()),'approved':True}).status_code==200
        r=c.post('/api/inspect',headers=H,json={'slots':s,'batch':'TEST-master','demo':False});assert r.json()['status']=='PASS',r.text
        assert c.post('/api/users',headers=H,json={'username':'newoperator','name':'New Operator','password':'temporary12345'}).status_code==200
