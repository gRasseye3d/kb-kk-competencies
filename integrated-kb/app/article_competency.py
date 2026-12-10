"""Revision-local article competencies and immutable catalog display snapshots."""
import uuid
from dataclasses import dataclass

from . import db
from .utils import ConflictError

ADDITIONAL_LIMIT = 50
ROLE_FIELDS = ('competency_id', 'additional_competency_ids')


def expected_version(data, *, required=False):
    if not required and 'expected_version' not in data:
        return None
    version = data.get('expected_version')
    if type(version) is not int or version < 1:
        raise ValueError('Укажите expected_version: положительный целый номер ревизии статьи')
    return version


def revision_conflict():
    return ConflictError('Версия статьи изменилась. Сохраните введённый текст отдельно и заново откройте статью.',
                         code='article_revision_conflict')


def _id(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def _snapshot(cid, snapshot):
    if (not cid or not isinstance(snapshot, dict) or _id(snapshot.get('id')) != cid
            or any(not isinstance(snapshot.get(k), str) or not snapshot[k].strip()
                   for k in ('code', 'name'))):
        return None
    return {'id': cid, 'code': snapshot['code'], 'name': snapshot['name']}


def project(revision):
    revision = revision or {}
    cid = _id(revision.get('competency_id'))
    content = revision.get('content')
    if not isinstance(content, dict):
        content = {}
    additions = content.get('additional_competencies')
    snapshots = []
    if isinstance(additions, list):
        for item in additions:
            if isinstance(item, dict) and (snapshot := _snapshot(_id(item.get('id')), item)):
                snapshots.append(snapshot)
    return {'competency_id': cid, 'competency': _snapshot(cid, content.get('competency')),
            'additional_competencies': snapshots}


def active(cid, conn):
    return db.query('''SELECT c.id,c.code,c.name FROM competencies c
        JOIN competency_categories cc ON cc.id=c.category_id
        WHERE c.id=%s AND c.is_active AND cc.is_active''', (cid,), one=True, conn=conn)


def can_submit(selection, conn=None):
    return bool(selection['competency'] and active(selection['competency_id'], conn))


def options(author_id, conn):
    # One statement: the reasons and the pool describe the same committed view.
    rows = db.query('''SELECT d.id IS NOT NULL AS eligible, p.id IS NOT NULL AS has_map,
            pool.id,pool.code,pool.name
        FROM users u
        LEFT JOIN departments d ON d.id=u.department_id AND d.is_active
        LEFT JOIN competency_profiles p ON p.department_id=d.id AND p.is_active AND p.status='approved'
        LEFT JOIN (
            SELECT pc.profile_id,c.id,c.code,c.name,c.position
            FROM profile_competencies pc JOIN competencies c ON c.id=pc.competency_id
            JOIN competency_categories cc ON cc.id=c.category_id
            WHERE c.is_active AND cc.is_active
        ) pool ON pool.profile_id=p.id
        WHERE u.id=%s AND u.is_active ORDER BY pool.position,pool.name,pool.id''',
        (author_id,), conn=conn)
    competencies = []
    for row in rows:
        if snapshot := _snapshot(_id(row['id']), row):
            competencies.append(snapshot)
    reason = ('no_author_department' if not rows or not rows[0]['eligible'] else
              'no_active_map' if not rows[0]['has_map'] else
              'empty_pool' if not competencies else None)
    return {'competencies': competencies, 'reason': reason, 'additional_limit': ADDITIONAL_LIMIT}


def _unavailable():
    return ConflictError('Выбор больше недоступен в карте отдела автора. Обновите варианты и проверьте компетенции. '
                         'Черновик не изменён.', code='article_competency_options_changed')


def lock_author_department(author_id, conn):
    # SHARE freezes row edits/deactivation, but accommodates FK KEY SHARE (also
    # acquired by map approval and department transfers). Do not lock profiles:
    # map writers may already hold a profile lock while waiting for the department.
    author = db.query('SELECT department_id FROM users WHERE id=%s AND is_active FOR SHARE',
                      (author_id,), one=True, conn=conn)
    if not author or not author['department_id']:
        return None
    did = author['department_id']
    if db.query('SELECT id FROM departments WHERE id=%s AND is_active FOR SHARE',
                (did,), one=True, conn=conn):
        return did
    return None


def _new_assignments(did, ids, conn):
    if did is None:
        raise _unavailable()
    # Separate statement after the department lock: at READ COMMITTED this
    # observes the new active profile even if the lock had to wait for approval.
    rows = db.query('''SELECT c.id,c.code,c.name,c.category_id
        FROM competency_profiles p JOIN profile_competencies pc ON pc.profile_id=p.id
        JOIN competencies c ON c.id=pc.competency_id
        WHERE p.department_id=%s AND p.is_active AND p.status='approved' AND c.is_active
          AND c.id=ANY(%s::uuid[]) ORDER BY c.id FOR SHARE OF c''',
        (did, sorted(ids)), conn=conn)
    found = {str(row['id']): _snapshot(_id(row['id']), row) for row in rows}
    if found.keys() != ids or None in found.values():
        raise _unavailable()
    # Resolve categories from the locked competency rows (including a category
    # change during the competency lock wait), then hold those until commit too.
    cats = sorted({str(row['category_id']) for row in rows})
    locked = db.query('''SELECT id FROM competency_categories
        WHERE id=ANY(%s::uuid[]) AND is_active ORDER BY id FOR SHARE''', (cats,), conn=conn)
    if len(locked) != len(cats):
        raise _unavailable()
    return found


@dataclass(frozen=True)
class SelectionPlan:
    old: dict
    primary_id: str | None
    additional_ids: tuple
    old_additions: dict
    new_ids: frozenset

    def resolve(self, did, conn):
        fresh = _new_assignments(did, self.new_ids, conn) if self.new_ids else {}
        cid = self.primary_id
        primary = self.old['competency'] if cid == self.old['competency_id'] else fresh.get(cid)
        return {'competency_id': cid, 'competency': primary,
                'additional_competencies': [self.old_additions[c] if c in self.old_additions else fresh[c]
                                            for c in self.additional_ids]}


def plan(data, previous=None):
    old = project(previous)
    cid = old['competency_id']
    if 'competency_id' in data:
        primary = data['competency_id']
        cid = _id(primary) if isinstance(primary, str) else None
        if primary is not None and not cid:
            raise ValueError('Некорректный идентификатор основной компетенции')
    old_additions = {item['id']: item for item in old['additional_competencies']}
    additional_ids = list(old_additions)
    if 'additional_competency_ids' in data:
        supplied = data['additional_competency_ids']
        if not isinstance(supplied, list):
            raise ValueError('Ожидается список идентификаторов дополнительных компетенций')
        if len(supplied) > max(ADDITIONAL_LIMIT, len(old_additions)):
            raise ValueError(f'Дополнительных компетенций может быть не более {ADDITIONAL_LIMIT}')
        additional_ids = [_id(value) if isinstance(value, str) else None for value in supplied]
        if None in additional_ids:
            raise ValueError('Некорректный идентификатор дополнительной компетенции')
        if len(set(additional_ids)) != len(additional_ids):
            raise ValueError('Дополнительные компетенции не должны повторяться')
    if cid in additional_ids:
        raise ValueError('Основная компетенция не может быть одновременно дополнительной')

    new_additions = set(additional_ids) - old_additions.keys()
    if new_additions and len(additional_ids) > ADDITIONAL_LIMIT:
        raise ValueError(f'Дополнительных компетенций может быть не более {ADDITIONAL_LIMIT}')
    new_primary = cid is not None and cid != old['competency_id']
    new_ids = new_additions | ({cid} if new_primary else set())
    return SelectionPlan(old, cid, tuple(additional_ids), old_additions, frozenset(new_ids))


def content(html, selection):
    result = {'html': html}
    if selection['competency'] is not None:
        result['competency'] = selection['competency']
    if selection['additional_competencies']:
        result['additional_competencies'] = selection['additional_competencies']
    return result
