import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from app.handlers import pages


class ArticleTreeProjectionTests(unittest.TestCase):
    def test_selects_only_primary_snapshot_and_type_and_checks_existing_acl(self):
        primary = {'id': str(uuid4()), 'code': 'P', 'name': 'Primary'}
        base = dict(title='Page', parent_id=None, space_id=str(uuid4()), status='published',
                    created_by=str(uuid4()), current_version=2, deleted_at=None, competency_id=primary['id'],
                    competency_snapshot=primary, article_type_id=str(uuid4()), article_type_name='FAQ')
        rows = [dict(base, id=str(uuid4())), dict(base, id=str(uuid4())),
                dict(base, id=str(uuid4()), competency_snapshot={'id': str(uuid4())})]
        req = SimpleNamespace(user={'user_id': str(uuid4()), 'roles': ['employee']})
        with patch.object(pages.db, 'query', return_value=rows) as query, \
                patch.object(pages.access, 'page', side_effect=[True, False, True]) as acl:
            response = json.loads(pages.tree(req).body)
        sql = query.call_args.args[0]
        self.assertIn("pr.content->'competency' AS competency_snapshot", sql)
        self.assertEqual(sql.count('pr.content'), 1)
        self.assertNotIn('additional_competencies', sql)
        self.assertNotIn('SELECT p.*', sql)
        self.assertIn('ORDER BY p.title LIMIT 1000', sql)
        self.assertEqual([x.args[1] for x in acl.call_args_list], rows)
        self.assertEqual([p['id'] for p in response], [rows[0]['id'], rows[2]['id']])
        self.assertEqual(response[0]['competency'], primary)
        self.assertEqual(response[0]['article_type_name'], 'FAQ')
        self.assertIsNone(response[1]['competency'])
        self.assertNotIn('additional_competencies', response[0])
        self.assertNotIn('content', response[0])
