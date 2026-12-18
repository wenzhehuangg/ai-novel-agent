"""Transactional domain storage. All persisted changes append immutable revisions."""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import tempfile
import zipfile
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from uuid import UUID, uuid4

from .schemas import EntityInput

TREE = {'book', 'volume', 'arc', 'chapter', 'scene'}
LEVEL = {'book': 0, 'volume': 1, 'arc': 2, 'chapter': 3, 'scene': 4}


class DomainError(Exception):
    def __init__(self, message: str, code: int = 400):
        self.message, self.code = message, code


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def check_id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise DomainError('无效的对象 ID')


def detach_entity_links(snapshot, unavailable):
    updated = {**snapshot}
    for key in ('parent_id', 'chapter_id'):
        if unavailable(snapshot[key]):
            updated[key] = None
    attributes = dict(snapshot['attributes'])
    for key, id_key in [('relationships', 'target_id'), ('merged_sources', 'id')]:
        entries = attributes.get(key)
        if isinstance(entries, list):
            attributes[key] = [entry for entry in entries if not isinstance(entry, dict) or not unavailable(entry.get(id_key))]
    for key in ('merged_into', 'guide_parent'):
        if unavailable(attributes.get(key)):
            attributes.pop(key, None)
            if key == 'guide_parent':
                attributes.pop('guide_slot', None)
    updated['attributes'] = attributes
    return updated


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._project_locks = defaultdict(RLock)

    def trash_directory(self):
        directory = self.root / '.project-trash'
        if directory.is_symlink() or directory.is_junction() or (directory.exists() and not directory.is_dir()):
            raise DomainError('项目回收站目录无效。请检查本地数据目录。', 409)
        return directory

    def path(self, project_id, *, trashed=False):
        parent = self.trash_directory() if trashed else self.root
        directory = parent / check_id(project_id)
        path = directory / 'project.sqlite3'
        if directory.is_symlink() or directory.is_junction() or path.is_symlink():
            raise DomainError('项目路径包含链接，无法打开或移动。', 409)
        if not path.is_file():
            raise DomainError('项目不存在', 404)
        return path

    @staticmethod
    def migrate(conn, path, backup=True):
        row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if not row or row[0] not in ('1', '2', '3'):
            raise DomainError('项目数据库版本不受支持，请使用相应版本或从备份恢复', 409)
        migrations = [(2, '002_relations.sql'), (3, '003_collaboration.sql')]
        for version, filename in migrations[int(row[0]) - 1:]:
            if backup:
                before = path.parent / f'before-schema-v{version}.sqlite3'
                if not before.exists():
                    dest = sqlite3.connect(before)
                    try:
                        conn.backup(dest)
                    finally:
                        dest.close()
            conn.executescript((Path(__file__).parent / 'migrations' / filename).read_text(encoding='utf-8'))

    @contextmanager
    def connect(self, project_id, write=False, *, trashed=False):
        project_id = check_id(project_id)
        # Windows requires the project's SQLite connections to close before moving its folder.
        with self._project_locks[project_id]:
            path = self.path(project_id, trashed=trashed)
            conn = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=10) if trashed else sqlite3.connect(path, timeout=10)
            try:
                conn.row_factory = sqlite3.Row
                conn.execute('PRAGMA foreign_keys=ON')
                if not trashed:
                    self.migrate(conn, path)
                if write:
                    conn.execute('BEGIN IMMEDIATE')
                yield conn
                if write:
                    conn.commit()
            except Exception:
                if write:
                    conn.rollback()
                raise
            finally:
                conn.close()

    def create_project(self, title):
        project_id = str(uuid4())
        directory = self.root / project_id
        directory.mkdir()
        conn = sqlite3.connect(directory / 'project.sqlite3')
        try:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.executescript((Path(__file__).parent / 'migrations/001_initial.sql').read_text(encoding='utf-8'))
            conn.executemany('INSERT INTO meta VALUES (?,?)', [('schema_version', '1'), ('id', project_id), ('title', title.strip()), ('created_at', now()), ('archived', 'false'), ('guide_step', '0')])
            conn.commit()
            self.migrate(conn, directory / 'project.sqlite3', backup=False)
        finally:
            conn.close()
        return self.project(project_id)

    def project(self, project_id, *, trashed=False):
        project_id = check_id(project_id)
        with self.connect(project_id, trashed=trashed) as c:
            meta = dict(c.execute('SELECT key,value FROM meta'))
            if meta.get('id') != project_id:
                raise DomainError('项目编号与文件夹不匹配。', 409)
            return {'id': project_id, 'title': meta['title'], 'archived': meta.get('archived') == 'true',
                    'created_at': meta['created_at'], 'guide_step': int(meta['guide_step']) if 'guide_step' in meta else None}

    def projects(self, *, trashed=False):
        projects, warnings = [], []
        root = self.trash_directory() if trashed else self.root
        for path in root.glob('*/project.sqlite3'):
            try:
                projects.append(self.project(path.parent.name, trashed=trashed))
            except (DomainError, sqlite3.DatabaseError, KeyError, ValueError, OSError):
                warnings.append(f'无法读取项目 {path.parent.name}，原文件已保留')
        return {'projects': sorted(projects, key=lambda x: x['created_at']), 'warnings': warnings}

    def project_folders(self):
        live = self.projects()
        try:
            trash = self.projects(trashed=True)
        except DomainError as error:
            trash = {'projects': [], 'warnings': [error.message]}
        trash_root = self.root / '.project-trash'
        return {'root': str(self.root),
                'projects': [{**item, 'folder': str(self.root / item['id'])} for item in live['projects']],
                'trash': [{**item, 'folder': str(trash_root / item['id'])} for item in trash['projects']],
                'warnings': live['warnings'] + trash['warnings']}

    def move_project_folder(self, project_id, *, restore=False):
        project_id = check_id(project_id)
        with self._project_locks[project_id]:
            source = self.path(project_id, trashed=restore).parent
            project = self.project(project_id, trashed=restore)
            if not restore:
                with self.connect(project_id) as conn:
                    if conn.execute("SELECT 1 FROM runs WHERE status IN ('queued','preparing','running','validating') LIMIT 1").fetchone():
                        raise DomainError('该项目还有生成任务在运行，请先取消任务或等它完成。', 409)
            destination_root = self.root if restore else self.trash_directory()
            destination = destination_root / project_id
            if destination.exists() or destination.is_symlink():
                raise DomainError('目标位置已有同编号的文件夹。请先检查项目目录。', 409)
            try:
                destination_root.mkdir(exist_ok=True)
                source.rename(destination)
            except OSError as exc:
                raise DomainError('无法移动项目文件夹。请关闭正在打开该文件夹的程序后重试。', 409) from exc
            return project

    def update_project(self, project_id, title=None, archived=None, guide_step=None):
        with self.connect(project_id, True) as c:
            if title is not None:
                c.execute("UPDATE meta SET value=? WHERE key='title'", (title.strip(),))
            if archived is not None:
                c.execute("UPDATE meta SET value=? WHERE key='archived'", ('true' if archived else 'false',))
            if guide_step is not None:
                c.execute("INSERT OR REPLACE INTO meta VALUES ('guide_step',?)", (str(guide_step),))
        return self.project(project_id)

    @staticmethod
    def current(c, entity_id):
        row = c.execute('SELECT snapshot FROM revisions r JOIN entities e ON e.id=r.entity_id AND e.revision=r.revision WHERE e.id=?', (entity_id,)).fetchone()
        if row is None:
            raise DomainError('条目不存在', 404)
        return json.loads(row[0])

    @staticmethod
    def all(c):
        return [json.loads(r[0]) for r in c.execute('SELECT snapshot FROM revisions r JOIN entities e ON e.id=r.entity_id AND e.revision=r.revision')]

    def entities(self, project_id):
        with self.connect(project_id) as c:
            flags = [dict(r) for r in c.execute('SELECT * FROM review_flags')]
            return {'entities': self.all(c), 'review_flags': flags}

    @staticmethod
    def expect(c, entity_id, revision):
        entity = Store.current(c, entity_id)
        if entity['revision'] != revision:
            raise DomainError('内容已在其他窗口或操作中改变。你的草稿已保留，请比较当前版本后再保存。', 409)
        return entity

    @staticmethod
    def validate_graph(state):
        for entity in state.values():
            EntityInput.model_validate({k: entity[k] for k in EntityInput.model_fields})
            if entity['deleted']:
                continue
            parent = entity.get('parent_id')
            if parent:
                p = state.get(parent)
                if not p or p['deleted']:
                    raise DomainError('父节点不存在或已删除')
                if entity['kind'] in TREE:
                    if p['kind'] not in TREE or LEVEL[p['kind']] >= LEVEL[entity['kind']]:
                        raise DomainError('大纲层级不合法：可省略层级，但不能形成循环或把卷放入章节')
                elif p['kind'] != entity['kind']:
                    raise DomainError('资料只能移动到同类条目下')
                seen = {entity['id']}
                while parent:
                    if parent in seen:
                        raise DomainError('移动会形成循环')
                    seen.add(parent)
                    parent = state[parent].get('parent_id')
            chapter = entity.get('chapter_id')
            if chapter:
                target = state.get(chapter)
                if not target or target['deleted'] or target['kind'] != 'chapter' or entity['kind'] not in {'manuscript', 'state'}:
                    raise DomainError('正文或状态必须关联当前项目中的有效章节')
            relationships = entity['attributes'].get('relationships', [])
            if not isinstance(relationships, list) or len(relationships) > 100:
                raise DomainError('关系字段必须是最多 100 项的列表')
            seen_relations = set()
            for relation in relationships:
                if not isinstance(relation, dict) or relation.get('target_id') not in state or relation.get('target_id') == entity['id']:
                    raise DomainError('关联目标必须是本项目中的其他条目')
                if not isinstance(relation.get('type'), str) or not 1 <= len(relation['type']) <= 100 or not isinstance(relation.get('notes', ''), str):
                    raise DomainError('关系类型或说明不合法')
                key = (relation['target_id'], relation['type'])
                if key in seen_relations:
                    raise DomainError('同一对象的同类关系不能重复')
                seen_relations.add(key)

    def apply(self, c, changes, kind):
        """Caller holds write lock and has checked revisions for every changed object."""
        state = {x['id']: x for x in self.all(c)}
        before = {key: state.get(key) for key in changes}
        op, stamp = str(uuid4()), now()
        for key, value in changes.items():
            value = dict(value)
            old = state.get(key)
            value.update(id=key, revision=old['revision'] + 1 if old else 1, updated_at=stamp)
            # Editing finalized prose yields a draft unless this is the explicit finalize action.
            if old and old['kind'] == 'manuscript' and old['body'] != value['body'] and kind != 'finalize':
                value['finalized'] = False
            state[key] = value
        self.validate_graph(state)
        after = {key: state[key] for key in changes}
        c.execute('INSERT INTO operations VALUES (?,?,?,?,?,NULL)', (op, kind, dump(before), dump(after), stamp))
        for key, value in after.items():
            c.execute('INSERT INTO entities VALUES (?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision', (key, value['revision']))
            c.execute('INSERT INTO revisions VALUES (?,?,?,?,?)', (key, value['revision'], dump(value), stamp, op))
            c.execute('INSERT OR REPLACE INTO consistency_queue VALUES (?,?,?,?)', (key, value['revision'], stamp, op))
        changed = set(after)
        peers = {relation['target_id'] for value in after.values() for relation in value['attributes'].get('relationships', [])
                 if isinstance(relation, dict) and 'target_id' in relation}
        for candidate in state.values():
            key = candidate['id']
            if candidate['deleted'] or key in changed:
                continue
            attrs = candidate['attributes']
            # Recheck direct relations in both directions and the source of recorded states.
            story_arcs = attrs.get('story_states', [])
            linked = [candidate['parent_id'], candidate['chapter_id'], attrs.get('source_id')]
            linked.extend(relation.get('target_id') for relation in attrs.get('relationships', []) if isinstance(relation, dict))
            if isinstance(story_arcs, list):
                linked.extend(record.get('arc_id') for record in story_arcs if isinstance(record, dict))
            if key in peers or any(isinstance(ref, str) and ref in changed for ref in linked):
                c.execute('INSERT OR IGNORE INTO consistency_queue VALUES (?,?,?,NULL)', (key, candidate['revision'], stamp))
        # Insert all new identities before projecting foreign-key relationships.
        for key, value in after.items():
            c.execute('DELETE FROM relations WHERE source_id=?', (key,))
            if not value['deleted']:
                for relation in value['attributes'].get('relationships', []):
                    c.execute('INSERT INTO relations VALUES (?,?,?,?)', (key, relation['target_id'], relation['type'], relation.get('notes', '')))
            c.execute('DELETE FROM search_fts WHERE entity_id=?', (key,))
            if not value['deleted']:
                c.execute('INSERT INTO search_fts(entity_id,title,body) VALUES (?,?,?)', (key, value['title'], value['body']))
            if kind == 'guide_arc_states':
                # These date-scoped records inform future arcs. Prior chapters keep their original context.
                continue
            for dep in c.execute('SELECT target_id FROM dependencies WHERE source_id=? AND source_revision<>?', (key, value['revision'])).fetchall():
                c.execute('INSERT OR REPLACE INTO review_flags VALUES (?,?,?)', (dep[0], key, '生成或状态来源已改变，请复核'))
            # Mark known and possible downstream impact; never rewrite prose automatically.
            if before[key] and value['kind'] in {'world', 'character', 'style', 'book', 'volume', 'arc', 'chapter', 'scene'}:
                for other in state.values():
                    if other['id'] != key and not other['deleted'] and other['kind'] in TREE | {'manuscript', 'state'}:
                        c.execute('INSERT OR REPLACE INTO review_flags VALUES (?,?,?)', (other['id'], key, '上游资料有变更，可能受影响（保守提示）'))
        return {'operation_id': op, 'entities': list(after.values())}

    def create_entity(self, project_id, data):
        with self.connect(project_id, True) as c:
            entity_id = str(uuid4())
            values = data.model_dump()
            siblings = [x for x in self.all(c) if x['parent_id'] == values['parent_id'] and x['kind'] == values['kind']]
            values['order'] = max([x['order'] for x in siblings] or [0]) + 1024
            return self.apply(c, {entity_id: values}, 'create')

    def update_entity(self, project_id, entity_id, data):
        with self.connect(project_id, True) as c:
            old = self.expect(c, entity_id, data.expected_revision)
            if old['kind'] != data.kind:
                raise DomainError('不能通过编辑变更对象类型')
            return self.apply(c, {entity_id: data.model_dump(exclude={'expected_revision'})}, 'edit')

    def history(self, project_id, entity_id):
        with self.connect(project_id) as c:
            self.current(c, entity_id)
            return [json.loads(r[0]) for r in c.execute('SELECT snapshot FROM revisions WHERE entity_id=? ORDER BY revision DESC LIMIT 100', (entity_id,))]

    def restore_revision(self, project_id, entity_id, data):
        with self.connect(project_id, True) as c:
            self.expect(c, entity_id, data.expected_revision)
            row = c.execute('SELECT snapshot FROM revisions WHERE entity_id=? AND revision=?', (entity_id, data.revision)).fetchone()
            if not row:
                raise DomainError('历史版本不存在', 404)
            existing_ids = {row[0] for row in c.execute('SELECT id FROM entities')}
            snapshot = detach_entity_links(json.loads(row[0]), lambda key: isinstance(key, str) and key not in existing_ids)
            return self.apply(c, {entity_id: snapshot}, 'restore_revision')

    def remove(self, project_id, entity_id, revision):
        with self.connect(project_id, True) as c:
            entity = self.expect(c, entity_id, revision)
            changes = {entity_id: {**entity, 'deleted': True}}
            # Keep children; move up. Keep prose in unassigned manuscripts.
            for child in self.all(c):
                if child['parent_id'] == entity_id:
                    changes[child['id']] = {**child, 'parent_id': entity['parent_id']}
                if child['chapter_id'] == entity_id:
                    changes[child['id']] = {**changes.get(child['id'], child), 'chapter_id': None}
            return self.apply(c, changes, 'delete_keep_children')

    def purge(self, project_id, entity_id, revision):
        with self.connect(project_id, True) as c:
            entity = self.expect(c, entity_id, revision)
            if not entity['deleted']:
                raise DomainError('请先将条目移入回收站，再彻底删除。', 409)
            c.execute('PRAGMA secure_delete=ON')
            changes = {}
            for item in self.all(c):
                if item['id'] != entity_id:
                    updated = detach_entity_links(item, lambda key: key == entity_id)
                    if updated != item:
                        changes[item['id']] = updated
            result = self.apply(c, changes, 'detach_purged_entity') if changes else {'entities': []}
            for table in ('relations', 'dependencies', 'review_flags'):
                c.execute(f'DELETE FROM {table} WHERE source_id=? OR target_id=?', (entity_id, entity_id))
            c.execute('DELETE FROM search_fts WHERE entity_id=?', (entity_id,))

            runs = c.execute('''SELECT id FROM runs WHERE instr(request_json, ?) OR instr(context_json, ?)
                OR id IN (SELECT run_id FROM proposals WHERE instr(payload_json, ?) OR instr(result_json, ?))''', (entity_id,) * 4)
            removed_runs = [(row[0],) for row in runs]
            c.execute('DELETE FROM consistency_queue WHERE entity_id=?', (entity_id,))
            c.execute('DELETE FROM consistency_findings WHERE anchor_id=? OR instr(value,?)', (entity_id, entity_id))
            c.execute('DELETE FROM collaboration_plans WHERE instr(value,?)', (entity_id,))
            c.executemany('DELETE FROM collaboration_plans WHERE scope=?', removed_runs)
            c.executemany('DELETE FROM proposals WHERE run_id=?', removed_runs)
            c.executemany('DELETE FROM runs WHERE id=?', removed_runs)
            workflow_row = c.execute("SELECT value FROM meta WHERE key='creation_workflow'").fetchone()
            if workflow_row:
                workflow = json.loads(workflow_row[0])
                if (workflow.get('run_id'),) in removed_runs:
                    workflow.update(run_id=None, paused=True, error='输入条目已彻底删除，请恢复创作流程以重新生成。')
                    c.execute("UPDATE meta SET value=? WHERE key='creation_workflow'", (dump(workflow),))
            if c.execute("SELECT 1 FROM meta WHERE key='fine_outline_plan' AND instr(value, ?)", (entity_id,)).fetchone():
                c.execute("DELETE FROM meta WHERE key='fine_outline_plan' OR key GLOB 'fine_outline_batch:*'")

            # Undo is atomic by operation, so drop any group that could resurrect this identity.
            snapshot_key = dump(entity_id) + ':'
            c.execute('DELETE FROM operations WHERE instr(before_json, ?) OR instr(after_json, ?)', (snapshot_key, snapshot_key))
            trigger = c.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='immutable_revision_delete'").fetchone()[0]
            # This exception to immutability is confined to this transaction and this entity.
            c.execute('DROP TRIGGER immutable_revision_delete')
            c.execute('DELETE FROM revisions WHERE entity_id=?', (entity_id,))
            c.execute(trigger)
            c.execute('DELETE FROM entities WHERE id=?', (entity_id,))
            return {**result, 'purged_run_ids': [run_id for (run_id,) in removed_runs]}

    def move(self, project_id, entity_id, data):
        with self.connect(project_id, True) as c:
            entity = self.expect(c, entity_id, data.expected_revision)
            state = self.all(c)
            siblings = sorted([x for x in state if not x['deleted'] and x['id'] != entity_id and x['parent_id'] == data.parent_id and (x['kind'] in TREE if entity['kind'] in TREE else x['kind'] == entity['kind'])], key=lambda x: (x['order'], x['id']))
            if data.before_id:
                ids = [x['id'] for x in siblings]
                if data.before_id not in ids:
                    raise DomainError('排序目标不在选定父节点下')
                siblings.insert(ids.index(data.before_id), entity)
            else:
                siblings.append(entity)
            changes = {}
            for i, item in enumerate(siblings):
                wanted = {**item, 'order': (i + 1) * 1024, 'parent_id': data.parent_id}
                if wanted != item:
                    if data.expected_revisions.get(item['id']) != item['revision']:
                        raise DomainError('树结构已改变，请刷新后重试移动', 409)
                    changes[item['id']] = wanted
            if entity_id not in changes:
                changes[entity_id] = {**entity, 'parent_id': data.parent_id}
            # Moving chapters may change state chronology even without content edits.
            result = self.apply(c, changes, 'move')
            if entity['kind'] in TREE:
                for item in state:
                    if item['kind'] == 'state' and not item['deleted']:
                        c.execute('INSERT OR REPLACE INTO review_flags VALUES (?,?,?)', (item['id'], entity_id, '章节顺序已改变，状态需复核'))
            return result

    def split(self, project_id, entity_id, data):
        with self.connect(project_id, True) as c:
            old = self.expect(c, entity_id, data.expected_revision)
            if data.offset > len(old['body']):
                raise DomainError('拆分点超出文本范围')
            if old['kind'] == 'chapter' and any(x['chapter_id'] == entity_id and not x['deleted'] for x in self.all(c)):
                raise DomainError('此章节已有正文。请先在正文中拆分，再调整大纲，避免自动误切正文。')
            new_id = str(uuid4())
            new = {**old, 'title': data.title, 'body': old['body'][data.offset:], 'order': old['order'] + 1, 'finalized': False}
            first = {**old, 'body': old['body'][:data.offset]}
            changes = {entity_id: first, new_id: new}
            if old['kind'] == 'manuscript' and old['chapter_id']:
                chapter = self.current(c, old['chapter_id'])
                new_chapter = str(uuid4())
                changes[new_chapter] = {**chapter, 'title': data.title, 'body': '', 'order': chapter['order'] + 1, 'status': 'Draft'}
                new['chapter_id'] = new_chapter
            return self.apply(c, changes, 'split')

    def merge(self, project_id, entity_id, data):
        with self.connect(project_id, True) as c:
            first = self.expect(c, entity_id, data.expected_revision)
            other = self.expect(c, data.other_id, data.other_revision)
            if entity_id == other['id'] or first['kind'] != other['kind'] or first['deleted'] or other['deleted']:
                raise DomainError('只能合并两个有效的同类条目')
            changes = {entity_id: {**first, 'body': first['body'] + '\n\n' + other['body']}, other['id']: {**other, 'deleted': True, 'attributes': {**other['attributes'], 'merged_into': entity_id}}}
            state = self.all(c)
            for item in state:
                if item['parent_id'] == other['id']:
                    changes[item['id']] = {**changes.get(item['id'], item), 'parent_id': entity_id}
                if item['chapter_id'] == other['id']:
                    changes[item['id']] = {**changes.get(item['id'], item), 'chapter_id': entity_id}
            # Relations and other structured attributes are not silently discarded.
            first_attrs = dict(first['attributes'])
            first_attrs['merged_sources'] = [*first_attrs.get('merged_sources', []), {'id': other['id'], 'attributes': other['attributes']}]
            outgoing = [*first_attrs.get('relationships', []), *other['attributes'].get('relationships', [])]
            first_attrs['relationships'] = list({(r['target_id'], r['type']): r for r in outgoing if r['target_id'] not in {entity_id, other['id']}}.values())
            changes[entity_id]['attributes'] = first_attrs
            for item in state:
                if item['id'] in {entity_id, other['id']} or item['deleted']:
                    continue
                rels = item['attributes'].get('relationships', [])
                if any(r['target_id'] == other['id'] for r in rels):
                    updated = [{**r, 'target_id': entity_id if r['target_id'] == other['id'] else r['target_id']} for r in rels]
                    updated = list({(r['target_id'], r['type']): r for r in updated}.values())
                    existing = changes.get(item['id'], item)
                    changes[item['id']] = {**existing, 'attributes': {**existing['attributes'], 'relationships': updated}}
            return self.apply(c, changes, 'merge')

    def undo(self, project_id, operation_id):
        with self.connect(project_id, True) as c:
            row = c.execute('SELECT * FROM operations WHERE id=?', (operation_id,)).fetchone()
            if not row or row['undone_by']:
                raise DomainError('操作不存在或已撤销', 409)
            if row['kind'] == 'detach_purged_entity':
                raise DomainError('彻底删除后的关联清理无法撤销。', 409)
            before, after = json.loads(row['before_json']), json.loads(row['after_json'])
            changes = {}
            existing_ids = {row[0] for row in c.execute('SELECT id FROM entities')}
            for key, value in after.items():
                self.expect(c, key, value['revision'])
                snapshot = before[key] or {**value, 'deleted': True}
                changes[key] = detach_entity_links(snapshot, lambda linked: isinstance(linked, str) and linked not in existing_ids)
            result = self.apply(c, changes, 'undo')
            c.execute('UPDATE operations SET undone_by=? WHERE id=?', (result['operation_id'], operation_id))
            return result

    def operations(self, project_id):
        with self.connect(project_id) as c:
            return [dict(r) for r in c.execute('SELECT id,kind,created_at,undone_by FROM operations ORDER BY rowid DESC LIMIT 50')]

    def search(self, project_id, query, canon_only=True):
        with self.connect(project_id) as c:
            # Trigrams for >=3 codepoints; bounded literal scan handles Chinese short names.
            hits = set()
            if len(query) >= 3:
                expression = '"' + query.replace('"', '""') + '"'
                hits = {r[0] for r in c.execute('SELECT entity_id FROM search_fts WHERE search_fts MATCH ? LIMIT 100', (expression,))}
            results = []
            for item in self.all(c):
                if item['deleted'] or (canon_only and item['status'] != 'Canon'):
                    continue
                aliases = str(item['attributes'].get('aliases', ''))
                if item['id'] in hits or query.casefold() in (item['title'] + aliases + item['body']).casefold():
                    results.append(item)
            return results[:100]

    def backup(self, project_id):
        with self.connect(project_id) as source, tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'project.sqlite3'
            dest = sqlite3.connect(target)
            try:
                source.backup(dest)
            finally:
                dest.close()
            data = target.read_bytes()
            manifest = {'format': 'novel-workbench', 'schema_version': 3, 'project_id': project_id, 'sha256': hashlib.sha256(data).hexdigest(), 'created_at': now()}
            out = io.BytesIO()
            with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('manifest.json', dump(manifest))
                archive.writestr('project.sqlite3', data)
            return out.getvalue()

    def restore_backup(self, data):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if set(z.namelist()) != {'manifest.json', 'project.sqlite3'} or len(z.infolist()) != 2 or any(i.file_size > 64_000_000 for i in z.infolist()):
                    raise DomainError('备份包内容或大小不合法')
                manifest = json.loads(z.read('manifest.json'))
                content = z.read('project.sqlite3')
                if manifest.get('format') != 'novel-workbench' or manifest.get('schema_version') not in (1, 2, 3) or hashlib.sha256(content).hexdigest() != manifest['sha256']:
                    raise DomainError('备份格式或校验值不匹配')
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                temp_db = Path(tmp) / 'project.sqlite3'
                temp_db.write_bytes(content)
                c = sqlite3.connect(temp_db)
                try:
                    if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or c.execute('PRAGMA foreign_key_check').fetchall():
                        raise DomainError('数据库完整性检查失败')
                    self.migrate(c, temp_db, backup=False)
                    c.row_factory = sqlite3.Row
                    self.validate_graph({e['id']: e for e in self.all(c)})
                    project_id = str(uuid4())
                    c.execute("UPDATE meta SET value=? WHERE key='id'", (project_id,))
                    # Restore is a new project and cannot overwrite any existing project.
                    c.execute("UPDATE meta SET value='false' WHERE key='archived'")
                    c.execute("UPDATE runs SET status='interrupted',error='从备份恢复的未完成任务，请重试' WHERE status IN ('queued','preparing','running','validating')")
                    c.commit()
                    c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                finally:
                    c.close()
                destination = self.root / project_id
                destination.mkdir()
                temp_db.replace(destination / 'project.sqlite3')
            return self.project(project_id)
        except DomainError:
            raise
        except (zipfile.BadZipFile, KeyError, ValueError, TypeError, sqlite3.DatabaseError) as exc:
            raise DomainError('无法恢复：文件不是有效的工作台备份') from exc
