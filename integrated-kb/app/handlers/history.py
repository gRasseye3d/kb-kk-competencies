import json
from .. import db, access, audit, article_competency, article_types, content as safe_content
from ..utils import json_response
from .pages import _bind_media, _page, _stored_content, valid


def register(r):
    r.route('GET', '/api/pages/<pid>/history')(list_hist)
    r.route('POST', '/api/pages/<pid>/restore/<vid>')(restore)


def list_hist(req, pid):
    require_history_role(req.user)
    p = _page(pid)
    if not access.page(req.user, p):
        return json_response({'error': 'not found'}, '404 Not Found')
    rows = db.query('''SELECT pr.id,pr.version,pr.editor_id,pr.created_at,pr.content,pr.competency_id,
        pr.article_type_id,at.name AS article_type_name
        FROM page_revisions pr LEFT JOIN article_types at ON at.id=pr.article_type_id
        WHERE pr.page_id=%s ORDER BY pr.version DESC''', (pid,))
    return json_response([{**{k: row[k] for k in ('id', 'version', 'editor_id', 'created_at')},
                           **article_competency.project(row),
                           **article_types.project(row)} for row in rows])


def restore(req, pid, vid):
    access.csrf(req)
    require_history_role(req.user)
    if not valid(vid):
        return json_response({'error': 'not found'}, '404 Not Found')
    with db.transaction() as conn:
        p = _page(pid, conn, lock=True)
        if not access.page(req.user, p, write=True, conn=conn):
            raise PermissionError('Page access denied')
        v = db.query('SELECT * FROM page_revisions WHERE page_id=%s AND id=%s', (pid, vid), one=True, conn=conn)
        if not v:
            return json_response({'error': 'not found'}, '404 Not Found')
        number = p['current_version'] + 1
        db.execute("UPDATE pages SET title=%s,current_version=%s,status='draft',updated_by=%s,updated_at=now() WHERE id=%s",
                   (v['title'], number, req.user['user_id'], pid), conn)
        content = dict(_stored_content(v))
        content['html'] = safe_content.clean(content.get('html', ''))
        db.execute('INSERT INTO page_revisions(page_id,version,title,content,editor_id,competency_id,article_type_id) VALUES(%s,%s,%s,%s::jsonb,%s,%s,%s)',
                   (pid, number, v['title'], json.dumps(content), req.user['user_id'], v.get('competency_id'), v.get('article_type_id')), conn)
        _bind_media(conn, req.user, pid, p['space_id'], content['html'], {})
        audit.log(req.user['user_id'], 'page.restore', 'page', pid, {'from': str(vid)}, conn)
    return json_response({'ok': True})


def require_history_role(user):
    if not user or not set(user['roles']) & {'admin', 'moderator', 'manager', 'eol', 'EOL', 'god'}:
        raise PermissionError('Page history role required')
