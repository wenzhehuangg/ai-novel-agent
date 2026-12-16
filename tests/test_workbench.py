import asyncio
import io
import json
import sqlite3
import time
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.workflow import mock_entries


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


def workflow_request(client, p, path='', **data):
    url = f'/api/projects/{p}/workflow{path}'
    result = client.post(url, json=data) if path else client.get(url)
    assert result.status_code == 200, result.text
    return result.json()


def wait_workflow(client, p, stage):
    for _ in range(150):
        view = workflow_request(client, p)
        assert view['workflow']['stage'] == stage
        run = view['run']
        assert run and run['status'] not in {'failed', 'cancelled', 'interrupted'}, view
        if run['status'] == 'awaiting_review':
            return run
        time.sleep(.03)
    raise AssertionError('workflow did not produce a proposal')


def confirm_workflow(client, p, run, **options):
    return workflow_request(client, p, '/confirm', run_id=run['id'], entries=run['entries'], **options)


def test_creation_workflow_saves_after_review_and_finishes_all_chapters(client):
    p = project(client)
    workflow_request(client, p, '/start', concept='送信的人要追回一封明天才会寄出的信。', provider='mock')
    idea = wait_workflow(client, p, 0)
    assert entities(client, p) == []
    idea['entries'][0]['body'] = '作者确认的灵感。'
    workflow_request(client, p, '/control', action='pause', run_id=idea['id'])
    paused = confirm_workflow(client, p, idea)
    assert paused['workflow']['paused'] and paused['workflow']['stage'] == 1 and paused['run'] is None
    assert entities(client, p)[0]['body'] == '作者确认的灵感。'
    workflow_request(client, p, '/control', action='resume', run_id=None)
    for stage, expected_kinds in [(1, {'world', 'character'}), (2, {'world'}),
                                  (3, {'book', 'volume', 'arc'}), (4, {'chapter'})]:
        run = wait_workflow(client, p, stage)
        assert {entry['kind'] for entry in run['entries']} == expected_kinds
        if stage == 3:
            next(entry for entry in run['entries'] if entry['kind'] == 'arc')['chapter_count'] = 6
        if stage == 4:
            assert len(run['entries']) == 6
            assert workflow_request(client, p)['workflow']['batch_done'] == 2
        next_ = confirm_workflow(client, p, run)
        assert next_['workflow']['stage'] == stage + 1 and next_['run']['id'] != run['id']
    chapters = sorted((row for row in entities(client, p) if row['kind'] == 'chapter'), key=lambda row: row['order'])
    assert len(chapters) == 6
    for index, chapter in enumerate(chapters):
        draft = wait_workflow(client, p, 5)
        assert workflow_request(client, p)['workflow']['chapter_title'] == chapter['title']
        assert sum(row['kind'] == 'manuscript' for row in entities(client, p)) == index
        result = confirm_workflow(client, p, draft)
        assert result['workflow']['chapters_done'] == index + 1
        duplicate = client.post(f'/api/projects/{p}/workflow/confirm', json={'run_id': draft['id'], 'entries': draft['entries']})
        assert duplicate.status_code == 409
    assert result['workflow']['stage'] == 6 and result['run'] is None
    manuscripts = [row for row in entities(client, p) if row['kind'] == 'manuscript']
    assert {row['chapter_id'] for row in manuscripts} == {row['id'] for row in chapters}
    assert all(row['finalized'] and row['status'] == 'Canon' for row in manuscripts)


def test_creation_workflow_redoes_stale_draft_and_allows_skipping_a_stage(client):
    p = project(client)
    workflow_request(client, p, '/start', concept='雨水倒流。')
    confirm_workflow(client, p, wait_workflow(client, p, 0))
    world = wait_workflow(client, p, 1)
    assert edit(client, p, entities(client, p)[0], body='每当时钟倒转，雨水就倒流。').status_code == 200
    stale = client.post(f'/api/projects/{p}/workflow/confirm', json={'run_id': world['id'], 'entries': world['entries']})
    assert stale.status_code == 409
    assert len(entities(client, p)) == 1
    workflow_request(client, p, '/control', action='retry', run_id=world['id'], feedback='聚焦小镇。')
    refreshed = wait_workflow(client, p, 1)
    assert refreshed['id'] != world['id']
    confirm_workflow(client, p, refreshed)
    rules = wait_workflow(client, p, 2)
    workflow_request(client, p, '/control', action='skip', run_id=rules['id'])
    assert wait_workflow(client, p, 3)['entries'][0]['kind'] == 'book'
    assert not any(row['attributes'].get('guide_role') == 'outline_constraints' for row in entities(client, p))


def test_creation_workflow_reviews_ten_chapters_then_cycles_between_outline_and_prose(client):
    p = project(client)
    book = create(client, p, kind='book', title='总纲', status='Canon')
    first = create(client, p, kind='volume', title='前卷', status='Canon', parent_id=book['id'], attributes={'planned_chapters': 7})
    second = create(client, p, kind='volume', title='后卷', status='Canon', parent_id=book['id'], attributes={'planned_chapters': 16})
    workflow_request(client, p, '/start', stage=4, concept='寻找走失的钟表师。')

    outline = wait_workflow(client, p, 4)
    assert [row['title'] for row in outline['entries']] == [f'第 {n} 章' for n in range(1, 11)]
    assert [row['parent_ref'] for row in outline['entries']] == [first['id']] * 7 + [second['id']] * 3
    assert not any(row['kind'] == 'chapter' for row in entities(client, p))
    first_prose = confirm_workflow(client, p, outline)
    assert first_prose['workflow']['stage'] == 5 and first_prose['workflow']['chapters_total'] == 10
    for n in range(1, 11):
        prose = wait_workflow(client, p, 5)
        assert prose['entries'][0]['title'] == f'第 {n} 章'
        result = confirm_workflow(client, p, prose)
    assert result['workflow']['stage'] == 4

    next_outline = wait_workflow(client, p, 4)
    assert [row['title'] for row in next_outline['entries']] == [f'第 {n} 章' for n in range(11, 21)]
    continued = confirm_workflow(client, p, next_outline, next_step='fine_outline')
    assert continued['workflow']['stage'] == 4
    last_outline = wait_workflow(client, p, 4)
    assert [row['title'] for row in last_outline['entries']] == [f'第 {n} 章' for n in range(21, 24)]
    assert workflow_request(client, p)['workflow']['fine_remaining'] == 0
    assert sum(row['kind'] == 'manuscript' for row in entities(client, p)) == 10
    final_prose = confirm_workflow(client, p, last_outline)
    assert final_prose['workflow']['stage'] == 5 and final_prose['workflow']['chapter_title'] == '第 11 章'
    for n in range(11, 24):
        prose = wait_workflow(client, p, 5)
        assert prose['entries'][0]['title'] == f'第 {n} 章'
        result = confirm_workflow(client, p, prose)
    assert result['workflow']['stage'] == 6
    chapters = [item for item in entities(client, p) if item['kind'] == 'chapter']
    assert len(chapters) == 23
    assert {item['chapter_id'] for item in entities(client, p) if item['kind'] == 'manuscript'} == {ch['id'] for ch in chapters}


def test_creation_workflow_recovers_world_aliases_without_replacing_existing_idea(client):
    p = project(client)
    idea = create(client, p, kind='idea', title='已有创意', body='修士和邻居一起开阵法铺子。')
    workflow = workflow_request(client, p, '/start', stage=1)
    assert workflow['workflow']['concept'] == idea['body']
    run = wait_workflow(client, p, 1)
    original = [*run['entries'],
                {'key': 'guild', 'kind': 'faction', 'title': '手艺人公会', 'body': '公会在雨季开市。'},
                {'key': 'hook', 'kind': 'plot', 'title': '主线伏笔', 'body': '第一位顾客带来了坏掉的阵盘。'}]
    with client.app.state.store.connect(p, True) as db:
        db.execute('DELETE FROM proposals WHERE run_id=?', (run['id'],))
        db.execute("UPDATE runs SET status='failed', output=?, usage_json=? WHERE id=?",
                   (json.dumps({'entries': original}), json.dumps({'finish_reason': 'stop'}), run['id']))
    assert workflow_request(client, p)['run']['recovery_available']
    recovered = workflow_request(client, p, '/control', action='recover', run_id=run['id'])['run']
    assert recovered['id'] == run['id'] and recovered['status'] == 'awaiting_review'
    assert [(row['kind'], row['title'], row['body']) for row in recovered['entries'][-2:]] == [
        ('world', '手艺人公会', '公会在雨季开市。'), ('idea', '主线伏笔', '第一位顾客带来了坏掉的阵盘。')]
    assert entities(client, p) == [idea]


def test_fine_outline_retries_only_failed_batch_and_preserves_the_first_batch(client, monkeypatch):
    p = project(client)
    create(client, p, kind='book', title='全书大纲', body='为失踪的族人寻回阵盘。', status='Canon', attributes={'planned_chapters': 6})
    create(client, p, kind='world', title='核心规则', body='阵法不能改变已发生的事。', status='Canon', attributes={'core': True})
    unrelated = create(client, p, kind='volume', title='别处的事件', body='本批不需要的详细内容。', status='Draft')
    # A separate confirmed volume with chapters supplies another batch and should stay out of the first batch's prompt.
    assert edit(client, p, unrelated, status='Canon', order=3072, attributes={'planned_chapters': 1}).status_code == 200
    tasks = client.app.state.tasks
    monkeypatch.setattr(tasks.providers, 'current', lambda: SimpleNamespace(configured=True))
    calls = []

    async def fake_output(project_id, run_id, request, context, config):
        prompt = context['messages'][0]['content']
        start, count = (1, 5) if '第 1 章起' in prompt else (6, 1) if '第 6 章起' in prompt else (7, 1)
        calls.append((start, request.max_output_tokens))
        if start == 1:
            assert '本批不需要的详细内容' not in context['messages'][1]['content']
            assert '阵法不能改变已发生的事' in context['messages'][1]['content']
        if start == 6 and len(calls) <= 3:
            return '{"entries":['
        return json.dumps({'entries': mock_entries(4, '', None, {'first': start, 'count': count})})

    monkeypatch.setattr(tasks, 'compatible_output', fake_output)
    started = workflow_request(client, p, '/start', stage=4, concept='寻找阵盘。', provider='compatible')
    assert wait(client, p, started['run'])['status'] == 'failed'
    failed = workflow_request(client, p)
    assert failed['workflow']['batch_done'] == 1 and failed['workflow']['chapters_done'] == 5
    assert failed['workflow']['fine_checkpoint']
    assert [chapter for chapter in entities(client, p) if chapter['kind'] == 'chapter'] == []
    workflow_request(client, p, '/control', action='retry', run_id=failed['run']['id'])
    draft = wait_workflow(client, p, 4)
    assert calls == [(1, 2800), (6, 1120), (6, 1120), (6, 1120), (7, 1120)]
    assert [row['key'] for row in draft['entries']] == [f'chapter_{number}' for number in range(1, 8)]
    confirm_workflow(client, p, draft)
    assert len([row for row in entities(client, p) if row['kind'] == 'chapter']) == 7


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


def test_debug_records_browser_request_and_task_errors_without_sensitive_payloads(client, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'local-debug-secret-fixture')
    private_text = 'private manuscript fixture'
    client.put('/api/debug/settings', json={'enabled': True}).raise_for_status()
    client.post('/api/debug/events', json={
        'kind': 'window-error', 'message': 'Browser bug local-debug-secret-fixture',
        'frames': ['Editor.tsx:50 render'],
    }).raise_for_status()
    response = client.post('/api/projects', json={'title': '', 'extra': private_text})
    assert response.status_code == 422
    p = project(client)
    e = create(client, p, body=private_text)
    run = wait(client, p, task(client, p, e, 'world', mock_mode='invalid'))
    assert run['status'] == 'failed'
    events = client.get('/api/debug/events').json()['events']
    assert {event['source'] for event in events} == {'browser', 'backend', 'generation'}
    assert any(event.get('request_id') == response.headers['x-request-id'] for event in events)
    generation = next(event for event in events if event['source'] == 'generation')
    assert generation['run_id'] == run['id'] and generation['exceptions'][0]['type'] == 'ValidationError'
    log = client.app.state.store.root / '.debug/events.jsonl'
    collected = log.read_text(encoding='utf-8')
    assert 'local-debug-secret-fixture' not in collected and private_text not in collected
    client.put('/api/debug/settings', json={'enabled': False}).raise_for_status()
    client.post('/api/debug/events', json={'kind': 'window-error', 'message': 'ignored'}).raise_for_status()
    assert log.read_text(encoding='utf-8') == collected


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
    assert 'thinking' not in captured[0] and 'response_format' not in captured[0]
    assert entities(client, p)[0]['body'] == ''
    assert accept(client, p, run).json()['entities'][0]['body'] == '只有审核后才会写入'


def test_deepseek_uses_json_and_retries_a_blank_completion_once(client, monkeypatch):
    import httpx

    original_client = httpx.AsyncClient
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        delta = {'content': ' \n '} if len(requests) == 1 else {'content': '{"title":"候选创意","body":"提案正文"}'}
        events = [
            {'choices': [{'delta': {'reasoning_content': '内部思考'}, 'finish_reason': None}]},
            {'choices': [{'delta': delta, 'finish_reason': None}]},
            {'choices': [{'delta': {}, 'finish_reason': 'stop'}], 'usage': {'total_tokens': 100}},
        ]
        return httpx.Response(200, text=''.join('data: ' + json.dumps(event) + '\n\n' for event in events) + 'data: [DONE]\n\n')

    monkeypatch.setenv('OPENAI_API_KEY', 'example-key')
    monkeypatch.setenv('OPENAI_MODEL', 'deepseek-flash')
    monkeypatch.setenv('OPENAI_BASE_URL', 'https://api.deepseek.com')
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original_client(transport=httpx.MockTransport(respond)))
    p = project(client)
    e = create(client, p, kind='idea', title='创意', body='作者原有创意')
    run = wait(client, p, task(client, p, e, 'idea', provider='compatible', max_output_tokens=6000))
    assert run['status'] == 'awaiting_review'
    assert len(requests) == 2 and requests[0] == requests[1]
    assert requests[0]['response_format'] == {'type': 'json_object'}
    assert requests[0]['thinking'] == {'type': 'disabled'}
    assert requests[0]['max_tokens'] == run['context']['reserved_output_tokens'] == 6000
    assert '内部思考' not in run['output']
    assert entities(client, p)[0]['body'] == '作者原有创意'
    assert run['proposals'][0]['payload']['candidate']['body'] == '提案正文'


def test_deepseek_consecutive_json_objects_yield_one_proposal(client, monkeypatch):
    import httpx

    original_client = httpx.AsyncClient
    captured = []
    output = '\n'.join(json.dumps({'title': f'第 {i} 份', 'body': f'正文 {i}'}, ensure_ascii=False) for i in range(1, 4))

    def respond(request):
        captured.append(json.loads(request.content))
        packet = {'choices': [{'delta': {'content': output}, 'finish_reason': 'stop'}]}
        return httpx.Response(200, text='data: ' + json.dumps(packet) + '\n\ndata: [DONE]\n\n')

    monkeypatch.setenv('OPENAI_API_KEY', 'example-key')
    monkeypatch.setenv('OPENAI_MODEL', 'deepseek-flash')
    monkeypatch.setenv('OPENAI_BASE_URL', 'https://api.deepseek.com')
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original_client(transport=httpx.MockTransport(respond)))
    p = project(client)
    e = create(client, p, kind='idea', body='原有创意')
    client.post(f'/api/projects/{p}/prompts/idea', json={'content': '先前的自定义提示词要求列出三份。'}).raise_for_status()
    run = wait(client, p, task(client, p, e, 'idea', provider='compatible'))
    assert '每次只交付一份完整提案' in captured[0]['messages'][0]['content']
    assert run['status'] == 'awaiting_review' and run['output'] == output
    assert len(run['proposals']) == 1
    assert run['proposals'][0]['payload']['candidate'] == {'title': '第 1 份', 'body': '正文 1'}
    assert entities(client, p)[0]['body'] == '原有创意'


def test_recover_old_multi_object_run_is_idempotent_and_checks_original_revision(client):
    p = project(client)
    e = create(client, p, body='保留原文')
    runs = [wait(client, p, task(client, p, e, 'world', mock_mode='invalid')) for _ in range(3)]
    first = {'title': '第一份提案', 'body': '第一份正文'}
    output = json.dumps(first, ensure_ascii=False) + '\n' + json.dumps({'title': '第二份提案', 'body': '第二份正文'}, ensure_ascii=False)
    with client.app.state.store.connect(p, True) as c:
        for index, run in enumerate(runs):
            c.execute('UPDATE runs SET output=?,usage_json=? WHERE id=?',
                      (output + ('\n{"title":' if index == 2 else ''), '{"finish_reason":"stop"}', run['id']))

    path = f'/api/projects/{p}/runs/{runs[0]["id"]}'
    assert client.get(path).json()['recoverable'] is True
    first_response = client.post(path + '/recovery').json()
    second_response = client.post(path + '/recovery').json()
    assert first_response['status'] == 'awaiting_review'
    assert len(first_response['proposals']) == 1
    assert first_response['proposals'] == second_response['proposals']
    assert first_response['proposals'][0]['payload']['candidate'] == first
    assert entities(client, p)[0]['body'] == '保留原文'

    malformed = f'/api/projects/{p}/runs/{runs[2]["id"]}'
    assert client.get(malformed).json()['recoverable'] is False
    assert client.post(malformed + '/recovery').status_code == 409
    edit(client, p, e, body='生成后我手动改过').raise_for_status()
    stale = f'/api/projects/{p}/runs/{runs[1]["id"]}'
    preview = client.get(stale).json()
    assert preview['recoverable'] is False and preview['recovery_preview'] == first
    assert '资料版本' in preview['recovery_blocked']
    assert client.post(stale + '/recovery').status_code == 409


@pytest.mark.parametrize(('finish_reason', 'content', 'message', 'expected_calls'), [
    ('length', '', '模型输出达到当前上限', 1),
    ('length', '{"title":"半成品","body":"', '模型输出达到当前上限', 1),
    ('stop', '  ', '模型没有返回可用的正文', 2),
    ('stop', '这是普通文本。', '模型返回了文字', 1),
])
def test_deepseek_failure_preserves_output_and_explains_the_cause(client, monkeypatch, finish_reason, content, message, expected_calls):
    import httpx

    original_client = httpx.AsyncClient
    calls = []

    def respond(request):
        calls.append(request)
        packet = {'choices': [{'delta': {'content': content}, 'finish_reason': finish_reason}]}
        return httpx.Response(200, text='data: ' + json.dumps(packet) + '\n\ndata: [DONE]\n\n')

    monkeypatch.setenv('OPENAI_API_KEY', 'example-key')
    monkeypatch.setenv('OPENAI_MODEL', 'deepseek-flash')
    monkeypatch.setenv('OPENAI_BASE_URL', 'https://api.deepseek.com/v1')
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original_client(transport=httpx.MockTransport(respond)))
    p = project(client)
    e = create(client, p, body='作者原文')
    run = wait(client, p, task(client, p, e, 'world', provider='compatible'))
    assert len(calls) == expected_calls
    assert run['status'] == 'failed' and run['output'] == content
    assert message in run['error'] and run['usage']['finish_reason'] == finish_reason
    assert not run['proposals']
    assert entities(client, p)[0]['body'] == '作者原文'


def test_provider_settings_are_private_persisted_and_used_by_requests(tmp_path, monkeypatch):
    import httpx

    for name in ('OPENAI_API_KEY', 'OPENAI_MODEL', 'OPENAI_BASE_URL'):
        monkeypatch.delenv(name, raising=False)
    original_client = httpx.AsyncClient
    captured = []
    key = 'test-credential-saved-only-in-backend'

    def respond(request):
        data = json.loads(request.content)
        captured.append((request.url, request.headers['Authorization'], data))
        if not data['stream']:
            return httpx.Response(200, json={'choices': [{'message': {'content': 'OK'}}]})
        packet = {'choices': [{'delta': {'content': '{"title":"候选","body":"流式响应"}'}}]}
        return httpx.Response(200, text='data: ' + json.dumps(packet) + '\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original_client(transport=httpx.MockTransport(respond)))
    root = tmp_path / 'projects'
    endpoint = '/api/settings/provider'
    with TestClient(create_app(root)) as c:
        c.headers['X-Workbench-Token'] = c.get('/api/session').json()['token']
        saved = c.put(endpoint, json={'base_url': 'https://models.example/v1/chat/completions/', 'model': 'my-model', 'api_key': key})
        assert saved.status_code == 200
        assert saved.json() == {'base_url': 'https://models.example/v1', 'model': 'my-model', 'configured': True, 'has_key': True, 'source': 'workbench'}
        for bad in ({'model': 'missing address', 'api_key': key}, {'base_url': 'https://next.example/v1', 'model': 'my-model'}):
            response = c.put(endpoint, json=bad)
            assert response.status_code in (400, 422)
            assert key not in response.text
        updated = c.put(endpoint, json={'base_url': 'https://models.example/v1', 'model': 'new-model'})
        assert updated.status_code == 200

    with TestClient(create_app(root)) as c:
        session = c.get('/api/session')
        assert key not in session.text
        assert session.json()['provider']['model'] == 'new-model'
        c.headers['X-Workbench-Token'] = session.json()['token']
        assert c.post(endpoint + '/test').json() == {'ok': True, 'model': 'new-model'}
        assert captured[0][2]['messages'] == [{'role': 'user', 'content': 'Reply OK.'}]
        p = project(c)
        e = create(c, p)
        run = wait(c, p, task(c, p, e, 'world', provider='compatible'))
        assert run['status'] == 'awaiting_review'
        assert str(captured[1][0]) == 'https://models.example/v1/chat/completions'
        assert captured[1][1] == 'Bearer ' + key and captured[1][2]['model'] == 'new-model'
        assert key not in json.dumps(run)
        backup = c.get(f'/api/projects/{p}/backup').content
        with zipfile.ZipFile(io.BytesIO(backup)) as archive:
            assert all(key.encode() not in archive.read(name) for name in archive.namelist())
        assert c.delete(endpoint).json()['configured'] is False


def test_project_guide_progress_is_project_specific_and_reopens(client):
    p, other = project(client), project(client)
    endpoint = f'/api/projects/{p}'
    assert client.patch(endpoint, json={'guide_step': 3}).json()['guide_step'] == 3
    projects = {row['id']: row for row in client.get('/api/projects').json()['projects']}
    assert projects[p]['guide_step'] == 3
    assert projects[other]['guide_step'] == 0
    assert client.patch(endpoint, json={'guide_step': 7}).status_code == 422
    assert client.patch(endpoint, json={'guide_step': 6}).json()['guide_step'] == 6
    with client.app.state.store.connect(other, True) as c:
        c.execute("DELETE FROM meta WHERE key='guide_step'")
    projects = {row['id']: row for row in client.get('/api/projects').json()['projects']}
    assert projects[other]['guide_step'] is None


def test_project_folder_trash_restores_the_database_and_other_files(client):
    project_id = project(client, '要恢复的小说')
    another_id = project(client, '另一部小说')
    entry = create(client, project_id, title='旧设定', body='第一版')
    edit(client, project_id, entry, body='第二版')
    store = client.app.state.store
    directory = store.path(project_id).parent
    (directory / 'notes.txt').write_text('随项目保存的资料', encoding='utf-8')
    client.patch(f'/api/projects/{project_id}', json={'archived': True, 'guide_step': 4})

    initial = client.get('/api/project-folders').json()
    assert initial['root'] == str(store.root)
    assert next(p for p in initial['projects'] if p['id'] == project_id)['folder'] == str(directory)

    assert client.delete(f'/api/project-folders/{project_id}').status_code == 200
    assert not directory.exists()
    assert store.path(another_id).exists()
    assert client.get(f'/api/projects/{project_id}/entities').status_code == 404
    trashed = client.get('/api/project-folders').json()['trash'][0]
    assert trashed['id'] == project_id and trashed['archived'] and trashed['guide_step'] == 4
    assert (store.root / '.project-trash' / project_id / 'notes.txt').is_file()

    assert client.post(f'/api/project-folders/{project_id}/restore').status_code == 200
    assert client.get('/api/project-folders').json()['trash'] == []
    history = client.get(f'/api/projects/{project_id}/entities/{entry["id"]}/history').json()
    assert [revision['body'] for revision in history] == ['第二版', '第一版']
    assert (directory / 'notes.txt').read_text(encoding='utf-8') == '随项目保存的资料'


def test_project_folder_rejects_a_running_task_and_restore_collision(client):
    project_id = project(client)
    store = client.app.state.store
    entry = create(client, project_id)
    running = task(client, project_id, entry, 'world', mock_mode='slow')
    endpoint = f'/api/project-folders/{project_id}'
    assert client.delete(endpoint).status_code == 409
    assert store.path(project_id).is_file()
    client.post(f'/api/projects/{project_id}/runs/{running["id"]}/cancel')
    assert client.delete(endpoint).status_code == 200

    occupied = store.root / project_id
    occupied.mkdir()
    note = occupied / 'do-not-overwrite.txt'
    note.write_text('existing data', encoding='utf-8')
    assert client.post(endpoint + '/restore').status_code == 409
    assert note.read_text(encoding='utf-8') == 'existing data'
    assert store.path(project_id, trashed=True).is_file()


def test_explorer_opens_only_managed_project_paths(client, monkeypatch):
    import os

    store = client.app.state.store
    project_id = project(client)
    opened = []
    monkeypatch.setattr(os, 'startfile', opened.append, raising=False)
    endpoint = '/api/project-folders/open'
    assert client.post(endpoint, json={}).status_code == 200
    assert client.post(endpoint, json={'project_id': project_id}).status_code == 200
    assert client.post(endpoint, json={'project_id': '../external'}).status_code == 400
    assert client.post(endpoint, json={'path': 'C:/Windows'}).status_code == 422
    assert opened == [str(store.root), str(store.path(project_id).parent)]
    token = client.headers.pop('X-Workbench-Token')
    assert client.delete(f'/api/project-folders/{project_id}').status_code == 403
    client.headers['X-Workbench-Token'] = token
    assert store.path(project_id).exists()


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
