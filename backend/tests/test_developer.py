import pytest
from app.routers.developer import candidate
from app.security import ValidationError

def test_edit_and_add():
    base={'app.py':'x=1','tests/test_app.py':'assert True'}
    result=candidate(base,{'files':[{'path':'app.py','content':'x=2'},{'path':'web/index.html','content':'<h1>Hi</h1>'}]})
    assert result['app.py']=='x=2' and result['tests/test_app.py']==base['tests/test_app.py'] and base['app.py']=='x=1'

@pytest.mark.parametrize('path',['../escape.py','tests/test_app.py','.env','conftest.py','package.json'])
def test_protected(path):
    with pytest.raises(ValidationError): candidate({'app.py':'x=1'},{'files':[{'path':path,'content':'x=2'}]})

def test_invalid_syntax():
    with pytest.raises(ValidationError): candidate({'app.py':'x=1'},{'files':[{'path':'app.py','content':'def :'}]})

def test_noop():
    with pytest.raises(ValidationError): candidate({'app.py':'x=1'},{'files':[{'path':'app.py','content':'x=1'}]})
