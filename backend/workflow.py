"""Project-wide generation with a human checkpoint between each stage and chapter."""

import asyncio
import json
from time import perf_counter
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from pydantic import Field, ValidationError, field_validator

from .schemas import EntityInput, Kind, StrictModel
from .storage import DomainError, LEVEL, TREE, dump, now
from .tasks import ACTIVE, chapter_order, parse_single_proposal

STAGES = (
    ('想法灵感', '把概念展开为一份创意，写清主角、核心矛盾、卖点和故事走向。只生成 idea。'),
    ('世界观和人物', '至少生成一条 world 和一条 character。kind 只能填写这两种值。势力、地点和规则都用 world，人物用 character。'
                  '写清规则、限制、人物动机与关系，剧情走向留到大纲阶段。'),
    ('初步大纲约束', '只生成一份 world 条目，写清不可违背的设定、叙事视角、结构和结局约束。'),
    ('大纲', '生成一个 book 总纲与下属 volume、arc。用 parent_ref 指向本批父节点的 key。给承担章节的叶节点填写 chapter_count，按作者明确要求分配章节总数；未指定时合理规划。每个叶节点最多 100 章。'),
    ('细纲', '每章只写一条 chapter，body 为约 180 至 260 个汉字的一段话。按顺序交代本章目标、主要冲突、关键行动、结果和章末钩子。'
            '场景节拍融入这一段。只输出一个 JSON 对象，字符串内使用中文引号和标点，body 不换行。'),
    ('正文', '只生成指定章节的一份 manuscript，按已确认细纲写成完整的小说正文，从前文接续。'),
)
WORLD_AND_CHARACTERS = {'world', 'character'}
KINDS = ({'idea'}, WORLD_AND_CHARACTERS | {'idea'}, {'world'}, {'book', 'volume', 'arc'}, {'chapter', 'scene'}, {'manuscript'})
OUTPUT_LIMIT = 8192
FINE_BATCH = 5
FINE_REVIEW_CHAPTERS = 10
FINE_PLAN = 'fine_outline_plan'
FINE_PART = 'fine_outline_batch:'


class WorkflowStart(StrictModel):
    concept: str = Field(default='', max_length=12000)
    provider: Literal['mock', 'compatible'] = 'mock'
    stage: int = Field(default=0, ge=0, le=5)


class WorkflowControl(StrictModel):
    action: Literal['pause', 'resume', 'retry', 'stop', 'skip', 'recover']
    feedback: str = Field(default='', max_length=8000)
    run_id: str | None = None


class GuideEntry(StrictModel):
    key: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    kind: Kind
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=2_000_000)
    parent_ref: str | None = Field(default=None, max_length=80)
    chapter_count: int | None = Field(default=None, ge=1, le=100)


class GuideProposal(StrictModel):
    entries: list[GuideEntry] = Field(min_length=1, max_length=4000)


class WorldGuideEntry(GuideEntry):
    @field_validator('kind', mode='before')
    @classmethod
    def normalize_kind(cls, value):
        # A plot note belongs with ideas so it stays editable as a suggestion for the outline.
        if value == 'faction':
            return 'world'
        if value == 'plot':
            return 'idea'
        return value


class WorldGuideProposal(GuideProposal):
    entries: list[WorldGuideEntry] = Field(min_length=1, max_length=4000)


class FineChapter(GuideEntry):
    kind: Literal['chapter']
    body: str = Field(min_length=1, max_length=700)


class FineProposal(GuideProposal):
    entries: list[FineChapter] = Field(min_length=1, max_length=FINE_BATCH)


class WorkflowReview(GuideProposal):
    run_id: str
    next_step: Literal['manuscript', 'fine_outline'] = 'manuscript'


def read_workflow(c):
    row = c.execute("SELECT value FROM meta WHERE key='creation_workflow'").fetchone()
    return json.loads(row[0]) if row else None


def save_workflow(c, workflow):
    c.execute("INSERT OR REPLACE INTO meta VALUES ('creation_workflow',?)", (dump(workflow),))
    c.execute("INSERT OR REPLACE INTO meta VALUES ('guide_step',?)", (str(workflow['stage']),))


def clear_fine_outline(c):
    c.execute('DELETE FROM meta WHERE key=? OR key GLOB ?', (FINE_PLAN, FINE_PART + '*'))


def fine_outline_checkpoint(c, batches, refs, feedback):
    row = c.execute('SELECT value FROM meta WHERE key=?', (FINE_PLAN,)).fetchone()
    current = {'batches': batches, 'refs': refs, 'feedback': feedback}
    reusable = []
    if row:
        previous = json.loads(row[0])
        if not feedback:
            current['feedback'] = previous['feedback']
        if previous['refs'] == refs and previous['feedback'] == current['feedback']:
            parts = c.execute('SELECT value FROM meta WHERE key GLOB ? ORDER BY key', (FINE_PART + '*',))
            for old_batch, new_batch, part in zip(previous['batches'], batches, parts):
                if any(old_batch[key] != new_batch[key] for key in ('parent_id', 'first', 'count')):
                    break
                reusable.append(part[0])
        if previous == current:
            return [GuideProposal.model_validate_json(part).entries for part in reusable], current['feedback']
    clear_fine_outline(c)
    c.execute('INSERT INTO meta VALUES (?,?)', (FINE_PLAN, dump(current)))
    c.executemany('INSERT INTO meta VALUES (?,?)', [(f'{FINE_PART}{index:04d}', part) for index, part in enumerate(reusable)])
    return [GuideProposal.model_validate_json(part).entries for part in reusable], current['feedback']


def canonical_entries(items):
    return [item for item in items if not item['deleted'] and item['status'] == 'Canon']


def writing_progress(items):
    canon = canonical_entries(items)
    # Include draft containers when determining the reading order of confirmed chapters.
    order = chapter_order(items)
    chapters = sorted((item for item in canon if item['kind'] == 'chapter' and item['id'] in order),
                      key=lambda item: order[item['id']])
    finished = {item['chapter_id'] for item in canon if item['kind'] == 'manuscript' and item['finalized']}
    return chapters, finished


def outline_batches(items):
    outline = [item for item in canonical_entries(items) if item['kind'] in {'book', 'volume', 'arc'}]
    if not outline:
        return []
    children = {}
    ids = {item['id'] for item in outline}
    for item in outline:
        parent = item['parent_id'] if item['parent_id'] in ids else None
        children.setdefault(parent, []).append(item)
    parents = []

    def visit(parent):
        for item in sorted(children.get(parent, []), key=lambda row: (row['order'], row['id'])):
            if children.get(item['id']):
                visit(item['id'])
            else:
                parents.append(item)

    visit(None)
    chapters_by_parent = {}
    for item in items:
        if not item['deleted'] and item['kind'] == 'chapter' and item['status'] in {'Canon', 'Draft'}:
            chapters_by_parent.setdefault(item['parent_id'], []).append(item)
    batches, chapter_number = [], 1
    for parent in parents:
        count = parent['attributes'].get('planned_chapters', 4)
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 100:
            raise DomainError('大纲叶节点的计划章节数须为 1 到 100。')
        existing = chapters_by_parent.get(parent['id'], [])
        occupied = set()
        for chapter in existing:
            slot = chapter['attributes'].get('guide_slot')
            if chapter['attributes'].get('guide_parent') == parent['id'] and type(slot) is int and 1 <= slot <= count:
                occupied.add(slot)
        available = [slot for slot in range(1, count + 1) if slot not in occupied]
        for slot in available[max(0, len(existing) - len(occupied)):]:
            number = chapter_number + slot - 1
            last = batches[-1] if batches else None
            if last and last['parent_id'] == parent['id'] and last['first'] + last['count'] == number and last['count'] < FINE_BATCH:
                last['count'] += 1
            else:
                batches.append({'parent_id': parent['id'], 'first': number, 'slot': slot, 'count': 1})
        chapter_number += count
    if chapter_number > 2001:
        raise DomainError('全书大纲超过自动创作流程的 2000 章上限，请调整计划章数。')
    return batches


def fine_review_batches(batches):
    selected, remaining = [], FINE_REVIEW_CHAPTERS
    for batch in batches:
        if not remaining:
            break
        count = min(batch['count'], remaining)
        selected.append({**batch, 'count': count})
        remaining -= count
    return selected


def after_last_manuscript(items):
    try:
        if outline_batches(canonical_entries(items)):
            return 4
    except DomainError:
        # Keep the confirmed manuscript and report invalid outline settings in the fine outline stage.
        return 4
    return 6


class CreationWorkflow:
    def __init__(self, store, tasks):
        self.store = store
        self.tasks = tasks

    def view(self, project_id):
        with self.store.connect(project_id) as c:
            workflow = read_workflow(c)
            if not workflow:
                return {'workflow': None}
            row = c.execute('SELECT id,status,error FROM runs WHERE id=?', (workflow['run_id'],)).fetchone()
            run = dict(row) if row else None
            if workflow['stage'] == 4:
                workflow['fine_checkpoint'] = c.execute('SELECT 1 FROM meta WHERE key=?', (FINE_PLAN,)).fetchone() is not None
            if run and run['status'] == 'awaiting_review':
                proposal = c.execute("SELECT payload_json FROM proposals WHERE run_id=? AND status='pending'", (run['id'],)).fetchone()
                if proposal:
                    run['entries'] = json.loads(proposal[0])['entries']
            elif run and run['status'] == 'failed' and workflow['stage'] == 1:
                run['recovery_available'] = self.recoverable_world(c, run['id']) is not None
            return {'workflow': workflow, 'run': run}

    def start(self, project_id, data):
        with self.store.connect(project_id, True) as c:
            if read_workflow(c):
                raise DomainError('该项目已有创作流程，请继续或重试当前阶段。', 409)
            items = self.store.all(c)
            concept = data.concept.strip()
            if not concept and data.stage > 0:
                ideas = [item for item in items if item['kind'] == 'idea' and not item['deleted']
                         and item['status'] in {'Draft', 'Canon'} and item['body'].strip()]
                source = next((item for item in ideas if item['status'] == 'Canon'), ideas[0] if ideas else None)
                concept = source['body'].strip() if source else ''
            if not concept:
                raise DomainError('请输入一个小说概念。')
            if len(concept) > 12000:
                raise DomainError('现有创意超过 12,000 字符，请输入一段小说概念后开始。')
            workflow = {'stage': data.stage, 'concept': concept, 'provider': data.provider,
                        'paused': False, 'run_id': None, 'error': None, 'chapter_title': None,
                        'chapters_done': 0, 'chapters_total': 0, 'batch_done': 0, 'batch_total': 0}
            save_workflow(c, workflow)
        return self.advance(project_id)

    def advance(self, project_id, feedback=''):
        try:
            while self.queue(project_id, feedback):
                pass
        except DomainError as error:
            with self.store.connect(project_id, True) as c:
                workflow = read_workflow(c)
                if workflow and not workflow['run_id']:
                    workflow['error'] = error.message
                    save_workflow(c, workflow)
        return self.view(project_id)

    def queue(self, project_id, feedback):
        run_id = str(uuid4())
        with self.store.connect(project_id, True) as c:
            workflow = read_workflow(c)
            if not workflow or workflow['paused'] or workflow['run_id'] or workflow['stage'] == 6:
                return
            if c.execute("SELECT 1 FROM runs WHERE status IN ('queued','preparing','running','validating')").fetchone():
                raise DomainError('该项目已有生成任务。等任务结束后可以重试。', 409)
            stage = workflow['stage']
            items = self.store.all(c)
            sources = canonical_entries(items)
            target = None
            batches = [None]
            if stage == 4:
                planned = outline_batches(items)
                batches = fine_review_batches(planned)
                if not batches:
                    chapters, finished = writing_progress(items)
                    if any(ch['id'] not in finished for ch in chapters):
                        workflow.update(stage=5, error=None)
                        save_workflow(c, workflow)
                        return True
                    if after_last_manuscript(items) == 4:
                        raise DomainError('已有手写细纲占用计划章位。请先把要写的章节设为正式。')
                    if not chapters:
                        raise DomainError('开始细纲前，请先确认总纲、卷纲或故事弧。')
                    workflow.update(stage=6, error=None)
                    save_workflow(c, workflow)
                    return
            if stage == 5:
                chapters, finished = writing_progress(items)
                workflow.update(chapters_done=sum(ch['id'] in finished for ch in chapters), chapters_total=len(chapters))
                if not chapters:
                    raise DomainError('还没有正式的章节细纲。请回到细纲阶段生成，或手动确认章节大纲。')
                target = next((ch for ch in chapters if ch['id'] not in finished), None)
                if target is None:
                    next_stage = after_last_manuscript(items)
                    workflow.update(stage=next_stage, error=None)
                    save_workflow(c, workflow)
                    return next_stage == 4
                drafts = [item for item in items if not item['deleted'] and item['kind'] == 'manuscript'
                          and item['chapter_id'] == target['id']]
                if drafts:
                    raise DomainError('下一章已有手写正文。请在编辑器中定稿，或移动该草稿后再继续生成。')
            config = self.tasks.providers.current() if workflow['provider'] == 'compatible' else None
            if config and not config.configured:
                raise DomainError('请先配置模型 API，再重试当前阶段。')
            if stage == 5:
                previous = [ch['id'] for ch in chapters[:chapters.index(target)]][-2:]
                sources = [item for item in sources if item['kind'] not in {'chapter', 'scene', 'manuscript'}
                           or item['id'] == target['id'] or item['parent_id'] == target['id']
                           or (item['finalized'] and item['chapter_id'] in previous)]
            refs = [{'id': item['id'], 'revision': item['revision']} for item in sources]
            completed = []
            if stage == 4:
                completed, feedback = fine_outline_checkpoint(c, batches, refs, feedback.strip())
                round_size = sum(batch['count'] for batch in batches)
                remaining = sum(batch['count'] for batch in planned) - round_size
                workflow.update(chapters_done=sum(map(len, completed)), chapters_total=round_size, fine_remaining=remaining)
            request = {'task': 'guided_creation', 'stage': stage, 'provider': workflow['provider']}
            context = {'refs': refs, 'target': target, 'feedback': feedback}
            if stage == 4:
                context['fine_batches'] = batches
            c.execute('INSERT INTO runs(id,status,request_json,context_json,created_at) VALUES (?,?,?,?,?)',
                      (run_id, 'queued', dump(request), dump(context), now()))
            workflow.update(run_id=run_id, error=None, chapter_title=target['title'] if target else None,
                            batch_done=len(completed), batch_total=len(batches), last_batch_seconds=None)
            save_workflow(c, workflow)
        worker = asyncio.create_task(self.generate(project_id, run_id, workflow, sources, target, batches, feedback, config, completed))
        self.tasks.workers[run_id] = worker
        worker.add_done_callback(lambda _: self.tasks.workers.pop(run_id, None))

    @staticmethod
    def messages(workflow, items, target, batch, feedback, previous_entries):
        stage = workflow['stage']
        instructions = STAGES[stage][1]
        if batch:
            parent = next(item for item in items if item['id'] == batch['parent_id'])
            instructions += f" 只为「{parent['title']}」写全书第 {batch['first']} 章起的 {batch['count']} 个章节条目，严格按章序排列。"
        if target:
            instructions += ' 当前要写的章节：' + target['title']
        example = 'world' if stage == 1 else sorted(KINDS[stage])[0]
        sample = {'key': 'a1', 'kind': example, 'title': '条目标题', 'body': '完整内容'}
        if not batch:
            sample.update(parent_ref=None, chapter_count=None)
        schema = {'entries': [sample]}
        system = ('你是中文小说创作助手。把作者已确认的条目作为正式设定；发生冲突时，以正式条目为准。'
                  '每轮写一份连贯的草案，选定一个方向。'
                  '输出一个合法 JSON 对象，entries 内是这份草案的条目，key 不重复。\n'
                  + instructions + '\nJSON 示例：' + dump(schema))
        concept = workflow['concept'][:800] if batch else workflow['concept']
        blocks = ['小说概念：\n' + concept]
        if feedback:
            blocks.append('作者本轮修改意见：\n' + feedback)
        chapter_context = previous_entries[-2:]
        if chapter_context:
            blocks.append('前两章细纲：\n' + '\n'.join(f'{item.title}：{item.body[-210:]}' for item in chapter_context))
        current_id = target['id'] if target else batch['parent_id'] if batch else None
        relevant_ids = {current_id} if current_id else set()
        by_id = {item['id']: item for item in items}
        parent_id = by_id.get(current_id, {}).get('parent_id')
        while parent_id and parent_id in by_id:
            relevant_ids.add(parent_id)
            parent_id = by_id[parent_id]['parent_id']

        def required(item):
            return item['id'] == current_id or (item['kind'] in {'world', 'style'} and item['attributes'].get('core', not batch))

        def priority(item):
            if required(item):
                return 0
            if item['id'] in relevant_ids or item['parent_id'] == current_id and current_id:
                return 1
            if item['kind'] in {'idea', 'character', 'manuscript'}:
                return 2
            return 3

        size = sum(map(len, blocks)) + len(system)
        for item in sorted(items, key=priority):
            essential = required(item)
            if batch and item['id'] not in relevant_ids and item['kind'] not in {'world', 'style', 'idea', 'character'}:
                continue
            limit = (500 if item['id'] in relevant_ids else 240) if batch else 2400
            body = item['body'] if essential else item['body'][-limit:]
            block = f"[{item['kind']}] {item['title']}\n{body}"
            if size + len(block) > 52000:
                if essential:
                    raise DomainError('核心设定或目标大纲超过本阶段输入预算，请缩短相关条目后重试。')
                continue
            if batch and not essential and size + len(block) > 5600:
                continue
            blocks.append(block)
            size += len(block)
        return [{'role': 'system', 'content': system}, {'role': 'user', 'content': '\n\n'.join(blocks)}]

    async def generate(self, project_id, run_id, workflow, sources, target, batches, feedback, config, completed):
        stage = workflow['stage']
        index = len(completed)
        try:
            self.tasks.progress(project_id, run_id, 'running')
            entries = [entry for rows in completed for entry in rows]
            previous = [SimpleNamespace(title=row['title'], body=row['body'])
                        for row in writing_progress(sources)[0][-2:]] if stage == 4 else []
            for index, batch in enumerate(batches[len(completed):], start=len(completed)):
                started = perf_counter()
                rows = await self.generate_batch(project_id, run_id, workflow, sources, target, batch, feedback, config, previous + entries[-2:])
                entries.extend(rows)
                with self.store.connect(project_id, True) as c:
                    current = read_workflow(c)
                    status = c.execute('SELECT status FROM runs WHERE id=?', (run_id,)).fetchone()[0]
                    if current['run_id'] != run_id or status not in ACTIVE:
                        return
                    current['batch_done'] = index + 1
                    if batch:
                        c.execute('INSERT INTO meta VALUES (?,?)', (f'{FINE_PART}{index:04d}', dump({'entries': [row.model_dump() for row in rows]})))
                        current.update(chapters_done=len(entries), last_batch_seconds=round(perf_counter() - started))
                    save_workflow(c, current)
            proposal = GuideProposal(entries=entries)
            self.validate_stage(stage, proposal.entries)
            self.build_changes(stage, sources, proposal.entries, target)
            with self.store.connect(project_id, True) as c:
                current = read_workflow(c)
                status = c.execute('SELECT status FROM runs WHERE id=?', (run_id,)).fetchone()[0]
                if current['run_id'] != run_id or status not in ACTIVE:
                    return
                c.execute('INSERT INTO proposals VALUES (?,?,?,?,NULL)', (str(uuid4()), run_id, 'pending', dump(proposal.model_dump())))
                c.execute("UPDATE runs SET status='awaiting_review' WHERE id=?", (run_id,))
        except asyncio.CancelledError:
            return
        except Exception as exc:
            message = exc.message if isinstance(exc, DomainError) else (
                f'模型返回的 JSON 或条目类型不符合「{STAGES[stage][0]}」的格式。请重试。' if isinstance(exc, ValidationError)
                else '阶段生成中断，请检查接口后重试。')
            if stage == 4 and not message.startswith('细纲第'):
                message = f'细纲第 {min(index + 1, len(batches))} 批：{message}'
            self.tasks.debug.record('generation', message, exception=exc, project_id=project_id, run_id=run_id, stage=stage)
            self.tasks.progress(project_id, run_id, 'failed', error=message)

    async def generate_batch(self, project_id, run_id, workflow, sources, target, batch, feedback, config, entries):
        stage = workflow['stage']
        messages = self.messages(workflow, sources, target, batch, feedback, entries)
        schema = FineProposal if batch else WorldGuideProposal if stage == 1 else GuideProposal
        limit = 700 + batch['count'] * 420 if batch else OUTPUT_LIMIT
        for attempt in range(2 if batch and config else 1):
            if config:
                request = SimpleNamespace(max_output_tokens=limit)
                context = {'messages': messages, 'estimated_input_tokens': sum(len(m['content']) for m in messages)}
                output = await self.tasks.compatible_output(project_id, run_id, request, context, config)
            else:
                await asyncio.sleep(.1)
                output = dump({'entries': mock_entries(stage, workflow['concept'], target, batch)})
            try:
                rows = parse_single_proposal(output, schema).entries
                if not batch:
                    return rows
                self.validate_stage(stage, rows)
                if len(rows) != batch['count']:
                    raise DomainError(f"本批需要 {batch['count']} 章，模型返回了 {len(rows)} 章。")
                return [row.model_copy(update={'key': f"chapter_{number}", 'parent_ref': batch['parent_id'], 'chapter_count': None})
                        for number, row in enumerate(rows, start=batch['first'])]
            except (ValidationError, DomainError):
                if not batch or not config or attempt == 1:
                    raise
                messages[0]['content'] += '\n上次的 JSON 或章节数未通过校验。严格按指定章数输出，每章用一个简短的单行 body。'

    @staticmethod
    def validate_stage(stage, entries):
        kinds = {row.kind for row in entries}
        if not kinds <= KINDS[stage] or any(not row.title.strip() or not row.body.strip() for row in entries):
            raise DomainError('提案包含不符合本阶段的条目或空内容。')
        if (stage in {0, 2, 5} and len(entries) != 1 or stage == 1 and not WORLD_AND_CHARACTERS <= kinds
                or stage == 3 and sum(row.kind == 'book' for row in entries) != 1
                or stage == 4 and 'chapter' not in kinds):
            raise DomainError('提案缺少本阶段需要的完整内容。')
        if len({row.key for row in entries}) != len(entries):
            raise DomainError('提案内条目的编号重复。')

    def recoverable_world(self, c, run_id):
        row = c.execute("SELECT output,usage_json,context_json FROM runs WHERE id=? AND status='failed'", (run_id,)).fetchone()
        if not row or not row['output'] or json.loads(row['usage_json'] or '{}').get('finish_reason') != 'stop':
            return None
        try:
            context = json.loads(row['context_json'])
            self.tasks.check_sources(c, context)
            proposal = parse_single_proposal(row['output'], WorldGuideProposal)
            self.validate_stage(1, proposal.entries)
            self.build_changes(1, self.store.all(c), proposal.entries, None)
            return proposal
        except (DomainError, ValidationError):
            return None

    def review(self, project_id, data):
        with self.store.connect(project_id, True) as c:
            workflow = read_workflow(c)
            if not workflow or workflow['run_id'] != data.run_id:
                raise DomainError('该提案已处理或不是当前阶段。', 409)
            run = c.execute("SELECT context_json FROM runs WHERE id=? AND status='awaiting_review'", (data.run_id,)).fetchone()
            original = c.execute("SELECT id,payload_json FROM proposals WHERE run_id=? AND status='pending'", (data.run_id,)).fetchone()
            if not run or not original:
                raise DomainError('当前没有待确认的草案。', 409)
            context = json.loads(run[0])
            self.tasks.check_sources(c, context)
            expected = GuideProposal.model_validate_json(original['payload_json'])
            structure = lambda rows: [(row.key, row.kind, row.parent_ref) for row in rows]
            if structure(data.entries) != structure(expected.entries):
                raise DomainError('草案的结构已变化。请先在审阅区编辑标题和内容。', 409)
            stage = workflow['stage']
            self.validate_stage(stage, data.entries)
            existing = self.store.all(c)
            target = context['target']
            fine_slots = {}
            if stage == 4 and (planned_round := context.get('fine_batches')):
                remaining = outline_batches(existing)
                if fine_review_batches(remaining) != planned_round:
                    raise DomainError('章节计划或已有细纲已变化，请重新生成本轮细纲。', 409)
                fine_slots = {f"chapter_{batch['first'] + offset}": batch['slot'] + offset
                              for batch in planned_round for offset in range(batch['count'])}
                if data.next_step == 'fine_outline' and sum(batch['count'] for batch in remaining) <= len(fine_slots):
                    raise DomainError('本轮已覆盖剩余计划章数，可以开始写正文。', 409)
            elif data.next_step == 'fine_outline':
                raise DomainError('当前草案可确认后进入正文。', 409)
            if target and any(not item['deleted'] and item['kind'] == 'manuscript' and item['chapter_id'] == target['id'] for item in existing):
                raise DomainError('该章已有正文，请在编辑器里处理这份正文。', 409)
            changes = self.build_changes(stage, existing, data.entries, target, fine_slots)
            result = self.store.apply(c, changes, 'guide_confirm')
            for entity_id in changes:
                c.executemany('INSERT INTO dependencies VALUES (?,?,?)',
                              [(entity_id, ref['id'], ref['revision']) for ref in context['refs']])
            c.execute("UPDATE proposals SET status='applied',result_json=? WHERE id=?", (dump(result), original['id']))
            c.execute("UPDATE runs SET status='completed' WHERE id=?", (data.run_id,))
            if stage == 4:
                clear_fine_outline(c)
            workflow.update(run_id=None, error=None, stage=stage + 1 if stage < 5 else 5)
            if stage == 4 and data.next_step == 'fine_outline':
                workflow['stage'] = 4
            if stage == 5:
                current_items = self.store.all(c)
                chapters, finished = writing_progress(current_items)
                done = sum(ch['id'] in finished for ch in chapters)
                next_stage = after_last_manuscript(current_items) if done == len(chapters) else 5
                workflow.update(chapters_done=done, chapters_total=len(chapters), stage=next_stage)
            save_workflow(c, workflow)
        return {**self.advance(project_id), 'accepted_ids': list(changes)}

    @staticmethod
    def build_changes(stage, items, entries, target, fine_slots=None):
        ids = {row.key: str(uuid4()) for row in entries}
        new_by_key = {row.key: row for row in entries}
        existing = {item['id']: item for item in items if not item['deleted']}
        orders, changes = {}, {}
        for item in existing.values():
            bucket = (item['parent_id'], 'tree' if item['kind'] in TREE else item['kind'])
            orders[bucket] = max(orders.get(bucket, 0), item['order'])
        for row in entries:
            parent = row.parent_ref
            if parent:
                owner = new_by_key.get(parent)
                parent_kind = owner.kind if owner else existing.get(parent, {}).get('kind')
                if row.kind not in TREE or parent_kind not in TREE or LEVEL[parent_kind] >= LEVEL[row.kind]:
                    raise DomainError('提案中有无效的大纲层级。')
                parent = ids.get(parent, parent)
            elif (stage == 3 and row.kind != 'book') or stage == 4:
                raise DomainError('大纲或细纲缺少父条目。')
            bucket = (parent, 'tree' if row.kind in TREE else row.kind)
            orders[bucket] = orders.get(bucket, 0) + 1024
            attributes = {}
            if stage == 2:
                attributes = {'guide_role': 'outline_constraints', 'core': True}
            if row.chapter_count and row.kind in {'book', 'volume', 'arc'}:
                attributes['planned_chapters'] = row.chapter_count
            if fine_slots and row.key in fine_slots:
                attributes.update(guide_slot=fine_slots[row.key], guide_parent=parent)
            if target:
                attributes['outline_revision'] = target['revision']
            changes[ids[row.key]] = EntityInput(kind=row.kind, title=row.title, body=row.body, status='Canon',
                                               parent_id=parent, chapter_id=target['id'] if target else None,
                                               order=orders[bucket], finalized=stage == 5, attributes=attributes).model_dump()
        return changes

    def control(self, project_id, data):
        cancel = None
        with self.store.connect(project_id, True) as c:
            workflow = read_workflow(c)
            if not workflow or workflow['stage'] == 6:
                raise DomainError('没有正在进行的流程。', 409)
            if data.run_id != workflow['run_id']:
                raise DomainError('流程状态已更新，请重新查看后操作。', 409)
            row = c.execute('SELECT status FROM runs WHERE id=?', (data.run_id,)).fetchone()
            status = row[0] if row else None
            if data.action == 'recover':
                proposal = self.recoverable_world(c, data.run_id) if workflow['stage'] == 1 else None
                if proposal is None:
                    raise DomainError('这次生成没有可恢复的完整草案。', 409)
                c.execute('INSERT INTO proposals VALUES (?,?,?,?,NULL)', (str(uuid4()), data.run_id, 'pending', dump(proposal.model_dump())))
                c.execute("UPDATE runs SET status='awaiting_review', error=NULL WHERE id=?", (data.run_id,))
                workflow.update(error=None, batch_done=workflow['batch_total'])
            elif data.action in {'pause', 'stop'}:
                workflow['paused'] = True
                if data.action == 'stop' and status in ACTIVE:
                    cancel = data.run_id
                    c.execute("UPDATE runs SET status='cancelled' WHERE id=?", (cancel,))
            elif data.action in {'retry', 'skip'}:
                if status in ACTIVE:
                    raise DomainError('当前仍在生成，请先停止。', 409)
                if data.action == 'skip' and workflow['stage'] == 5:
                    raise DomainError('正文阶段按章审核，可暂停或手动定稿。', 409)
                if data.action == 'skip' and workflow['stage'] == 4:
                    chapters, finished = writing_progress(self.store.all(c))
                    if not any(chapter['id'] not in finished for chapter in chapters):
                        raise DomainError('请先确认至少一章细纲，再开始写正文。', 409)
                if status == 'awaiting_review':
                    c.execute("UPDATE proposals SET status='rejected' WHERE run_id=? AND status='pending'", (data.run_id,))
                    c.execute("UPDATE runs SET status='completed' WHERE id=?", (data.run_id,))
                if workflow['stage'] == 4 and (status == 'awaiting_review' or data.action == 'skip'):
                    clear_fine_outline(c)
                workflow.update(paused=False, run_id=None, error=None)
                if data.action == 'skip':
                    workflow['stage'] += 1
            else:
                workflow['paused'] = False
                if status in {'failed', 'cancelled', 'interrupted'}:
                    workflow['run_id'] = None
            save_workflow(c, workflow)
        if cancel and (worker := self.tasks.workers.get(cancel)):
            worker.cancel()
        return self.advance(project_id, data.feedback)


def mock_entries(stage, concept, target, batch):
    def entry(key, kind, title, text, parent=None, count=None):
        return dict(key=key, kind=kind, title=title, body=text, parent_ref=parent, chapter_count=count)

    if stage == 0:
        return [entry('idea', 'idea', '核心创意', '概念：' + concept + '\n主角必须为一个意外的选择承担后果。')]
    if stage == 1:
        return [entry('world', 'world', '世界规则', '力量必须付出代价。'), entry('hero', 'character', '主角', '动机：查明意外背后的真相。')]
    if stage == 2:
        return [entry('rule', 'world', '初步大纲约束', '视角紧跟主角。结局回应开篇的选择。')]
    if stage == 3:
        return [entry('book', 'book', '全书总纲', '从发现真相，到为选择负责。'),
                entry('volume', 'volume', '第一卷', '意外迫使主角改变计划。', 'book'),
                entry('arc', 'arc', '主线故事弧', '追查真相，并做出最后的选择。', 'volume', 2)]
    if batch:
        return [entry(f'c{i}', 'chapter', f'第 {i} 章', f'第 {i} 章安排：主角追查线索，并直面这一章的选择。')
                for i in range(batch['first'], batch['first'] + batch['count'])]
    return [entry('prose', 'manuscript', target['title'], '【模拟正文】\n\n门外的脚步声停了。他将手中的信折起，决定走出去。')]
