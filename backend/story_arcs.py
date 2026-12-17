"""Scope and sources for the part of the story the author is working on."""

from collections import defaultdict

from .storage import DomainError, TREE


def ordered_tree(items):
    children = defaultdict(list)
    for item in items:
        if not item['deleted'] and item['kind'] in TREE:
            children[item['parent_id']].append(item)

    def walk(parent):
        for item in sorted(children[parent], key=lambda row: (row['order'], row['id'])):
            yield item
            yield from walk(item['id'])

    return list(walk(None))


def available_arcs(items):
    return [row for row in ordered_tree(items) if row['kind'] == 'arc' and (
        row['status'] == 'Canon' or row['status'] == 'Draft' and row['attributes'].get('guide_reference'))]


def outline_spec(workflow, items):
    mode = workflow.get('outline_mode') or 'opening'
    lookup = {row['id']: row for row in items}
    arc = lookup.get(workflow.get('arc_id'))
    if mode != 'opening' and not arc:
        raise DomainError('当前故事弧已移除，请从大纲里选择要继续的故事弧。')
    parent = lookup.get(arc['parent_id']) if arc else None
    book = lookup.get(parent['parent_id']) if parent and parent['kind'] == 'volume' else parent
    new_volume = mode != 'extend_arc'
    if new_volume and not book:
        book = next((row for row in items if row['kind'] == 'book'), None)
    return {
        'mode': mode,
        'book_id': book['id'] if book else None,
        'arc_parent': arc['parent_id'] if arc else None,
        'extend_id': arc['id'] if mode == 'extend_arc' else None,
        'needs_book': new_volume and book is None,
        'needs_volume': new_volume,
        'whole_volume': new_volume,
    }


def continuation_sources(items, arc_id, include_volume_arcs=False):
    written = {row['chapter_id']: row for row in items if row['kind'] == 'manuscript' and row['finalized']}
    in_order = [written[row['id']] for row in ordered_tree(items) if row['id'] in written]
    state_order = {row['chapter_id']: index for index, row in enumerate(in_order)}
    states = []
    for row in items:
        source = written.get(row['chapter_id']) if row['kind'] == 'state' else None
        if source and row['chapter_id'] in state_order:
            attributes = row['attributes']
            if attributes.get('source_id') is None or (attributes['source_id'] == source['id']
                    and attributes.get('source_revision') == source['revision']):
                states.append(row)
    recent_states = sorted(states, key=lambda row: state_order[row['chapter_id']])[-10:]
    lookup = {row['id']: row for row in items}
    arc = lookup.get(arc_id)
    volume_id = arc['parent_id'] if arc and include_volume_arcs and lookup.get(arc['parent_id'], {}).get('kind') == 'volume' else None
    lineage = set()
    while arc:
        lineage.add(arc['id'])
        arc = lookup.get(arc['parent_id'])
    return [*in_order[-4:], *recent_states, *(row for row in items if row['id'] in lineage
                                             or (volume_id and row['kind'] == 'arc' and row['parent_id'] == volume_id)
                                             or row['kind'] in {'book', 'idea', 'character', 'world', 'style'})]


def chapter_offset(items, arc_id, include_confirmed=False):
    finished = {row['chapter_id'] for row in items if row['kind'] == 'manuscript' and row['status'] == 'Canon'
                and row['finalized'] and not row['deleted']}
    count = 0
    for row in ordered_tree(items):
        if row['id'] == arc_id:
            return count
        count += row['id'] in finished or include_confirmed and row['kind'] == 'chapter' and row['status'] == 'Canon'
    return count
