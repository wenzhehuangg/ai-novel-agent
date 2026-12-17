"""One reviewed outcome per card and story arc, separate from the card's base text."""

from typing import Annotated

from pydantic import Field

from .schemas import StrictModel
from .story_arcs import ordered_tree

StateText = Annotated[str, Field(max_length=440)]


class StateChange(StrictModel):
    arc_id: str = Field(min_length=1, max_length=80)
    card_id: str = Field(min_length=1, max_length=80)
    change: StateText = Field(pattern=r'\S')

    @property
    def key(self):
        return f'{self.arc_id}:{self.card_id}'


def story_states(card):
    value = card['attributes'].get('story_states')
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, dict) and isinstance(row.get('arc_id'), str)
            and isinstance(row.get('change'), str) and row['change'].strip()]


def with_story_states(card, states):
    return {**card, 'attributes': {**card['attributes'], 'story_states': states}}


def state_context(items, arc_id=None, include_plan=False):
    arcs = {row['id']: index for index, row in enumerate(ordered_tree(items))
            if row['kind'] == 'arc' and row['status'] == 'Canon'}
    cutoff = arcs.get(arc_id, len(items))
    result = {}
    for card in items:
        if card['kind'] not in {'world', 'character'} or card['deleted'] or card['status'] != 'Canon':
            continue
        states = story_states(card)
        prior = [row for row in states if row.get('status') == 'active' and arcs.get(row['arc_id'], cutoff) < cutoff]
        lines = []
        if prior:
            recent = sorted(prior, key=lambda row: arcs[row['arc_id']])[-3:]
            lines.append('已发生的剧情状态（按顺序，后续变化优先）：' + '；'.join(row['change'][:440] for row in recent))
        if include_plan:
            planned = next((row for row in states if row['arc_id'] == arc_id and row.get('status') == 'planned'), None)
            if planned:
                lines.append('本弧预期收束状态（按剧情展开，尚未发生）：' + planned['change'][:440])
        if lines:
            result[card['id']] = '\n'.join(lines)
    return result
