"""Project-wide generation with a human checkpoint between each stage and chapter."""

import asyncio
import json
from time import perf_counter
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from pydantic import Field, ValidationError, field_validator

from .card_review import CardAudit, CardNeed, CardNeeds, CardType, card_catalog, resolve_cards, unique_needs
from .schemas import EntityInput, Kind, StrictModel
from .storage import DomainError, LEVEL, TREE, dump, now
from .story_arcs import available_arcs, chapter_offset, continuation_sources, ordered_tree, outline_spec
from .story_states import StateChange, StateText, state_context, story_states, with_story_states
from .tasks import ACTIVE, chapter_order, parse_single_proposal
from .writing_modules import (MODULE_FIELDS, ChapterCount, ChapterOptions, ModuleValue,
                              chapter_defaults, module_kind, render_modules)

STAGES = (
    ('想法灵感', '把概念展开为一份创意，写清主角、核心矛盾、卖点和故事走向。只生成 idea。'),
    ('世界观和人物', '至少生成一条 world 和一条 character。kind 只能填写这两种值。势力、地点和规则都用 world，人物用 character。'
                  '写清规则、限制、人物动机与关系，剧情走向留到大纲阶段。'),
    ('初步大纲约束', '只生成一份 world 条目，写清不可违背的设定、叙事视角、结构和结局约束。'),
    ('大纲', '根据创作进度生成当前故事弧的大纲。'),
    ('细纲', '每章只写一条 chapter，按字段交代目标、关键事件、场景顺序、结果、章末钩子和信息揭示。每章字段合计约 180 至 260 字。'),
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
    genre: str = Field(default='', max_length=1000)
    hook: str = Field(default='', max_length=2000)
    feedback: str = Field(default='', max_length=8000)
    fine_count: ChapterCount | None = None
    chapter_options: ChapterOptions | None = None
    confirm_before_generation: bool = False


class WorkflowControl(StrictModel):
    action: Literal['generate', 'pause', 'resume', 'retry', 'stop', 'skip', 'recover', 'use_arc', 'reference_arc', 'extend_arc',
                    'new_arc', 'new_volume', 'ending_arc', 'finish_story', 'return_to_arc',
                    'plan_fine', 'preview_volume', 'return_to_prose', 'reopen_arc']
    feedback: str = Field(default='', max_length=8000)
    run_id: str | None = None
    arc_id: str | None = None
    fine_count: ChapterCount | None = None
    chapter_options: ChapterOptions | None = None
    prepare_next: bool = False


class GuideEntry(StrictModel):
    key: str = Field(pattern=r'^[A-Za-z0-9_-]{1,80}$')
    kind: Kind
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(default='', max_length=2_000_000)
    modules: dict[str, ModuleValue] = Field(default_factory=dict, max_length=12)
    parent_ref: str | None = Field(default=None, max_length=80)
    chapter_count: int | None = Field(default=None, ge=1, le=100)
    card_name: str | None = Field(default=None, max_length=120)
    card_type: CardType | None = None


class GuideProposal(StrictModel):
    entries: list[GuideEntry] = Field(max_length=4000)
    card_audit: CardAudit | None = None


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
    body: str = Field(default='', max_length=700)


class FineProposal(GuideProposal):
    entries: list[FineChapter] = Field(min_length=1, max_length=FINE_BATCH)


class WorkflowReview(GuideProposal):
    run_id: str
    next_step: Literal['manuscript', 'fine_outline', 'plan_ahead', 'adopt_arc'] = 'manuscript'
    arc_id: str | None = None
    fine_count: ChapterCount | None = None
    chapter_options: ChapterOptions | None = None
    prepare_next: bool = False
    deferred_cards: list[str] = Field(default_factory=list, max_length=80)
    card_matches: dict[str, str] = Field(default_factory=dict, max_length=80)
    acknowledge_card_error: bool = False
    state_edits: dict[str, StateText] = Field(default_factory=dict, max_length=48)


class CardRetry(StrictModel):
    run_id: str
    entries: list[GuideEntry] = Field(max_length=4000)
    feedback: str = Field(default='', max_length=8000)
    recheck: bool = False
    deferred_cards: list[str] = Field(default_factory=list, max_length=80)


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


def writing_progress(items, arc_id=None):
    canon = canonical_entries(items)
    # Include draft containers when determining the reading order of confirmed chapters.
    order = chapter_order(items)
    chapters = sorted((item for item in canon if item['kind'] == 'chapter' and item['id'] in order
                       and (not arc_id or item['parent_id'] == arc_id)),
                      key=lambda item: order[item['id']])
    finished = {item['chapter_id'] for item in canon if item['kind'] == 'manuscript' and item['finalized']}
    return chapters, finished


def outline_batches(items, arc_id=None, planning_ahead=False):
    outline = [item for item in canonical_entries(items) if item['kind'] in {'book', 'volume', 'arc'}
               and (not arc_id or item['id'] == arc_id)]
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
    batches, chapter_number = [], chapter_offset(items, arc_id, include_confirmed=planning_ahead) + 1 if arc_id else 1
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
    if not arc_id and chapter_number > 2001:
        raise DomainError('全书大纲超过自动创作流程的 2000 章上限，请调整计划章数。')
    return batches


def fine_scopes(workflow, items):
    arc_id = workflow.get('arc_id')
    volume_id = workflow.get('volume_id')
    if not arc_id or not volume_id:
        return [arc_id]
    arcs = [row['id'] for row in available_arcs(items) if row['status'] == 'Canon' and row['parent_id'] == volume_id]
    return arcs[arcs.index(arc_id):] if arc_id in arcs else []


def fine_scopes_with_gaps(workflow, items, *, after=None):
    scopes = fine_scopes(workflow, items)
    if after is not None:
        scopes = scopes[scopes.index(after) + 1:] if after in scopes else []
    return [scope for scope in scopes if outline_batches(items, scope)]


def fine_review_batches(batches, count=FINE_REVIEW_CHAPTERS):
    selected, remaining = [], count
    for batch in batches:
        if not remaining:
            break
        count = min(batch['count'], remaining)
        selected.append({**batch, 'count': count})
        remaining -= count
    return selected


def restored_chapter_order(items, parent, slot, appended_order):
    siblings = [row for row in items if row['kind'] == 'chapter' and row['parent_id'] == parent and not row['deleted']]
    following = [row['order'] for row in siblings if row['attributes'].get('guide_parent') == parent
                 and type(row['attributes'].get('guide_slot')) is int and row['attributes']['guide_slot'] > slot]
    if not following:
        return appended_order
    upper = min(following)
    lower = max((row['order'] for row in siblings if row['order'] < upper), default=upper - 1024)
    return lower + 1 if lower + 1 < upper else appended_order


def after_last_manuscript(items, arc_id=None):
    try:
        if outline_batches(canonical_entries(items), arc_id):
            return 4
    except DomainError:
        # Keep the confirmed manuscript and report invalid outline settings in the fine outline stage.
        return 4
    return 3 if arc_id else 6


def set_progress_stage(workflow, stage):
    workflow.update(stage=stage, arc_boundary=stage == 3 and bool(workflow.get('arc_id')))
    if stage != 4:
        workflow.pop('fine_plan_arc_id', None)
    if stage != 5:
        workflow['chapter_title'] = None
        workflow.pop('chapter_id', None)


def finish_arc_stage(workflow, items):
    arc_id = workflow.get('arc_id')
    stage = after_last_manuscript(items, arc_id)
    if stage != 3 or not workflow.get('volume_id'):
        return stage
    arcs = sorted((row for row in canonical_entries(items) if row['kind'] == 'arc'
                   and row['parent_id'] == workflow['volume_id']), key=lambda row: (row['order'], row['id']))
    index = next((index for index, row in enumerate(arcs) if row['id'] == arc_id), len(arcs))
    for row in arcs[index + 1:]:
        chapters, finished = writing_progress(items, row['id'])
        if any(chapter['id'] not in finished for chapter in chapters):
            workflow['arc_id'] = row['id']
            workflow.pop('chapter_id', None)
            return 5
        if after_last_manuscript(items, row['id']) == 4:
            workflow['arc_id'] = row['id']
            workflow.pop('chapter_id', None)
            return 4
    return 3


def reopenable_arc(workflow, items):
    boundary = workflow.get('arc_boundary')
    if workflow.get('run_id') or not (boundary or workflow.get('awaiting_input') and workflow['stage'] in {4, 5}):
        return None
    arc_id = workflow.get('arc_id')
    arcs = [row for row in available_arcs(items) if row['status'] == 'Canon']
    current = next((row for row in arcs if row['id'] == arc_id), None)
    if not current:
        return None
    chapters, finished = writing_progress(items)
    last = next((row for row in reversed(chapters) if row['id'] in finished), None)
    if not last:
        return None
    if boundary:
        previous = current
    else:
        siblings = [row for row in arcs if row['parent_id'] == current['parent_id']]
        index = siblings.index(current)
        if not index:
            return None
        previous = siblings[index - 1]
    if last['parent_id'] != previous['id']:
        return None
    if any(row['parent_id'] == previous['id'] and row['id'] not in finished for row in chapters):
        return previous
    return previous if after_last_manuscript(items, previous['id']) == 4 else None


def missing_prerequisite(c, workflow, items):
    if not workflow or (workflow['stage'] not in {4, 5} and not workflow.get('volume_card_review')):
        return None
    by_id = {row['id']: row for row in canonical_entries(items)}
    arc_id, volume_id, book_id = (workflow.get(key) for key in ('arc_id', 'volume_id', 'book_id'))
    if (arc_id and arc_id not in by_id or volume_id and (volume_id not in by_id or by_id.get(arc_id, {}).get('parent_id') != volume_id)
            or book_id and (book_id not in by_id or by_id.get(volume_id, {}).get('parent_id') != book_id)):
        return 3, '当前上层大纲已缺失或移出正式范围，请先生成或选用大纲。'
    if workflow.get('volume_card_review'):
        return None
    has_outline = any(row['kind'] in {'book', 'volume', 'arc'} for row in by_id.values())
    if workflow['stage'] == 4:
        fine_arc = workflow.get('fine_plan_arc_id')
        if fine_arc and fine_arc not in fine_scopes(workflow, items):
            return 5, '提前规划的故事弧已变化，已回到当前正文进度。'
        return None if has_outline else (3, '当前还没有正式大纲，请先生成一卷大纲。')
    chapters, finished = writing_progress(items, arc_id)
    chapter_id = workflow.get('chapter_id')
    if not chapter_id and workflow.get('run_id'):
        run = c.execute('SELECT context_json FROM runs WHERE id=?', (workflow['run_id'],)).fetchone()
        if run:
            chapter_id = (json.loads(run[0]).get('target') or {}).get('id')
    if not chapters or chapter_id and not any(chapter['id'] == chapter_id for chapter in chapters):
        if not has_outline:
            return 3, '当前缺少大纲和对应细纲，请先生成一卷大纲。'
        return 4, '对应的章节细纲已缺失，请先生成或确认细纲。'
    next_chapter = next((chapter for chapter in chapters if chapter['id'] not in finished), None)
    next_slot = next_chapter['attributes'].get('guide_slot') if next_chapter else None
    if arc_id and type(next_slot) is int and next_chapter['attributes'].get('guide_parent') == arc_id:
        try:
            missing = outline_batches(canonical_entries(items), arc_id)
        except DomainError:
            return 4, '当前大纲的章数计划有变，请先检查细纲。'
        if missing and missing[0]['slot'] < next_slot:
            return 4, '前面的章节细纲已缺失，请先补齐再写正文。'
    return None


class CreationWorkflow:
    def __init__(self, store, tasks):
        self.store = store
        self.tasks = tasks

    def finish_arc(self, c, workflow, items):
        arc_id = workflow.get('arc_id')
        stage = finish_arc_stage(workflow, items)
        if arc_id and (stage == 3 or workflow.get('arc_id') != arc_id):
            changes = {}
            for card in canonical_entries(items):
                states = story_states(card)
                if any(row['arc_id'] == arc_id and row.get('status') == 'planned' for row in states):
                    changes[card['id']] = with_story_states(card, [
                        {**row, 'status': 'active'} if row['arc_id'] == arc_id and row.get('status') == 'planned' else row
                        for row in states])
            if changes:
                self.store.apply(c, changes, 'guide_arc_states')
        return stage

    def redirect_missing_prerequisite(self, project_id):
        with self.store.connect(project_id) as c:
            workflow = read_workflow(c)
            if not workflow or (workflow['stage'] not in {4,5} and not workflow.get('volume_card_review')) or not missing_prerequisite(c, workflow, self.store.all(c)):
                return False
        with self.store.connect(project_id, True) as c:
            workflow = read_workflow(c)
            redirect = missing_prerequisite(c, workflow, self.store.all(c))
            if not redirect:
                return False
            stage, message = redirect
            if (run_id := workflow['run_id']):
                c.execute("UPDATE proposals SET status='rejected' WHERE run_id=? AND status='pending'", (run_id,))
                c.execute("UPDATE runs SET status='cancelled',error=? WHERE id=? AND status IN ('queued','preparing','running','validating','awaiting_review')", (message, run_id))
            if stage == 3:
                for key in ('arc_id', 'volume_id', 'book_id', 'outline_mode', 'ending_arc', 'volume_card_review'):
                    workflow.pop(key, None)
            clear_fine_outline(c)
            workflow.pop('generation_options', None)
            set_progress_stage(workflow, stage)
            workflow.update(run_id=None, error=None, return_note=message, paused=False, awaiting_input=True,
                            chapters_done=0, chapters_total=0, batch_done=0, batch_total=0)
            save_workflow(c, workflow)
        if worker := self.tasks.workers.get(run_id):
            worker.get_loop().call_soon_threadsafe(worker.cancel)
        return True

    def view(self, project_id):
        self.redirect_missing_prerequisite(project_id)
        with self.store.connect(project_id) as c:
            workflow = read_workflow(c)
            if not workflow:
                return {'workflow': None}
            if workflow['stage'] >= 3:
                items = self.store.all(c)
                arc_id = workflow.get('arc_id')
                arcs = available_arcs(items)
                suggested = arcs[0]['id'] if arcs else None
                if arc_id:
                    index = next((index for index, row in enumerate(arcs) if row['id'] == arc_id), -1)
                    if index + 1 < len(arcs):
                        suggested = arcs[index + 1]['id']
                elif arcs:
                    chapters, finished = writing_progress(items)
                    current = next((ch for ch in chapters if ch['id'] not in finished), chapters[-1] if chapters else None)
                    if current:
                        suggested = current['parent_id']
                workflow['arc_title'] = next((row['title'] for row in arcs if row['id'] == arc_id), None)
                workflow['volume_title'] = next((row['title'] for row in items if row['id'] == workflow.get('volume_id') and not row['deleted']), None)
                workflow['available_arcs'] = [{'id': row['id'], 'title': row['title'], 'reference': row['status'] == 'Draft'}
                                              for row in arcs if row['id'] != arc_id]
                workflow['suggested_arc_id'] = suggested
                if reopen := reopenable_arc(workflow, items):
                    workflow['reopen_arc'] = {'id': reopen['id'], 'title': reopen['title']}
            row = c.execute('SELECT id,status,error,context_json FROM runs WHERE id=?', (workflow['run_id'],)).fetchone()
            run = dict(row) if row else None
            if run:
                context = json.loads(run.pop('context_json'))
                run['fine_count'] = context.get('fine_count')
                run['chapter_options'] = context.get('chapter_options')
                run['feedback'] = context.get('feedback', '')
            if workflow['stage'] == 5:
                workflow['chapter_defaults'] = chapter_defaults(canonical_entries(items))
                if workflow.get('awaiting_input'):
                    chapters, finished = writing_progress(items, arc_id)
                    target = next((chapter for chapter in chapters if chapter['id'] not in finished), None)
                    workflow.update(chapter_title=target['title'] if target else None,
                                    chapters_done=sum(row['id'] in finished for row in chapters), chapters_total=len(chapters))
                    try:
                        workflow['can_plan_fine'] = bool(fine_scopes_with_gaps(workflow, items))
                    except DomainError:
                        workflow['can_plan_fine'] = True
            if workflow['stage'] == 4:
                chapters, finished = writing_progress(items, arc_id)
                workflow['can_write_current'] = any(chapter['id'] not in finished for chapter in chapters)
                workflow['fine_checkpoint'] = c.execute('SELECT 1 FROM meta WHERE key=?', (FINE_PLAN,)).fetchone() is not None
                fine_arc = workflow.get('fine_plan_arc_id', arc_id)
                workflow['fine_plan_title'] = next((row['title'] for row in arcs if row['id'] == fine_arc and fine_arc != arc_id), None)
                if fine_arc:
                    try:
                        workflow['fine_next_arc'] = bool(fine_scopes_with_gaps(workflow, items, after=fine_arc))
                    except DomainError:
                        workflow['fine_next_arc'] = False
            if run and run['status'] == 'awaiting_review':
                proposal = c.execute("SELECT payload_json FROM proposals WHERE run_id=? AND status='pending'", (run['id'],)).fetchone()
                if proposal:
                    draft = GuideProposal.model_validate_json(proposal[0])
                    run['entries'] = [entry.model_dump() for entry in draft.entries]
                    if draft.card_audit:
                        cards = self.store.all(c)
                        run['card_review'] = {
                            'error': draft.card_audit.error,
                            'scanned': draft.card_audit.scanned,
                            'requirements': resolve_cards(draft.card_audit.needs, card_catalog(cards), draft.entries),
                        }
                        if context.get('volume_card_review'):
                            titles = {row['id']: row['title'] for row in cards if not row['deleted']}
                            run['card_review']['state_changes'] = [
                                {'key': row.key, **row.model_dump(), 'card_title': titles.get(row.card_id),
                                 'arc_title': titles.get(row.arc_id)} for row in draft.card_audit.state_changes
                                if row.card_id in titles and row.arc_id in titles]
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
                        'rolling_outline': data.stage <= 3,
                        'chapters_done': 0, 'chapters_total': 0, 'batch_done': 0, 'batch_total': 0}
            workflow['idea_seed'] = {'concept': concept, **{key: value.strip() for key, value in
                                     {'genre': data.genre, 'hook': data.hook}.items() if value.strip()}}
            workflow['confirm_before_generation'] = data.confirm_before_generation
            self.generation_options(workflow, data, data.feedback)
            save_workflow(c, workflow)
        return self.advance(project_id, data.feedback)

    @staticmethod
    def generation_options(workflow, data, feedback=''):
        options = {'feedback': feedback.strip()}
        if data.fine_count is not None:
            options['fine_count'] = data.fine_count
        if data.chapter_options is not None:
            options['chapter_options'] = data.chapter_options.model_dump()
        workflow['generation_options'] = options

    @staticmethod
    def prepare_generation(workflow):
        workflow['awaiting_input'] = bool(workflow.get('confirm_before_generation') and
                                          workflow['stage'] < 6 and not workflow.get('arc_boundary'))

    def resume_outline_preview(self, c, workflow):
        workflow.update(outline_mode=None, run_id=None, error=None)
        if previous := workflow.pop('preview_return', None):
            set_progress_stage(workflow, 4)
            if 'fine_plan_arc_id' in previous:
                workflow['fine_plan_arc_id'] = previous['fine_plan_arc_id']
            workflow['generation_options'] = previous['options']
            return
        items = self.store.all(c)
        chapters, finished = writing_progress(items, workflow.get('arc_id'))
        stage = 5 if any(row['id'] not in finished for row in chapters) else self.finish_arc(c, workflow, items)
        set_progress_stage(workflow, stage)

    def advance(self, project_id, feedback=''):
        if self.redirect_missing_prerequisite(project_id):
            return self.view(project_id)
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
            if not workflow or workflow['paused'] or workflow['run_id'] or workflow['stage'] == 6 or workflow.get('arc_boundary') or workflow.get('awaiting_input'):
                return
            if c.execute("SELECT 1 FROM runs WHERE status IN ('queued','preparing','running','validating')").fetchone():
                raise DomainError('该项目已有生成任务。等任务结束后可以重试。', 409)
            stage = workflow['stage']
            options = workflow.get('generation_options', {})
            feedback = options.get('feedback', feedback)
            fine_count = options.get('fine_count', FINE_REVIEW_CHAPTERS)
            chapter_options = options.get('chapter_options', {})
            items = self.store.all(c)
            sources = canonical_entries(items)
            arc_id = workflow.get('arc_id')
            fine_arc = workflow.get('fine_plan_arc_id', arc_id)
            planning_ahead = fine_arc != arc_id
            if arc_id and not any(row['id'] == arc_id and row['kind'] == 'arc' for row in sources):
                raise DomainError('当前故事弧已移除或转为草案，请重新选择要继续的故事弧。')
            target = None
            batches = [None]
            spec = None
            card_scope = []
            if stage == 3 and workflow.get('volume_card_review'):
                scope_id = workflow.get('volume_id') or workflow.get('arc_id')
                card_scope = [row for row in sources if row['id'] == scope_id or
                              row['parent_id'] == scope_id and row['kind'] == 'arc'] if scope_id else []
                if not card_scope:
                    workflow.update(volume_card_review=False, volume_id=None, arc_id=None, book_id=None,
                                    outline_mode=None, arc_boundary=False, awaiting_input=True,
                                    return_note='本卷大纲已缺失，请先重新生成大纲。')
                    save_workflow(c, workflow)
                    return
                sources = [*card_scope, *(row for row in sources if row['kind'] in {'world', 'character'})]
            elif stage == 3:
                workflow['rolling_outline'] = True
                spec = outline_spec(workflow, sources)
                sources = continuation_sources(sources, arc_id, include_volume_arcs=spec['mode'] == 'preview')
            if stage == 4:
                planned = outline_batches(items, fine_arc, planning_ahead=planning_ahead)
                batches = fine_review_batches(planned, fine_count)
                if not batches:
                    chapters, finished = writing_progress(items, arc_id)
                    if any(ch['id'] not in finished for ch in chapters):
                        set_progress_stage(workflow, 5)
                        workflow['error'] = None
                        self.prepare_generation(workflow)
                        save_workflow(c, workflow)
                        return not workflow['awaiting_input']
                    if after_last_manuscript(items, arc_id) == 4:
                        raise DomainError('已有手写细纲占用计划章位。请先把要写的章节设为正式。')
                    if not chapters:
                        raise DomainError('开始细纲前，请先确认总纲、卷纲或故事弧。')
                    next_stage = self.finish_arc(c, workflow, items)
                    set_progress_stage(workflow, next_stage)
                    workflow['error'] = None
                    self.prepare_generation(workflow)
                    save_workflow(c, workflow)
                    return next_stage in {4, 5} and not workflow['awaiting_input']
            if stage == 5:
                chapters, finished = writing_progress(items, arc_id)
                workflow.update(chapters_done=sum(ch['id'] in finished for ch in chapters), chapters_total=len(chapters))
                if not chapters:
                    raise DomainError('还没有正式的章节细纲。请回到细纲阶段生成，或手动确认章节大纲。')
                target = next((ch for ch in chapters if ch['id'] not in finished), None)
                if target is None:
                    next_stage = self.finish_arc(c, workflow, items)
                    set_progress_stage(workflow, next_stage)
                    workflow['error'] = None
                    self.prepare_generation(workflow)
                    save_workflow(c, workflow)
                    return next_stage in {4, 5} and not workflow['awaiting_input']
                drafts = [item for item in items if not item['deleted'] and item['kind'] == 'manuscript'
                          and item['chapter_id'] == target['id']]
                if drafts:
                    raise DomainError('下一章已有手写正文。请在编辑器中定稿，或移动该草稿后再继续生成。')
            config = self.tasks.providers.current() if workflow['provider'] == 'compatible' else None
            if config and not config.configured:
                raise DomainError('请先配置模型 API，再重试当前阶段。')
            if stage == 5:
                global_chapters, _ = writing_progress(items)
                previous = [ch['id'] for ch in global_chapters[:global_chapters.index(target)]][-2:]
                if arc_id:
                    ancestors = {arc_id}
                    by_id = {row['id']: row for row in sources}
                    parent = by_id[arc_id]['parent_id']
                    while parent in by_id:
                        ancestors.add(parent)
                        parent = by_id[parent]['parent_id']
                    sources = [row for row in sources if row['kind'] not in {'book', 'volume', 'arc', 'state'}
                               or row['id'] in ancestors or row['chapter_id'] in previous]
                sources = [item for item in sources if item['kind'] not in {'chapter', 'scene', 'manuscript'}
                           or item['id'] == target['id'] or item['parent_id'] == target['id']
                           or (item['finalized'] and item['chapter_id'] in previous)]
            state_inputs = state_context(items, fine_arc if stage == 4 else arc_id if stage == 5 else None, include_plan=stage in {4, 5})
            refs = [{'id': item['id'], 'revision': item['revision']} for item in sources]
            completed = []
            if stage == 4:
                completed, feedback = fine_outline_checkpoint(c, batches, refs, feedback.strip())
                round_size = sum(batch['count'] for batch in batches)
                remaining = sum(batch['count'] for batch in planned) - round_size
                workflow.update(chapters_done=sum(map(len, completed)), chapters_total=round_size, fine_remaining=remaining)
            request = {'task': 'guided_creation', 'stage': stage, 'provider': workflow['provider']}
            context = {'refs': refs, 'target': target, 'feedback': feedback}
            if card_scope:
                context['volume_card_review'] = True
            if stage == 4:
                context['fine_batches'] = batches
                context['fine_count'] = fine_count
            if spec:
                context['outline_spec'] = spec
            if stage == 5:
                context['chapter_options'] = chapter_options
            c.execute('INSERT INTO runs(id,status,request_json,context_json,created_at) VALUES (?,?,?,?,?)',
                      (run_id, 'queued', dump(request), dump(context), now()))
            workflow.update(run_id=run_id, error=None, chapter_title=target['title'] if target else None,
                            batch_done=len(completed), batch_total=len(batches), last_batch_seconds=None)
            workflow['chapter_id'] = target['id'] if target else None
            workflow.pop('return_note', None)
            workflow.pop('generation_options', None)
            save_workflow(c, workflow)
        worker = asyncio.create_task(self.generate(project_id, run_id, {**workflow, 'chapter_options': chapter_options,
                                                                       'story_states': state_inputs}, sources, target, batches, feedback, config, completed, spec, card_scope))
        self.tasks.workers[run_id] = worker
        worker.add_done_callback(lambda _: self.tasks.workers.pop(run_id, None))

    @staticmethod
    def messages(workflow, items, target, batch, feedback, previous_entries, spec=None):
        stage = workflow['stage']
        instructions = STAGES[stage][1]
        if spec:
            mode = spec['mode']
            instructions = ('生成一卷完整大纲，列出本卷开端、发展、高潮和收束所需的全部故事弧。'
                            '按剧情顺序输出至少两个 arc，通常用 2 至 5 个，直到本卷的主要冲突获得阶段性结果。'
                            if spec.get('whole_volume') else '只生成当前要延续的一个 arc。')
            instructions += ('写清各段目标、冲突、关键转折、预期收束和未决伏笔。'
                             '章数是各段预计值，后续剧情保留延展空间。')
            if spec['needs_book']:
                instructions += ' 生成一个 book，简写全书方向、核心矛盾和写作约束。'
            if spec['needs_volume']:
                instructions += ' 生成一个 volume，写清本卷目标、主要矛盾、转折和收束。'
            if mode == 'extend_arc':
                instructions += ' 延长当前故事弧，保留已经发生的剧情。arc.modules 写延展后的完整大纲；chapter_count 是预计新增章数。'
            elif mode == 'ending_arc':
                instructions += ' 设计能收束全书的终卷，回应核心冲突和重要伏笔。'
            elif mode != 'opening':
                instructions += ' 以已定稿正文和有效章后状态为事实接续。大纲与正文冲突时以定稿为准。概括承接的人物变化和未解决的伏笔。'
                if mode == 'preview':
                    instructions += ' 本卷尚未写完的故事弧是后续计划；从整卷预期收束点安排下一卷，勿把计划表述为已发生事实。'
            instructions += ' 全书方向和卷各最多一条；故事弧按本卷推进顺序排列；所有 parent_ref 可留空。'
        if batch:
            parent = next(item for item in items if item['id'] == batch['parent_id'])
            instructions += f" 只为「{parent['title']}」写全书第 {batch['first']} 章起的 {batch['count']} 个章节条目，严格按章序排列。"
        if target:
            instructions += ' 本章设置可覆盖全书的默认字数、叙事视角和文风。当前要写的章节：' + target['title']
        example = 'world' if stage == 1 else 'arc' if spec else sorted(KINDS[stage])[0]
        sample = {'key': 'a1', 'kind': example, 'title': '条目标题', 'body': '完整内容'}
        if not batch:
            sample.update(parent_ref=None, chapter_count=None)
        if stage == 1:
            instructions += ' 单独制卡的具名人物、势力和设定填写 card_name（简名）以及 card_type（character、faction、setting）。势力使用 kind=world。'
            sample.update(card_name='示例设定', card_type='setting')
        kinds = ['world', 'character'] if stage == 1 else [example]
        if spec:
            kinds += [kind for kind in ('book', 'volume') if spec[f'needs_{kind}']]
        for kind in kinds:
            fields = MODULE_FIELDS.get(module_kind(kind, stage))
            if fields:
                instructions += f' {kind} 必须把内容分别写进 modules。字段：' + '、'.join(f'{key}（{label}）' for key, label in fields.items()) + '。除字数外均为字符串，多项使用中文分号；确实没有适用内容可填“暂无”。该条目的 body 留空。'
                if kind == example:
                    sample.update(body='', modules={key: 2500 if key == 'target_words' else label + '示例' for key, label in fields.items()})
        if stage == 2:
            instructions += ' target_words 必须是 1 到 20000 的整数。'
        if spec:
            instructions += ' arc 须填写 chapter_count。'
            sample['chapter_count'] = 8
        schema = {'entries': [sample]}
        system = ('你是中文小说创作助手。把作者已确认的条目作为正式设定；发生冲突时，以正式条目为准。'
                  '每轮写一份连贯的草案，选定一个方向。'
                  '输出一个合法 JSON 对象，entries 内是这份草案的条目，key 不重复。\n'
                  + instructions + '\nJSON 示例：' + dump(schema))
        concept = workflow['concept'][:800] if batch else workflow['concept']
        blocks = ['小说概念：\n' + concept]
        if feedback:
            blocks.append('作者本次生成修改建议：\n' + feedback)
        if stage == 0:
            blocks.append('作者已填写并希望保留的模块：' + dump(workflow.get('idea_seed', {'concept': concept})))
        if target:
            settings = chapter_defaults(items)
            settings.update({key: value for key, value in workflow.get('chapter_options', {}).items()
                             if value is not None and str(value).strip()})
            labels = {'target_words': '目标字数', 'viewpoint': '叙事视角', 'style': '文风',
                      'scenes': '重点场景', 'required_events': '必须保留的情节'}
            if settings:
                blocks.append('本章生成设置：\n' + '\n'.join(f'{labels[key]}：{value}' for key, value in settings.items()))
        chapter_context = previous_entries[-2:]
        if chapter_context:
            blocks.append('前两章细纲：\n' + '\n'.join(f'{item.title}：{(item.body or render_modules("chapter", getattr(item, "modules", {})))[-350:]}' for item in chapter_context))
        if state_inputs := workflow.get('story_states'):
            states = [f"{item['title']}\n{state_inputs[item['id']]}" for item in items if item['id'] in state_inputs]
            if states:
                blocks.append('设定卡的剧情状态。以正式正文已发生的事件为准。\n' + '\n\n'.join(states)[:1600 if batch else 4800])
        current_id = target['id'] if target else batch['parent_id'] if batch else workflow.get('arc_id') if spec else None
        relevant_ids = {current_id} if current_id else set()
        by_id = {item['id']: item for item in items}
        parent_id = by_id.get(current_id, {}).get('parent_id')
        while parent_id and parent_id in by_id:
            relevant_ids.add(parent_id)
            parent_id = by_id[parent_id]['parent_id']

        def required(item):
            return item['id'] == current_id or (item['kind'] in {'world', 'style'} and item['attributes'].get('core', not batch and not spec))

        def priority(item):
            if required(item):
                return 0
            if item['id'] in relevant_ids or item['parent_id'] == current_id and current_id:
                return 1
            if item['kind'] in {'idea', 'character', 'manuscript', 'state'}:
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

    async def generate(self, project_id, run_id, workflow, sources, target, batches, feedback, config, completed, spec, card_scope):
        stage = workflow['stage']
        index = len(completed)
        try:
            self.tasks.progress(project_id, run_id, 'running')
            entries = [entry for rows in completed for entry in rows]
            previous = []
            if stage == 4:
                arc_id = workflow.get('fine_plan_arc_id', workflow.get('arc_id'))
                chapters, finished = writing_progress(sources, arc_id)
                if arc_id and not chapters:
                    if arc_id != workflow.get('arc_id'):
                        # An unwritten predecessor can still provide the last confirmed chapter outlines.
                        for row in ordered_tree(sources):
                            if row['id'] == arc_id:
                                break
                            if row['kind'] == 'chapter':
                                chapters.append(row)
                    else:
                        all_chapters, finished = writing_progress(sources)
                        chapters = [row for row in all_chapters if row['id'] in finished]
                previous = [SimpleNamespace(title=row['title'], body=row['body']) for row in chapters[-2:]]
            for index, batch in enumerate([] if card_scope else batches[len(completed):], start=len(completed)):
                started = perf_counter()
                rows = await self.generate_batch(project_id, run_id, workflow, sources, target, batch, feedback, config, previous + entries[-2:], spec)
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
            if not card_scope:
                self.validate_stage(stage, proposal.entries, spec)
                self.build_changes(stage, sources, proposal.entries, target, spec=spec)
            if stage == 1 or card_scope:
                proposal = await self.audit_cards(project_id, run_id, proposal, sources, card_scope, workflow['concept'], feedback, config)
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

    async def card_model(self, project_id, run_id, config, instruction, data, schema):
        messages = [{'role': 'system', 'content': instruction}, {'role': 'user', 'content': dump(data)}]
        context = {'messages': messages, 'estimated_input_tokens': sum(len(row['content']) for row in messages)}
        output = await self.tasks.compatible_output(project_id, run_id, SimpleNamespace(max_output_tokens=OUTPUT_LIMIT), context, config)
        return parse_single_proposal(output, schema)

    async def audit_cards(self, project_id, run_id, proposal, sources, scope, concept, feedback, config, recheck=False, deferred=()):
        catalog = card_catalog(sources)
        if scope:
            active_states = {item['id']: [row['change'][:440] for row in story_states(item) if row.get('status') == 'active'][-2:]
                             for item in sources if item['kind'] in WORLD_AND_CHARACTERS}
            for entry in catalog:
                if recent := active_states.get(entry['id']):
                    entry['current_state'] = recent
        draft = [row.model_dump() for row in proposal.entries]
        outline = [{'key': row['id'], 'kind': row['kind'], 'title': row['title'], 'content': row['body'][:6000]} for row in scope]
        arc_order = {row['id']: index for index, row in enumerate(sorted(scope, key=lambda row: row['order'])) if row['kind'] == 'arc'}
        prior = proposal.card_audit
        scan = prior is None or not prior.scanned or recheck
        needs = prior.needs if prior else []
        state_changes = prior.state_changes if prior else []
        try:
            if scan:
                if config:
                    instructions = (' 若给出了卷纲及故事弧，同时输出 state_changes 数组；每项含 arc_id、card_id、change。'
                                    '仅用 outline 中 kind=arc 的 key 与 catalog 中已有正式卡的 id。'
                                    '每张卡每弧至多一条，只记录弧末仍影响后续的变化，例如阵营变更、势力易主、重要地点被毁。'
                                    '描述弧结束时的新状态，避免临时动作、重复状态及猜测。没有这样的变化时给空数组。' if scope else '')
                    raw = await self.card_model(project_id, run_id, config, (
                        '核对人物和世界观制卡。读取作者概念、已有草案、已经确认的卷纲及故事弧、正式卡片目录。'
                        '找出当前阶段有关键行动、承担直接关系或人物归属的具名人物、势力和重要设定。'
                        '列出缺卡和已有卡的关键引用；清单必须覆盖已有草案中的关键关系、势力归属和卷中关键情节。'
                        '晚期或仅一笔带过的元素可标 required=false。不要为了补卡发明无关角色。'
                        '输出单个 JSON 对象，字段 needs 为数组，各项包含 name（精确简名）、card_type（character、faction、setting）、'
                        'reason、required、source_key（引用它的草案 key 或大纲 key，可为空）。' + instructions),
                        {'concept': concept, 'draft': draft, 'outline': outline, 'catalog': catalog, 'feedback': feedback}, CardNeeds)
                    needs = unique_needs(raw.needs)
                    card_ids = {row['id'] for row in catalog}
                    scoped = {row.key: row for row in raw.state_changes if row.arc_id in arc_order and row.card_id in card_ids}
                    state_changes = sorted(scoped.values(), key=lambda row: arc_order[row.arc_id])
                else:
                    text = dump([draft, outline])
                    needs = [CardNeed(name=name, card_type=role, reason=reason) for name, role, reason in (
                        ('守夜人', 'character', '为当前情节提供证词或帮助。'), ('巡夜队', 'faction', '负责旧城区秩序。')) if name in text]
                    first_arc = next(iter(arc_order), None)
                    watchman = next((row for row in catalog if '守夜人' in row['names']), None)
                    state_changes = ([StateChange(arc_id=first_arc, card_id=watchman['id'], change='守夜人公开作证，成为主角团的盟友。')]
                                     if first_arc and watchman and '守夜人' in text else [])
        except Exception as error:
            self.tasks.debug.record('generation', '制卡查漏未完成', exception=error, project_id=project_id, run_id=run_id)
            return GuideProposal(entries=proposal.entries, card_audit=CardAudit(needs=needs, state_changes=state_changes, scanned=False,
                                                                                 error='未能完成查漏。已有草案已保留，可以重新核对。'))

        entries = list(proposal.entries)
        rows = resolve_cards(needs, catalog, entries)
        missing = [row for row in rows if row['required'] and row['status'] == 'missing' and row['key'] not in deferred]
        error_message = None
        if missing:
            try:
                if config:
                    added = await self.card_model(project_id, run_id, config, (
                        '只给 missing 中明确列出的名称补一张卡，不重写或复制已有卡，禁止添加其他条目。'
                        '沿用现有关系和卷纲，未知细节用“待定”。输出 JSON 对象，其 entries 数组各项含 key（沿用 missing 的 key）、'
                        'title、card_name（沿用名称）、card_type、kind、modules。人物 kind=character，模块 identity、motivation、goal、relationships。'
                        '势力和设定 kind=world，模块 rules、power、places_factions。模块值用字符串。'),
                        {'missing': missing, 'draft': draft, 'outline': outline, 'concept': concept, 'feedback': feedback}, GuideProposal)
                    proposed = added.entries
                else:
                    proposed = [GuideEntry(key=row['key'], kind='character' if row['card_type'] == 'character' else 'world',
                                           title=row['name'], card_name=row['name'], card_type=row['card_type'],
                                           modules={key: row['reason'] if index == 0 else '待定' for index, key in enumerate(
                                               MODULE_FIELDS['character' if row['card_type'] == 'character' else 'world'])}) for row in missing]
                by_key = {row['key']: row for row in missing}
                used = {entry.key for entry in entries}
                for entry in proposed:
                    wanted = by_key.get(entry.key)
                    if not wanted or entry.key in used:
                        continue
                    kind = 'character' if wanted['card_type'] == 'character' else 'world'
                    if entry.kind != kind or any(not str(entry.modules.get(key, '')).strip() for key in MODULE_FIELDS[kind]):
                        continue
                    entries.append(entry.model_copy(update={'card_name': wanted['name'], 'card_type': wanted['card_type'],
                                                             'parent_ref': None, 'chapter_count': None}))
                    used.add(entry.key)
            except Exception as error:
                self.tasks.debug.record('generation', '缺失卡片补生成未完成', exception=error, project_id=project_id, run_id=run_id)
                error_message = '补卡未完成。已有草案已保留，未补齐的项目可以单独重试或手动处理。'
        return GuideProposal(entries=entries, card_audit=CardAudit(needs=needs, state_changes=state_changes, error=error_message))

    async def generate_batch(self, project_id, run_id, workflow, sources, target, batch, feedback, config, entries, spec):
        stage = workflow['stage']
        messages = self.messages(workflow, sources, target, batch, feedback, entries, spec)
        schema = FineProposal if batch else WorldGuideProposal if stage == 1 else GuideProposal
        limit = 700 + batch['count'] * 420 if batch else OUTPUT_LIMIT
        attempts = 2 if config and stage < 5 else 1
        for attempt in range(attempts):
            if config:
                request = SimpleNamespace(max_output_tokens=limit)
                context = {'messages': messages, 'estimated_input_tokens': sum(len(m['content']) for m in messages)}
                output = await self.tasks.compatible_output(project_id, run_id, request, context, config)
            else:
                await asyncio.sleep(.1)
                output = dump({'entries': mock_entries(stage, workflow['concept'], target, batch, spec)})
            try:
                rows = parse_single_proposal(output, schema).entries
                for row in rows:
                    fields = MODULE_FIELDS.get(module_kind(row.kind, stage), {})
                    if stage == 0:
                        row.modules.update(workflow.get('idea_seed', {'concept': workflow['concept']}))
                    if any(not str(row.modules.get(key, '')).strip() for key in fields):
                        raise DomainError(f'模型没有补齐「{row.title}」的条目模块，请重试。')
                    if 'target_words' in fields and (type(row.modules['target_words']) is not int or not 1 <= row.modules['target_words'] <= 20000):
                        raise DomainError('默认单章目标字数须为 1 到 20000 的整数。')
                    if spec and row.kind == 'arc' and row.chapter_count is None:
                        raise DomainError('模型没有填写本段预计章数，请重试。')
                if spec:
                    return self.attach_story_arc(rows, spec)
                if not batch:
                    return rows
                self.validate_stage(stage, rows)
                if len(rows) != batch['count']:
                    raise DomainError(f"本批需要 {batch['count']} 章，模型返回了 {len(rows)} 章。")
                return [row.model_copy(update={'key': f"chapter_{number}", 'parent_ref': batch['parent_id'], 'chapter_count': None})
                        for number, row in enumerate(rows, start=batch['first'])]
            except (ValidationError, DomainError):
                if attempt + 1 == attempts:
                    raise
                messages[0]['content'] += '\n上次校验失败。严格按指定类型、数量和模块字段输出一个完整 JSON 对象。'

    @staticmethod
    def validate_stage(stage, entries, spec=None):
        kinds = {row.kind for row in entries}
        if not kinds <= KINDS[stage] or any(not row.title.strip() or not (row.body.strip() or render_modules(module_kind(row.kind, stage), row.modules)) for row in entries):
            raise DomainError('提案包含不符合本阶段的条目或空内容。')
        if (stage in {0, 2, 5} and len(entries) != 1 or stage == 1 and not WORLD_AND_CHARACTERS <= kinds
                or stage == 3 and not spec and sum(row.kind == 'book' for row in entries) != 1
                or stage == 4 and 'chapter' not in kinds):
            raise DomainError('提案缺少本阶段需要的完整内容。')
        if len({row.key for row in entries}) != len(entries):
            raise DomainError('提案内条目的编号重复。')
        if any(not isinstance(value, str) for row in entries for key, value in row.modules.items() if key != 'target_words'):
            raise DomainError('除目标字数外，条目模块须使用文字。')
        if spec:
            expected = {'book': int(spec['needs_book']), 'volume': int(spec['needs_volume'])}
            arcs = sum(row.kind == 'arc' for row in entries)
            if any(sum(row.kind == kind for row in entries) != count for kind, count in expected.items()):
                raise DomainError('本轮大纲需按要求包含全书方向和卷大纲。')
            if (spec.get('whole_volume') and arcs < 2) or (not spec.get('whole_volume') and arcs != 1):
                raise DomainError('请提供本卷的完整故事弧，至少两个。' if spec.get('whole_volume') else '请一次延续一个故事弧。')

    @classmethod
    def attach_story_arc(cls, rows, spec):
        cls.validate_stage(3, rows, spec)
        by_kind = {row.kind: row for row in rows}
        book, volume = (by_kind.get(kind) for kind in ('book', 'volume'))
        book_parent = book.key if book else spec['book_id']
        ordered = [book.model_copy(update={'parent_ref': None, 'chapter_count': None})] if book else []
        if volume:
            ordered.append(volume.model_copy(update={'parent_ref': book_parent, 'chapter_count': None}))
        ordered.extend(row.model_copy(update={'parent_ref': volume.key if volume else spec['arc_parent']})
                       for row in rows if row.kind == 'arc')
        return ordered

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
            return proposal.model_copy(update={'card_audit': CardAudit(scanned=False, error='草案已恢复，请核对关键卡片。')})
        except (DomainError, ValidationError):
            return None

    @staticmethod
    def review_entries(expected, received, stage):
        by_key = {entry.key: entry for entry in received}
        original = {entry.key: entry for entry in expected.entries}
        if len(by_key) != len(received) or [entry.key for entry in received if entry.key in original] != list(original):
            raise DomainError('草案条目已变化，请重新打开当前审核。', 409)
        needs = {row.key: row for row in expected.card_audit.needs} if expected.card_audit else {}
        entries = []
        for edited in received:
            previous = original.get(edited.key)
            if previous is None:
                need = needs.get(edited.key)
                kind = 'character' if need and need.card_type == 'character' else 'world'
                if not need or edited.kind != kind or edited.parent_ref:
                    raise DomainError('手动补卡必须对应本轮查漏清单。', 409)
                edited = edited.model_copy(update={'card_name': need.name, 'card_type': need.card_type})
                previous = edited
            if (edited.kind, edited.parent_ref) != (previous.kind, previous.parent_ref):
                raise DomainError('草案的结构已变化。请先在审阅区编辑标题和内容。', 409)
            fields = MODULE_FIELDS.get(module_kind(edited.kind, stage), {})
            modules = {key: edited.modules[key] if str(edited.modules.get(key, '')).strip() else previous.modules[key]
                       for key in fields if str(edited.modules.get(key, '')).strip() or key in previous.modules}
            if 'target_words' in modules and (type(modules['target_words']) is not int or not 1 <= modules['target_words'] <= 20000):
                raise DomainError('默认单章目标字数须为 1 到 20000 的整数。')
            entries.append(edited.model_copy(update={'modules': modules, 'chapter_count': edited.chapter_count or previous.chapter_count,
                                                    'card_name': previous.card_name, 'card_type': previous.card_type}))
        return entries

    @staticmethod
    def references_changed(expected, entries):
        original = {entry.key: entry for entry in expected.entries}
        for entry in entries:
            previous = original.get(entry.key)
            if previous and (entry.body != previous.body or any(entry.modules.get(key) != previous.modules.get(key)
                                for key in ('relationships', 'places_factions'))):
                return True
        return False

    def retry_cards(self, project_id, data):
        with self.store.connect(project_id, True) as c:
            workflow = read_workflow(c)
            if not workflow or workflow['run_id'] != data.run_id:
                raise DomainError('当前审核已变更。', 409)
            run = c.execute("SELECT context_json FROM runs WHERE id=? AND status='awaiting_review'", (data.run_id,)).fetchone()
            row = c.execute("SELECT id,payload_json FROM proposals WHERE run_id=? AND status='pending'", (data.run_id,)).fetchone()
            if not run or not row:
                raise DomainError('当前没有待审核的制卡清单。', 409)
            if c.execute("SELECT 1 FROM runs WHERE status IN ('queued','preparing','running','validating')").fetchone():
                raise DomainError('该项目已有生成任务。请等任务结束后重试补卡。', 409)
            expected = GuideProposal.model_validate_json(row['payload_json'])
            if not expected.card_audit:
                raise DomainError('这份草案没有制卡清单。', 409)
            context = json.loads(run[0])
            self.tasks.check_sources(c, context)
            entries = self.review_entries(expected, data.entries, 1)
            sources = canonical_entries(self.store.all(c))
            scope_id = workflow.get('volume_id') or workflow.get('arc_id')
            scope = [item for item in sources if item['id'] == scope_id or item['kind'] == 'arc' and item['parent_id'] == scope_id] if context.get('volume_card_review') else []
            if context.get('volume_card_review') and not scope:
                raise DomainError('本卷大纲已缺失，请先恢复大纲。', 409)
            config = self.tasks.providers.current() if workflow['provider'] == 'compatible' else None
            if config and not config.configured:
                raise DomainError('请先配置模型 API。')
            recheck = data.recheck or self.references_changed(expected, entries)
            draft = GuideProposal(entries=entries, card_audit=expected.card_audit)
            # Persist author edits before issuing the retry so a cancelled request cannot lose them.
            c.execute('UPDATE proposals SET payload_json=? WHERE id=?', (dump(draft.model_dump()), row['id']))
            c.execute("UPDATE runs SET status='queued',error=NULL WHERE id=?", (data.run_id,))
        worker = asyncio.create_task(self.complete_card_retry(project_id, data.run_id, row['id'], draft, sources, scope, workflow['concept'], data.feedback, config, recheck, data.deferred_cards))
        self.tasks.workers[data.run_id] = worker
        worker.add_done_callback(lambda _: self.tasks.workers.pop(data.run_id, None))
        return self.view(project_id)

    async def complete_card_retry(self, project_id, run_id, proposal_id, draft, sources, scope, concept, feedback, config, recheck, deferred):
        try:
            self.tasks.progress(project_id, run_id, 'running')
            proposal = await self.audit_cards(project_id, run_id, draft, sources, scope, concept, feedback, config, recheck, deferred)
            with self.store.connect(project_id, True) as c:
                status = c.execute('SELECT status FROM runs WHERE id=?', (run_id,)).fetchone()
                if status and status[0] in ACTIVE:
                    c.execute('UPDATE proposals SET payload_json=? WHERE id=?', (dump(proposal.model_dump()), proposal_id))
                    c.execute("UPDATE runs SET status='awaiting_review' WHERE id=?", (run_id,))
        except asyncio.CancelledError:
            return

    @staticmethod
    def check_card_review(expected, entries, items, data):
        audit = expected.card_audit
        if not audit:
            return [], set()
        if CreationWorkflow.references_changed(expected, entries):
            raise DomainError('卡片正文、关系或势力描述已修改。请先点击重新核对，再确认。', 409)
        if not audit.scanned and not data.acknowledge_card_error:
            raise DomainError('查漏未完成。请重新核对，或确认已人工核对。', 409)
        resolutions = resolve_cards(audit.needs, card_catalog(items), entries)
        discarded = set()
        selected = set()
        for row in resolutions:
            if row['key'] in data.deferred_cards:
                row['status'] = 'deferred'
                continue
            chosen = data.card_matches.get(row['key'])
            if chosen:
                match = next((entry for entry in row['matches'] if chosen in (entry.get('id'), entry.get('key'))), None)
                if not match:
                    raise DomainError('选中的卡片已变化。请重新核对。', 409)
                discarded.update(entry['key'] for entry in row['matches'] if 'key' in entry and entry['key'] != chosen)
                row.update(status='existing' if 'id' in match else 'draft', matches=[match])
            if row['status'] == 'draft':
                selected.add(row['matches'][0]['key'])
            if row['required'] and row['status'] in {'ambiguous', 'missing'}:
                raise DomainError(f'「{row["name"]}」仍需补卡、指定关联或标为后续补充。', 409)
        return resolutions, discarded - selected

    def review(self, project_id, data):
        if self.redirect_missing_prerequisite(project_id):
            return self.view(project_id)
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
            stage = workflow['stage']
            spec = context.get('outline_spec')
            volume_review = context.get('volume_card_review')
            entry_stage = 1 if volume_review else stage
            entries = self.review_entries(expected, data.entries, entry_stage)
            if not volume_review:
                self.validate_stage(stage, entries, spec)
            elif any(entry.kind not in WORLD_AND_CHARACTERS or not (entry.body.strip() or render_modules(entry.kind, entry.modules)) for entry in entries):
                raise DomainError('请填写有效的人物卡或设定卡。', 409)
            existing = self.store.all(c)
            card_results, discarded = self.check_card_review(expected, entries, existing, data)
            entries = [entry for entry in entries if entry.key not in discarded]
            arc_id = workflow.get('arc_id')
            fine_arc = workflow.get('fine_plan_arc_id', arc_id)
            next_fine_arc = fine_arc
            adoption = None
            if data.next_step == 'adopt_arc':
                if stage != 5 or workflow.get('rolling_outline'):
                    raise DomainError('可从旧流程的正文审核切换到分段大纲。', 409)
                adoption = next((row for row in available_arcs(existing) if row['id'] == data.arc_id), None)
                if not adoption:
                    raise DomainError('请选择可采用的故事弧。', 409)
            target = context['target']
            fine_slots = {}
            if stage == 4 and (planned_round := context.get('fine_batches')):
                remaining = outline_batches(existing, fine_arc, planning_ahead=fine_arc != arc_id)
                if fine_review_batches(remaining, context.get('fine_count', FINE_REVIEW_CHAPTERS)) != planned_round:
                    raise DomainError('章节计划或已有细纲已变化，请重新生成本轮细纲。', 409)
                fine_slots = {f"chapter_{batch['first'] + offset}": batch['slot'] + offset
                              for batch in planned_round for offset in range(batch['count'])}
                if data.next_step == 'fine_outline' and sum(batch['count'] for batch in remaining) <= len(fine_slots):
                    later = fine_scopes_with_gaps(workflow, existing, after=fine_arc) if fine_arc else []
                    if not later:
                        raise DomainError('本卷已确认的大纲均已排好细纲。', 409)
                    next_fine_arc = later[0]
            elif data.next_step == 'fine_outline':
                raise DomainError('当前草案可确认后进入正文。', 409)
            if data.next_step == 'plan_ahead' and not (arc_id and stage in {4, 5}):
                raise DomainError('可以在确认细纲或正文时提前规划下一段。', 409)
            if target and any(not item['deleted'] and item['kind'] == 'manuscript' and item['chapter_id'] == target['id'] for item in existing):
                raise DomainError('该章已有正文，请在编辑器里处理这份正文。', 409)
            changes = self.build_changes(entry_stage, existing, entries, target, fine_slots, spec)
            if card_results:
                self.link_reviewed_cards(card_results, entries, changes)
            state_changes = self.review_state_changes(expected, data, existing, workflow) if volume_review else {}
            result = self.store.apply(c, changes, 'guide_confirm') if changes else {'entities': []}
            if state_changes:
                result['entities'].extend(self.store.apply(c, state_changes, 'guide_arc_states')['entities'])
            if expected.card_audit:
                result['card_review'] = card_results
            for entity_id in changes:
                c.executemany('INSERT OR REPLACE INTO dependencies VALUES (?,?,?)',
                              [(entity_id, ref['id'], ref['revision']) for ref in context['refs'] if ref['id'] != entity_id])
            c.execute("UPDATE proposals SET status='applied',result_json=? WHERE id=?", (dump(result), original['id']))
            c.execute("UPDATE runs SET status='completed' WHERE id=?", (data.run_id,))
            if stage == 4:
                clear_fine_outline(c)
            if stage == 0 and entries[0].modules.get('concept'):
                workflow['concept'] = entries[0].modules['concept']
            workflow.update(run_id=None, error=None)
            set_progress_stage(workflow, stage + 1 if stage < 5 else 5)
            if volume_review:
                workflow.pop('volume_card_review', None)
            if spec:
                workflow['outline_mode'] = None
                if spec['mode'] == 'preview':
                    self.resume_outline_preview(c, workflow)
                else:
                    workflow['arc_id'] = next(key for key, value in changes.items() if value['kind'] == 'arc')
                    if spec['mode'] != 'extend_arc':
                        workflow['ending_arc'] = spec['mode'] == 'ending_arc'
                        workflow['volume_id'] = next((key for key, value in changes.items() if value['kind'] == 'volume'), None)
                        workflow['book_id'] = (next((key for key, value in changes.items() if value['kind'] == 'book'), spec['book_id'])
                                               if workflow['volume_id'] else None)
                        if spec.get('whole_volume'):
                            set_progress_stage(workflow, 3)
                            workflow.update(arc_boundary=False, volume_card_review=True)
            if stage == 4 and data.next_step == 'fine_outline':
                set_progress_stage(workflow, 4)
                workflow['fine_plan_arc_id'] = next_fine_arc
            if stage == 5:
                current_items = self.store.all(c)
                chapters, finished = writing_progress(current_items, arc_id)
                done = sum(ch['id'] in finished for ch in chapters)
                next_stage = self.finish_arc(c, workflow, current_items) if done == len(chapters) else 5
                set_progress_stage(workflow, next_stage)
                workflow.update(chapters_done=done, chapters_total=len(chapters))
            if data.next_step == 'plan_ahead':
                set_progress_stage(workflow, 3)
                workflow.update(arc_boundary=False, outline_mode='preview')
            elif adoption:
                self.adopt_story_arc(c, workflow, adoption)
            if data.prepare_next:
                workflow['confirm_before_generation'] = True
            if not spec or spec['mode'] != 'preview':
                self.generation_options(workflow, data)
            self.prepare_generation(workflow)
            save_workflow(c, workflow)
        return {**self.advance(project_id), 'accepted_ids': list(changes), 'updated_ids': list(state_changes)}

    @staticmethod
    def review_state_changes(expected, data, items, workflow):
        proposed = expected.card_audit.state_changes if expected.card_audit else []
        if set(data.state_edits) - {row.key for row in proposed}:
            raise DomainError('状态提案已变化，请重新查看本卷审核。', 409)
        cards = {item['id']: item for item in canonical_entries(items)}
        changes = {}
        for row in proposed:
            change = data.state_edits.get(row.key, row.change).strip()
            arc = cards.get(row.arc_id)
            card = changes.get(row.card_id) or cards.get(row.card_id)
            if not arc or arc['kind'] != 'arc' or arc['parent_id'] != workflow.get('volume_id'):
                raise DomainError('状态提案关联的故事弧已变化，请重新核对。', 409)
            if not card or card['kind'] not in WORLD_AND_CHARACTERS:
                raise DomainError('状态提案关联的卡片已变化，请重新核对。', 409)
            states = story_states(card)
            if any(old['arc_id'] == row.arc_id and old.get('status') == 'active' for old in states):
                continue
            remaining = [old for old in states if old['arc_id'] != row.arc_id]
            if change:
                remaining.append({'arc_id': row.arc_id, 'arc_title': arc['title'], 'change': change, 'status': 'planned'})
            if remaining != states:
                changes[row.card_id] = with_story_states(card, remaining)
        return changes

    @staticmethod
    def link_reviewed_cards(resolutions, entries, changes):
        ids = dict(zip((entry.key for entry in entries), changes))
        for row in resolutions:
            source = ids.get(row['source_key'])
            if not source or row['status'] not in {'existing', 'draft'}:
                continue
            linked = row['matches'][0]
            target = linked.get('id') or ids.get(linked.get('key'))
            if target and target != source:
                relationships = changes[source]['attributes'].setdefault('relationships', [])
                if not any(link['target_id'] == target for link in relationships):
                    relationships.append({'target_id': target, 'type': '创作关联', 'notes': row['reason']})

    @staticmethod
    def build_changes(stage, items, entries, target, fine_slots=None, spec=None):
        ids = {row.key: str(uuid4()) for row in entries}
        new_by_key = {row.key: row for row in entries}
        existing = {item['id']: item for item in items if not item['deleted']}
        orders, changes = {}, {}
        for item in existing.values():
            bucket = (item['parent_id'], 'tree' if item['kind'] in TREE else item['kind'])
            orders[bucket] = max(orders.get(bucket, 0), item['order'])
        for row in entries:
            rendered = render_modules(module_kind(row.kind, stage), row.modules)
            body = '\n\n'.join(part for part in (rendered, row.body) if part)
            module_attrs = {'writing_modules': row.modules} if rendered else {}
            if spec and spec['extend_id'] and row.kind == 'arc':
                arc = existing[spec['extend_id']]
                chapters = sum(item['kind'] == 'chapter' and item['parent_id'] == arc['id'] for item in existing.values())
                current = arc['attributes'].get('planned_chapters', 4)
                if type(current) is not int or current < 1:
                    current = chapters
                count = max(current, chapters) + (row.chapter_count or 4)
                if count > 100:
                    raise DomainError('本段扩展后超过 100 章，请少延长几章，或开启下一段。')
                changes[arc['id']] = {**arc, 'title': row.title, 'body': body,
                                      'attributes': {**arc['attributes'], **module_attrs, 'planned_chapters': count}}
                continue
            parent = row.parent_ref
            if parent:
                owner = new_by_key.get(parent)
                parent_kind = owner.kind if owner else existing.get(parent, {}).get('kind')
                if row.kind not in TREE or parent_kind not in TREE or LEVEL[parent_kind] >= LEVEL[row.kind]:
                    raise DomainError('提案中有无效的大纲层级。')
                parent = ids.get(parent, parent)
            elif (stage == 3 and not spec and row.kind != 'book') or stage == 4:
                raise DomainError('大纲或细纲缺少父条目。')
            bucket = (parent, 'tree' if row.kind in TREE else row.kind)
            orders[bucket] = orders.get(bucket, 0) + 1024
            attributes = dict(module_attrs)
            if row.card_name:
                attributes['card_name'] = row.card_name
            if row.card_type:
                attributes['card_type'] = row.card_type
            order = orders[bucket]
            if stage == 2:
                attributes.update(guide_role='outline_constraints', core=True)
            if row.chapter_count and row.kind in {'book', 'volume', 'arc'}:
                attributes['planned_chapters'] = row.chapter_count
            if fine_slots and row.key in fine_slots:
                slot = fine_slots[row.key]
                attributes.update(guide_slot=slot, guide_parent=parent)
                order = restored_chapter_order([*existing.values(), *changes.values()], parent, slot, order)
            if target:
                attributes['outline_revision'] = target['revision']
            reference = bool(spec and spec['mode'] == 'preview')
            if reference:
                attributes['guide_reference'] = True
            changes[ids[row.key]] = EntityInput(kind=row.kind, title=row.title, body=body, status='Draft' if reference else 'Canon',
                                               parent_id=parent, chapter_id=target['id'] if target else None,
                                               order=order, finalized=stage == 5, attributes=attributes).model_dump()
        return changes

    def adopt_story_arc(self, c, workflow, arc):
        volume_id = book_id = None
        if arc['status'] == 'Draft':
            items = {row['id']: row for row in self.store.all(c) if not row['deleted']}
            volume = items.get(arc['parent_id'], {})
            promoted = [arc]
            if volume.get('kind') == 'volume' and volume['status'] == 'Draft' and volume['attributes'].get('guide_reference'):
                volume_id = volume['id']
                book_id = volume['parent_id']
                promoted = [volume, *(row for row in items.values() if row['kind'] == 'arc' and row['parent_id'] == volume_id
                                     and row['status'] == 'Draft' and row['attributes'].get('guide_reference'))]
                book = items.get(book_id)
                if book and book['status'] == 'Draft' and book['attributes'].get('guide_reference'):
                    promoted.append(book)
            changes = {row['id']: {**row, 'status': 'Canon', 'attributes': {key: value for key, value in row['attributes'].items()
                                                                           if key != 'guide_reference'}} for row in promoted}
            self.store.apply(c, changes, 'guide_adopt_arc')
        clear_fine_outline(c)
        workflow.update(rolling_outline=True, arc_id=arc['id'], volume_id=volume_id, book_id=book_id, ending_arc=False, outline_mode=None, run_id=None, error=None)
        workflow.pop('chapter_id', None)
        chapters, finished = writing_progress(self.store.all(c), arc['id'])
        set_progress_stage(workflow, 5 if any(ch['id'] not in finished for ch in chapters) else 4)
        if volume_id:
            set_progress_stage(workflow, 3)
            workflow.update(arc_boundary=False, volume_card_review=True)

    def control(self, project_id, data):
        if self.redirect_missing_prerequisite(project_id):
            return self.view(project_id)
        cancel = None
        updated_reference = None
        with self.store.connect(project_id, True) as c:
            workflow = read_workflow(c)
            if not workflow or workflow['stage'] == 6 and data.action not in {'use_arc', 'reference_arc'}:
                raise DomainError('没有正在进行的流程。', 409)
            if data.run_id != workflow['run_id']:
                raise DomainError('流程状态已更新，请重新查看后操作。', 409)
            if data.prepare_next:
                workflow['confirm_before_generation'] = True
            row = c.execute('SELECT status,context_json FROM runs WHERE id=?', (data.run_id,)).fetchone()
            status = row[0] if row else None
            if data.action == 'generate':
                if not workflow.get('awaiting_input') or data.run_id:
                    raise DomainError('当前阶段没有待开始的生成任务。', 409)
                workflow.update(awaiting_input=False, paused=False)
                self.generation_options(workflow, data, data.feedback)
            elif data.action == 'reopen_arc':
                items = self.store.all(c)
                previous = reopenable_arc(workflow, items)
                if not previous or data.arc_id != previous['id']:
                    raise DomainError('当前进度已变化，请重新查看可继续的故事弧。', 409)
                arc_id = previous['id']
                clear_fine_outline(c)
                workflow.update(arc_id=arc_id, outline_mode=None, error=None, paused=False, confirm_before_generation=True)
                workflow.pop('generation_options', None)
                chapters, finished = writing_progress(items, arc_id)
                set_progress_stage(workflow, 5 if any(row['id'] not in finished for row in chapters) else 4)
                workflow['return_note'] = f'已回到「{previous["title"]}」继续创作。'
                self.prepare_generation(workflow)
            elif data.action in {'plan_fine', 'preview_volume', 'return_to_prose'}:
                if data.run_id or not workflow.get('awaiting_input'):
                    raise DomainError('请在生成设置页切换创作步骤。', 409)
                stage = workflow['stage']
                if data.action == 'return_to_prose' and stage == 4 and 'fine_plan_arc_id' in workflow:
                    set_progress_stage(workflow, 5)
                elif stage == 5 and data.action == 'plan_fine':
                    scopes = fine_scopes_with_gaps(workflow, self.store.all(c))
                    if not scopes:
                        raise DomainError('当前已确认的大纲均已排好细纲。', 409)
                    set_progress_stage(workflow, 4)
                    workflow['fine_plan_arc_id'] = scopes[0]
                elif stage in {4, 5} and data.action == 'preview_volume' and workflow.get('arc_id') and workflow.get('rolling_outline'):
                    if stage == 4:
                        self.generation_options(workflow, data, data.feedback)
                        previous = {'options': workflow['generation_options']}
                        if 'fine_plan_arc_id' in workflow:
                            previous['fine_plan_arc_id'] = workflow['fine_plan_arc_id']
                        workflow['preview_return'] = previous
                    set_progress_stage(workflow, 3)
                    workflow.update(arc_boundary=False, outline_mode='preview')
                else:
                    raise DomainError('当前阶段无法切换到所选步骤。', 409)
                workflow.update(error=None, paused=False, confirm_before_generation=True)
                workflow.pop('return_note', None)
                workflow.pop('generation_options', None)
                self.prepare_generation(workflow)
            elif data.action in {'use_arc', 'reference_arc'}:
                if status in ACTIVE or status == 'awaiting_review':
                    raise DomainError('请先结束正在生成或待审的草案。', 409)
                items = self.store.all(c)
                if workflow.get('rolling_outline') and not workflow.get('arc_boundary') and workflow.get('arc_id'):
                    if any(row['id'] == workflow['arc_id'] for row in canonical_entries(items)):
                        raise DomainError('请先写完当前故事弧，再选用已有大纲。', 409)
                arc = next((row for row in available_arcs(items) if row['id'] == data.arc_id), None)
                if not arc:
                    raise DomainError('指定的故事弧不存在或尚未成为可用的参考。', 409)
                if data.action == 'reference_arc':
                    _, finished = writing_progress(items)
                    if workflow.get('arc_id') == arc['id'] or any(row['parent_id'] == arc['id'] and row['id'] in finished for row in items):
                        raise DomainError('要保留这段已写的正文，请继续使用其正式大纲。', 409)
                    if arc['status'] == 'Canon':
                        attrs = {**arc['attributes'], 'guide_reference': True}
                        self.store.apply(c, {arc['id']: {**arc, 'status': 'Draft', 'attributes': attrs}}, 'guide_reference_arc')
                        updated_reference = arc['id']
                else:
                    workflow['paused'] = False
                    self.adopt_story_arc(c, workflow, arc)
                    self.prepare_generation(workflow)
            elif data.action in {'extend_arc', 'new_arc', 'new_volume', 'ending_arc', 'finish_story'}:
                if not workflow.get('arc_boundary') or data.run_id:
                    raise DomainError('请先写完当前故事弧，再选择故事下一步。', 409)
                workflow.update(arc_boundary=False, paused=False, run_id=None, error=None)
                workflow['awaiting_input'] = False
                self.generation_options(workflow, data, data.feedback)
                if data.action == 'finish_story':
                    set_progress_stage(workflow, 6)
                else:
                    workflow['outline_mode'] = data.action
            elif data.action == 'return_to_arc':
                if workflow.get('outline_mode') != 'preview' or status in ACTIVE:
                    raise DomainError('请先停止本次卷纲生成，再返回原来的创作步骤。', 409)
                if status == 'awaiting_review':
                    c.execute("UPDATE proposals SET status='rejected' WHERE run_id=? AND status='pending'", (data.run_id,))
                    c.execute("UPDATE runs SET status='completed' WHERE id=?", (data.run_id,))
                self.resume_outline_preview(c, workflow)
                self.prepare_generation(workflow)
            elif data.action == 'recover':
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
                    pending = c.execute("SELECT 1 FROM proposals WHERE run_id=? AND status='pending'", (cancel,)).fetchone()
                    c.execute('UPDATE runs SET status=? WHERE id=?', ('awaiting_review' if pending else 'cancelled', cancel))
            elif data.action in {'retry', 'skip'}:
                if status in ACTIVE:
                    raise DomainError('当前仍在生成，请先停止。', 409)
                if data.action == 'skip' and workflow['stage'] == 5:
                    raise DomainError('正文阶段按章审核，可暂停或手动定稿。', 409)
                if data.action == 'skip' and workflow['stage'] == 3 and workflow.get('rolling_outline'):
                    raise DomainError('请确认当前故事弧，或选用已有大纲。', 409)
                if data.action == 'skip' and workflow['stage'] == 4:
                    chapters, finished = writing_progress(self.store.all(c), workflow.get('arc_id'))
                    if not any(chapter['id'] not in finished for chapter in chapters):
                        raise DomainError('请先确认至少一章细纲，再开始写正文。', 409)
                if status == 'awaiting_review':
                    c.execute("UPDATE proposals SET status='rejected' WHERE run_id=? AND status='pending'", (data.run_id,))
                    c.execute("UPDATE runs SET status='completed' WHERE id=?", (data.run_id,))
                if workflow['stage'] == 4 and (status == 'awaiting_review' or data.action == 'skip'):
                    clear_fine_outline(c)
                workflow.update(paused=False, run_id=None, error=None)
                if data.action == 'skip':
                    set_progress_stage(workflow, workflow['stage'] + 1)
                    self.prepare_generation(workflow)
                else:
                    previous = json.loads(row[1]) if row else {}
                    options = workflow.get('generation_options', {})
                    for key in ('fine_count', 'chapter_options'):
                        if key in previous and key not in options:
                            options[key] = previous[key]
                    if data.fine_count is not None:
                        options['fine_count'] = data.fine_count
                    if data.chapter_options is not None:
                        options['chapter_options'] = data.chapter_options.model_dump()
                    options['feedback'] = data.feedback.strip()
                    workflow.update(generation_options=options, awaiting_input=False)
            else:
                workflow['paused'] = False
                if status in {'failed', 'cancelled', 'interrupted'}:
                    pending = c.execute("SELECT 1 FROM proposals WHERE run_id=? AND status='pending'", (data.run_id,)).fetchone()
                    if pending:
                        c.execute("UPDATE runs SET status='awaiting_review',error=NULL WHERE id=?", (data.run_id,))
                    else:
                        workflow['run_id'] = None
                        if row:
                            previous = json.loads(row[1])
                            workflow['generation_options'] = {key: previous[key] for key in ('feedback', 'fine_count', 'chapter_options') if key in previous}
            save_workflow(c, workflow)
        if cancel and (worker := self.tasks.workers.get(cancel)):
            worker.cancel()
        if data.action == 'reference_arc':
            return {**self.view(project_id), 'updated_ids': [updated_reference] if updated_reference else []}
        return self.advance(project_id, data.feedback)


def mock_entries(stage, concept, target, batch, spec=None):
    def entry(key, kind, title, text='', parent=None, count=None, **modules):
        return dict(key=key, kind=kind, title=title, body=text, parent_ref=parent, chapter_count=count, modules=modules)

    if stage == 0:
        return [entry('idea', 'idea', '核心创意', concept=concept, genre='奇幻悬疑', hook='主角必须为一个意外的选择承担后果。')]
    if stage == 1:
        return [entry('world', 'world', '世界规则', rules='力量必须付出代价。', power='使用仪式借用力量。', places_factions='旧城区与巡夜队。'),
                entry('hero', 'character', '主角', identity='在旧城区长大的信使。', motivation='追查意外。', goal='找出真相。', relationships='信任曾经帮助自己的守夜人。')]
    if stage == 2:
        return [entry('rule', 'world', '初步大纲约束', viewpoint='第三人称限知', style='简洁有张力', target_words=2500,
                      hard_rules='力量必须有代价。', taboos='主要冲突不得靠偶然解决。', ending='回应开篇的选择。')]
    if stage == 3:
        if spec:
            arc_title = {'opening': '开篇故事弧', 'extend_arc': '延续当前故事弧', 'ending_arc': '终局故事弧'}.get(spec['mode'], '下一故事弧')
            rows = [entry('book', 'book', '全书方向', direction='追寻真相，后续随已写剧情发展。', conflict='接受安稳还是追查来信。', principles='选择必须产生后果。')] if spec['needs_book'] else []
            if spec['needs_volume']:
                rows.append(entry('volume', 'volume', '当前卷', goal='查明来信的原因。', conflict='线索与主角的旧关系冲突。', turns='守夜人给出证词。', resolution='处理来信引发的眼前危机。'))
            rows.append(entry('arc', 'arc', arc_title, count=2, conflict='追查线索与避免付出代价之间的冲突。',
                              characters='主角与守夜人。', payoffs='开篇出现的求助信。', turns='发现线索指向意想不到的人。', resolution='确定下一步要追查的人。'))
            if spec.get('whole_volume'):
                rows.append(entry('closure', 'arc', '本卷收束故事弧', count=1, conflict='主角必须公开线索或独自承担风险。',
                                  characters='主角与当事人。', payoffs='守夜人的证词。', turns='当事人承认一段旧事。', resolution='解决眼前危机，留下主线钩子。'))
            return rows
        return [entry('book', 'book', '全书总纲', '从发现真相，到为选择负责。'),
                entry('volume', 'volume', '第一卷', '意外迫使主角改变计划。', 'book'),
                entry('arc', 'arc', '主线故事弧', '追查真相，并做出最后的选择。', 'volume', 2)]
    if batch:
        return [entry(f'c{i}', 'chapter', f'第 {i} 章', goal='继续追查线索。', events='主角作出一个有代价的选择。',
                      scenes='先走访旧址，再与守夜人对质。', result='得到下一条线索。', hook='新的脚步声从门外传来。',
                      revealed='证人知道来信一事。', unrevealed='写信的人究竟是谁。')
                for i in range(batch['first'], batch['first'] + batch['count'])]
    return [entry('prose', 'manuscript', target['title'], '【模拟正文】\n\n门外的脚步声停了。他将手中的信折起，决定走出去。')]
