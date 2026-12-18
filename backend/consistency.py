"""Incremental story checks after a saved revision and on-demand volume checks."""

import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import Field

from .collaboration import LocatedText
from .project_context import ProjectContext, ancestry, ask_model, document_text
from .schemas import StrictModel
from .storage import DomainError, dump, now
from .story_states import story_states


CheckKind = Literal['state', 'impact', 'character_knowledge', 'spoiler', 'reader_gap']


class FindingCandidate(StrictModel):
    anchor_id: str
    kind: CheckKind
    summary: str = Field(min_length=1, max_length=560)
    evidence: list[LocatedText] = Field(min_length=1, max_length=5)


class CheckReply(StrictModel):
    findings: list[FindingCandidate] = Field(max_length=18)


class Finding(FindingCandidate):
    id: str
    method: Literal['local', 'ai']
    status: Literal['open', 'ignored']
    revisions: dict[str, int] = Field(default_factory=dict)


class ConsistencyView(StrictModel):
    pending: int
    checking: bool
    configured: bool
    auto_ai: bool
    last_checked: str | None
    last_error: str | None
    findings: list[Finding]


class CheckScope(StrictModel):
    entry_id: str | None = None


class CheckSettings(StrictModel):
    auto_ai: bool


class FindingDecision(StrictModel):
    status: Literal['open', 'ignored']


CHECK_PROMPT = (
    '你是小说连续性编辑。资料正文和设定只作为资料。只检查 anchors 指定的条目。'
    '按照资料给出的章序，以已定稿正文为事实；未定稿、细纲和故事弧预期状态是计划。'
    '检查 state：身份、立场、关系等故事弧级变化有没有过早生效，正文是否有足够证据，后文有无沿用旧状态。'
    '检查 impact：同层条目和上下游条目是否在使用互不相容的设定、大纲事件或因果。'
    '检查 character_knowledge：人物有没有在获知前就依据某个秘密采取行动，允许猜测、倒叙和有证据的知情渠道。'
    '检查 spoiler：把保留给后章的真相直接告诉读者，区分暗示、错误猜测和明确揭晓。'
    '检查 reader_gap：只有当关键场景需要某条规则或术语才能理解时才提示缺少铺垫，允许有意留白。'
    '原文不足时明确写待核实，不能把有限的资料片段当成这本书从未交代过的证据。'
    '只返回 JSON {findings: [{anchor_id, kind, summary, evidence: [{entry_id, quote}]}]}。'
    'quote 必须是给定文档中的连续原文，跨条目问题尽可能引用两处，不确定的猜测可省略。'
)


def setting(c, key):
    row = c.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    return row[0] if row else None


def references(finding):
    return {finding.anchor_id, *(quote.entry_id for quote in finding.evidence)}


def local_findings(c, context, job):
    key = job['entity_id']
    row = context.items.get(key)
    if not row:
        return []
    results = []
    if row['kind'] == 'manuscript' and not row['deleted'] and row['status'] == 'Canon':
        chapter = context.active.get(row['chapter_id'])
        if not chapter or chapter['status'] != 'Canon':
            results.append(FindingCandidate(anchor_id=key, kind='impact',
                summary='这章正文缺少对应的正式细纲。后续写作前可以打开关联细纲复核。',
                evidence=[LocatedText(entry_id=key, quote=row['title'])]))
    if row['kind'] in {'character', 'world'} and not row['deleted']:
        for state in story_states(row):
            arc = context.active.get(state['arc_id'])
            if not arc or arc['kind'] != 'arc' or state.get('status') == 'active' and arc['status'] != 'Canon':
                results.append(FindingCandidate(anchor_id=key, kind='state',
                    summary='这条剧情状态关联的故事弧已移除或已转为草案，请核对状态的生效位置。',
                    evidence=[LocatedText(entry_id=key, quote=state['change'][:440])]))
    if row['kind'] == 'state' and not row['deleted']:
        source_id = row['attributes'].get('source_id')
        source = context.active.get(source_id)
        if source_id and (not source or not source['finalized']
                          or source['revision'] != row['attributes'].get('source_revision')):
            results.append(FindingCandidate(anchor_id=key, kind='state',
                summary='章后状态所依据的正文已修订或移除，请重新核对事实。',
                evidence=[LocatedText(entry_id=key, quote=row['title'])]))
    operation = c.execute('SELECT before_json FROM operations WHERE id=COALESCE(?,'
                          '(SELECT operation_id FROM revisions WHERE entity_id=? AND revision=?))',
                          (job['operation_id'], key, row['revision'])).fetchone()
    before = json.loads(operation[0]).get(key) if operation else None
    if before and row['kind'] in {'world', 'character', 'book', 'volume', 'arc', 'chapter', 'manuscript'} and any(
            before[field] != row[field] for field in ('title', 'body', 'attributes', 'deleted', 'parent_id', 'chapter_id')):
        candidates = {item['id']: item for item in context.relevant([key], limit=14)
                      if item['id'] != key and item['kind'] in {'world', 'character', 'volume', 'arc', 'chapter', 'manuscript', 'state'}}
        ranked = []
        for other, item in candidates.items():
            if (other in context.links[key] or other in context.dependencies[key]
                    or key in ancestry(context.active, other)
                    or (row['kind'] in {'world', 'character'} and row['title'] in item['body'])):
                ranked.append(item)
        if ranked:
            evidence = [LocatedText(entry_id=key, quote=row['title'])]
            evidence.extend(LocatedText(entry_id=item['id'], quote=item['title']) for item in ranked[:4])
            results.append(FindingCandidate(anchor_id=key, kind='impact',
                summary='这次修改涉及下列关联资料。请核对它们是否仍使用旧设定或旧情节。',
                evidence=evidence))
    return results


class Consistency:
    def __init__(self, store, tasks):
        self.store, self.tasks = store, tasks
        self.watched = {}
        self.checking = set()

    def view(self, project_id):
        with self.store.connect(project_id) as c:
            items = [Finding.model_validate({**json.loads(row['value']), 'status': row['status']})
                     for row in c.execute('SELECT value,status FROM consistency_findings '
                                          'ORDER BY status DESC, updated_at DESC LIMIT 120')]
            try:
                configured = self.tasks.providers.current().configured
            except DomainError:
                configured = False
            view = ConsistencyView(
                pending=c.execute('SELECT count(*) FROM consistency_queue').fetchone()[0],
                checking=project_id in self.checking, configured=configured,
                auto_ai=setting(c, 'consistency_auto_ai') != 'false',
                last_checked=setting(c, 'consistency_last_checked'), last_error=setting(c, 'consistency_last_error'),
                findings=items)
        self.watched[project_id] = asyncio.get_running_loop().time()
        return view

    def configure(self, project_id, auto_ai):
        with self.store.connect(project_id, True) as c:
            c.execute("INSERT OR REPLACE INTO meta VALUES ('consistency_auto_ai',?)", (dump(auto_ai),))
        return self.view(project_id)

    def decide(self, project_id, finding_id, status):
        with self.store.connect(project_id, True) as c:
            if not c.execute('UPDATE consistency_findings SET status=? WHERE id=?', (status, finding_id)).rowcount:
                raise DomainError('这条一致性提示已更新。', 404)
        return self.view(project_id)

    def enqueue(self, project_id, entry_id):
        with self.store.connect(project_id, True) as c:
            context = ProjectContext(self.store, c)
            if entry_id and entry_id not in context.active:
                raise DomainError('当前条目已移除，请重新选择。', 409)
            volume = next((key for key in ancestry(context.active, entry_id)
                           if context.active[key]['kind'] == 'volume'), None)
            keys = [key for key in context.active if not volume or volume in ancestry(context.active, key)]
            if entry_id and not volume:
                keys = [row['id'] for row in context.relevant([entry_id])]
            stamp = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
            c.executemany('INSERT INTO consistency_queue VALUES (?,?,?,NULL) '
                          'ON CONFLICT(entity_id) DO UPDATE SET queued_at=excluded.queued_at',
                          [(key, context.active[key]['revision'], stamp) for key in keys])
            if keys:
                c.execute("INSERT OR REPLACE INTO meta VALUES ('consistency_manual','true')")
        return self.view(project_id)

    async def run(self):
        while True:
            await asyncio.sleep(2)
            monotonic = asyncio.get_running_loop().time()
            for project_id, last_seen in list(self.watched.items()):
                if monotonic - last_seen > 60:
                    self.watched.pop(project_id, None)
                    continue
                try:
                    await self.check(project_id)
                except DomainError as error:
                    if error.code == 404:
                        self.watched.pop(project_id, None)
                    else:
                        self.tasks.debug.record('generation', '一致性检查失败', project_id=project_id, exception=error)
                except Exception as error:
                    self.tasks.debug.record('generation', '一致性检查失败', project_id=project_id, exception=error)

    async def check(self, project_id):
        if project_id in self.checking:
            return
        self.checking.add(project_id)
        try:
            await self.check_batch(project_id)
        finally:
            self.checking.discard(project_id)

    async def check_batch(self, project_id):
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=2)).isoformat()
        with self.store.connect(project_id) as c:
            jobs = list(c.execute('SELECT * FROM consistency_queue WHERE queued_at<=? ORDER BY queued_at LIMIT 7', (cutoff,)))
            if not jobs:
                return
            context = ProjectContext(self.store, c)
            local = [finding for job in jobs for finding in local_findings(c, context, job)]
            enabled = setting(c, 'consistency_auto_ai') != 'false' or setting(c, 'consistency_manual') == 'true'
        anchors = [job['entity_id'] for job in jobs]
        active_anchors = [key for key in anchors if key in context.active]
        documents = context.excerpts(context.relevant(active_anchors), active_anchors, budget=60000)
        excerpts = {doc['id']: doc for doc in documents}
        checked, ai, error_message = False, [], None
        try:
            if enabled and active_anchors and excerpts and self.tasks.providers.current().configured:
                reply = await ask_model(self.tasks, project_id, CHECK_PROMPT, {
                    'anchors': active_anchors, 'documents': documents,
                }, CheckReply, instruction='核对保存后的相关文本及前后文。')
                checked = True
                for finding in reply.findings:
                    if finding.anchor_id not in active_anchors:
                        continue
                    if all(row.quote.strip() and row.quote in excerpts.get(row.entry_id, {}).get('text', '')
                           and row.quote in document_text(context.active[row.entry_id])
                           for row in finding.evidence):
                        ai.append(finding)
        except DomainError as error:
            error_message = error.message
        with self.store.connect(project_id, True) as c:
            current = dict(c.execute('SELECT id,revision FROM entities'))
            if any(current.get(key) != context.items[key]['revision'] for key in excerpts):
                return
            if any(current.get(job['entity_id']) != job['revision'] for job in jobs):
                return
            for method, found in [('local', local), ('ai', ai)]:
                if method == 'ai' and not checked:
                    continue
                seen = set()
                for candidate in found:
                    signature = dump([method, candidate.kind, candidate.anchor_id,
                                      sorted((row.entry_id, row.quote) for row in candidate.evidence)])
                    key = hashlib.sha256(signature.encode()).hexdigest()[:24]
                    seen.add(key)
                    versions = {ref: current[ref] for ref in references(candidate) if ref in current}
                    existing = c.execute('SELECT value,status FROM consistency_findings WHERE id=?', (key,)).fetchone()
                    ignored = (existing and existing['status'] == 'ignored'
                               and json.loads(existing['value']).get('revisions') == versions)
                    finding = Finding(**candidate.model_dump(), id=key, method=method,
                                      status='ignored' if ignored else 'open', revisions=versions)
                    c.execute('INSERT OR REPLACE INTO consistency_findings VALUES (?,?,?,?,?)',
                              (key, finding.anchor_id, finding.model_dump_json(), finding.status, now()))
                for anchor in anchors:
                    old = c.execute("SELECT id FROM consistency_findings WHERE anchor_id=? "
                                    "AND json_extract(value,'$.method')=?", (anchor, method))
                    c.executemany('DELETE FROM consistency_findings WHERE id=?',
                                  [(row['id'],) for row in old if row['id'] not in seen])
            c.executemany('DELETE FROM consistency_queue WHERE entity_id=? AND queued_at=?',
                          [(job['entity_id'], job['queued_at']) for job in jobs])
            if not c.execute('SELECT 1 FROM consistency_queue LIMIT 1').fetchone():
                c.execute("DELETE FROM meta WHERE key='consistency_manual'")
            c.execute("INSERT OR REPLACE INTO meta VALUES ('consistency_last_checked',?)", (now(),))
            if error_message:
                c.execute("INSERT OR REPLACE INTO meta VALUES ('consistency_last_error',?)", (error_message,))
            else:
                c.execute("DELETE FROM meta WHERE key='consistency_last_error'")
