from __future__ import annotations

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .schemas import (DecisionInput, Entity, EntityInput, MergeInput, MoveInput,
                      ProjectCreate, PromptInput, RestoreInput, RevisionInput,
                      SplitInput, StrictModel, TaskInput, UpdateInput)
from .storage import DomainError, Store, dump
from .tasks import DEFAULTS, TASK_LABELS, Tasks


class ProjectUpdate(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    archived: bool | None = None


def create_app(data_dir: Path | None = None):
    store = Store(data_dir or Path(os.getenv('NOVEL_DATA_DIR', Path(__file__).parent.parent / 'data')))
    tasks = Tasks(store)
    csrf = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        tasks.recover()
        yield
        workers = list(tasks.workers.values())
        for task in workers:
            task.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)

    app = FastAPI(title='Novel Workbench', version='0.1.0', lifespan=lifespan)
    app.state.store, app.state.tasks = store, tasks
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse({'detail': exc.message}, status_code=exc.code)

    @app.middleware('http')
    async def local_boundary(request: Request, call_next):
        if request.url.path.startswith('/api'):
            origin = request.headers.get('origin')
            allowed = {f'http://{request.headers.get("host")}', 'http://127.0.0.1:5173', 'http://localhost:5173'}
            if origin and origin not in allowed:
                return JSONResponse({'detail': '不允许的来源'}, 403)
            if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
                if not secrets.compare_digest(request.headers.get('x-workbench-token', ''), csrf):
                    return JSONResponse({'detail': '会话已过期，请刷新页面后重试。草稿仍在本地。'}, 403)
                if int(request.headers.get('content-length', '0')) > 64_000_000:
                    return JSONResponse({'detail': '请求超过 64 MB 限制'}, 413)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
        return response

    @app.get('/api/session')
    def session():
        return {'token': csrf, 'version': '0.1.0', 'tasks': TASK_LABELS, 'provider': {'base_url': os.getenv('OPENAI_BASE_URL', 'https://api.openai.com/v1'), 'model': os.getenv('OPENAI_MODEL', ''), 'configured': bool(os.getenv('OPENAI_API_KEY') and os.getenv('OPENAI_MODEL'))}}

    @app.get('/api/projects')
    def projects():
        return store.projects()

    @app.post('/api/projects')
    def create_project(data: ProjectCreate):
        if not data.title.strip():
            raise DomainError('请输入项目名')
        return store.create_project(data.title)

    @app.patch('/api/projects/{project_id}')
    def update_project(project_id: str, data: ProjectUpdate):
        if data.title is not None and not data.title.strip():
            raise DomainError('项目名不能为空')
        return store.update_project(project_id, data.title, data.archived)

    @app.get('/api/projects/{project_id}/entities')
    def entities(project_id: str):
        return store.entities(project_id)

    @app.get('/api/projects/{project_id}/entities/{entity_id}', response_model=Entity)
    def entity(project_id: str, entity_id: str):
        with store.connect(project_id) as c:
            return store.current(c, entity_id)

    @app.post('/api/projects/{project_id}/entities')
    def create_entity(project_id: str, data: EntityInput):
        return store.create_entity(project_id, data)

    @app.put('/api/projects/{project_id}/entities/{entity_id}')
    def update_entity(project_id: str, entity_id: str, data: UpdateInput):
        return store.update_entity(project_id, entity_id, data)

    @app.get('/api/projects/{project_id}/entities/{entity_id}/history', response_model=list[Entity])
    def history(project_id: str, entity_id: str):
        return store.history(project_id, entity_id)

    @app.post('/api/projects/{project_id}/entities/{entity_id}/restore')
    def restore(project_id: str, entity_id: str, data: RestoreInput):
        return store.restore_revision(project_id, entity_id, data)

    @app.post('/api/projects/{project_id}/entities/{entity_id}/delete')
    def delete(project_id: str, entity_id: str, data: RevisionInput):
        return store.remove(project_id, entity_id, data.expected_revision)

    @app.post('/api/projects/{project_id}/entities/{entity_id}/move')
    def move(project_id: str, entity_id: str, data: MoveInput):
        return store.move(project_id, entity_id, data)

    @app.post('/api/projects/{project_id}/entities/{entity_id}/split')
    def split(project_id: str, entity_id: str, data: SplitInput):
        return store.split(project_id, entity_id, data)

    @app.post('/api/projects/{project_id}/entities/{entity_id}/merge')
    def merge(project_id: str, entity_id: str, data: MergeInput):
        return store.merge(project_id, entity_id, data)

    @app.post('/api/projects/{project_id}/entities/{entity_id}/finalize')
    def finalize(project_id: str, entity_id: str, data: RevisionInput):
        with store.connect(project_id, True) as c:
            value = store.expect(c, entity_id, data.expected_revision)
            if value['kind'] != 'manuscript' or value['deleted']:
                raise DomainError('只能定稿有效正文')
            return store.apply(c, {entity_id: {**value, 'finalized': True, 'status': 'Canon'}}, 'finalize')

    @app.get('/api/projects/{project_id}/operations')
    def operations(project_id: str):
        return store.operations(project_id)

    @app.post('/api/projects/{project_id}/operations/{operation_id}/undo')
    def undo(project_id: str, operation_id: str):
        return store.undo(project_id, operation_id)

    @app.get('/api/projects/{project_id}/search', response_model=list[Entity])
    def search(project_id: str, q: str = '', canon_only: bool = True):
        return store.search(project_id, q[:100], canon_only)

    @app.post('/api/projects/{project_id}/reindex')
    def reindex(project_id: str):
        with store.connect(project_id, True) as c:
            c.execute('DELETE FROM search_fts')
            values = [x for x in store.all(c) if not x['deleted']]
            c.executemany('INSERT INTO search_fts(entity_id,title,body) VALUES (?,?,?)', [(x['id'], x['title'], x['body']) for x in values])
        return {'indexed': len(values)}

    @app.post('/api/projects/{project_id}/review-flags/{entity_id}/resolve')
    def resolve_flags(project_id: str, entity_id: str):
        with store.connect(project_id, True) as c:
            store.current(c, entity_id)
            c.execute('DELETE FROM review_flags WHERE target_id=?', (entity_id,))
        return {'resolved': True}

    @app.get('/api/projects/{project_id}/prompts/{task}')
    def get_prompt(project_id: str, task: str):
        return tasks.prompt(project_id, task)

    @app.post('/api/projects/{project_id}/prompts/{task}')
    def save_prompt(project_id: str, task: str, data: PromptInput):
        return tasks.save_prompt(project_id, task, data.content)

    @app.post('/api/projects/{project_id}/context')
    def preview_context(project_id: str, data: TaskInput):
        return tasks.context(project_id, data)

    @app.post('/api/projects/{project_id}/runs')
    async def start_run(project_id: str, data: TaskInput):
        return tasks.start(project_id, data)

    @app.get('/api/projects/{project_id}/runs')
    def list_runs(project_id: str):
        return tasks.list(project_id)

    @app.get('/api/projects/{project_id}/runs/{run_id}')
    def get_run(project_id: str, run_id: str):
        return tasks.get(project_id, run_id)

    @app.post('/api/projects/{project_id}/runs/{run_id}/cancel')
    def cancel_run(project_id: str, run_id: str):
        return tasks.cancel(project_id, run_id)

    @app.get('/api/projects/{project_id}/runs/{run_id}/events')
    async def events(project_id: str, run_id: str, request: Request):
        tasks.get(project_id, run_id)
        async def stream():
            previous = None
            sequence = 0
            while not await request.is_disconnected():
                value = tasks.get(project_id, run_id)
                encoded = dump(value)
                if encoded != previous:
                    sequence += 1
                    yield f'id: {sequence}\ndata: {encoded}\n\n'
                    previous = encoded
                if value['status'] not in ('queued', 'preparing', 'running', 'validating'):
                    return
                await asyncio.sleep(0.15)
        return StreamingResponse(stream(), media_type='text/event-stream', headers={'Cache-Control': 'no-cache'})

    @app.post('/api/projects/{project_id}/proposals/{proposal_id}/decide')
    def decide(project_id: str, proposal_id: str, data: DecisionInput):
        return tasks.decide(project_id, proposal_id, data)

    @app.get('/api/projects/{project_id}/backup')
    def backup(project_id: str):
        return Response(store.backup(project_id), media_type='application/zip', headers={'Content-Disposition': 'attachment; filename="novel-project.novel.zip"'})

    @app.post('/api/restore')
    async def restore_backup(request: Request):
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > 64_000_000:
                raise DomainError('备份超过 64 MB 限制', 413)
        return store.restore_backup(bytes(data))

    @app.get('/api/projects/{project_id}/export/{format}')
    def export(project_id: str, format: str):
        items = store.entities(project_id)['entities']
        if format == 'json':
            content, media, filename = dump({'project': store.project(project_id), 'entities': items}), 'application/json', 'novel.json'
        elif format in ('md', 'txt'):
            from .tasks import chapter_order
            order = chapter_order(items)
            active = sorted([x for x in items if not x['deleted']], key=lambda x: (order.get(x['chapter_id'] or x['id'], 999999), x['order']))
            content = '\n\n'.join(('# ' if format == 'md' else '') + x['title'] + '\n\n' + x['body'] for x in active)
            media, filename = 'text/plain; charset=utf-8', 'novel.' + format
        else:
            raise DomainError('未知导出格式')
        return Response(content, media_type=media, headers={'Content-Disposition': f'attachment; filename="{filename}"'})

    dist = Path(__file__).parent.parent / 'frontend/dist'
    if dist.is_dir():
        app.mount('/assets', StaticFiles(directory=dist / 'assets'), name='assets')

    @app.get('/', include_in_schema=False)
    def index():
        if not (dist / 'index.html').is_file():
            return JSONResponse({'detail': '请先在 frontend 执行 npm run build'}, status_code=503)
        return FileResponse(dist / 'index.html')
    return app


app = create_app()
