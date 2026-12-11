"""Bounded, review-first AI source editing. No host execution or automatic application."""
import ast
import difflib
import json
import secrets
import threading
import time
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from .. import db, repository
from ..config import ROOT_DIR
from ..security import normalise_path, validate_content, ValidationError, ConflictError, detect_language
from ..services import llm, analyzer, testing, developer_budget
from ..services.sandbox import sandbox

router = APIRouter()
_lock = threading.Lock()
_pending = {}
_generation = threading.BoundedSemaphore(1)

class Instruction(BaseModel):
    instruction: str = Field(min_length=8, max_length=4000)
class Approval(BaseModel):
    token: str = Field(min_length=20, max_length=100)

def protected(path):
    parts = path.lower().split('/')
    name = parts[-1]
    return ('tests' in parts or name.startswith(('test_', '.env', 'pytest', 'conftest', '_nexus')) or name.endswith(('_test.py', '.pem', '.key')) or name in {'pyproject.toml','setup.cfg','setup.py','tox.ini','requirements.txt','package.json','package-lock.json','dockerfile','makefile','sitecustomize.py','usercustomize.py'} or any(p.startswith('.') for p in parts))

def candidate(base, response):
    entries = response.get('files')
    if not isinstance(entries, list) or not 1 <= len(entries) <= 12:
        raise ValidationError('Expected 1–12 complete changed files.')
    result = dict(base); seen = set()
    for entry in entries:
        if not isinstance(entry, dict): raise ValidationError('Invalid file entry.')
        path = normalise_path(entry.get('path'))
        if protected(path) or path in seen: raise ValidationError('Protected or duplicate path: '+path)
        seen.add(path)
        if 'edits' in entry:
            edits = entry['edits']
            if path not in base or 'content' in entry or not isinstance(edits,list) or not 1 <= len(edits) <= 30:
                raise ValidationError('Invalid targeted edits: '+path)
            content = base[path]
            for edit in edits:
                if not isinstance(edit,dict): raise ValidationError('Invalid edit.')
                old, new = edit.get('old'), edit.get('new')
                if not isinstance(old,str) or not old or not isinstance(new,str) or content.count(old)!=1:
                    raise ValidationError('Edit anchor missing or ambiguous: '+path)
                content = content.replace(old,new,1)
            content = validate_content(content)
        else:
            content = validate_content(entry.get('content'))
        if path.endswith('.py'):
            try: ast.parse(content)
            except SyntaxError: raise ValidationError('Invalid Python syntax: '+path) from None
        if path.endswith('.json'):
            try: json.loads(content)
            except ValueError: raise ValidationError('Invalid JSON: '+path) from None
        result[path] = content
    if len(result)>400 or result == base: raise ValidationError('No changes or project file limit exceeded.')
    return result

@router.get('/developer', include_in_schema=False)
def studio_home():
    return FileResponse(ROOT_DIR/'frontend'/'dist'/'developer.html', headers={'Cache-Control':'no-store'})

@router.get('/developer/{project_id}' , include_in_schema=False)
def page(project_id: str):
    repository.get_project(project_id)
    return FileResponse(ROOT_DIR/'frontend'/'dist'/'developer.html', headers={'Cache-Control':'no-store'})

@router.post('/api/projects/{project_id}/developer/propose')
def propose(project_id: str, payload: Instruction):
    repository.get_project(project_id)
    if not _generation.acquire(blocking=False): raise ConflictError('Another developer request is running.')
    try:
        base = repository.files_map(project_id)
        if not base: raise ValidationError('Project is empty.')
        findings = analyzer.analyze_project(base)
        try:
            request, selected, output_budget = developer_budget.prepare(payload.instruction, base, [{'path':i.file_path,'rule':i.rule,'message':i.message} for i in findings], protected)
        except ValueError as exc: raise ValidationError(str(exc)) from None
        try:
            answer = llm.chat_json(developer_budget.SYSTEM, request, max_tokens=output_budget)
        except llm.LLMError as exc: raise HTTPException(502,str(exc)) from None
        entries = answer.get('files')
        if isinstance(entries,list) and any(isinstance(e,dict) and e.get('path') in base and e.get('path') not in selected for e in entries):
            raise ValidationError('AI attempted to edit an unselected file. Request that file explicitly.')
        if 'only' in payload.instruction.lower() and isinstance(entries,list) and any(isinstance(e,dict) and e.get('path') not in selected for e in entries):
            raise ValidationError('AI attempted to edit outside the requested scope.')
        updated = candidate(base,answer)
        return publish(project_id, base, updated, str(answer.get("summary", "Proposed edits")))
    finally: _generation.release()

def lookup(project_id, token):
    item=_pending.get(token)
    if not item or item['project']!=project_id or item['expires']<time.monotonic(): raise ConflictError('Proposal expired. Generate again.')
    return item

@router.post('/api/projects/{project_id}/developer/validate')
def validate(project_id: str, payload: Approval):
    with _lock:
        item=lookup(project_id,payload.token)
        if repository.files_map(project_id)!=item['base']: raise ConflictError('Project changed; regenerate proposal.')
        if sandbox.status()['configured_mode']!='docker' or sandbox.status()['tier']!='docker': raise ConflictError('Developer validation requires explicit Docker mode.')
        result=testing.run_tests(project_id,item['updated'])
        item['validated']=result['status']=='passed' and result['passed']>0 and result['isolation'].startswith('container')
        return result

@router.post('/api/projects/{project_id}/developer/apply')
def apply(project_id: str, payload: Approval):
    with _lock:
        item=lookup(project_id,payload.token)
        if not item['validated']: raise ConflictError('Passing Docker tests required before applying.')
        base=item['base']; updated=item['updated']; findings=analyzer.analyze_project(updated)
        if analyzer.compute_health(findings)<analyzer.compute_health(analyzer.analyze_project(base)): raise ConflictError('Static health regressed; revise the proposal.')
        with db.tx() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current={r['path']:r['content'] for r in conn.execute('SELECT path,content FROM files WHERE project_id=?',(project_id,))}
            if current!=base: raise ConflictError('Project changed; regenerate proposal.')
            if conn.execute('SELECT COUNT(*) FROM snapshots WHERE project_id=?',(project_id,)).fetchone()[0]>=50: raise ConflictError('Snapshot limit reached.')
            stamp=db.now(); sid=db.new_id('snap_')
            snapshot=json.dumps({'files':[{'path':p,'content':c} for p,c in base.items()],'tasks':repository.tasks(project_id),'captured_at':stamp})
            conn.execute('INSERT INTO snapshots (id,project_id,label,message,kind,files_count,lines_count,payload,created_at) VALUES (?,?,?,?,?,?,?,?,?)',(sid,project_id,'Before AI developer edit','Automatic recovery point','manual',len(base),sum(c.count('\n')+1 for c in base.values()),snapshot,stamp))
            for p,c in updated.items():
                if base.get(p)==c: continue
                conn.execute('INSERT INTO files (id,project_id,path,content,language,updated_at) VALUES (?,?,?,?,?,?) ON CONFLICT(project_id,path) DO UPDATE SET content=excluded.content,language=excluded.language,updated_at=excluded.updated_at',(db.new_id('file_'),project_id,p,c,detect_language(p),stamp))
            conn.execute('DELETE FROM issues WHERE project_id=?',(project_id,))
            for issue in findings: repository.store_issue(conn,project_id,issue)
            conn.execute("UPDATE proposals SET status='stale' WHERE project_id=? AND status='proposed'",(project_id,))
            conn.execute('UPDATE projects SET health=?,updated_at=? WHERE id=?',(analyzer.compute_health(findings),stamp,project_id))
        del _pending[payload.token]
        return {'applied':True,'snapshot_id':sid,'health':analyzer.compute_health(findings)}


def publish(project_id, base, updated, summary):
    findings = analyzer.analyze_project(base)
    after = analyzer.analyze_project(updated)
    changes = [{'path':p,'diff':''.join(difflib.unified_diff(base.get(p,'').splitlines(True),c.splitlines(True),fromfile='before/'+p,tofile='after/'+p))} for p,c in updated.items() if base.get(p)!=c]
    token = secrets.token_urlsafe(32)
    with _lock:
        now=time.monotonic()
        for k in list(_pending):
            if _pending[k]['expires']<now: del _pending[k]
        if len(_pending)>=12: del _pending[next(iter(_pending))]
        _pending[token]={'project':project_id,'base':base,'updated':updated,'expires':now+1800,'validated':False}
    return {'token':token,'summary':summary[:2000],'changes':changes,'before':analyzer.compute_health(findings),'after':analyzer.compute_health(after),'findings':[{'path':i.file_path,'severity':i.severity,'message':i.message} for i in after][:100]}

# Checkpointed staged development. No writes to project source until approval.
from ..services import autonomous

@router.post('/api/projects/{project_id}/developer/plan')
def create_plan(project_id: str, payload: Instruction):
    repository.get_project(project_id)
    base = repository.files_map(project_id)
    if not _generation.acquire(blocking=False): raise ConflictError("Another developer request is running.")
    try: return autonomous.create(project_id, base, payload.instruction, protected)
    finally: _generation.release()

@router.get('/api/projects/{project_id}/developer/plan')
def read_plan(project_id: str):
    repository.get_project(project_id)
    return autonomous.public(autonomous.load(project_id))

@router.post('/api/projects/{project_id}/developer/step')
def plan_step(project_id: str):
    if not _generation.acquire(blocking=False): raise ConflictError('Another developer request is running.')
    try:
        job = autonomous.load(project_id)
        if not job: raise ConflictError('Create a plan first.')
        if repository.files_map(project_id) != job['base']: raise ConflictError('Project changed; create a new plan.')
        return autonomous.advance(project_id, job, candidate, protected)
    finally: _generation.release()

@router.post('/api/projects/{project_id}/developer/review-plan')
def review_plan(project_id: str):
    job = autonomous.load(project_id)
    if not job or job['index'] != len(job['tasks']): raise ConflictError('Finish all planned steps first.')
    if repository.files_map(project_id) != job['base']: raise ConflictError('Project changed; create a new plan.')
    if job['base'] == job['draft']: raise ConflictError('No changes to review.')
    return publish(project_id, job['base'], job['draft'], 'Staged development: '+job['instruction'])
