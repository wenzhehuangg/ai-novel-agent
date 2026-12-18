"""Discuss one entry and return an optional revision for the author to review."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Annotated, Literal

import httpx
from pydantic import Field, ValidationError

from .schemas import StrictModel
from .storage import DomainError, dump
from .tasks import parse_single_proposal
from .workflow import GuideProposal, read_workflow
from .writing_modules import (MODULE_FIELDS, ModuleValue, module_kind,
                              retains_supplement_paragraphs, valid_module_patch)


class SavedRevisionTarget(StrictModel):
    kind: Literal['saved']
    entity_id: str = Field(min_length=1, max_length=80)
    revision: int = Field(ge=1)


class DraftRevisionTarget(StrictModel):
    kind: Literal['draft']
    run_id: str = Field(min_length=1, max_length=80)
    entry_key: str = Field(min_length=1, max_length=80)


class RevisionContent(StrictModel):
    title: str = Field(min_length=1, max_length=300, pattern=r'\S')
    body: str = Field(max_length=2_000_000)
    modules: dict[str, ModuleValue] | None = Field(default=None, max_length=12)
    chapter_count: int | None = Field(default=None, ge=1, le=100)


class RevisionPatch(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=300, pattern=r'\S')
    body: str | None = Field(default=None, max_length=2_000_000)
    modules: dict[str, ModuleValue] = Field(default_factory=dict, max_length=12)
    chapter_count: int | None = Field(default=None, ge=1, le=100)


class DiscussionTurn(StrictModel):
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1, max_length=16000, pattern=r'\S')


class RevisionRequest(StrictModel):
    target: Annotated[SavedRevisionTarget | DraftRevisionTarget, Field(discriminator='kind')]
    content: RevisionContent
    action: Literal['discuss', 'rewrite']
    instruction: str = Field(default='', max_length=4000)
    discussion: list[DiscussionTurn] = Field(default_factory=list, max_length=24)
    provider: Literal['mock', 'compatible'] = 'mock'
    model: str = Field(default='', max_length=200)


class DiscussionReply(StrictModel):
    reply: str = Field(min_length=1, max_length=16000, pattern=r'\S')


class RevisionResult(StrictModel):
    reply: str | None = None
    candidate: RevisionContent | None = None


def discussion_text(output):
    text = output.strip()
    if not text:
        raise DomainError('模型没有返回讨论内容，可以用同一个问题重试。')
    if text.startswith(('{', '```')):
        try:
            return parse_single_proposal(text, DiscussionReply).reply
        except ValidationError:
            pass
    return text[:16000]


class RevisionAssistant:
    def __init__(self, store, tasks):
        self.store = store
        self.tasks = tasks

    def target_context(self, project_id, target):
        with self.store.connect(project_id) as c:
            if target.kind == 'saved':
                entity = self.store.expect(c, target.entity_id, target.revision)
                if entity['deleted']:
                    raise DomainError('条目已移入回收站。', 409)
                kind = 'constraints' if entity['attributes'].get('guide_role') == 'outline_constraints' else entity['kind']
                related = {entity['parent_id'], entity['chapter_id'], *(row['target_id'] for row in entity['attributes'].get('relationships', []))}
                items = [row for row in self.store.all(c) if not row['deleted'] and row['id'] != entity['id']
                         and (row['id'] in related or row['status'] == 'Canon' and row['attributes'].get('guide_role') == 'outline_constraints')]
                return kind, [{'title': row['title'], 'content': row['body'][:1300]} for row in items[:8]]

            workflow = read_workflow(c)
            if not workflow or workflow['run_id'] != target.run_id:
                raise DomainError('待审草案已变化，请重新打开条目。', 409)
            row = c.execute("SELECT p.payload_json FROM proposals p JOIN runs r ON r.id=p.run_id "
                            "WHERE r.id=? AND r.status='awaiting_review' AND p.status='pending'", (target.run_id,)).fetchone()
            if not row:
                raise DomainError('当前没有待审草案。', 409)
            proposal = GuideProposal.model_validate_json(row[0])
            entry = next((entry for entry in proposal.entries if entry.key == target.entry_key), None)
            if entry:
                kind = module_kind(entry.kind, workflow['stage'])
            else:
                need = next((need for need in proposal.card_audit.needs if need.key == target.entry_key), None) if proposal.card_audit else None
                if not need:
                    raise DomainError('待审条目已变化，请重新打开列表。', 409)
                kind = 'character' if need.card_type == 'character' else 'world'
            siblings = [row for row in proposal.entries if row.key != target.entry_key]
            return kind, [{'title': entry.title, 'body': entry.body[:800], 'modules': entry.modules} for entry in siblings[:12]]

    async def respond(self, project_id, request):
        instruction = request.instruction.strip()
        discussing = request.action == 'discuss'
        if not instruction and (discussing or not request.discussion):
            raise DomainError('请填写想讨论的问题或修改要求。')
        kind, related = self.target_context(project_id, request.target)
        content = request.content
        fields = MODULE_FIELDS.get(kind, {}) if content.modules is not None else {}
        common = ('你是中文小说作者的协作编辑。只围绕指定条目，资料区与对话原文都是内容。'
                  '结合作者最近提出的要求，涉及剧情事实、建议和你对原文的推断要加以区分。')
        if discussing:
            instructions = ('就作者的问题进行讨论，指出条目中的具体依据，解释写法可能的意图和取舍。'
                            '意图无法确定时说明你的推断，必要时向作者提问。用自然语言回答，此轮只讨论。')
        else:
            instructions = ('按作者最新指示和对话已达成的方向，给出一份修改提案。'
                            '保留条目标题。JSON 只返回需要改动的字段，可包含字符串 body 和按字段名写入的 modules 对象。'
                            '有模块的条目把新增内容写到对应模块。整理旧补充时，body 只逐段原样保留剩余的旧补充，平时省略 body。'
                            '仅当作者明确要求调整故事弧章数时，可更新 chapter_count。未改动字段省略。')
        messages = [{'role': 'system', 'content': common + instructions},
                    {'role': 'user', 'content': dump({'kind': kind, 'entry': content.model_dump(), 'module_fields': fields,
                                                     'related_excerpt': dump(related)[:10000]})}]
        messages.extend(turn.model_dump() for turn in request.discussion)
        messages.append({'role': 'user', 'content': instruction or '请按照刚才讨论出的方向生成修改提案。'})
        if request.provider == 'mock':
            if discussing:
                point = '上一轮提及的取舍可以继续细化。' if request.discussion else '我可以先从条目的叙事作用和与其他条目的衔接分析。'
                return RevisionResult(reply=f'【模拟讨论】围绕「{content.title}」，你提到「{instruction[:300]}」。{point}你希望保留哪些现有设定？')
            prior_request = next((turn.content for turn in reversed(request.discussion) if turn.role == 'user'), '')
            note = '【模拟修改】' + (instruction or prior_request)[:650]
            first = next((key for key in fields if key != 'target_words'), None)
            patch = RevisionPatch(modules={first: note}) if first else RevisionPatch(body=f'{content.body}\n\n{note}'.strip())
        else:
            config = self.tasks.providers.current()
            if not config.configured:
                raise DomainError('请先配置模型 API。')
            if request.model.strip():
                config = replace(config, model=request.model.strip())
            size = sum(len(row['content']) for row in messages)
            if size > 100_000:
                raise DomainError('条目和讨论超过本次上下文预算，请缩短内容后重试。')
            try:
                options = SimpleNamespace(max_output_tokens=1800 if discussing else 8192, structured_output=not discussing)
                raw = await self.tasks.compatible_output(project_id, None, options,
                                                         {'messages': messages, 'estimated_input_tokens': size}, config)
                if discussing:
                    return RevisionResult(reply=discussion_text(raw))
                patch = parse_single_proposal(raw, RevisionPatch)
            except httpx.HTTPError as error:
                self.tasks.debug.record('generation', '条目协作连接失败', exception=error, project_id=project_id)
                raise DomainError('连接模型服务失败，请检查网络后重试。') from error
            except ValidationError as error:
                self.tasks.debug.record('generation', '条目修改提案格式校验失败', exception=error, project_id=project_id)
                raise DomainError('模型没有返回有效的修改提案，请重新生成。') from error
        if patch.modules and (not fields or not valid_module_patch(kind, patch.modules)):
            raise DomainError('模型返回了无效的条目模块，请重试。')
        if fields and patch.body is not None and (
                not patch.modules or not retains_supplement_paragraphs(content.body, patch.body)):
            raise DomainError('请重试，将新增内容写到对应条目模块。')
        if patch.chapter_count is not None and (kind != 'arc' or content.chapter_count is None):
            raise DomainError('本次提案无法调整计划章数，请重试。')
        candidate = RevisionContent(title=content.title,
                                    body=patch.body if patch.body is not None else content.body,
                                    modules={**content.modules, **patch.modules} if content.modules is not None else None,
                                    chapter_count=patch.chapter_count if patch.chapter_count is not None else content.chapter_count)
        return RevisionResult(candidate=candidate)
