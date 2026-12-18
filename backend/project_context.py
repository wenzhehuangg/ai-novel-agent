"""Find related entries and assemble bounded, ordered model context."""

import re
from collections import defaultdict
from types import SimpleNamespace

import httpx
from pydantic import ValidationError

from .storage import DomainError, dump
from .story_arcs import ordered_tree
from .story_states import story_states
from .tasks import parse_single_proposal
from .writing_modules import render_modules


class ModelFormatError(DomainError):
    pass


def ancestry(entries, entry_id):
    chain = []
    while entry := entries.get(entry_id):
        chain.append(entry_id)
        entry_id = entry['parent_id'] or entry['chapter_id']
    return chain


class ProjectContext:
    def __init__(self, store, connection):
        self.items = {row['id']: row for row in store.all(connection)}
        self.active = {key: row for key, row in self.items.items() if not row['deleted']}
        self.order = {row['id']: i for i, row in enumerate(
            (row for row in ordered_tree(self.active.values()) if row['kind'] == 'chapter'), 1)}
        self.paths = {key: ancestry(self.items, key) for key in self.items}
        self.chapters = {key: next((self.order[parent] for parent in chain if parent in self.order), None)
                         for key, chain in self.paths.items()}
        self.links = defaultdict(set)
        for row in self.active.values():
            linked = [row['parent_id'], row['chapter_id'], row['attributes'].get('source_id')]
            linked.extend(value['arc_id'] for value in story_states(row))
            for linked_id in linked:
                if isinstance(linked_id, str) and linked_id:
                    self.links[row['id']].add(linked_id)
                    self.links[linked_id].add(row['id'])
        for source, target in connection.execute('SELECT source_id,target_id FROM relations'):
            self.links[source].add(target)
            self.links[target].add(source)
        self.dependencies = defaultdict(set)
        for source, target in connection.execute('SELECT source_id,target_id FROM dependencies'):
            self.dependencies[source].add(target)
            self.dependencies[target].add(source)

    def chapter(self, key):
        return self.chapters.get(key)

    def relevant(self, focus, instruction='', limit=22):
        text = instruction.casefold()
        phrases = re.findall(r'「([^」]{2,30})」', text)
        weights = defaultdict(int)
        for key, row in self.active.items():
            title, aliases = names(row)
            if any(alias in text for alias in (title, *aliases)):
                weights[key] += 70
            if phrases and any(part in row['body'].casefold() for part in phrases):
                weights[key] += 15
        selected = set(focus) | {key for key, weight in weights.items() if weight >= 70}
        for key in selected:
            weights[key] += 100
            owner = self.items.get(key)
            if not owner:
                continue
            for related in self.links[key]:
                weights[related] += 42
            for related in self.dependencies[key]:
                weights[related] += 14
            title, aliases = names(owner)
            chapter = self.chapter(key)
            chapter_row = next((self.active[parent] for parent in self.paths[key] if parent in self.order), None)
            timing = chapter_row['attributes'].get('writing_modules', {}) if chapter_row else {}
            reveals = (str(timing.get('revealed', '')) + '。' + str(timing.get('unrevealed', ''))
                       if isinstance(timing, dict) else '')
            clues = [part.strip() for part in re.split('[，。、；：？！\n]', reveals)
                     if 4 <= len(part.strip()) <= 36 and part.strip() not in {'暂无揭晓', '暂无信息'}][:8]
            for candidate, row in self.active.items():
                if candidate == key:
                    continue
                if owner['kind'] in {'character', 'world', 'arc'} and any(
                        label in row['body'].casefold() for label in (title, *aliases)):
                    weights[candidate] += 30
                path = self.paths[candidate]
                if key in path:
                    weights[candidate] += max(16, 36 - path.index(key) * 5)
                if chapter is not None and row['kind'] in {'chapter', 'manuscript', 'state'}:
                    candidate_number = self.chapter(candidate)
                    if candidate_number is not None and abs(chapter - candidate_number) <= 2:
                        weights[candidate] += 30 - abs(chapter - candidate_number) * 4
                    if clues and any(clue in row['body'] for clue in clues):
                        weights[candidate] += 36
        return sorted(self.active.values(), key=lambda row: (
            -weights[row['id']], row['status'] != 'Canon',
            row['kind'] not in {'volume', 'arc', 'character', 'world', 'idea'},
            self.chapter(row['id']) or 0, row['order'], row['id']))[:limit]

    def catalog(self):
        return [{'id': row['id'], 'title': row['title'], 'kind': row['kind'], 'chapter': self.chapter(row['id'])}
                for row in self.active.values()]

    def excerpts(self, entries, focus=(), budget=44000):
        result = []
        remaining = budget
        preferred_limit = min(11000, budget // (len(focus) + 2))
        for row in entries:
            preferred = row['id'] in focus
            evidence = document_text(row)
            limit = min(preferred_limit if preferred else 1800, remaining)
            if limit < 200:
                break
            if len(evidence) > limit:
                beginning = limit * 2 // 3
                evidence = evidence[:beginning] + '\n〔中段略〕\n' + evidence[-(limit - beginning):]
            result.append({'id': row['id'], 'title': row['title'], 'kind': row['kind'],
                           'chapter': self.chapter(row['id']), 'finalized': row['finalized'],
                           'status': row['status'], 'parent_id': row['parent_id'], 'text': evidence})
            remaining -= len(evidence) + 180
        return result


def names(row):
    attrs = row['attributes']
    title = str(attrs.get('card_name') or re.split('[:：]', row['title'])[0]).strip().casefold()
    aliases = attrs.get('aliases', [])
    if isinstance(aliases, str):
        aliases = re.split('[,，、]', aliases)
    if not isinstance(aliases, list):
        aliases = []
    return title if len(title) >= 2 else '\0', [
        str(alias).strip().casefold() for alias in aliases if len(str(alias).strip()) >= 2]


def document_text(row):
    attrs = row['attributes']
    sections = [row['body']]
    modules = attrs.get('writing_modules')
    if isinstance(modules, dict):
        kind = 'constraints' if attrs.get('guide_role') == 'outline_constraints' else row['kind']
        formatted = render_modules(kind, modules)
        if formatted and not row['body'].startswith(formatted):
            sections.insert(0, formatted)
    for field, key in [('人物已知信息（无章序）', 'known_information'), ('作者掌握的秘密', 'author_secrets')]:
        if attrs.get(key):
            sections.append(f'{field}\n{attrs[key]}')
    for value in story_states(row):
        status = '已发生' if value.get('status') == 'active' else '预期'
        sections.append(f"{value.get('arc_title', '')} · {status}\n{value['change']}")
    return '\n\n'.join(sections)


def parse_model_reply(output, schema):
    try:
        return parse_single_proposal(output, schema)
    except ValidationError:
        fenced = re.findall(r'^```json[ \t]*\r?\n(.*?)\r?\n```[ \t]*$', output,
                            re.IGNORECASE | re.MULTILINE | re.DOTALL)
        if len(fenced) == 1:
            return schema.model_validate_json(fenced[0])
        raise


async def ask_model(tasks, project_id, system, material, schema, *, turns=(), instruction='',
                    output_limit=4096, discussion_fallback=None):
    config = tasks.providers.current()
    if not config.configured:
        raise DomainError('请先配置模型 API。')
    contract = ('回复必须是一个符合以下格式的 JSON 对象。保留英文键名，数组即使只有一项也要使用方括号。'
                '本次不修改的可选字段可省略。不要把类型说明或格式本身当成正文返回。\n' +
                dump(schema.model_json_schema()))
    messages = [{'role': 'system', 'content': system + '\n\n' + contract},
                {'role': 'user', 'content': dump(material)}]
    history = [turn.model_dump() for turn in turns[-16:]]
    while history and sum(len(row['content']) for row in history) > 22000:
        del history[:2]
    messages.extend(history)
    request = instruction.strip() or '请根据以上资料和已讨论的方向，执行本轮任务并返回指定格式。'
    messages.append({'role': 'user', 'content': request})
    length = sum(len(row['content']) for row in messages)
    if length > 110000:
        raise DomainError('相关资料和讨论超出本轮预算，请缩小修改范围。')
    options = SimpleNamespace(max_output_tokens=output_limit, structured_output=True)
    for attempt in (1, 2):
        try:
            output = await tasks.compatible_output(project_id, None, options,
                                                   {'messages': messages, 'estimated_input_tokens': length}, config)
        except httpx.HTTPError as error:
            tasks.debug.record('generation', '联动或一致性模型连接失败', exception=error,
                               project_id=project_id, response_kind=schema.__name__)
            raise DomainError('连接模型服务失败，请检查网络后重试。') from error
        try:
            return parse_model_reply(output, schema)
        except ValidationError as error:
            text = output.strip()
            if (discussion_fallback and text and not text.startswith(('{', '[', '```'))
                    and '```json' not in text.casefold()):
                return discussion_fallback(text)
            problems = error.errors(include_input=False, include_context=False, include_url=False)
            tasks.debug.record('generation', '模型回复格式校验失败', exception=error, project_id=project_id,
                               response_kind=schema.__name__, attempt=attempt, output_length=len(output),
                               validation_types=[row['type'] for row in problems[:8]])
            if attempt == 2:
                raise ModelFormatError('模型回复两次未符合本轮的结构要求。可保留当前对话，补充要求后重试。') from error
            correction = ('\n\n上一次回复未通过格式校验。按系统要求重新返回完整 JSON，'
                          '逐项检查必填字段及值类型，无内容的数组使用 []。')
            messages = [*messages[:-1], {'role': 'user', 'content': request + correction}]
            length += len(correction)
