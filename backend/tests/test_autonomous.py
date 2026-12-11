from app.services import autonomous as a
from app.routers.developer import candidate, protected
from app.security import ValidationError
import pytest

def test_css_raw(monkeypatch):
    monkeypatch.setattr(a.llm,'chat',lambda *args,**kw:'body { color: blue; }')
    result=a.css_append('Improve design','web/a.css','body { color: red; }')
    assert 'color: blue' in result['files'][0]['content']

def test_css_reject(monkeypatch):
    monkeypatch.setattr(a.llm,'chat',lambda *args,**kw:'@import url("https://example.com"); body {}')
    with pytest.raises(ValidationError): a.css_append('Improve','a.css','body {}')

def test_plan_scope(monkeypatch):
    monkeypatch.setattr(a,'save',lambda *args:None)
    j=a.create('p',{'web/a.css':'body {}','api/__init__.py':'','web/index.html':'<h1>Hi</h1>'},'Modify only web/a.css',protected)
    assert j['tasks']==['web/a.css']

def test_step_checkpoint(monkeypatch):
    monkeypatch.setattr(a,'save',lambda *args:None)
    monkeypatch.setattr(a.llm,'chat',lambda *args,**kw:'body { color: blue; }')
    base={'web/a.css':'body {}'}
    j={'base':base,'draft':dict(base),'tasks':['web/a.css'],'index':0,'error':'','instruction':'Improve style'}
    assert a.advance('p',j,candidate,protected)['index']==1
    assert base['web/a.css']=='body {}'

def test_step_failure(monkeypatch):
    monkeypatch.setattr(a,'save',lambda *args:None)
    def fail(*args,**kw): raise a.llm.LLMError('quota')
    monkeypatch.setattr(a.llm,'chat',fail)
    base={'web/a.css':'body {}'}
    j={'base':base,'draft':dict(base),'tasks':['web/a.css'],'index':0,'error':'','instruction':'Improve style'}
    assert a.advance('p',j,candidate,protected)['error']=='quota'
    assert j['index']==0 and j['draft']==base
