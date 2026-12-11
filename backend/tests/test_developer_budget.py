import json
import pytest
from app.services.developer_budget import prepare, estimate, SYSTEM

def test_explicit_file():
    req, selected, out = prepare('Modify only web/styles.css', {'web/styles.css':'body{}','web/app.js':'x'*50000,'.env':'secret'}, [], lambda p:p.startswith('.'))
    assert selected == {'web/styles.css'}
    assert list(json.loads(req)['files']) == ['web/styles.css']
    assert 'secret' not in req
    assert estimate(req)+estimate(SYSTEM)+out+300 <=7200

def test_large_file():
    with pytest.raises(ValueError): prepare('Modify only web/styles.css',{'web/styles.css':'x'*50000},[],lambda p:False)

def test_rank():
    req, selected, out = prepare('Improve frontend dashboard theme',{'api.py':'x'*50000,'web/styles.css':'body{}'},[],lambda p:False)
    assert selected == {'web/styles.css'}
