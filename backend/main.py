from __future__ import annotations

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .schemas import (DecisionInput, Entity, EntityInput, MergeInput, MoveInput,
                      ProjectCreate, PromptInput, RestoreInput, RevisionInput,
                      SplitInput, StrictModel, TaskInput, UpdateInput)
from .storage import DomainError, Store, dump
from .provider_settings import ProviderSettings
from .diagnostics import Diagnostics
from .tasks import DEFAULTS, TASK_LABELS, Tasks
from .workflow import CardRetry, CreationWorkflow, WorkflowControl, WorkflowReview, WorkflowStart
from .writing_modules import MODULE_FIELDS
from .revision_assistant import RevisionAssistant, RevisionRequest, RevisionResult
from .collaboration import (ApplyCollaboration, ApplyCollaborationResult, Collaboration,
                            CollaborationPlan, CollaborationRequest, CollaborationResult)
from .consistency import CheckScope, CheckSettings, Consistency, ConsistencyView, FindingDecision


class ProjectUpdate(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    archived: bool | None = None
    guide_step: int | None = Field(default=None, ge=0, le=6)


class ProviderUpdate(StrictModel):
    base_url: str = Field(min_length=1, max_length=2000)
    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr | None = Field(default=None, max_length=4096)


class FolderOpen(StrictModel):
    project_id: str | None = None
    trashed: bool = False


class DebugSwitch(StrictModel):
    enabled: bool


class BrowserError(StrictModel):
    kind: str = Field(max_length=40)
    message: str = Field(max_length=1000)
    frames: list[str] = Field(default_factory=list, max_length=8)


def create_app(data_dir: Path | None = None):
    store = Store(data_dir or Path(os.getenv('NOVEL_DATA_DIR', Path(__file__).parent.parent / 'data')))
    providers = ProviderSettings(store.root)
    debug = Diagnostics(store.root, providers)
    tasks = Tasks(store, providers, debug)
    workflow = CreationWorkflow(store, tasks)
    revision_assistant = RevisionAssistant(store, tasks)
    collaboration = Collaboration(store, tasks)
    consistency = Consistency(store, tasks)
    csrf = (os.getenv('NOVEL_DEV_SESSION_TOKEN') if debug.development else None) or secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        tasks.recover()
        checker = asyncio.create_task(consistency.run())
        yield
        workers = [checker, *tasks.workers.values()]
        for task in workers:
            task.cancel()
        if workers:
            await asyncio.gather(*workers, return_exceptions=True)
        debug.handler.close()

    app = FastAPI(title='Novel Workbench', version='0.3.0', lifespan=lifespan)
    app.state.store, app.state.tasks = store, tasks
    app.state.consistency = consistency
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        request.state.error_detail = exc.message
        return JSONResponse({'detail': exc.message}, status_code=exc.code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        request.state.error_detail = '请求参数校验失败'
        request.state.validation = [{'location': [debug.redact(str(part)) for part in error['loc'][:5]], 'type': error['type']}
                                    for error in exc.errors()[:12] if error['type'] != 'extra_forbidden']
        if request.url.path == '/api/settings/provider':
            return JSONResponse({'detail': 'API 地址、模型名或 Key 的格式不正确。'}, status_code=422)
        from fastapi.exception_handlers import request_validation_exception_handler
        return await request_validation_exception_handler(request, exc)

    @app.middleware('http')
    async def local_boundary(request: Request, call_next):
        is_api = request.url.path.startswith('/api/')
        if is_api:
            origin = request.headers.get('origin')
            allowed = {f'http://{request.headers.get("host")}', 'http://127.0.0.1:5173', 'http://localhost:5173'}
            frontend_port = os.getenv('NOVEL_DEV_FRONTEND_PORT', '8765')
            if debug.development and frontend_port.isdecimal():
                allowed.update({f'http://127.0.0.1:{frontend_port}', f'http://localhost:{frontend_port}'})
            if origin and origin not in allowed:
                debug.record('backend', '请求来自未允许的浏览器来源', method=request.method, status=403)
                return JSONResponse({'detail': '不允许的来源'}, 403)
            if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
                if not secrets.compare_digest(request.headers.get('x-workbench-token', ''), csrf):
                    if not request.url.path.startswith('/api/debug/'):
                        debug.record('backend', '写入请求的会话已过期或缺失', method=request.method, status=403)
                    return JSONResponse({'detail': '会话已过期，请刷新页面后重试。草稿仍在本地。'}, 403)
                if int(request.headers.get('content-length', '0')) > 64_000_000:
                    return JSONResponse({'detail': '请求超过 64 MB 限制'}, 413)
        request_id = secrets.token_hex(6)
        try:
            response = await call_next(request)
        except Exception as exc:
            route = getattr(request.scope.get('route'), 'path', '(unmatched)')
            debug.record('backend', '后端请求出现未处理异常', exception=exc, request_id=request_id,
                         method=request.method, route=route, status=500)
            response = JSONResponse({'detail': '后端请求失败。可在调试记录中按请求编号查看详情。'}, status_code=500)
        else:
            if is_api and response.status_code >= 400 and not request.url.path.startswith('/api/debug/'):
                route = getattr(request.scope.get('route'), 'path', '(unmatched)')
                debug.record('backend', getattr(request.state, 'error_detail', 'HTTP 请求失败'),
                             request_id=request_id, method=request.method, route=route,
                             status=response.status_code, validation=getattr(request.state, 'validation', []))
        response.headers['X-Request-Id'] = request_id
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
        return response

    @app.get('/api/session')
    def session():
        try:
            provider = providers.current().public()
        except DomainError:
            provider = {'base_url': '', 'model': '', 'configured': False, 'has_key': False, 'source': 'unreadable'}
        return {'token': csrf, 'version': app.version, 'tasks': TASK_LABELS, 'provider': provider,
                'debug': debug.settings(), 'writing_modules': MODULE_FIELDS}

    @app.get('/api/debug/settings')
    def debug_settings():
        return debug.settings()

    @app.put('/api/debug/settings')
    def configure_debug(data: DebugSwitch):
        return debug.configure(data.enabled)

    @app.get('/api/debug/events')
    def debug_events(limit: int = Query(100, ge=1, le=200)):
        return {'events': debug.recent(limit)}

    @app.post('/api/debug/events')
    def browser_error(data: BrowserError):
        debug.record('browser', data.message, kind=debug.redact(data.kind),
                     frames=[debug.redact(line) for line in data.frames])
        return {'enabled': debug.enabled()}

    @app.put('/api/settings/provider')
    def save_provider(data: ProviderUpdate):
        key = data.api_key.get_secret_value() if data.api_key is not None else None
        return providers.save(data.base_url, data.model, key).public()

    @app.delete('/api/settings/provider')
    def reset_provider():
        return providers.reset().public()

    @app.post('/api/settings/provider/test')
    async def test_provider():
        return await providers.test_connection()

    @app.get('/api/projects')
    def projects():
        return store.projects()

    @app.get('/api/project-folders')
    def project_folders():
        return store.project_folders()

    @app.post('/api/project-folders/open')
    def open_project_folder(data: FolderOpen):
        target = store.path(data.project_id, trashed=data.trashed).parent if data.project_id is not None else store.root
        opener = getattr(os, 'startfile', None)
        if opener is None:
            raise DomainError('当前系统无法打开资源管理器，可以复制界面上的路径。', 501)
        try:
            opener(str(target))
        except OSError as exc:
            raise DomainError('无法打开资源管理器，可以复制界面上的路径。', 409) from exc
        return {'opened': True}

    @app.delete('/api/project-folders/{project_id}')
    def trash_project_folder(project_id: str):
        return store.move_project_folder(project_id)

    @app.post('/api/project-folders/{project_id}/restore')
    def restore_project_folder(project_id: str):
        return store.move_project_folder(project_id, restore=True)

    @app.post('/api/projects')
    def create_project(data: ProjectCreate):
        if not data.title.strip():
            raise DomainError('请输入项目名')
        return store.create_project(data.title)

    @app.patch('/api/projects/{project_id}')
    def update_project(project_id: str, data: ProjectUpdate):
        if data.title is not None and not data.title.strip():
            raise DomainError('项目名不能为空')
        return store.update_project(project_id, data.title, data.archived, data.guide_step)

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

    @app.post('/api/projects/{project_id}/entities/{entity_id}/purge')
    async def purge(project_id: str, entity_id: str, data: RevisionInput):
        result = store.purge(project_id, entity_id, data.expected_revision)
        for run_id in result['purged_run_ids']:
            worker = tasks.workers.get(run_id)
            if worker:
                worker.cancel()
        return result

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

    @app.post('/api/projects/{project_id}/revision-assistance', response_model=RevisionResult)
    async def revise_entry(project_id: str, data: RevisionRequest):
        return await revision_assistant.respond(project_id, data)

    @app.get('/api/projects/{project_id}/collaboration', response_model=CollaborationPlan | None)
    def read_collaboration(project_id: str, run_id: str | None = None):
        return collaboration.get(project_id, run_id)

    @app.post('/api/projects/{project_id}/collaboration', response_model=CollaborationResult)
    async def discuss_collaboration(project_id: str, data: CollaborationRequest):
        return await collaboration.respond(project_id, data)

    @app.post('/api/projects/{project_id}/collaboration/apply', response_model=ApplyCollaborationResult)
    def apply_collaboration(project_id: str, data: ApplyCollaboration):
        return collaboration.apply(project_id, data)

    @app.get('/api/projects/{project_id}/consistency', response_model=ConsistencyView)
    async def read_consistency(project_id: str):
        return consistency.view(project_id)

    @app.post('/api/projects/{project_id}/consistency/check', response_model=ConsistencyView)
    async def queue_consistency(project_id: str, data: CheckScope):
        return consistency.enqueue(project_id, data.entry_id)

    @app.put('/api/projects/{project_id}/consistency/settings', response_model=ConsistencyView)
    async def configure_consistency(project_id: str, data: CheckSettings):
        return consistency.configure(project_id, data.auto_ai)

    @app.put('/api/projects/{project_id}/consistency/findings/{finding_id}', response_model=ConsistencyView)
    async def decide_consistency(project_id: str, finding_id: str, data: FindingDecision):
        return consistency.decide(project_id, finding_id, data.status)

    @app.get('/api/projects/{project_id}/workflow')
    def view_workflow(project_id: str):
        return workflow.view(project_id)

    @app.post('/api/projects/{project_id}/workflow/start')
    async def start_workflow(project_id: str, data: WorkflowStart):
        return workflow.start(project_id, data)

    @app.post('/api/projects/{project_id}/workflow/control')
    async def control_workflow(project_id: str, data: WorkflowControl):
        return workflow.control(project_id, data)

    @app.post('/api/projects/{project_id}/workflow/confirm')
    async def confirm_workflow(project_id: str, data: WorkflowReview):
        return workflow.review(project_id, data)

    @app.post('/api/projects/{project_id}/workflow/cards')
    async def retry_workflow_cards(project_id: str, data: CardRetry):
        return workflow.retry_cards(project_id, data)

    @app.post('/api/projects/{project_id}/runs')
    async def start_run(project_id: str, data: TaskInput):
        return tasks.start(project_id, data)

    @app.get('/api/projects/{project_id}/runs')
    def list_runs(project_id: str):
        return tasks.list(project_id)

    @app.get('/api/projects/{project_id}/runs/{run_id}')
    def get_run(project_id: str, run_id: str):
        return tasks.get(project_id, run_id)

    @app.post('/api/projects/{project_id}/runs/{run_id}/recovery')
    def recover_proposal(project_id: str, run_id: str):
        return tasks.recover_proposal(project_id, run_id)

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
                try:
                    value = tasks.get(project_id, run_id)
                except DomainError as error:
                    if error.code == 404:
                        return
                    raise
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
