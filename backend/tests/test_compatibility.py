from app.services.compatibility import repair_pydantic

def test_repair():
    source = 'from pydantic import Field\nx = Field(..., regex="abc")\nclass Config:\n    orm_mode = True\n'
    result = repair_pydantic(source)
    assert 'pattern="abc"' in result
    assert 'from_attributes = True' in result
    compile(result, 'test.py', 'exec')
    assert repair_pydantic(result) == result

def test_unrelated():
    source = 'x = Field(regex="abc")'
    assert repair_pydantic(source) == source
