"""Shared field definitions for structured creative entries."""

from typing import Annotated

from pydantic import Field

from .schemas import StrictModel

MODULE_FIELDS = {
    'idea': {'concept': '小说概念', 'genre': '题材', 'hook': '核心看点'},
    'world': {'rules': '世界规则', 'power': '力量体系', 'places_factions': '已有地点与势力'},
    'character': {'identity': '身份', 'motivation': '动机', 'goal': '目标', 'relationships': '关键关系'},
    'constraints': {'viewpoint': '默认叙事视角', 'style': '默认文风', 'target_words': '默认单章目标字数',
                    'hard_rules': '全书硬性规则', 'taboos': '剧情禁区', 'ending': '结局方向'},
    'book': {'direction': '全书方向', 'conflict': '核心矛盾', 'principles': '写作约束'},
    'volume': {'goal': '本卷目标', 'conflict': '本卷主要冲突', 'turns': '本卷关键转折', 'resolution': '本卷收束点'},
    'arc': {'conflict': '本段冲突', 'characters': '重点人物', 'payoffs': '待回收伏笔', 'turns': '关键转折', 'resolution': '预期收束点'},
    'chapter': {'goal': '章节目标', 'events': '关键事件', 'scenes': '场景顺序', 'result': '结果',
                'hook': '章末钩子', 'revealed': '已揭晓的信息', 'unrevealed': '待揭晓的信息'},
}
ModuleValue = Annotated[str, Field(max_length=12000)] | int
ChapterCount = Annotated[int, Field(ge=1, le=10)]
WordCount = Annotated[int, Field(ge=1, le=20000)]
ShortNote = Annotated[str, Field(max_length=2000)]


class ChapterOptions(StrictModel):
    target_words: WordCount | None = None
    viewpoint: ShortNote = ''
    style: ShortNote = ''
    scenes: ShortNote = ''
    required_events: ShortNote = ''


def module_kind(kind, stage):
    return 'constraints' if stage == 2 and kind == 'world' else kind


def render_modules(kind, modules):
    return '\n\n'.join(f'## {label}\n\n{modules[key]}' for key, label in MODULE_FIELDS.get(kind, {}).items()
                       if key in modules and str(modules[key]).strip())


def chapter_defaults(sources):
    constraints = [row for row in sources if row['kind'] == 'world'
                   and row['attributes'].get('guide_role') == 'outline_constraints']
    if not constraints:
        return {}
    attrs = max(constraints, key=lambda row: row['updated_at'])['attributes'].get('writing_modules', {})
    if not isinstance(attrs, dict):
        return {}
    return {key: attrs[key] for key in ('target_words', 'viewpoint', 'style')
            if isinstance(attrs.get(key), (str, int)) and str(attrs[key]).strip()}
