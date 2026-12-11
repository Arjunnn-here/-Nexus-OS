import pytest
from app.services.repair import candidate
from app.security import ValidationError


def test_candidate_preserves_tests():
    files={'main.py':'x=1','tests/test_main.py':'assert True'}
    assert candidate(files,[{'path':'main.py','content':'x=2'}]) == {'main.py':'x=2','tests/test_main.py':'assert True'}
    with pytest.raises(ValidationError):
        candidate(files,[{'path':'tests/test_main.py','content':'assert True'}])


def test_candidate_rejects_new_files():
    with pytest.raises(ValidationError):
        candidate({'main.py':'x=1'},[{'path':'new.py','content':'x=2'}])
