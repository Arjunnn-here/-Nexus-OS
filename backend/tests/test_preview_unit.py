from app.services import preview

def test_preview_wrapper_compiles():
    compile(preview.WRAPPER, 'wrapper.py', 'exec')
    compile(preview.RELAY, 'relay.py', 'exec')

def test_preview_idle_status():
    assert preview.status('nonexistent-unit-test') == {'running': False, 'url': None, 'logs': ''}
