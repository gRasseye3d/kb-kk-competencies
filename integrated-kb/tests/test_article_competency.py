import json
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from app import article_competency as articles, wsgi
from app.handlers import pages
from app.utils import ConflictError


PRIMARY = '11111111-abcd-4111-8111-111111111111'
EXTRA = '22222222-abcd-4222-8222-222222222222'
OTHER = '33333333-abcd-4333-8333-333333333333'
DEPT = '44444444-abcd-4444-8444-444444444444'
CAT = '55555555-abcd-4555-8555-555555555555'
ACTOR = '66666666-abcd-4666-8666-666666666666'
AUTHOR = '77777777-abcd-4777-8777-777777777777'


def snapshot(cid, code='OLD', name='Historical name'):
    return {'id': cid, 'code': code, 'name': name}


class ArticleCompetencyTests(unittest.TestCase):
    def setUp(self):
        self.conn = object()
        self.previous = {'competency_id': PRIMARY, 'content': {
            'html': '<p>Old</p>', 'competency': snapshot(PRIMARY),
            'additional_competencies': [snapshot(EXTRA)]}}

    def choose(self, data, previous=None):
        plan = articles.plan(data, previous)
        did = articles.lock_author_department(AUTHOR, self.conn) if plan.new_ids else None
        return plan.resolve(did, self.conn)

    def test_unchanged_omitted_and_clear_do_not_require_department_or_catalog(self):
        with patch.object(articles.db, 'query') as query:
            for data in ({}, {'competency_id': PRIMARY.upper(), 'additional_competency_ids': [EXTRA.upper()]},
                         {'competency': snapshot(OTHER), 'additional_competencies': [snapshot(OTHER)]}):
                self.assertEqual(self.choose(data, self.previous), articles.project(self.previous))
            cleared = self.choose({'competency_id': None, 'additional_competency_ids': []}, self.previous)
            self.assertEqual(articles.content('<p>Cleared</p>', cleared), {'html': '<p>Cleared</p>'})
            self.assertEqual(self.choose({}, None), cleared)
            legacy = {'competency_id': PRIMARY, 'content': {'html': 'no historical snapshot'}}
            self.assertEqual(self.choose({}, legacy), {'competency_id': PRIMARY, 'competency': None,
                                                       'additional_competencies': []})
            query.assert_not_called()

    def test_rejects_bad_type_bad_uuid_normalized_duplicates_and_final_role_overlap(self):
        invalid = [
            {'additional_competency_ids': value} for value in (None, '', {}, EXTRA, [None], [False], ['bad'],
                [EXTRA, EXTRA.upper().replace('-', '')], [PRIMARY], [EXTRA] * 51)
        ] + [
            {'competency_id': value} for value in ('', {}, False, 'bad', EXTRA)
        ]
        with patch.object(articles.db, 'query') as query:
            for data in invalid:
                with self.subTest(data=data), self.assertRaises(ValueError):
                    self.choose(data, self.previous)
            query.assert_not_called()

    def test_no_truncation_of_legacy_arrays_over_the_technical_limit(self):
        ids = [str(UUID(int=n)) for n in range(1, articles.ADDITIONAL_LIMIT + 4)]
        previous = {'content': {'additional_competencies': [snapshot(cid) for cid in ids]}}
        with patch.object(articles.db, 'query') as query:
            self.assertEqual([s['id'] for s in self.choose({}, previous)['additional_competencies']], ids)
            self.assertEqual([s['id'] for s in self.choose({'additional_competency_ids': ids[1:]}, previous)
                              ['additional_competencies']], ids[1:])
            with self.assertRaises(ValueError):
                self.choose({'additional_competency_ids': ids[2:] + [EXTRA]}, previous)
            query.assert_not_called()

    def test_role_swap_locks_only_new_assignments_and_both_snapshots_are_server_owned(self):
        changed_primary = snapshot(EXTRA, 'NOW', 'Extra promoted')
        changed_extra = snapshot(PRIMARY, 'FRESH', 'Primary demoted')
        with patch.object(articles.db, 'query', side_effect=[
                {'department_id': DEPT}, {'id': DEPT},
                [dict(s, category_id=CAT) for s in [changed_primary, changed_extra]], [{'id': CAT}]
        ]) as query:
            actual = self.choose({'competency_id': EXTRA, 'additional_competency_ids': [PRIMARY],
                                  'additional_competencies': [snapshot(OTHER)]}, self.previous)
        self.assertEqual(actual, {'competency_id': EXTRA, 'competency': changed_primary,
                                  'additional_competencies': [changed_extra]})
        author, department, catalog, category = query.call_args_list
        self.assertIn('FROM users WHERE id=%s AND is_active FOR SHARE', author.args[0])
        self.assertEqual(author.args[1], (AUTHOR,))
        self.assertIn('FROM departments WHERE id=%s AND is_active FOR SHARE', department.args[0])
        self.assertIn("p.is_active AND p.status='approved' AND c.is_active", catalog.args[0])
        self.assertIn('FOR SHARE OF c', catalog.args[0])
        self.assertEqual(catalog.args[1], (DEPT, sorted([PRIMARY, EXTRA])))
        self.assertIn('AND is_active ORDER BY id FOR SHARE', category.args[0])
        self.assertTrue(all(call.kwargs['conn'] is self.conn for call in query.call_args_list))

    def test_assignments_are_all_or_nothing_under_missing_department_map_member_or_category(self):
        cases = ([None], [{'department_id': None}], [{'department_id': DEPT}, None],
                 [{'department_id': DEPT}, {'id': DEPT}, []],
                 [{'department_id': DEPT}, {'id': DEPT}, [dict(snapshot(OTHER), category_id=CAT)], []])
        for responses in cases:
            with (self.subTest(responses=responses), patch.object(articles.db, 'query', side_effect=responses),
                  self.assertRaises(ConflictError) as error):
                self.choose({'additional_competency_ids': [EXTRA, OTHER]}, self.previous)
            self.assertEqual(error.exception.code, 'article_competency_options_changed')

    def test_public_conflict_has_no_pool_details(self):
        for code in ('article_competency_options_changed', 'article_revision_conflict'):
            response = []
            with (self.subTest(code=code), patch.object(wsgi, 'Request', return_value=SimpleNamespace(path='/api/pages')),
                  patch.object(wsgi.app_router, 'dispatch', side_effect=ConflictError(
                      'Reload', code=code, details={'competencies': [snapshot(EXTRA)]}))):
                body = b''.join(wsgi.application({'PATH_INFO': '/api/pages'},
                                                lambda status, headers: response.append((status, dict(headers)))))
                self.assertEqual(response[0][0], '409 Conflict')
                self.assertEqual(response[0][1]['Cache-Control'], 'no-store')
                self.assertEqual(json.loads(body), {'error': 'Reload', 'code': code})

    def test_options_report_distinct_reasons_without_department_profile_or_user_ids(self):
        for rows, reason in (([], 'no_author_department'),
                             ([{'eligible': False, 'has_map': False, 'id': None}], 'no_author_department'),
                             ([{'eligible': True, 'has_map': False, 'id': None}], 'no_active_map'),
                             ([{'eligible': True, 'has_map': True, 'id': None}], 'empty_pool'),
                             ([dict(snapshot(EXTRA), eligible=True, has_map=True)], None)):
            with self.subTest(reason=reason), patch.object(articles.db, 'query', return_value=rows) as query:
                actual = articles.options(AUTHOR, self.conn)
            self.assertEqual(actual, {'reason': reason, 'competencies': [] if reason else [snapshot(EXTRA)],
                                      'additional_limit': articles.ADDITIONAL_LIMIT})
            self.assertEqual(query.call_args.args[1], (AUTHOR,))

    def test_options_acl_checked_before_pool_and_always_uses_trusted_author(self):
        req = SimpleNamespace(user={'user_id': ACTOR}, q=lambda *args: OTHER)
        page = {'created_by': AUTHOR, 'current_version': 2}
        with (patch.object(pages.db, 'transaction', return_value=nullcontext(self.conn)),
              patch.object(pages, '_page', return_value=page),
              patch.object(pages.access, 'space', return_value=False) as space_access,
              patch.object(pages.access, 'page', return_value=False) as page_access,
              patch.object(articles, 'options', return_value={'competencies': []}) as options,
              patch.object(pages.db, 'query', return_value=self.previous) as query,
              patch.object(articles, 'active', return_value={'id': PRIMARY})):
            with self.assertRaises(PermissionError):
                pages.create_competency_options(req, EXTRA)
            with self.assertRaises(PermissionError):
                pages.update_competency_options(req, EXTRA)
            options.assert_not_called()
            query.assert_not_called()
            space_access.assert_called_once_with(req.user, EXTRA, write=True, conn=self.conn)
            page_access.assert_called_once_with(req.user, page, write=True, conn=self.conn)
            space_access.return_value = page_access.return_value = True
            pages.create_competency_options(req, EXTRA)
            options.assert_called_once_with(ACTOR, self.conn)
            options.reset_mock()
            result = pages.update_competency_options(req, EXTRA)
            options.assert_called_once_with(AUTHOR, self.conn)
            self.assertEqual(json.loads(result.body), {'competencies': [], 'saved_primary_id': PRIMARY,
                                                        'saved_primary_can_submit': True})

    def test_role_write_locks_author_department_before_page_then_checks_version_identity_and_acl(self):
        req = SimpleNamespace(user={'user_id': ACTOR}, json=lambda: {})
        data = {'additional_competency_ids': [OTHER], 'expected_version': 2}
        before = {'created_by': AUTHOR, 'current_version': 2}
        for changed, allowed, error in (({}, True, None), ({'current_version': 3}, True, ConflictError),
                                        ({'created_by': ACTOR}, True, ConflictError), ({}, False, PermissionError)):
            after = {'id': EXTRA, 'space_id': OTHER, 'title': 'Old', **before, **changed}
            steps = []

            def read_page(pid, conn, lock=False):
                steps.append('page lock' if lock else 'page read')
                return after if lock else before

            def check_page(user, p, *, write, conn):
                self.assertEqual(user, req.user)
                self.assertTrue(write)
                steps.append('acl')
                return allowed if p is after else True

            def department(author_id, conn):
                self.assertEqual(author_id, AUTHOR)
                steps.append('department lock')
                return DEPT

            def current_revision(*args):
                steps.append('revision read')
                return self.previous

            def catalog(did, ids, conn):
                self.assertEqual((did, ids), (DEPT, {OTHER}))
                steps.append('current catalog')
                return {OTHER: snapshot(OTHER)}

            with (self.subTest(changed=changed, allowed=allowed),
                  patch.object(pages.db, 'transaction', return_value=nullcontext(self.conn)),
                  patch.object(pages.access, 'csrf', return_value=data),
                  patch.object(pages, '_page', side_effect=read_page),
                  patch.object(pages, '_revision', side_effect=current_revision),
                  patch.object(pages.access, 'page', side_effect=check_page),
                  patch.object(articles, 'lock_author_department', side_effect=department),
                  patch.object(articles, '_new_assignments', side_effect=catalog),
                  patch.object(pages.db, 'execute') as write, patch.object(pages.audit, 'log')):
                if error:
                    with self.assertRaises(error):
                        pages.update_page(req, EXTRA)
                    write.assert_not_called()
                else:
                    response = pages.update_page(req, EXTRA)
                    self.assertEqual(json.loads(response.body), {'ok': True, 'current_version': 3})
                    self.assertEqual(steps[-2:], ['revision read', 'current catalog'])
                self.assertEqual(steps[:6], ['page read', 'acl', 'revision read', 'department lock', 'page lock', 'acl'])

    def test_missing_and_malformed_version_or_stale_preflight_never_locks_department(self):
        req = SimpleNamespace(user={'user_id': ACTOR})
        page = {'created_by': AUTHOR, 'current_version': 3}
        for data, error in (({}, ValueError), ({'expected_version': None}, ValueError),
                            ({'expected_version': True}, ValueError), ({'expected_version': 2}, ConflictError)):
            with (self.subTest(data=data), patch.object(pages.db, 'transaction', return_value=nullcontext(self.conn)),
                  patch.object(pages.access, 'csrf', return_value={'competency_id': None, **data}),
                  patch.object(pages.access, 'page', return_value=True),
                  patch.object(pages, '_page', return_value=page) as read,
                  patch.object(articles, 'lock_author_department') as dept,
                  self.assertRaises(error)):
                try:
                    pages.update_page(req, EXTRA)
                finally:
                    dept.assert_not_called()
                    if error is ConflictError:
                        self.assertTrue(read.call_args.kwargs['lock'])

    def test_removal_only_and_content_only_do_not_acquire_department_locks(self):
        req = SimpleNamespace(user={'user_id': ACTOR})
        page = {'id': EXTRA, 'space_id': OTHER, 'title': 'Saved', 'created_by': AUTHOR, 'current_version': 3}
        for fields, additions, primary in (({}, [snapshot(EXTRA)], snapshot(PRIMARY)),
                                            ({'expected_version': 3}, [snapshot(EXTRA)], snapshot(PRIMARY)),
                                            ({'competency_id': None, 'additional_competency_ids': [],
                                              'expected_version': 3}, [], None)):
            with (self.subTest(fields=fields), patch.object(pages.db, 'transaction', return_value=nullcontext(self.conn)),
                  patch.object(pages.access, 'csrf', return_value={'content': 'Edited', **fields}),
                  patch.object(pages.access, 'page', return_value=True),
                  patch.object(pages, '_page', return_value=page) as read,
                  patch.object(pages, '_revision', return_value=self.previous),
                  patch.object(articles, 'lock_author_department') as dept,
                  patch.object(articles, '_new_assignments') as assignments,
                  patch.object(pages.db, 'execute') as write, patch.object(pages.audit, 'log')):
                pages.update_page(req, EXTRA)
                self.assertEqual(read.call_count, 2 if 'competency_id' in fields else 1)
                dept.assert_not_called()
                assignments.assert_not_called()
                content = json.loads(write.call_args.args[1][3])
                self.assertEqual(content.get('additional_competencies', []), additions)
                self.assertEqual(content.get('competency'), primary)

    def test_optional_version_without_roles_is_checked_under_page_lock_before_writing(self):
        req = SimpleNamespace(user={'user_id': ACTOR})
        page = {'current_version': 2}
        for version, error in ((1, ConflictError), (None, ValueError), (True, ValueError), ('2', ValueError)):
            with (self.subTest(version=version), patch.object(pages.db, 'transaction', return_value=nullcontext(self.conn)),
                  patch.object(pages.access, 'csrf', return_value={'title': 'Stale', 'expected_version': version}),
                  patch.object(pages.access, 'page', return_value=True),
                  patch.object(pages, '_page', return_value=page) as read,
                  patch.object(pages, '_revision') as revision,
                  patch.object(pages.db, 'execute') as write, patch.object(pages.audit, 'log') as audit):
                with self.assertRaises(error) as rejected:
                    pages.update_page(req, EXTRA)
                if error is ConflictError:
                    self.assertEqual(rejected.exception.code, 'article_revision_conflict')
                read.assert_called_once_with(EXTRA, self.conn, lock=True)
                revision.assert_not_called()
                write.assert_not_called()
                audit.assert_not_called()
