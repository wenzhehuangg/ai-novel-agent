"""Discover and resolve the characters and setting cards a draft depends on."""

import re
from hashlib import sha256
from typing import Literal
from unicodedata import normalize

from pydantic import Field

from .schemas import StrictModel
from .story_states import StateChange

CardType = Literal['character', 'faction', 'setting']
CARD_TITLES = {'character': '人物', 'faction': '势力', 'setting': '设定'}


def name_key(value):
    return normalize('NFKC', value).strip(' \t\n「」『』《》“”').casefold()


class CardNeed(StrictModel):
    name: str = Field(min_length=1, max_length=120, pattern=r'\S')
    card_type: CardType
    reason: str = Field(min_length=1, max_length=440)
    required: bool = True
    source_key: str | None = None

    @property
    def key(self):
        return 'card_' + sha256(f'{self.card_type}:{name_key(self.name)}'.encode()).hexdigest()[:20]


class CardNeeds(StrictModel):
    needs: list[CardNeed] = Field(max_length=80)
    state_changes: list[StateChange] = Field(default_factory=list, max_length=48)


class CardAudit(StrictModel):
    needs: list[CardNeed] = Field(default_factory=list, max_length=80)
    state_changes: list[StateChange] = Field(default_factory=list, max_length=48)
    error: str | None = None
    scanned: bool = True


def unique_needs(needs):
    result = {}
    for need in needs:
        previous = result.get(need.key)
        if previous is None or need.required and not previous.required:
            result[need.key] = need
    return list(result.values())


def card_identity(kind, title, card_type=None, card_name=None, aliases=()):
    if kind not in {'world', 'character'}:
        return None
    if kind == 'character':
        role = 'character'
    else:
        role = card_type if card_type in ('faction', 'setting') else 'world'
    short = re.split(r'[:：]', title, maxsplit=1)[0]
    if isinstance(aliases, str):
        aliases = re.split(r'[,，、;；\n]', aliases)
    names = {name_key(value) for value in (title, short, card_name, *(aliases or ())) if isinstance(value, str) and value.strip()}
    return role, names


def card_catalog(items):
    entries = []
    for item in items:
        if item['deleted'] or item['status'] != 'Canon' or item['kind'] not in {'world', 'character'}:
            continue
        attrs = item['attributes']
        if attrs.get('guide_role') == 'outline_constraints':
            continue
        aliases = attrs.get('aliases')
        if not isinstance(aliases, (list, tuple, str)):
            aliases = ()
        role, names = card_identity(item['kind'], item['title'], attrs.get('card_type'), attrs.get('card_name'), aliases)
        entries.append({'id': item['id'], 'title': item['title'], 'role': role, 'names': sorted(names)})
    return entries


def resolve_cards(needs, catalog, draft):
    proposed = []
    for entry in draft:
        identity = card_identity(entry.kind, entry.title, entry.card_type, entry.card_name)
        if identity and (entry.body.strip() or any(str(value).strip() for value in entry.modules.values())):
            proposed.append({'key': entry.key, 'title': entry.title, 'role': identity[0], 'names': identity[1]})
    rows = []
    for need in needs:
        roles = {need.card_type} if need.card_type == 'character' else {need.card_type, 'world'}
        matches = [item for item in [*catalog, *proposed] if item['role'] in roles and name_key(need.name) in item['names']]
        state = 'ambiguous' if len(matches) > 1 else 'missing' if not matches else 'existing' if 'id' in matches[0] else 'draft'
        rows.append({**need.model_dump(), 'key': need.key, 'status': state,
                     'matches': [{key: val for key, val in item.items() if key in {'id', 'key', 'title'}} for item in matches]})
    return rows
