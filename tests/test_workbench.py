import asyncio
import io
import json
import sqlite3
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / 'projects')
    with TestClient(app) as c:
        c.headers['X-Workbench-Token'] = c.get('/api/session').json()['token']
        yield c


def project(client, title='测试小说'):
    return client.post('/api/projects', json={'title': title}).json()['id']


def create(client, p, **values):
    result = client.post(f'/api/projects/{p}/entities', json={'kind': 'world', 'title': '青云宗', **values})
    assert result.status_code == 200, result.text
    return result.json()['entities'][0]


def edit(client, p, entity, **values):
    data = {k: v for k, v in entity.items() if k not in ('id', 'revision', 'updated_at')}
    return client.put(f'/api/projects/{p}/entities/{entity["id"]}', json={**data, 'expected_revision': entity['revision'], **values})


def entities(client, p):
    return client.get(f'/api/projects/{p}/entities').json()['entities']


def task(client, p, target, kind, **values):
    r = client.post(f'/api/projects/{p}/runs', json={'task': kind, 'target_id': target['id'], 'expected_revision': target['revision'], **values})
    assert r.status_code == 200, r.text
    return r.json()


def wait(client, p, run):
    for _ in range(150):
        r = client.get(f'/api/projects/{p}/runs/{run["id"]}').json()
        if r['status'] not in ('queued', 'running', 'preparing', 'validating'):
            return r
        time.sleep(.03)
    raise AssertionError('task did not finish')


def accept(client, p, run, **values):
    return client.post(f'/api/projects/{p}/proposals/{run["proposals"][0]["id"]}/decide', json={'action': 'accept', **values})


def test_immutable_history_restart_and_restore(tmp_path):
    root = tmp_path / 'store'
    app = create_app(root)
    with TestClient(app) as c:
        c.headers['X-Workbench-Token'] = c.get('/api/session').json()['token']
        p = project(c)
        original = create(c, p, body='力量有代价。', status='Canon')
        revised = edit(c, p, original, title='云归宗', body='不能凭空恢复灵力。').json()['entities'][0]
        with app.state.store.connect(p, True) as db:
            with pytest.raises(sqlite3.IntegrityError, match='immutable'):
                db.execute('UPDATE revisions SET snapshot=?', ('{}',))
    with TestClient(create_app(root)) as c:
        c.headers['X-Workbench-Token'] = c.get('/api/session').json()['token']
        assert entities(c, p)[0]['title'] == '云归宗'
        history = c.get(f'/api/projects/{p}/entities/{original["id"]}/history').json()
        assert [h['revision'] for h in history] == [2, 1]
        r = c.post(f'/api/projects/{p}/entities/{original["id"]}/restore', json={'expected_revision': revised['revision'], 'revision': 1})
        assert r.json()['entities'][0]['revision'] == 3
        assert r.json()['entities'][0]['body'] == '力量有代价。'


def test_stale_edit_and_cross_project_are_rejected(client):
    p = project(client)
    e = create(client, p)
    assert edit(client, p, e, body='first').status_code == 200
    assert edit(client, p, e, body='stale').status_code == 409
    p2 = project(client)
    assert edit(client, p2, e, body='cross-project').status_code == 404
    assert entities(client, p)[0]['body'] == 'first'


def test_tree_move_keeps_prose_and_rejects_cycles(client):
    p = project(client)
    v1 = create(client, p, kind='volume', title='第一卷')
    v2 = create(client, p, kind='volume', title='第二卷')
    ch = create(client, p, kind='chapter', parent_id=v1['id'])
    prose = create(client, p, kind='manuscript', chapter_id=ch['id'], body='已写正文')
    revisions = {x['id']: x['revision'] for x in entities(client, p)}
    r = client.post(f'/api/projects/{p}/entities/{ch["id"]}/move', json={'expected_revision': ch['revision'], 'parent_id': v2['id'], 'expected_revisions': revisions})
    assert r.status_code == 200
    current = {x['id']: x for x in entities(client, p)}
    assert current[prose['id']]['chapter_id'] == ch['id']
    assert current[prose['id']]['revision'] == prose['revision']
    bad = edit(client, p, v2, parent_id=ch['id'])
    assert bad.status_code == 400
    assert {x['id']: x for x in entities(client, p)}[v2['id']]['parent_id'] is None


def test_split_unicode_and_group_undo(client):
    p = project(client)
    ch = create(client, p, kind='chapter')
    text = '开头🙂后半章'
    prose = create(client, p, kind='manuscript', chapter_id=ch['id'], body=text)
    r = client.post(f'/api/projects/{p}/entities/{prose["id"]}/split', json={'expected_revision': 1, 'offset': 3, 'title': '下一章'})
    assert r.status_code == 200, r.text
    values = r.json()['entities']
    assert values[0]['body'] == '开头🙂'
    assert values[1]['body'] == '后半章'
    assert values[1]['chapter_id'] != ch['id']
    undo = client.post(f'/api/projects/{p}/operations/{r.json()["operation_id"]}/undo')
    assert undo.status_code == 200, undo.text
    current = {e['id']: e for e in entities(client, p)}
    assert current[prose['id']]['body'] == text
    assert current[values[1]['id']]['deleted']
    assert current[values[2]['id']]['deleted']


def test_merge_preserves_attributes_and_conflicted_undo(client):
    p = project(client)
    a = create(client, p, body='甲', attributes={'motivation': '寻找答案'})
    b = create(client, p, body='乙', attributes={'rule': '有代价'})
    r = client.post(f'/api/projects/{p}/entities/{a["id"]}/merge', json={'expected_revision': 1, 'other_id': b['id'], 'other_revision': 1})
    assert r.status_code == 200
    merged = r.json()['entities'][0]
    assert merged['body'] == '甲\n\n乙'
    assert merged['attributes']['merged_sources'][0]['attributes']['rule'] == '有代价'
    assert edit(client, p, merged, body='作者后续修改').status_code == 200
    assert client.post(f'/api/projects/{p}/operations/{r.json()["operation_id"]}/undo').status_code == 409


def test_delete_keeps_children_and_unassigns_prose(client):
    p = project(client)
    ch = create(client, p, kind='chapter')
    scene = create(client, p, kind='scene', parent_id=ch['id'])
    prose = create(client, p, kind='manuscript', chapter_id=ch['id'])
    r = client.post(f'/api/projects/{p}/entities/{ch["id"]}/delete', json={'expected_revision': 1})
    assert r.status_code == 200
    state = {x['id']: x for x in entities(client, p)}
    assert state[scene['id']]['parent_id'] is None
    assert state[prose['id']]['chapter_id'] is None
    assert not state[prose['id']]['deleted']


def test_mock_proposal_never_writes_until_accept_and_is_idempotent(client):
    p = project(client)
    e = create(client, p, body='原始规则', status='Canon')
    run = wait(client, p, task(client, p, e, 'world'))
    assert run['status'] == 'awaiting_review'
    assert entities(client, p)[0]['body'] == '原始规则'
    r = accept(client, p, run, body='作者修改过的候选')
    assert r.status_code == 200
    assert entities(client, p)[0]['body'] == '作者修改过的候选'
    assert accept(client, p, run).status_code == 200
    assert entities(client, p)[0]['revision'] == 2


def test_reject_and_stale_input_rule(client):
    p = project(client)
    e = create(client, p, body='原设定', status='Canon')
    run = wait(client, p, task(client, p, e, 'world'))
    proposal = run['proposals'][0]
    assert client.post(f'/api/projects/{p}/proposals/{proposal["id"]}/decide', json={'action': 'reject'}).status_code == 200
    assert entities(client, p)[0]['revision'] == 1
    run2 = wait(client, p, task(client, p, e, 'world'))
    assert edit(client, p, e, body='生成期间作者改了').status_code == 200
    assert accept(client, p, run2).status_code == 409


def test_polish_codepoint_selection_only(client):
    p = project(client)
    e = create(client, p, kind='manuscript', body='前文🙂选中段落后文')
    run = wait(client, p, task(client, p, e, 'polish', selection=[3, 7]))
    r = accept(client, p, run, body='精修')
    assert r.status_code == 200
    assert r.json()['entities'][0]['body'] == '前文🙂精修后文'
    assert client.get(f'/api/projects/{p}/entities/{e["id"]}/history').json()[-1]['body'] == e['body']


def test_cancel_and_invalid_output_preserve_canon(client):
    p = project(client)
    e = create(client, p, status='Canon', body='保持原文')
    run = task(client, p, e, 'world', mock_mode='slow')
    client.post(f'/api/projects/{p}/runs/{run["id"]}/cancel')
    time.sleep(.4)
    assert client.get(f'/api/projects/{p}/runs/{run["id"]}').json()['status'] == 'cancelled'
    bad = wait(client, p, task(client, p, e, 'world', mock_mode='invalid'))
    assert bad['status'] == 'failed' and bad['output']
    assert bad['proposals'] == []
    assert entities(client, p)[0]['revision'] == 1


def test_context_excludes_deprecated_future_and_stale_state(client):
    p = project(client)
    rule = create(client, p, title='必须规则', status='Canon', body='灵力不能凭空恢复')
    create(client, p, title='废弃法宝', status='Deprecated', body='不该出现')
    ch1 = create(client, p, kind='chapter', title='第一章', status='Canon')
    ch2 = create(client, p, kind='chapter', title='第二章', status='Canon')
    ch3 = create(client, p, kind='chapter', title='未来章', status='Canon', body='未来秘密')
    prose = create(client, p, kind='manuscript', chapter_id=ch1['id'], body='发生过的事')
    finalized = client.post(f'/api/projects/{p}/entities/{prose["id"]}/finalize', json={'expected_revision': 1}).json()['entities'][0]
    run = wait(client, p, task(client, p, finalized, 'extract'))
    state = accept(client, p, run, body='已确认：人物在城中').json()['entities'][0]
    req = {'task': 'write', 'target_id': ch2['id'], 'expected_revision': 1}
    ctx = client.post(f'/api/projects/{p}/context', json=req).json()
    ids = [r['id'] for r in ctx['refs']]
    assert rule['id'] in ids and state['id'] in ids and ch3['id'] not in ids
    assert '废弃法宝' not in json.dumps(ctx, ensure_ascii=False)
    edit(client, p, finalized, body='作者改了旧正文')
    ctx2 = client.post(f'/api/projects/{p}/context', json=req).json()
    assert state['id'] not in [r['id'] for r in ctx2['refs']]


def test_budget_hard_constraints_and_short_search(client):
    p = project(client)
    e = create(client, p, status='Canon', body='青云宗修炼秘法')
    assert len(client.get(f'/api/projects/{p}/search?q=青云&canon_only=true').json()) == 1
    create(client, p, status='Deprecated', body='青云')
    assert len(client.get(f'/api/projects/{p}/search?q=青云&canon_only=true').json()) == 1
    r = client.post(f'/api/projects/{p}/context', json={'task': 'world', 'target_id': e['id'], 'expected_revision': 1, 'max_context_tokens': 256})
    assert r.status_code == 400
    assert '没有静默截断' in r.json()['detail']


def test_backup_roundtrip_and_tamper_rejection(client):
    p = project(client)
    e = create(client, p, body='版本一')
    edit(client, p, e, body='版本二')
    client.post(f'/api/projects/{p}/prompts/world', json={'content': '我自己的 Prompt'})
    backup = client.get(f'/api/projects/{p}/backup').content
    restored = client.post('/api/restore', content=backup)
    assert restored.status_code == 200, restored.text
    other = restored.json()['id']
    assert other != p
    assert entities(client, other) == entities(client, p)
    assert len(client.get(f'/api/projects/{other}/entities/{e["id"]}/history').json()) == 2
    assert client.get(f'/api/projects/{other}/prompts/world').json()['content'] == '我自己的 Prompt'
    malicious = io.BytesIO()
    with zipfile.ZipFile(malicious, 'w') as z:
        z.writestr('../outside.txt', 'bad')
    assert client.post('/api/restore', content=malicious.getvalue()).status_code == 400


def test_security_requires_token_and_rejects_other_origins(client):
    token = client.headers.pop('X-Workbench-Token')
    assert client.post('/api/projects', json={'title': 'bad'}).status_code == 403
    client.headers['X-Workbench-Token'] = token
    assert client.post('/api/projects', json={'title': 'bad'}, headers={'Origin': 'https://evil.invalid'}).status_code == 403
    assert client.get('/api/session', headers={'Host': 'evil.invalid'}).status_code == 400
    assert client.get('/api/projects/not-a-uuid/entities').status_code == 400


def test_compatible_provider_stream_is_adapted_without_network(client, monkeypatch):
    import httpx
    from backend import tasks as tasks_module
    original_client = httpx.AsyncClient
    captured = []

    def respond(request):
        captured.append(json.loads(request.content))
        text = json.dumps({'title': '接口候选', 'body': '只有审核后才会写入'}, ensure_ascii=False)
        packet = {'choices': [{'delta': {'content': text}}]}
        return httpx.Response(200, text='data: ' + json.dumps(packet) + '\n\ndata: [DONE]\n\n')

    monkeypatch.setenv('OPENAI_API_KEY', 'unit-test-placeholder')
    monkeypatch.setenv('OPENAI_MODEL', 'fake-model')
    monkeypatch.setenv('OPENAI_BASE_URL', 'https://example.invalid/v1')
    monkeypatch.setattr(tasks_module.httpx, 'AsyncClient', lambda **kwargs: original_client(transport=httpx.MockTransport(respond)))
    p = project(client)
    e = create(client, p)
    run = wait(client, p, task(client, p, e, 'world', provider='compatible'))
    assert run['status'] == 'awaiting_review'
    assert captured[0]['model'] == 'fake-model'
    assert captured[0]['stream'] is True
    assert entities(client, p)[0]['body'] == ''
    assert accept(client, p, run).json()['entities'][0]['body'] == '只有审核后才会写入'


def test_prompt_history_and_interrupted_task_recovery(client):
    p = project(client)
    a = client.post(f'/api/projects/{p}/prompts/world', json={'content': '第一个版本'}).json()
    b = client.post(f'/api/projects/{p}/prompts/world', json={'content': '第二个版本'}).json()
    assert a['revision'] == 1 and b['revision'] == 2
    assert [x['content'] for x in b['versions']] == ['第二个版本', '第一个版本']
    e = create(client, p)
    with client.app.state.store.connect(p, True) as c:
        c.execute('INSERT INTO runs(id,status,request_json,context_json,output,created_at) VALUES (?,?,?,?,?,?)', ('interrupted-test', 'running', '{}', '{}', '部分候选', '2026-12-15'))
    client.app.state.tasks.recover()
    run = client.get(f'/api/projects/{p}/runs/interrupted-test').json()
    assert run['status'] == 'interrupted' and run['output'] == '部分候选'


def test_relations_are_versioned_projected_and_rewired_on_merge(client):
    p = project(client)
    a = create(client, p, title='云归宗')
    b = create(client, p, title='青云宗')
    person = create(client, p, kind='character', title='林舟', attributes={'motivation': '寻找友人', 'relationships': [{'target_id': b['id'], 'type': '出身', 'notes': '外门弟子'}]})
    with client.app.state.store.connect(p) as c:
        assert c.execute('SELECT target_id FROM relations WHERE source_id=?', (person['id'],)).fetchone()[0] == b['id']
    merged = client.post(f'/api/projects/{p}/entities/{a["id"]}/merge', json={'expected_revision': 1, 'other_id': b['id'], 'other_revision': 1})
    assert merged.status_code == 200
    state = {x['id']: x for x in entities(client, p)}
    assert state[person['id']]['attributes']['relationships'][0]['target_id'] == a['id']
    assert state[person['id']]['revision'] == 2
    undo = client.post(f'/api/projects/{p}/operations/{merged.json()["operation_id"]}/undo')
    assert undo.status_code == 200
    with client.app.state.store.connect(p) as c:
        assert c.execute('SELECT target_id FROM relations WHERE source_id=?', (person['id'],)).fetchone()[0] == b['id']
    other_project = project(client)
    foreign = create(client, other_project)
    update = edit(client, p, state[person['id']], attributes={'relationships': [{'target_id': foreign['id'], 'type': '关联'}]})
    # Re-read after undo; old revision is intentionally rejected before even testing the reference.
    assert update.status_code == 409
    current = {x['id']: x for x in entities(client, p)}[person['id']]
    assert edit(client, p, current, attributes={'relationships': [{'target_id': foreign['id'], 'type': '关联'}]}).status_code == 400


def test_schema_upgrade_creates_a_pre_migration_backup(client):
    p = project(client)
    store = client.app.state.store
    with store.connect(p, True) as c:
        c.execute('DROP TABLE relations')
        c.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
    assert store.project(p)['id'] == p
    assert (store.path(p).parent / 'before-schema-v2.sqlite3').is_file()
    with store.connect(p) as c:
        assert c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == '2'
        assert c.execute('SELECT COUNT(*) FROM relations').fetchone()[0] == 0
