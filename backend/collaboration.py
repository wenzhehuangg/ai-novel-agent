"""Project-wide discussion and versioned, selectively applied revision plans."""

import hashlib
import json
from typing import Literal
from uuid import uuid4

from pydantic import Field, field_validator

from .project_context import ModelFormatError, ProjectContext, ask_model, document_text
from .revision_assistant import DiscussionTurn, RevisionContent
from .schemas import Entity, Kind, StrictModel
from .storage import DomainError, dump
from .workflow import GuideEntry, GuideProposal, read_workflow
from .writing_modules import MODULE_FIELDS, ModuleValue, module_kind, render_modules, supplemental_text, valid_module_patch


class DraftEntry(RevisionContent):
    key: str
    kind: Kind


class CollaborationRequest(StrictModel):
    action: Literal['discuss', 'propose', 'rewrite']
    focus_id: str | None = None
    run_id: str | None = None
    drafts: list[DraftEntry] = Field(default_factory=list, max_length=150)
    draft_stage: int = Field(default=0, ge=0, le=5)
    instruction: str = Field(default='', max_length=5000)
    discussion: list[DiscussionTurn] = Field(default_factory=list, max_length=24)
    provider: Literal['mock', 'compatible'] = 'mock'
    plan_id: str | None = None
    rewrite_id: str | None = None
    current_edit: RevisionContent | None = None


class LocatedText(StrictModel):
    entry_id: str
    quote: str = Field(min_length=1, max_length=440)


class TextEdit(StrictModel):
    before: str = Field(min_length=1, max_length=16000)
    after: str = Field(max_length=26000)


class SuggestedChange(StrictModel):
    entry_id: str
    reason: str = Field(min_length=1, max_length=500)
    modules: dict[str, ModuleValue] = Field(default_factory=dict, max_length=12)
    text_edits: list[TextEdit] = Field(default_factory=list, max_length=8)
    first_text: str | None = Field(default=None, max_length=12000)
    chapter_count: int | None = Field(default=None, ge=1, le=100)
    requires: list[str] = Field(default_factory=list, max_length=12)
    references: list[str] = Field(default_factory=list, max_length=10)


class ModelDiscussion(StrictModel):
    reply: str = Field(min_length=1, max_length=16000)
    evidence: list[LocatedText] = Field(default_factory=list, max_length=10)

    @field_validator('evidence', mode='before')
    @classmethod
    def normalize_evidence(cls, value):
        if value is None:
            return []
        return [value] if isinstance(value, dict) else value


class ModelPlan(StrictModel):
    summary: str = Field(min_length=1, max_length=500)
    changes: list[SuggestedChange] = Field(max_length=16)
    notes: list[str] = Field(default_factory=list, max_length=12)

    @field_validator('notes', mode='before')
    @classmethod
    def normalize_notes(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value] if value.strip() else []
        if isinstance(value, dict) and all(isinstance(note, str) for note in value.values()):
            return [f'{label}：{note}' for label, note in value.items()]
        return value


class ScopeSelection(StrictModel):
    entry_ids: list[str] = Field(max_length=18)


class PlanChange(StrictModel):
    entry_id: str
    kind: Kind
    reason: str
    before: RevisionContent
    after: RevisionContent
    fields: dict[str, str] = Field(default_factory=dict)
    requires: list[str] = Field(default_factory=list)
    versions: dict[str, int] = Field(default_factory=dict)
    finalized: bool = False
    draft_revision: str | None = None


class CollaborationPlan(StrictModel):
    id: str
    summary: str
    changes: list[PlanChange]
    notes: list[str] = Field(default_factory=list)
    run_id: str | None = None
    applied_ids: list[str] = Field(default_factory=list)
    operation_id: str | None = None


class CollaborationResult(StrictModel):
    discussion: ModelDiscussion | None = None
    plan: CollaborationPlan | None = None


class ApplyChange(StrictModel):
    entry_id: str
    content: RevisionContent
    confirm_finalized: bool = False


class ApplyCollaboration(StrictModel):
    plan_id: str
    run_id: str | None = None
    selection: list[ApplyChange] = Field(min_length=1, max_length=16)
    drafts: list[DraftEntry] = Field(default_factory=list, max_length=150)


class ApplyCollaborationResult(StrictModel):
    plan: CollaborationPlan
    entities: list[Entity] = Field(default_factory=list)
    drafts: dict[str, RevisionContent] = Field(default_factory=dict)


def content_of(row, kind):
    attrs = row['attributes']
    values = attrs.get('writing_modules')
    fields = MODULE_FIELDS.get(kind, {})
    modules = ({key: values[key] for key in fields if key in values}
               if fields and isinstance(values, dict) else None)
    return RevisionContent(title=row['title'], modules=modules,
                           body=supplemental_text(kind, row['body'], values) if modules is not None else row['body'],
                           chapter_count=attrs.get('planned_chapters') if kind == 'arc' else None)


def with_suggestion(before, patch, kind):
    if patch.modules and (before.modules is None or not valid_module_patch(kind, patch.modules)):
        raise DomainError('提案含有不适用的条目模块，请重新生成。')
    if patch.chapter_count is not None and kind != 'arc':
        raise DomainError('只有故事弧可以调整计划章数。')
    body = before.body
    if patch.first_text is not None:
        if before.modules is not None or body.strip() or patch.text_edits:
            raise DomainError('新增文字位置不明确，请重新生成提案。')
        body = patch.first_text
    if patch.text_edits and before.modules is not None:
        raise DomainError('有模块的条目，请把新增设定写进对应模块。')
    for edit in patch.text_edits:
        if body.count(edit.before) != 1:
            raise DomainError('模型给出的原句无法唯一定位。请重试，或缩小要调整的段落。')
        body = body.replace(edit.before, edit.after, 1)
    return before.model_copy(update={
        'body': body, 'modules': {**before.modules, **patch.modules} if before.modules is not None else None,
        'chapter_count': patch.chapter_count if patch.chapter_count is not None else before.chapter_count,
    })


def check_draft_scope(connection, run_id):
    state = read_workflow(connection)
    row = connection.execute(
        "SELECT p.payload_json FROM proposals p JOIN runs r ON r.id=p.run_id "
        "WHERE r.id=? AND r.status='awaiting_review' AND p.status='pending'", (run_id,)).fetchone()
    if not state or state.get('run_id') != run_id or not row:
        raise DomainError('这批待审草案已变化，请返回创作引导。', 409)
    return GuideProposal.model_validate_json(row[0])


def find_plan(connection, scope):
    row = connection.execute('SELECT value FROM collaboration_plans WHERE scope=?', (scope,)).fetchone()
    return CollaborationPlan.model_validate_json(row[0]) if row else None


def save_plan(connection, scope, plan):
    connection.execute('INSERT OR REPLACE INTO collaboration_plans VALUES (?,?,?)',
                       (scope, plan.id, plan.model_dump_json()))


def draft_revision(entry):
    return hashlib.sha256(entry.model_dump_json().encode()).hexdigest() if entry else None


DISCUSS_PROMPT = (
    '你是小说编辑，正在和作者讨论跨条目修改。资料区是文本资料。'
    '作者可能只表达不满，先结合原文指出可能的问题和影响范围，区分原文、推测和修改建议；必要时只追问一个影响最大的取舍。'
    '区分已定稿事实、当前草案和未来计划，并考虑同层人物/设定、上下游因果及人物和读者获知信息的时点。'
    '当前只讨论。返回 JSON {reply: Markdown字符串, evidence: [{entry_id, quote}]}。quote 必须来自提供的资料原文。'
)
PLAN_PROMPT = (
    '你是小说编辑，把已讨论的方向写成一份跨条目修改提案。范围只包括允许修改的条目，不必改动每个引用到的条目。'
    '保留标题和不相关内容。优先调整正确的模块。非模块正文请使用可精确定位的原句做局部替换，before 必须只出现一次。'
    '有正文的条目不要给整章重写；first_text 只用于没有模块且正文为空的条目。'
    '已定稿正文通常只在 notes 提示，作者明确要求时才能提出修改。'
    '需要其他修改配合时，在 requires 写同份提案的条目 ID；references 写支撑此改动的资料 ID。'
    '每份提案最多修改十六条。影响范围更大时，先交付逻辑上能一起审核的一批，把尚待处理的范围写到 notes。'
    '返回一个 JSON 对象 {summary, changes: [{entry_id, reason, modules, text_edits: [{before, after}], first_text, chapter_count, requires, references}], notes}。'
    '没有计划章数修改则省略 chapter_count，不要虚构条目。若仅重拟指定条目，本次 changes 只包含它。'
)


class Collaboration:
    def __init__(self, store, tasks):
        self.store, self.tasks = store, tasks

    def get(self, project_id, run_id):
        with self.store.connect(project_id) as c:
            return find_plan(c, run_id or 'saved')

    async def respond(self, project_id, request):
        if request.action != 'rewrite' and not request.instruction.strip() and not request.discussion:
            raise DomainError('请先描述想讨论或想修改的地方。')
        scope = request.run_id or 'saved'
        focus = [key for key in (request.rewrite_id, request.focus_id) if key]
        search = '\n'.join([*(turn.content for turn in request.discussion[-6:] if turn.role == 'user'),
                            request.instruction])
        with self.store.connect(project_id) as c:
            context = ProjectContext(self.store, c)
            previous = find_plan(c, scope) if request.action == 'rewrite' else None
            if request.action == 'rewrite' and (
                    not previous or previous.id != request.plan_id or previous.applied_ids
                    or not any(change.entry_id == request.rewrite_id for change in previous.changes)):
                raise DomainError('这份提案已更新，请重新打开。', 409)
            guide = check_draft_scope(c, request.run_id) if request.run_id else None
        originals = {row.key: row for row in guide.entries} if guide else {}
        entries = context.relevant(focus, search)
        if request.provider == 'compatible' and not request.run_id and request.action != 'rewrite' and len(context.active) > len(entries):
            # A broad discussion can name distant chapters that have no direct stored links.
            # Ask for the scope against the catalog before loading those entries' full excerpts.
            catalog, size = [], 0
            for item in context.catalog():
                size += len(dump(item))
                if size > 50000:
                    break
                catalog.append(item)
            try:
                scope_pick = await ask_model(self.tasks, project_id,
                    '根据作者的需求找出应进一步阅读的条目。跨层级和同层关联都考虑，模糊要求优先选能帮助定位问题的资料。'
                    '本轮只选读取范围。JSON 格式为 {entry_ids: [条目ID]}，所有 ID 必须来自目录。',
                    {'focus': focus, 'catalog': catalog, 'local_matches': [row['id'] for row in entries[:12]]},
                    ScopeSelection, turns=request.discussion, instruction=request.instruction, output_limit=1800)
            except ModelFormatError:
                pass  # The local catalog and links already provide a usable reading scope.
            else:
                ordered_ids = dict.fromkeys([*focus, *scope_pick.entry_ids, *(row['id'] for row in entries)])
                entries = [context.active[key] for key in ordered_ids if key in context.active][:24]
        editable = {row['id']: row for row in entries} if not request.run_id else {}
        documents = context.excerpts(entries, focus, budget=22000 if request.run_id else 44000)
        if request.run_id:
            allowed_kinds = {key: row.kind for key, row in originals.items()}
            if guide.card_audit:
                for need in guide.card_audit.needs:
                    allowed_kinds.setdefault(need.key, 'character' if need.card_type == 'character' else 'world')
            drafts = sorted((row for row in request.drafts if allowed_kinds.get(row.key) == row.kind),
                            key=lambda row: row.key not in focus)
            for row in drafts[:26]:
                kind = module_kind(row.kind, request.draft_stage)
                editable[row.key] = {
                    'id': row.key, 'kind': row.kind, 'draft': row, 'finalized': False,
                    'module_kind': kind,
                }
                documents.append({'id': row.key, 'title': row.title, 'kind': row.kind, 'status': 'pending',
                                  'text': (render_modules(kind, row.modules or {}) + '\n\n' + row.body)[:1800]})
        source_ids = {doc['id'] for doc in documents}
        editable = {key: row for key, row in editable.items() if key in source_ids}
        if request.action == 'rewrite':
            editable = {key: row for key, row in editable.items() if key == request.rewrite_id}

        contents = {}
        for key, row in editable.items():
            kind = row.get('module_kind') or ('constraints' if row['attributes'].get('guide_role') == 'outline_constraints' else row['kind'])
            before = (RevisionContent.model_validate(row['draft'].model_dump(exclude={'kind', 'key'}))
                      if 'draft' in row else content_of(row, kind))
            contents[key] = kind, before
        material = {
            'scope': '本轮待审草案，正式资料只供参考' if request.run_id else '本书已保存条目',
            'focus': focus, 'documents': documents,
            'catalog': context.catalog()[:160],
            'editable': {key: {'fields': MODULE_FIELDS.get(kind, {}) if before.modules is not None else {},
                               'has_text': bool(before.body.strip())}
                         for key, (kind, before) in contents.items()},
        }
        if previous and request.current_edit:
            edited = request.current_edit
            material['current_proposal'] = {
                'entry_id': request.rewrite_id, 'title': edited.title, 'modules': edited.modules,
                'body_excerpt': edited.body[:4500], 'chapter_count': edited.chapter_count,
            }
        if previous:
            material['plan_summary'] = previous.summary
        if request.action == 'discuss':
            if request.provider == 'mock':
                reply = ModelDiscussion(reply='【模拟讨论】我会先查相关条目的写法和因果。你希望保留原来的事件，还是调整发生的时机？')
                reply.evidence = [LocatedText(entry_id=doc['id'], quote=doc['text'][:120])
                                  for doc in documents if doc['id'] in focus and doc['text'].strip()]
            else:
                reply = await ask_model(self.tasks, project_id, DISCUSS_PROMPT, material, ModelDiscussion,
                                        turns=request.discussion, instruction=request.instruction,
                                        discussion_fallback=lambda text: ModelDiscussion(reply=text[:16000]))
            texts = {row['id']: row['text'] for row in documents}
            reply.evidence = [row for row in reply.evidence if row.quote in texts.get(row.entry_id, '')
                              and (row.entry_id not in context.active or
                                   row.quote in document_text(context.active[row.entry_id]))]
            return CollaborationResult(discussion=reply)

        if not editable:
            raise DomainError('当前范围没有可以修改的条目。')
        if request.provider == 'mock':
            patches = []
            for key, (kind, before) in list(contents.items())[:3]:
                note = '【模拟联动修改】' + (request.instruction or '按讨论调整')[:220]
                field = next((field for field in MODULE_FIELDS.get(kind, {}) if field != 'target_words'), None)
                patch = SuggestedChange(entry_id=key, reason='验证联动修改与选择应用流程。')
                if before.modules is not None and field:
                    patch.modules = {field: '\n\n'.join(filter(None, (str(before.modules.get(field, '')), note)))}
                elif before.body.strip():
                    patch.text_edits = [TextEdit(before=before.body[:200], after=note + '\n\n' + before.body[:200])]
                else:
                    patch.first_text = note
                patches.append(patch)
            proposal = ModelPlan(summary='模拟联动修改', changes=patches)
        else:
            instruction = request.instruction or ('重拟指定条目，重新核对原文并保留合适的修改。' if previous else '')
            proposal = await ask_model(self.tasks, project_id, PLAN_PROMPT, material, ModelPlan,
                                       turns=request.discussion, instruction=instruction, output_limit=10000)
        changes = []
        seen = set()
        for patch in proposal.changes:
            key = patch.entry_id
            if key not in editable or key in seen:
                raise DomainError('模型提议修改范围之外或重复的条目，请重新生成。')
            seen.add(key)
            row = editable[key]
            kind, before = contents[key]
            try:
                after = with_suggestion(before, patch, kind)
            except DomainError as error:
                raise DomainError(f'「{before.title}」{error.message}') from error
            if after == before:
                continue
            selected_sources = {ref for ref in patch.references if ref in source_ids and ref in context.active}
            if key in context.active:
                selected_sources.add(key)
            changes.append(PlanChange(entry_id=key, kind=row['kind'], reason=patch.reason, before=before, after=after,
                                      fields=MODULE_FIELDS.get(kind, {}) if before.modules is not None else {},
                                      requires=list(dict.fromkeys(ref for ref in patch.requires if ref != key)),
                                      versions={ref: context.active[ref]['revision'] for ref in selected_sources},
                                      finalized=row['finalized'], draft_revision=draft_revision(originals.get(key))))
        if not changes:
            raise DomainError('这次没有生成可应用的修改。可以继续讨论或补充要求。')
        if previous:
            updated = changes[0]
            changes = [updated if row.entry_id == updated.entry_id else row for row in previous.changes]
        valid_targets = {row.entry_id for row in changes}
        for row in changes:
            row.requires = [ref for ref in row.requires if ref in valid_targets]
        plan = CollaborationPlan(id=str(uuid4()), summary=previous.summary if previous else proposal.summary,
                                 notes=[*(previous.notes if previous else []), *proposal.notes][:12],
                                 changes=changes, run_id=request.run_id)
        with self.store.connect(project_id, True) as c:
            if request.run_id:
                current_guide = check_draft_scope(c, request.run_id)
                current_entries = {row.key: row for row in current_guide.entries}
                if any(draft_revision(current_entries.get(row.entry_id)) != row.draft_revision
                       for row in plan.changes if row.entry_id in seen):
                    raise DomainError('待审草案在生成期间有变动，请重新生成提案。', 409)
            if previous:
                current = find_plan(c, scope)
                if not current or current.id != previous.id or current.applied_ids:
                    raise DomainError('这份提案已在另一窗口更新。', 409)
            save_plan(c, scope, plan)
        return CollaborationResult(plan=plan)

    def apply(self, project_id, request):
        scope = request.run_id or 'saved'
        with self.store.connect(project_id, True) as c:
            plan = find_plan(c, scope)
            if not plan or plan.id != request.plan_id:
                raise DomainError('这份提案已变化，请重新打开。', 409)
            selected = {row.entry_id: row for row in request.selection}
            if len(selected) != len(request.selection):
                raise DomainError('不能重复应用同一个条目。')
            if plan.applied_ids:
                if set(plan.applied_ids) != set(selected):
                    raise DomainError('这份提案已应用。请生成新的提案。', 409)
                if plan.run_id:
                    return ApplyCollaborationResult(plan=plan, drafts={row.entry_id: row.after for row in plan.changes
                                                                     if row.entry_id in selected})
                return ApplyCollaborationResult(plan=plan, entities=[self.store.current(c, key) for key in selected])
            suggestions = {row.entry_id: row for row in plan.changes}
            if not selected.keys() <= suggestions.keys():
                raise DomainError('选择中有不属于这份提案的条目。')
            drafts = {row.key: row for row in request.drafts}
            guide = check_draft_scope(c, request.run_id) if request.run_id else None
            originals = {row.key: row for row in guide.entries} if guide else {}
            changes, changed_drafts, stale = {}, {}, set()
            present = {row['id']: row for row in self.store.all(c)}
            for key, choice in selected.items():
                suggestion = suggestions[key]
                for ref, revision in suggestion.versions.items():
                    current = present.get(ref)
                    if not current or current['deleted'] or current['revision'] != revision:
                        stale.add(current['title'] if current else ref)
                if request.run_id:
                    draft = drafts.get(key)
                    if (not draft or draft.kind != suggestion.kind or
                            draft.model_dump(exclude={'key', 'kind'}) != suggestion.before.model_dump()
                            or draft_revision(originals.get(key)) != suggestion.draft_revision):
                        stale.add(suggestion.before.title)
                elif suggestion.finalized and not choice.confirm_finalized:
                    raise DomainError('请显式选中已定稿正文并确认其修改。')
            if stale:
                raise DomainError('以下资料已变化，请只重拟受影响的条目。' + '、'.join(sorted(stale)), 409)
            for key, choice in selected.items():
                suggestion = suggestions[key]
                content = choice.content
                if request.run_id:
                    stage = read_workflow(c)['stage']
                    kind = module_kind(drafts[key].kind, stage)
                else:
                    row = present[key]
                    kind = 'constraints' if row['attributes'].get('guide_role') == 'outline_constraints' else row['kind']
                if (content.modules is None) != (suggestion.before.modules is None) or (
                        content.modules is not None and not valid_module_patch(kind, content.modules, allow_blank_words=True)):
                    raise DomainError('条目模块与现有格式不符。')
                if kind != 'arc' and content.chapter_count is not None:
                    raise DomainError('只有故事弧可以设置计划章数。')
                if request.run_id:
                    changed_drafts[key] = content
                else:
                    attrs = dict(row['attributes'])
                    if content.modules is not None:
                        attrs['writing_modules'] = {**attrs.get('writing_modules', {}), **content.modules}
                    if kind == 'arc' and content.chapter_count is not None:
                        attrs['planned_chapters'] = content.chapter_count
                    body = '\n\n'.join(filter(None, (render_modules(kind, content.modules or {}), content.body)))
                    changes[key] = {**row, 'title': content.title, 'body': body, 'attributes': attrs}
                suggestion.after = content
            if changes:
                saved = self.store.apply(c, changes, 'collaboration')
                plan.operation_id = saved['operation_id']
                entities = saved['entities']
            else:
                entities = []
            if guide and changed_drafts:
                # Save only the selected edits to the existing pending batch. Its normal
                # confirmation still controls when these drafts become official entries.
                for key, content in changed_drafts.items():
                    source = originals.get(key)
                    values = {**content.model_dump(), 'modules': content.modules or {}}
                    originals[key] = (source.model_copy(update=values) if source else
                                      GuideEntry(key=key, kind=drafts[key].kind, **values))
                guide.entries = list(originals.values())
                c.execute("UPDATE proposals SET payload_json=? WHERE run_id=? AND status='pending'",
                          (guide.model_dump_json(), request.run_id))
            plan.applied_ids = list(selected)
            save_plan(c, scope, plan)
            return ApplyCollaborationResult(plan=plan, entities=entities, drafts=changed_drafts)
