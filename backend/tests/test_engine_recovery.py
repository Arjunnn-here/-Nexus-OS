import pytest
from app.routers.developer import candidate
from app.security import ValidationError
from app.services import llm
from app.services.developer_budget import prepare

def test_targeted_edit():
    assert candidate({'a.css':'body {color:red}'},{'files':[{'path':'a.css','edits':[{'old':'red','new':'blue'}]}]})['a.css']=='body {color:blue}'

def test_ambiguous():
    with pytest.raises(ValidationError): candidate({'a.css':'red red'},{'files':[{'path':'a.css','edits':[{'old':'red','new':'blue'}]}]})

def test_scope():
    _, paths, _ = prepare('Improve dashboard',{'api/__init__.py':'','web/index.html':'<h1>Hi</h1>'},[],lambda p:False)
    assert paths == {'web/index.html'}

@pytest.mark.parametrize('first',[{'choices':[{'finish_reason':'length','message':{'content':'{"a":'}}]}, {'choices':[{'finish_reason':'stop','message':{'content':'bad json'}}]}])
def test_retry(monkeypatch,first):
    from types import SimpleNamespace
    monkeypatch.setattr(llm,'settings',SimpleNamespace(llm_configured=True,llm_model='test',llm_timeout=1))
    responses=iter([first,{'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]}])
    monkeypatch.setattr(llm,'_post',lambda *a:next(responses))
    assert llm.chat_json('system','user')=={'ok':True}
