"""Opt-in real PostgreSQL stage-3 import API tests; use a NEW empty kb_it_* DB.

Run separately from other PG modules: each module atomically bootstraps the schema
and refuses a database that already contains objects. Fixtures are rolled back.
"""
import io
import json
import secrets
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch
from urllib.parse import urlencode

import test_pg_testing_integration as integration


@unittest.skipUnless(integration.os.environ.get('DATABASE_URL'), 'Requires a new kb_it_* database')
class QuestionImportPGTests(unittest.TestCase):
    setUpClass = classmethod(integration.PublishedTestApiIntegration.setUpClass.__func__)
    setUp = integration.PublishedTestApiIntegration.setUp
    _rollback_and_close = integration.PublishedTestApiIntegration._rollback_and_close
    row = integration.PublishedTestApiIntegration.row
    api = integration.PublishedTestApiIntegration.api
    seed = integration.PublishedTestApiIntegration.seed
    call = integration.PublishedTestApiIntegration.call

    def item(self, code, external, **changes):
        item = dict(external_id=external, competency_code=code, question='Import question', type='single',
                    options=[dict(id='a', text='Private correct option', is_correct=True),
                             dict(id='b', text='Wrong option', is_correct=False)])
        item.update(changes)
        return item

    def competency_snapshot(self, competency=None):
        cid = competency or self.comps[0]
        code, name = self.row('SELECT code,name FROM competencies WHERE id=%s', (cid,))
        return {'id': str(cid), 'code': code, 'name': name}

    def published_source(self, title='Visible', visibility='internal', author='employee',
                          competency=True, snapshot=None, additional_competencies=()):
        cid = self.comps[0] if competency is True else competency
        author_id = self.users[author][0] if author is not None else None
        if snapshot is None:
            snapshot = self.competency_snapshot(cid) if cid else None
        sid = self.row('''INSERT INTO spaces(space_key,name,owner_id,visibility)
            VALUES(%s,%s,%s,%s) RETURNING id''',
            ('SRC_' + secrets.token_hex(6), 'Source space', self.users['admin'][0], visibility))[0]
        pid = self.row('''INSERT INTO pages(space_id,title,created_by,updated_by,status,current_version)
            VALUES(%s,%s,%s,%s,'published',1) RETURNING id''',
            (sid, title, author_id, author_id))[0]
        rid = self.row('''INSERT INTO page_revisions(page_id,version,title,content,editor_id,competency_id)
            VALUES(%s,1,%s,%s::jsonb,%s,%s) RETURNING id''',
            (pid, title, json.dumps({'competency': snapshot, **(
                {'additional_competencies': additional_competencies} if additional_competencies else {})}), author_id, cid))[0]
        return str(pid), str(rid), str(sid)

    def test_source_author_null_departmentless_and_foreign_list_manual_and_real_http_generation(self):
        self.seed()
        other = self.row('INSERT INTO departments(code,name) VALUES(%s,%s) RETURNING id',
                         ('author_' + secrets.token_hex(6), 'Foreign author department'))[0]
        self.row('UPDATE users SET department_id=%s WHERE id=%s RETURNING id',
                 (other, self.users['employee'][0]))
        self.row('UPDATE users SET department_id=NULL WHERE id=%s RETURNING id', (self.users['manager'][0],))
        sources = [self.published_source('Author eligibility ' + str(index), author=author)
                   for index, author in enumerate((None, 'manager', 'employee'))]
        prefix = '/api/testing/imports/'
        for index, (pid, rid, _) in enumerate(sources):
            listing, _ = self.call('kk_responsible', 'GET',
                prefix + 'source-pages?q=Author%20eligibility&limit=1&offset=' + str(index))
            self.assertEqual((listing['total'], len(listing['items'])), (3, 1))
            self.assertEqual((listing['items'][0]['id'], listing['items'][0]['current_revision_id']), (pid, rid))

        response = {'questions': [{'question': 'Controlled local stub', 'options': ['A', 'B'], 'correct_answer': 0}]}
        requests = []

        class Stub(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length']))),
                                 self.headers.get('Cookie'), self.headers.get('Authorization')))
                raw = json.dumps(response).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), Stub)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        # Real llm_client transport, pinned to our loopback server, never an external LLM.
        with patch.dict(integration.os.environ, {'KB_LLM_BASE_URL': 'http://127.0.0.1:' + str(server.server_port)}):
            for pid, rid, _ in sources:
                for route in ('from-generated', 'generate'):
                    with self.subTest(page=pid, route=route):
                        before = self.row('SELECT count(*) FROM questions')[0]
                        created, _ = self.call('kk_responsible', 'POST', prefix + route,
                            source_page_id=pid, source_revision_id=rid, settings={'questions_count': 1},
                            response=response, department_id=str(other))
                        self.assertEqual(self.row('SELECT count(*) FROM questions')[0], before)
                        base = prefix + created['id']
                        detail, _ = self.call('kk_responsible', 'GET', base)
                        self.assertEqual((detail['pending'], detail['invalid'], detail['approved']), (1, 0, 0))
                        self.assertEqual(detail['payload']['response'], response)
                        item = detail['items'][0]
                        self.assertEqual(item['validation_errors'], [])
                        self.assertEqual(detail['payload']['source']['competency'], self.competency_snapshot())
                        self.assertEqual(item['edited_payload']['competency_code'], self.competency_snapshot()['code'])
                        path = base + '/items/' + item['id']
                        edited, _ = self.call('kk_responsible', 'PUT', path,
                            edited_payload=dict(item['edited_payload'], question='Reviewed local fixture'),
                            expected_token=item['expected_token'])
                        self.assertEqual((edited['status'], edited['validation_errors']), ('pending', []))
                        self.call('kk_responsible', 'POST', path + '/review', status='400 Bad Request',
                            decision='approve', expected_token=edited['expected_token'])
                        approved, _ = self.call('kk_responsible', 'POST', path + '/review',
                            decision='approve', source_confirmed=True, expected_token=edited['expected_token'])
                        bound = self.row('''SELECT source_page_id,source_revision_id,bank_department_id
                            FROM questions WHERE id=%s''', (approved['question_id'],))
                        self.assertEqual(tuple(map(str, bound)), (pid, rid, str(self.dept)))
                        after, _ = self.call('kk_responsible', 'GET', base)
                        self.assertEqual(after['payload'], detail['payload'])
        self.assertEqual(requests, [('/questions/generate', {
            'questions_count': 1, 'answers_count': 4, 'page_ids': [pid],
            'topics': []}, None, None) for pid, _, _ in sources])

    def test_cross_author_acl_and_foreign_only_map_denied_before_count_limit_and_transport(self):
        from app import llm_client
        self.seed()
        other = self.row('INSERT INTO departments(code,name) VALUES(%s,%s) RETURNING id',
                         ('wrongmap_' + secrets.token_hex(6), 'Foreign map'))[0]
        self.row('UPDATE users SET department_id=%s WHERE id=%s RETURNING id',
                 (other, self.users['employee'][0]))
        category = self.row('INSERT INTO competency_categories(code,name) VALUES(%s,%s) RETURNING id',
                            ('wrongmap_' + secrets.token_hex(6), 'Active category'))[0]
        comp = self.row('INSERT INTO competencies(category_id,code,name) VALUES(%s,%s,%s) RETURNING id',
                        (category, 'wrongmap_' + secrets.token_hex(6), 'Foreign only competency'))[0]
        profile = self.row('''INSERT INTO competency_profiles(department_id,name,status,is_active,version,
            prepared_by,approved_by,approved_at) VALUES(%s,'Foreign active map','approved',TRUE,1,%s,%s,now()) RETURNING id''',
            (other, self.users['kk_responsible'][0], self.users['manager'][0]))[0]
        self.row('INSERT INTO profile_competencies(profile_id,competency_id,target_level) VALUES(%s,%s,2) RETURNING competency_id',
                 (profile, comp))
        denied = []
        for author in (None, 'employee'):
            denied.append(self.published_source('Cross ACL A private', 'private', author=author))
            restricted = self.published_source('Cross ACL B restricted', author=author)
            self.row("INSERT INTO page_permissions(page_id,user_id,permission) VALUES(%s,%s,'view') RETURNING id",
                     (restricted[0], self.users['manager'][0]))
            denied.append(restricted)
            denied.append(self.published_source('Cross ACL C foreign only map', author=author, competency=comp))
        good, good_rev, _ = self.published_source('Cross ACL Z allowed', author=None)
        prefix = '/api/testing/imports/'
        listing, _ = self.call('kk_responsible', 'GET',
            prefix + 'source-pages?q=Cross%20ACL&limit=1&department_id=' + str(other))
        self.assertEqual((listing['total'], len(listing['items'])), (1, 1))
        self.assertEqual((listing['items'][0]['id'], listing['items'][0]['current_revision_id']), (good, good_rev))
        listing, _ = self.call('kk_responsible', 'GET', prefix + 'source-pages?q=Cross%20ACL&limit=1&offset=1')
        self.assertEqual((listing['total'], listing['items']), (1, []))
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}
        with patch.object(llm_client, 'generate') as network:
            for pid, rid, _ in denied:
                for route in ('from-generated', 'generate'):
                    with self.subTest(page=pid, route=route):
                        self.call('kk_responsible', 'POST', prefix + route, status='409 Conflict',
                            source_page_id=pid, source_revision_id=rid, settings={}, response=response,
                            department_id=str(other))
            network.assert_not_called()
        for table in ('question_imports', 'question_import_items', 'questions'):
            self.assertEqual(self.row('SELECT count(*) FROM ' + table)[0], 0)

    def test_source_search_literal_sql_mask_with_real_parameters(self):
        self.seed()
        pid, rid, _ = self.published_source('Literal _%\\ source', author=None)
        self.published_source('Literal AB source', author=None)
        query = urlencode({'q': '_%\\', 'limit': 1, 'offset': 0})
        listing, _ = self.call('kk_responsible', 'GET', '/api/testing/imports/source-pages?' + query)
        self.assertEqual((listing['total'], len(listing['items'])), (1, 1))
        self.assertEqual((listing['items'][0]['id'], listing['items'][0]['current_revision_id']), (pid, rid))

    def test_file_sources_null_and_foreign_author_allow_edit_approve_but_not_stale_revision(self):
        self.seed()
        other = self.row('INSERT INTO departments(code,name) VALUES(%s,%s) RETURNING id',
                         ('fileauthor_' + secrets.token_hex(6), 'Foreign author'))[0]
        self.row('UPDATE users SET department_id=%s WHERE id=%s RETURNING id',
                 (other, self.users['employee'][0]))
        for author in (None, 'employee'):
            with self.subTest(author=author):
                pid, rid, _ = self.published_source(author=author, competency=None)
                original = self.item(self.competency_snapshot()['code'], 'file-source',
                                     source_page_id=pid, source_revision_id=rid)
                raw = [original, dict(original, external_id='stale-source')]
                created, _ = self.call('kk_responsible', 'POST', '/api/testing/imports',
                    filename='source.json', json_text=json.dumps(raw))
                base = '/api/testing/imports/' + created['id']
                detail, _ = self.call('kk_responsible', 'GET', base)
                self.assertEqual((detail['pending'], detail['invalid']), (2, 0))
                first, stale = detail['items']
                path = base + '/items/' + first['id']
                edited, _ = self.call('kk_responsible', 'PUT', path,
                    edited_payload=dict(original, question='File source edit'), expected_token=first['expected_token'])
                self.assertEqual(edited['status'], 'pending')
                approved, _ = self.call('kk_responsible', 'POST', path + '/review',
                    decision='approve', source_confirmed=True, expected_token=edited['expected_token'])
                self.assertEqual(approved['status'], 'approved')
                self.row('UPDATE pages SET current_version=2 WHERE id=%s RETURNING id', (pid,))
                self.row('''INSERT INTO page_revisions(page_id,version,title,content)
                    VALUES(%s,2,'Changed','{}'::jsonb) RETURNING id''', (pid,))
                stale_path = base + '/items/' + stale['id']
                self.call('kk_responsible', 'POST', stale_path + '/review', status='409 Conflict',
                    decision='approve', source_confirmed=True, expected_token=stale['expected_token'])
                invalid, _ = self.call('kk_responsible', 'PUT', stale_path,
                    edited_payload=stale['payload'], expected_token=stale['expected_token'])
                self.assertEqual(invalid['status'], 'invalid')
                self.assertIn('Source revision is not current for page', invalid['validation_errors'])
                after, _ = self.call('kk_responsible', 'GET', base)
                self.assertEqual(after['payload'], raw)

    def test_llm_generation_real_sql_staging_and_human_confirmation(self):
        from app import db, llm_client
        self.seed()
        pid, rid, _ = self.published_source()
        response = {'questions': [
            {'question': 'Generated', 'options': ['Yes', 'No'], 'correct_answer': 0},
            {'question': 'Invalid index', 'options': ['Yes', 'No'], 'correct_answer': 99}, 42],
            'metadata': {'original': '<untrusted service data>'}}
        text = json.dumps(response)[:-1] + ',"exact_number":1.234567890123456789}'
        payload, _ = llm_client.validation.parse(text)
        generated = llm_client.GeneratedResponse(payload, text, 'http://llm.invalid' + llm_client.PATH)
        settings = {'questions_count': 2, 'answers_count': 2, 'topics': ['Topic']}
        snapshot = self.competency_snapshot()
        expected = dict(settings, topics=['Topic'], page_ids=[pid])
        # The enclosing rollback fixture deliberately holds its own transaction;
        # assert no APP-owned transaction survives across the mocked HTTP call.
        original_transaction, active = db.transaction, []

        @contextmanager
        def tracked_transaction():
            with original_transaction() as conn:
                active.append(conn)
                try:
                    yield conn
                finally:
                    active.pop()

        def network(body):
            self.assertEqual(body, expected)
            self.assertFalse(active, 'Application DB transaction open during HTTP')
            return generated

        with patch.object(db, 'transaction', tracked_transaction), \
             patch.object(llm_client, 'generate', side_effect=network) as request:
            created, _ = self.call('kk_responsible', 'POST', '/api/testing/imports/generate',
                                  source_page_id=pid, source_revision_id=rid, settings=settings)
        request.assert_called_once()
        self.assertEqual((created['status'], created['total']), ('validated', 3))
        self.assertIn('warning', created)
        base = '/api/testing/imports/' + created['id']
        detail, _ = self.call('kk_responsible', 'GET', base)
        envelope = detail['payload']
        self.assertEqual(envelope['source'], {'page_id': pid, 'revision_id': rid,
            'provenance': 'request_completed', 'competency': snapshot, 'competency_current_code': snapshot['code']})
        self.assertEqual(envelope['generation'], {'request': expected, 'endpoint': generated.endpoint,
                                                  'revision_pinned': False, 'content_verified': False})
        self.assertEqual(envelope['response']['questions'], response['questions'])
        self.assertEqual(envelope['response']['metadata'], response['metadata'])
        self.assertEqual(self.row("SELECT payload->'response'->>'exact_number' FROM question_imports WHERE id=%s",
                                  (created['id'],))[0], '1.234567890123456789')
        self.assertEqual((detail['pending'], detail['invalid'], detail['approved']), (1, 2, 0))
        self.assertEqual([x['payload'] for x in detail['items']], response['questions'])
        self.assertFalse(any(o['is_correct'] for o in detail['items'][1]['edited_payload']['options']))
        self.assertEqual(self.row('SELECT count(*) FROM questions')[0], 0)
        code = self.row('SELECT code FROM competencies WHERE id=%s', (self.comps[0],))[0]
        item = detail['items'][0]
        self.assertEqual(item['edited_payload']['competency_code'], code)
        self.assertFalse(item['competency_mismatch'])
        path = base + '/items/' + item['id']
        edited, _ = self.call('kk_responsible', 'PUT', path,
                              edited_payload=dict(item['edited_payload'], competency_code=code),
                              expected_token=item['expected_token'])
        self.assertEqual(edited['status'], 'pending')
        self.call('kk_responsible', 'POST', path + '/review', status='400 Bad Request',
                  decision='approve', expected_token=edited['expected_token'])
        self.assertEqual(self.row('SELECT count(*) FROM questions')[0], 0)
        approved, _ = self.call('kk_responsible', 'POST', path + '/review', decision='approve',
                                expected_token=edited['expected_token'], source_confirmed=True)
        self.assertTrue(approved['question_id'])

    def test_llm_generation_rechecks_actual_authority_source_and_revision(self):
        from app import llm_client
        self.seed()
        pid, rid, sid = self.published_source(author=None)
        uid = self.users['kk_responsible'][0]
        other = self.row('INSERT INTO departments(code,name) VALUES(%s,%s) RETURNING id',
                         ('llm_' + secrets.token_hex(6), 'Other department'))[0]
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}
        generated = llm_client.GeneratedResponse(response, json.dumps(response), 'http://llm.invalid' + llm_client.PATH)

        def change_during_http(kind):
            def network(body):
                if kind == 'role':
                    self.row('DELETE FROM user_roles WHERE user_id=%s RETURNING user_id', (uid,))
                elif kind == 'inactive':
                    self.row('UPDATE users SET is_active=FALSE WHERE id=%s RETURNING id', (uid,))
                elif kind == 'appointment':
                    self.row('DELETE FROM department_kk_responsibles WHERE user_id=%s RETURNING user_id', (uid,))
                elif kind == 'department':
                    self.row('UPDATE users SET department_id=%s WHERE id=%s RETURNING id', (other, uid))
                    self.row('''INSERT INTO department_kk_responsibles(department_id,user_id,appointed_by)
                        VALUES(%s,%s,%s) RETURNING user_id''', (other, uid, self.users['admin'][0]))
                elif kind == 'acl':
                    self.row("INSERT INTO page_permissions(page_id,user_id,permission) VALUES(%s,%s,'view') RETURNING id",
                             (pid, self.users['employee'][0]))
                elif kind == 'space':
                    self.row("UPDATE spaces SET visibility='private' WHERE id=%s RETURNING id", (sid,))
                elif kind == 'revision':
                    self.row('UPDATE pages SET current_version=2 WHERE id=%s RETURNING id', (pid,))
                    self.row('''INSERT INTO page_revisions(page_id,version,title,content,editor_id)
                        VALUES(%s,2,'Changed','{}'::jsonb,%s) RETURNING id''', (pid, self.users['employee'][0]))
                elif kind == 'unpublished':
                    self.row("UPDATE pages SET status='draft' WHERE id=%s RETURNING id", (pid,))
                elif kind == 'deleted':
                    self.row('UPDATE pages SET deleted_at=now() WHERE id=%s RETURNING id', (pid,))
                elif kind == 'competency':
                    self.row('UPDATE page_revisions SET competency_id=%s WHERE id=%s RETURNING id',
                             (self.comps[1], rid))
                elif kind == 'snapshot':
                    self.row('''UPDATE page_revisions SET content=jsonb_set(content,'{competency,name}',
                        '"Changed snapshot"'::jsonb) WHERE id=%s RETURNING id''', (rid,))
                elif kind == 'code':
                    self.row("UPDATE competencies SET code=code||'_renamed' WHERE id=%s RETURNING id", (self.comps[0],))
                elif kind == 'category':
                    self.row('''UPDATE competency_categories SET is_active=FALSE
                        WHERE id=(SELECT category_id FROM competencies WHERE id=%s) RETURNING id''', (self.comps[0],))
                elif kind == 'competency_inactive':
                    self.row('UPDATE competencies SET is_active=FALSE WHERE id=%s RETURNING id', (self.comps[0],))
                elif kind == 'profile':
                    self.row('UPDATE competency_profiles SET is_active=FALSE WHERE department_id=%s RETURNING id', (self.dept,))
                elif kind == 'map':
                    self.row('DELETE FROM profile_competencies WHERE competency_id=%s RETURNING competency_id', (self.comps[0],))
                elif kind == 'profile_switch':
                    self.row('UPDATE competency_profiles SET is_active=FALSE WHERE department_id=%s RETURNING id', (self.dept,))
                    profile = self.row('''INSERT INTO competency_profiles(department_id,name,status,is_active,version,
                        prepared_by,approved_by,approved_at) VALUES(%s,'Replacement','approved',TRUE,2,%s,%s,now()) RETURNING id''',
                        (self.dept, uid, self.users['manager'][0]))[0]
                    self.row('''INSERT INTO profile_competencies(profile_id,competency_id,target_level)
                        VALUES(%s,%s,2) RETURNING competency_id''', (profile, self.comps[0]))
                return generated
            return network

        for kind in ('role', 'inactive', 'appointment', 'department', 'acl', 'space', 'revision', 'unpublished',
                     'deleted', 'competency', 'snapshot', 'code', 'category', 'competency_inactive',
                     'profile', 'map', 'profile_switch'):
            with self.subTest(change=kind), patch.object(llm_client, 'generate', side_effect=change_during_http(kind)) as request:
                self.call('kk_responsible', 'POST', '/api/testing/imports/generate',
                          status='403 Forbidden' if kind in ('role', 'inactive', 'appointment') else '409 Conflict',
                          source_page_id=pid, source_revision_id=rid, settings={})
                request.assert_called_once()
                self.assertEqual(self.row('SELECT count(*) FROM question_imports')[0], 0)
                self.assertEqual(self.row('SELECT count(*) FROM question_import_items')[0], 0)
                self.assertEqual(self.row('SELECT count(*) FROM questions')[0], 0)
            # The API fixture's request savepoint rolls each failed request back,
            # including the callback's simulated concurrent changes.

    def test_llm_generation_unauthorized_and_upstream_failures_never_import(self):
        from app import llm_client
        self.seed()
        pid, rid, _ = self.published_source()
        path = '/api/testing/imports/generate'
        with patch.object(llm_client, 'generate') as request:
            for role in ('employee', 'manager', 'admin'):
                self.call(role, 'POST', path, status='403 Forbidden',
                          source_page_id=pid, source_revision_id=rid, settings={})
            self.call('kk_responsible', 'POST', path, status='409 Conflict',
                      source_page_id=pid, source_revision_id=pid, settings={})
            request.assert_not_called()
        for error in (llm_client.LLMError('llm_not_configured', '503 Service Unavailable'),
                      llm_client.LLMError('llm_timeout', '504 Gateway Timeout'),
                      llm_client.LLMError('llm_request_rejected', upstream_status=422),
                      llm_client.LLMError('llm_invalid_response')):
            with self.subTest(code=error.code), patch.object(llm_client, 'generate', side_effect=error):
                data, _ = self.call('kk_responsible', 'POST', path, status=error.status,
                                    source_page_id=pid, source_revision_id=rid, settings={})
                self.assertEqual(data, error.payload())
                self.assertEqual(self.row('SELECT count(*) FROM question_imports')[0], 0)

    def test_source_competency_filter_before_count_limit_and_no_service_call_for_invalid_source(self):
        from app import llm_client
        self.seed()
        snapshot = self.competency_snapshot()
        invalid = [self.published_source('Filter A legacy', competency=None, additional_competencies=[snapshot])]
        for index, malformed in enumerate(({}, dict(snapshot, id='not-a-uuid'),
                dict(snapshot, id=str(self.comps[1])), dict(snapshot, name=42),
                dict(snapshot, name=''), dict(snapshot, name='x' * 256), dict(snapshot, code=None))):
            invalid.append(self.published_source('Filter B malformed ' + str(index), snapshot=malformed))
        inactive = self.comps[1]
        invalid.append(self.published_source('Filter C inactive', competency=inactive))
        self.row('UPDATE competencies SET is_active=FALSE WHERE id=%s RETURNING id', (inactive,))
        category = self.row('INSERT INTO competency_categories(code,name) VALUES(%s,%s) RETURNING id',
                            ('inactive_' + secrets.token_hex(6), 'Inactive category'))[0]
        comp = self.row('INSERT INTO competencies(category_id,code,name) VALUES(%s,%s,%s) RETURNING id',
                       (category, 'outside_' + secrets.token_hex(6), 'Outside map'))[0]
        invalid.append(self.published_source('Filter D outside map', competency=comp))
        category_comp = self.row('INSERT INTO competencies(category_id,code,name) VALUES(%s,%s,%s) RETURNING id',
                                (category, 'category_' + secrets.token_hex(6), 'Inactive category competency'))[0]
        profile = self.row('SELECT id FROM competency_profiles WHERE department_id=%s AND is_active', (self.dept,))[0]
        self.row('INSERT INTO profile_competencies(profile_id,competency_id,target_level) VALUES(%s,%s,2) RETURNING competency_id',
                 (profile, category_comp))
        invalid.append(self.published_source('Filter E inactive category', competency=category_comp))
        self.row('UPDATE competency_categories SET is_active=FALSE WHERE id=%s RETURNING id', (category,))
        first, first_revision, _ = self.published_source('Filter Y valid')
        last, _, _ = self.published_source('Filter Z valid')
        self.row("UPDATE competencies SET name='Mutable catalog name' WHERE id=%s RETURNING id", (self.comps[0],))
        listing, _ = self.call('kk_responsible', 'GET', '/api/testing/imports/source-pages?q=Filter&limit=1')
        self.assertEqual((listing['total'], len(listing['items'])), (2, 1))
        self.assertEqual(listing['items'][0], dict(id=first, title='Filter Y valid',
            current_revision_id=first_revision, space_name='Source space', competency_id=snapshot['id'],
            competency_code=snapshot['code'], competency_name=snapshot['name'], competency_current_code=snapshot['code']))
        listing, _ = self.call('kk_responsible', 'GET', '/api/testing/imports/source-pages?q=Filter&limit=1&offset=1')
        self.assertEqual((listing['total'], listing['items'][0]['id']), (2, last))
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}
        with patch.object(llm_client, 'generate') as network:
            for pid, rid, _ in invalid:
                for route in ('generate', 'from-generated'):
                    result, _ = self.call('kk_responsible', 'POST', '/api/testing/imports/' + route,
                        status='409 Conflict', source_page_id=pid, source_revision_id=rid, settings={}, response=response)
                    self.assertEqual(result.get('code'), 'article_competency_required', (pid, route, result))
            network.assert_not_called()
        self.assertEqual(self.row('SELECT count(*) FROM question_imports')[0], 0)

    def test_snapshot_name_full_length_and_canonical_assignment_after_catalog_rename(self):
        from app import llm_client
        self.seed()
        name = 'К' * 255
        self.row('UPDATE competencies SET name=%s WHERE id=%s RETURNING id', (name, self.comps[0]))
        pid, rid, _ = self.published_source(additional_competencies=[self.competency_snapshot(self.comps[1])])
        snapshot = self.competency_snapshot()
        canonical = snapshot['code'] + '_new'
        self.row("UPDATE competencies SET code=%s,name='New catalog name' WHERE id=%s RETURNING id", (canonical, self.comps[0]))
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0,
                                   'competency_code': 'UNTRUSTED'}]}
        generated = llm_client.GeneratedResponse(response, json.dumps(response), 'http://llm.invalid' + llm_client.PATH)
        with patch.object(llm_client, 'generate', return_value=generated) as network:
            created, _ = self.call('kk_responsible', 'POST', '/api/testing/imports/generate',
                source_page_id=pid, source_revision_id=rid, settings={'topics': ['Extra', ' Extra ']})
        self.assertEqual(network.call_args.args[0]['topics'], ['Extra'])
        self.assertEqual(network.call_args.args[0]['page_ids'], [pid])
        detail, _ = self.call('kk_responsible', 'GET', '/api/testing/imports/' + created['id'])
        self.assertEqual(detail['payload']['source']['competency'], snapshot)
        self.assertNotIn('additional_competencies', detail['payload']['source'])
        self.assertEqual(detail['payload']['source']['competency_current_code'], canonical)
        self.assertEqual(detail['items'][0]['edited_payload']['competency_code'], canonical)
        self.assertEqual(detail['items'][0]['status'], 'pending')
        self.assertEqual(detail['items'][0]['payload'], response['questions'][0])
        self.assertFalse(detail['items'][0]['competency_mismatch'])

    def test_explicit_topics_zero_ten_dedup_and_eleven_rejected_before_transport(self):
        from app import llm_client
        self.seed()
        pid, rid, _ = self.published_source(author=None)
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}
        generated = llm_client.GeneratedResponse(response, json.dumps(response), 'http://llm.invalid' + llm_client.PATH)
        with patch.object(llm_client, 'generate', return_value=generated) as network:
            for topics, expected in (([], []), ([str(i) for i in range(10)], [str(i) for i in range(10)]),
                                     ([' Topic ', 'topic', 'Other'], ['Topic', 'Other'])):
                with self.subTest(topics=topics):
                    created, _ = self.call('kk_responsible', 'POST', '/api/testing/imports/generate',
                        source_page_id=pid, source_revision_id=rid, settings={'topics': topics})
                    self.assertEqual(network.call_args.args[0], {'questions_count': 5, 'answers_count': 4,
                        'page_ids': [pid], 'topics': expected})
                    detail, _ = self.call('kk_responsible', 'GET', '/api/testing/imports/' + created['id'])
                    self.assertEqual((detail['pending'], detail['approved']), (1, 0))
                    self.assertEqual(detail['items'][0]['edited_payload']['competency_code'], self.competency_snapshot()['code'])
            network.reset_mock()
            for route in ('generate', 'from-generated'):
                self.call('kk_responsible', 'POST', '/api/testing/imports/' + route, status='400 Bad Request',
                    source_page_id=pid, source_revision_id=rid, settings={'topics': [str(i) for i in range(11)]},
                    response=response)
            network.assert_not_called()
        self.assertEqual(self.row('SELECT count(*) FROM question_imports')[0], 3)
        self.assertEqual(self.row('SELECT count(*) FROM questions')[0], 0)

    def test_manual_competency_override_in_own_map_keeps_original_source_immutable(self):
        self.seed()
        pid, rid, _ = self.published_source()
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}
        created, _ = self.call('kk_responsible', 'POST', '/api/testing/imports/from-generated',
            source_page_id=pid, source_revision_id=rid, settings={}, response=response)
        base = '/api/testing/imports/' + created['id']
        detail, _ = self.call('kk_responsible', 'GET', base)
        original_source = detail['payload']['source']
        item = detail['items'][0]
        self.assertEqual(item['status'], 'pending')
        path = base + '/items/' + item['id']
        code = self.competency_snapshot(self.comps[1])['code']
        edited, _ = self.call('kk_responsible', 'PUT', path,
            edited_payload=dict(item['edited_payload'], competency_code=code), expected_token=item['expected_token'])
        self.assertEqual((edited['status'], edited['competency_mismatch']), ('pending', True))
        changed, _ = self.call('kk_responsible', 'GET', base)
        self.assertEqual(changed['payload']['source'], original_source)
        self.assertTrue(changed['items'][0]['competency_mismatch'])
        invalid, _ = self.call('kk_responsible', 'PUT', path,
            edited_payload=dict(item['edited_payload'], competency_code='OUTSIDE'), expected_token=edited['expected_token'])
        self.assertEqual(invalid['status'], 'invalid')
        edited, _ = self.call('kk_responsible', 'PUT', path,
            edited_payload=dict(item['edited_payload'], competency_code=code), expected_token=invalid['expected_token'])
        self.call('kk_responsible', 'POST', path + '/review', status='400 Bad Request',
            decision='approve', expected_token=edited['expected_token'])
        approved, _ = self.call('kk_responsible', 'POST', path + '/review',
            decision='approve', source_confirmed=True, expected_token=edited['expected_token'])
        self.assertEqual(str(self.row('SELECT competency_id FROM questions WHERE id=%s', (approved['question_id'],))[0]),
                         str(self.comps[1]))
        self.assertEqual(self.row('SELECT payload FROM question_import_items WHERE id=%s', (item['id'],))[0], response['questions'][0])
        self.assertEqual(self.row('SELECT payload FROM question_imports WHERE id=%s', (created['id'],))[0]['source'], original_source)

    def test_generated_override_inactive_category_invalid_and_deactivation_before_approve_is_atomic(self):
        self.seed()
        # A remains a valid source. B belongs to the same active approved map,
        # but has a separate category so its deactivation cannot mask the bug
        # by failing the article's source-competency guard instead.
        category = self.row('INSERT INTO competency_categories(code,name) VALUES(%s,%s) RETURNING id',
                            ('override_' + secrets.token_hex(6), 'Override category'))[0]
        self.row('UPDATE competencies SET category_id=%s WHERE id=%s RETURNING id', (category, self.comps[1]))
        code = self.competency_snapshot(self.comps[1])['code']
        pid, rid, _ = self.published_source()
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}
        created, _ = self.call('kk_responsible', 'POST', '/api/testing/imports/from-generated',
            source_page_id=pid, source_revision_id=rid, settings={}, response=response)
        base = '/api/testing/imports/' + created['id']
        detail, _ = self.call('kk_responsible', 'GET', base)
        item = detail['items'][0]
        path = base + '/items/' + item['id']
        override = dict(item['edited_payload'], competency_code=code)
        self.assertEqual(item['status'], 'pending')
        self.row('UPDATE competency_categories SET is_active=FALSE WHERE id=%s RETURNING id', (category,))
        invalid, _ = self.call('kk_responsible', 'PUT', path,
            edited_payload=override, expected_token=item['expected_token'])
        self.assertEqual((invalid['status'], invalid['competency_mismatch']), ('invalid', True))
        self.assertIn('competency_code outside approved active department profile', invalid['validation_errors'])

        def persisted_import():
            return (self.row('SELECT to_jsonb(i) FROM question_imports i WHERE id=%s', (created['id'],))[0],
                    self.row('SELECT to_jsonb(x) FROM question_import_items x WHERE id=%s', (item['id'],))[0])

        before = persisted_import()
        self.call('kk_responsible', 'POST', path + '/review', status='409 Conflict',
            decision='approve', source_confirmed=True, expected_token=invalid['expected_token'])
        self.assertEqual(persisted_import(), before)
        self.assertEqual(self.row('SELECT count(*) FROM questions')[0], 0)

        self.row('UPDATE competency_categories SET is_active=TRUE WHERE id=%s RETURNING id', (category,))
        pending, _ = self.call('kk_responsible', 'PUT', path,
            edited_payload=override, expected_token=invalid['expected_token'])
        self.assertEqual((pending['status'], pending['validation_errors']), ('pending', []))
        before = persisted_import()
        self.row('UPDATE competency_categories SET is_active=FALSE WHERE id=%s RETURNING id', (category,))
        self.call('kk_responsible', 'POST', path + '/review', status='409 Conflict',
            decision='approve', source_confirmed=True, expected_token=pending['expected_token'])
        self.assertEqual(persisted_import(), before)
        self.assertEqual(self.row('SELECT count(*) FROM questions')[0], 0)
        self.assertEqual(self.row('SELECT count(*) FROM answer_options')[0], 0)
        self.assertEqual(self.row('SELECT count(*) FROM question_revisions')[0], 0)
        after, _ = self.call('kk_responsible', 'GET', base)
        self.assertEqual(after['payload']['source'], detail['payload']['source'])
        self.assertEqual(after['items'][0]['payload'], response['questions'][0])
        self.assertEqual(after['items'][0]['status'], 'pending')

    def test_legacy_generated_envelope_without_competency_still_readable_editable_and_reviewable(self):
        self.seed()
        other = self.row('INSERT INTO departments(code,name) VALUES(%s,%s) RETURNING id',
                         ('legacyauthor_' + secrets.token_hex(6), 'Foreign legacy author'))[0]
        self.row('UPDATE users SET department_id=%s WHERE id=%s RETURNING id',
                 (other, self.users['employee'][0]))
        for author in (None, 'employee'):
            with self.subTest(author=author):
                pid, rid, _ = self.published_source(competency=None, author=author)
                code = self.competency_snapshot()['code']
                original = self.item(code, 'legacy', source_page_id=pid, source_revision_id=rid)
                envelope = {'kind': 'generated_response_v1', 'source': {
                    'page_id': pid, 'revision_id': rid, 'provenance': 'selection_only'}, 'response': {'questions': []}, 'settings': {}}
                iid = self.row('''INSERT INTO question_imports(uploaded_by,department_id,filename,payload,status)
                    VALUES(%s,%s,'legacy.json',%s::jsonb,'validated') RETURNING id''',
                    (self.users['kk_responsible'][0], self.dept, json.dumps(envelope)))[0]
                self.row('''INSERT INTO question_import_items(import_id,ordinal,external_id,payload,status)
                    VALUES(%s,0,'legacy',%s::jsonb,'pending') RETURNING id''', (iid, json.dumps(original)))
                base = '/api/testing/imports/' + str(iid)
                detail, _ = self.call('kk_responsible', 'GET', base)
                item = detail['items'][0]
                self.assertNotIn('competency_mismatch', item)
                edited, _ = self.call('kk_responsible', 'PUT', base + '/items/' + item['id'],
                    edited_payload=dict(original, question='Legacy edit'), expected_token=item['expected_token'])
                approved, _ = self.call('kk_responsible', 'POST', base + '/items/' + item['id'] + '/review',
                    decision='approve', source_confirmed=True, expected_token=edited['expected_token'])
                self.assertEqual(approved['status'], 'approved')
                self.assertEqual(self.row('SELECT payload FROM question_imports WHERE id=%s', (iid,))[0], envelope)

    def test_generated_selection_acl_and_review_provenance(self):
        self.seed()
        pid, rid, sid = self.published_source()
        private, private_rid, private_sid = self.published_source('Private title', 'private')
        restricted, restricted_rid, _ = self.published_source('Restricted title')
        self.row("INSERT INTO page_permissions(page_id,user_id,permission) VALUES(%s,%s,'view') RETURNING id",
                 (restricted, self.users['employee'][0]))
        first_visible, first_revision, _ = self.published_source('A title')
        last_visible, last_revision, _ = self.published_source('Z title')
        draft, _, _ = self.published_source('B draft title')
        self.row("UPDATE pages SET status='draft' WHERE id=%s RETURNING id", (draft,))
        prefix = '/api/testing/imports/source-pages'
        listing, _ = self.call('kk_responsible', 'GET', prefix + '?q=title&limit=20&offset=0')
        self.assertEqual(([(x['id'], x['current_revision_id']) for x in listing['items']], listing['total']),
                         ([(first_visible, first_revision), (last_visible, last_revision)], 2))
        listing, _ = self.call('kk_responsible', 'GET', prefix + '?q=title&limit=1&offset=1')
        self.assertEqual((listing['total'], listing['items'][0]['id']), (2, last_visible))
        listing, _ = self.call('kk_responsible', 'GET', prefix + '?q=title&limit=1&offset=2')
        self.assertEqual((listing['total'], listing['items']), (2, []))
        listing, _ = self.call('kk_responsible', 'GET', prefix + '?q=Visible&limit=1&offset=0')
        self.assertEqual((listing['total'], listing['items'][0]['id'], listing['items'][0]['current_revision_id']),
                         (1, pid, rid))
        for role in ('employee', 'manager'):
            self.call(role, 'GET', prefix, status='403 Forbidden')
        self.call('kk_responsible', 'GET', prefix + '?q=' + 'x' * 101, status='400 Bad Request')
        response = {'questions': [
            {'question': 'First', 'options': ['Yes', 'No'], 'correct_answer': 0},
            {'question': 'Broken', 'options': ['Yes', 'No'], 'correct_answer': 8}, 42]}
        path = '/api/testing/imports/from-generated'
        for inaccessible, revision in ((private, private_rid), (restricted, restricted_rid), (pid, private_rid)):
            self.call('kk_responsible', 'POST', path, status='409 Conflict', source_page_id=inaccessible,
                      source_revision_id=revision, settings={}, response=response)
        for role in ('employee', 'manager'):
            self.call(role, 'POST', path, status='403 Forbidden', source_page_id=pid,
                      source_revision_id=rid, settings={}, response=response)
        created, _ = self.call('kk_responsible', 'POST', path, source_page_id=pid,
                               source_revision_id=rid, settings={'questions_count': 2}, response=response)
        self.assertEqual(created['total'], 3)
        self.assertIn('warning', created)
        base = '/api/testing/imports/' + created['id']
        self.assertEqual(self.row('SELECT count(*) FROM questions WHERE import_item_id IN '
                                  '(SELECT id FROM question_import_items WHERE import_id=%s)',
                                  (created['id'],))[0], 0)
        details, _ = self.call('kk_responsible', 'GET', base)
        self.assertEqual(details['payload']['source']['provenance'], 'selection_only')
        self.assertEqual(details['payload']['kind'], 'generated_response_v1')
        self.assertEqual(details['payload']['settings'], {'questions_count': 2})
        self.assertEqual(details['payload']['response'], response)
        self.assertEqual((details['total'], details['pending'], details['invalid'], details['approved']),
                          (3, 1, 2, 0))
        self.assertEqual([x['status'] for x in details['items']], ['pending', 'invalid', 'invalid'])
        self.assertEqual(details['items'][2]['payload'], 42)
        self.assertFalse(any(o['is_correct'] for o in details['items'][1]['edited_payload']['options']))
        code = self.row('SELECT code FROM competencies WHERE id=%s', (self.comps[0],))[0]
        first = details['items'][0]
        url = base + '/items/' + first['id']
        edited = dict(first['edited_payload'], competency_code=code)
        for tampered in (dict(edited, source_page_id=private),
                         dict(edited, source_revision_id=private_rid)):
            self.call('kk_responsible', 'PUT', url, status='409 Conflict',
                      edited_payload=tampered, expected_token=first['expected_token'])
        self.assertIsNone(self.row('SELECT reviewed_at FROM question_import_items WHERE id=%s', (first['id'],))[0])
        changed, _ = self.call('kk_responsible', 'PUT', url, edited_payload=edited,
                               expected_token=first['expected_token'])
        self.assertEqual(changed['status'], 'pending')
        self.call('kk_responsible', 'POST', url + '/review', status='400 Bad Request',
                  decision='approve', expected_token=changed['expected_token'])
        # No model-proven source access: review requires explicit human confirmation.
        approved, _ = self.call('kk_responsible', 'POST', url + '/review',
                                decision='approve', expected_token=changed['expected_token'],
                                source_confirmed=True)
        self.assertTrue(approved['question_id'])
        second = details['items'][1]
        second_url = base + '/items/' + second['id']
        fixed = dict(second['edited_payload'], competency_code=code,
                     options=[dict(option, is_correct=index == 0)
                              for index, option in enumerate(second['edited_payload']['options'])])
        second_edited, _ = self.call('kk_responsible', 'PUT', second_url,
                                     edited_payload=fixed, expected_token=second['expected_token'])
        self.row("UPDATE pages SET current_version=2 WHERE id=%s RETURNING id", (pid,))
        self.row('''INSERT INTO page_revisions(page_id,version,title,content,editor_id)
            VALUES(%s,2,'New revision','{}'::jsonb,%s) RETURNING id''', (pid, self.users['employee'][0]))
        self.call('kk_responsible', 'POST', second_url + '/review', status='409 Conflict',
                  decision='approve', expected_token=second_edited['expected_token'], source_confirmed=True)
        self.call('kk_responsible', 'PUT', second_url, status='409 Conflict',
                  edited_payload=fixed, expected_token=second_edited['expected_token'])
        self.assertEqual(self.row('SELECT count(*) FROM questions WHERE import_item_id=%s', (second['id'],))[0], 0)
        self.assertEqual(self.row('SELECT edited_payload FROM question_import_items WHERE id=%s',
                                  (second['id'],))[0], fixed)

    def test_manual_generated_response_repair_approve_and_reject(self):
        self.seed()
        pid, rid, _ = self.published_source()
        code = self.row('SELECT code FROM competencies WHERE id=%s', (self.comps[0],))[0]
        response = {'questions': [
            {'question': 'Valid first', 'options': ['Right', 'Wrong'], 'correct_answer': 0},
            {'question': 'Fix index', 'options': ['Wrong', 'Right'], 'correct_answer': 9},
            {'question': 'Reject me', 'options': ['Right', 'Wrong'], 'correct_answer': 0}]}
        settings = {'questions_count': 3, 'answers_count': 2, 'topics': ['Review manually']}
        result, _ = self.call('kk_responsible', 'POST', '/api/testing/imports/from-generated',
                              source_page_id=pid, source_revision_id=rid, settings=settings, response=response)
        base = '/api/testing/imports/' + result['id']
        detail, _ = self.call('kk_responsible', 'GET', base)
        self.assertEqual((detail['total'], detail['pending'], detail['invalid'], detail['approved'], detail['rejected']),
                          (3, 2, 1, 0, 0))
        self.assertEqual(detail['payload'], {'kind': 'generated_response_v1', 'source': {
            'page_id': pid, 'revision_id': rid, 'provenance': 'selection_only',
            'competency': self.competency_snapshot(), 'competency_current_code': code},
            'settings': settings, 'response': response})
        before_bank, _ = self.call('kk_responsible', 'GET', '/api/testing/questions')
        self.assertEqual(before_bank, [])
        approved_ids = []
        for index in (0, 1):
            item = detail['items'][index]
            self.assertEqual(item['payload'], response['questions'][index])
            self.assertEqual(item['edited_payload']['competency_code'], code)
            corrected = dict(item['edited_payload'], competency_code=code)
            if index == 1:
                self.assertFalse(any(option['is_correct'] for option in corrected['options']))
                corrected['options'] = [dict(option, is_correct=pos == 1)
                                        for pos, option in enumerate(corrected['options'])]
            path = base + '/items/' + item['id']
            self.call('kk_responsible', 'POST', path + '/review',
                      status='409 Conflict' if index == 1 else '400 Bad Request',
                      decision='approve', expected_token=item['expected_token'])
            saved, _ = self.call('kk_responsible', 'PUT', path,
                                 edited_payload=corrected, expected_token=item['expected_token'])
            self.assertEqual((saved['status'], saved['validation_errors']), ('pending', []))
            self.call('kk_responsible', 'POST', path + '/review', status='400 Bad Request',
                      decision='approve', expected_token=saved['expected_token'])
            approved, _ = self.call('kk_responsible', 'POST', path + '/review',
                                    decision='approve', expected_token=saved['expected_token'], source_confirmed=True)
            approved_ids.append(approved['question_id'])
            self.assertEqual(approved['status'], 'approved')
            private, _ = self.call('kk_responsible', 'GET', '/api/testing/questions/' + approved['question_id'])
            self.assertEqual((private['import_id'], private['import_item_id'], private['source_page_id'],
                              private['source_revision_id']), (result['id'], item['id'], pid, rid))
            self.assertEqual([o['is_correct'] for o in private['options']],
                             [index == 0, index == 1])
            self.assertEqual(self.row('SELECT count(*) FROM question_revisions WHERE question_id=%s AND version=1',
                                      (approved['question_id'],))[0], 1)
            for role in ('manager', 'employee'):
                _, raw = self.call(role, 'GET', '/api/testing/questions/' + approved['question_id'],
                                   status='403 Forbidden')
                self.assertNotIn(b'Right', raw)
                self.assertNotIn(b'is_correct', raw)
                _, raw = self.call(role, 'GET', '/api/testing/questions', status='403 Forbidden')
                self.assertNotIn(b'is_correct', raw)
        third = detail['items'][2]
        rejected, _ = self.call('kk_responsible', 'POST', base + '/items/' + third['id'] + '/review',
                                decision='reject', reason='Not suitable', expected_token=third['expected_token'])
        self.assertEqual((rejected['status'], rejected['question_id']), ('rejected', None))
        summary, _ = self.call('kk_responsible', 'GET', base)
        self.assertEqual((summary['status'], summary['pending'], summary['invalid'],
                          summary['approved'], summary['rejected']), ('processed', 0, 0, 2, 1))
        self.assertEqual(self.row('SELECT count(*) FROM questions WHERE import_item_id IN '
                                  '(SELECT id FROM question_import_items WHERE import_id=%s)',
                                  (result['id'],))[0], 2)
        after_bank, _ = self.call('kk_responsible', 'GET', '/api/testing/questions')
        self.assertEqual({q['id'] for q in after_bank}, set(approved_ids))

    def test_200_raw_ordinals_duplicate_repair_review_and_department_acl(self):
        self.seed()
        code = self.row('SELECT code FROM competencies WHERE id=%s', (self.comps[0],))[0]
        items = [self.item(code, 'item-' + str(i)) for i in range(197)]
        items.extend([self.item(code, 'repeated'), self.item(code, 'repeated'), 42])
        result, _ = self.call('kk_responsible', 'POST', '/api/testing/imports',
                              filename='stage3.json', json_text=json.dumps({'questions': items}))
        self.assertEqual(result['total'], 200)
        iid = result['id']; base = '/api/testing/imports/' + iid
        rows = self.row('''SELECT count(*),count(*) FILTER (WHERE status='invalid'),
            count(DISTINCT ordinal),min(ordinal),max(ordinal) FROM question_import_items WHERE import_id=%s''', (iid,))
        self.assertEqual(rows, (200, 3, 200, 0, 199))
        self.assertEqual(self.row('SELECT payload FROM question_import_items WHERE import_id=%s AND ordinal=199', (iid,))[0], 42)
        self.assertEqual(self.row('SELECT payload FROM question_imports WHERE id=%s', (iid,))[0], {'questions': items})
        page, _ = self.call('kk_responsible', 'GET', base + '?limit=50&offset=150')
        self.assertEqual([r['ordinal'] for r in page['items']], list(range(150, 200)))
        self.assertEqual((page['pending'], page['invalid'], page['status']), (197, 3, 'validated'))
        self.assertEqual([r['status'] for r in page['items'][-3:]], ['invalid'] * 3)
        self.assertTrue(all(r['validation_errors'] for r in page['items'][-3:]))
        for role in ('manager', 'employee', 'admin'):
            for method, path, data in (('GET', '/api/testing/imports', {}), ('GET', base, {}),
                                       ('POST', base + '/items/' + page['items'][-3]['id'] + '/review',
                                        dict(decision='approve', expected_token=page['items'][-3]['expected_token']))):
                _, raw = self.call(role, method, path, status='403 Forbidden', **data)
                self.assertNotIn(b'Private correct option', raw)
                self.assertNotIn(b'is_correct', raw)
        foreign = self.row('INSERT INTO departments(code,name) VALUES(%s,%s) RETURNING id',
                           ('foreign_' + secrets.token_hex(6), 'Foreign'))[0]
        uid = self.row('''INSERT INTO users(department_id,email,username,display_name)
            VALUES(%s,%s,%s,'Foreign KK') RETURNING id''',
            (foreign, 'foreign_' + secrets.token_hex(8) + '@example.invalid', 'foreign_' + secrets.token_hex(8)))[0]
        self.row('INSERT INTO user_roles(user_id,role_id) SELECT %s,id FROM roles WHERE code=%s RETURNING user_id',
                 (uid, 'kk_responsible'))
        self.row('INSERT INTO department_kk_responsibles(department_id,user_id,appointed_by) VALUES(%s,%s,%s) RETURNING user_id',
                 (foreign, uid, self.users['admin'][0]))
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        self.row('INSERT INTO sessions(token,user_id,csrf_token,expires_at) VALUES(%s,%s,%s,now()+interval \'1 hour\') RETURNING user_id',
                 (integration.hashlib.sha256(token.encode()).hexdigest(), uid, csrf))
        for path in ('/api/testing/imports', base):
            status, data, raw = self.api('GET', path, token)
            if path == base:
                self.assertEqual(status, '403 Forbidden')
            else:
                self.assertEqual((status, data), ('200 OK', []))
            self.assertNotIn(b'Private correct option', raw)

        # Fix both duplicates via tokened edits; raw payload never changes.
        for index, external in ((-3, 'fixed-a'), (-2, 'fixed-b')):
            original = page['items'][index]
            path = base + '/items/' + original['id']
            self.call('kk_responsible', 'POST', path + '/review', status='409 Conflict',
                      decision='approve', expected_token=original['expected_token'])
            edited, _ = self.call('kk_responsible', 'PUT', path,
                                  expected_token=original['expected_token'],
                                  edited_payload=self.item(code, external))
            self.assertEqual((edited['status'], edited['validation_errors']), ('pending', []))
            self.assertEqual(self.row('SELECT payload->>\'external_id\' FROM question_import_items WHERE id=%s',
                                      (original['id'],))[0], 'repeated')
            page['items'][index] = edited
        primitive = page['items'][-1]
        path = base + '/items/' + primitive['id']
        self.call('kk_responsible', 'POST', path + '/review', status='409 Conflict',
                  decision='approve', expected_token=primitive['expected_token'])
        repaired, _ = self.call('kk_responsible', 'PUT', path, expected_token=primitive['expected_token'],
                                edited_payload=self.item(code, 'primitive-repaired'))
        self.assertEqual(self.row('SELECT payload FROM question_import_items WHERE id=%s', (primitive['id'],))[0], 42)
        approved, _ = self.call('kk_responsible', 'POST', path + '/review', decision='approve',
                                expected_token=repaired['expected_token'])
        qid = approved['question_id']
        detail, _ = self.call('kk_responsible', 'GET', '/api/testing/questions/' + qid)
        self.assertEqual((detail['import_id'], detail['import_item_id'], detail['bank_department_id']),
                         (iid, primitive['id'], str(self.dept)))
        self.assertEqual(sum(bool(o['is_correct']) for o in detail['options']), 1)
        metadata = self.row('''SELECT bank_department_id,import_item_id,moderation_status,created_by,reviewed_by
            FROM questions WHERE id=%s''', (qid,))
        self.assertEqual(tuple(map(str, metadata)),
                         (str(self.dept), primitive['id'], 'approved',
                          str(self.users['kk_responsible'][0]), str(self.users['kk_responsible'][0])))
        keys = self.row('SELECT answer_key_snapshot FROM question_revisions WHERE question_id=%s AND version=1', (qid,))[0]
        correct = self.row('SELECT id FROM answer_options WHERE question_id=%s AND is_correct', (qid,))[0]
        self.assertEqual(keys, [str(correct)])
        self.assertEqual(self.row('SELECT count(*) FROM answer_options WHERE question_id=%s', (qid,))[0], 2)
        self.assertEqual(self.call('kk_responsible', 'GET', base)[0]['status'], 'validated')
        self.call('kk_responsible', 'POST', path + '/review', status='409 Conflict',
                  decision='approve', expected_token=repaired['expected_token'])
        # Review all remaining entries: only then may the import become processed.
        for offset in (0, 50, 100, 150):
            listing, _ = self.call('kk_responsible', 'GET', base + f'?limit=50&offset={offset}')
            for entry in listing['items']:
                if entry['status'] in ('pending', 'invalid'):
                    self.call('kk_responsible', 'POST', base + '/items/' + entry['id'] + '/review',
                              decision='reject', reason='Reviewed', expected_token=entry['expected_token'])
        summary, _ = self.call('kk_responsible', 'GET', base)
        self.assertEqual((summary['status'], summary['approved'], summary['rejected'], summary['invalid']),
                         ('processed', 1, 199, 0))

    def test_one_primitive_and_malformed_numeric_and_size_guards_real_wsgi(self):
        self.seed()
        code = self.row('SELECT code FROM competencies WHERE id=%s', (self.comps[0],))[0]
        _, auth_token, csrf = self.users['kk_responsible']
        valid = self.item(code, 'single')
        for invalid in ('[1e309]', '[{"external_id":1e309}]'):
            self.call('kk_responsible', 'POST', '/api/testing/imports', status='400 Bad Request',
                      filename='bad.json', json_text=invalid)
        result, _ = self.call('kk_responsible', 'POST', '/api/testing/imports',
                              filename='primitive.json', json_text='[false]')
        base = '/api/testing/imports/' + result['id']
        primitive = self.call('kk_responsible', 'GET', base)[0]['items'][0]
        self.assertIs(primitive['payload'], False)
        self.assertEqual(primitive['status'], 'invalid')
        path = base + '/items/' + primitive['id']
        class Unreadable:
            def read(self, *args):
                raise AssertionError('Oversized body read')
        for method, url, size in (('POST', '/api/testing/imports', 1024 * 1024 + 1),
                                   ('POST', '/api/testing/imports/from-generated', 512 * 1024 + 1),
                                   ('PUT', path, 512 * 1024 + 1),
                                   ('POST', path + '/review', 512 * 1024 + 1)):
            env = dict(REQUEST_METHOD=method, PATH_INFO=url, CONTENT_LENGTH=str(size),
                       CONTENT_TYPE='application/json', **{'wsgi.input': Unreadable(),
                       'HTTP_COOKIE': 'sid=' + auth_token, 'REMOTE_ADDR': '127.0.0.1',
                       'wsgi.url_scheme': 'https'})
            out = []
            response = b''.join(self.application(env, lambda status, headers: out.append(status)))
            self.assertEqual(out[0], '413 Payload Too Large')
            self.assertIn(b'error', response)
        self.assertEqual(self.row('SELECT status FROM question_import_items WHERE id=%s', (primitive['id'],))[0], 'invalid')
        self.assertEqual(self.row('SELECT count(*) FROM questions WHERE import_item_id=%s', (primitive['id'],))[0], 0)
        raw = ('{"csrf":' + json.dumps(csrf) + ',"expected_token":' +
               json.dumps(primitive['expected_token']) + ',"edited_payload":{"x":1e309}}').encode()
        env = dict(REQUEST_METHOD='PUT', PATH_INFO=path, CONTENT_LENGTH=str(len(raw)),
                   CONTENT_TYPE='application/json', **{'wsgi.input': io.BytesIO(raw),
                   'HTTP_COOKIE': 'sid=' + auth_token, 'REMOTE_ADDR': '127.0.0.1',
                   'wsgi.url_scheme': 'https'})
        out = []
        self.assertIn(b'error', b''.join(self.application(env, lambda status, headers: out.append(status))))
        self.assertEqual(out[0], '400 Bad Request')
        self.assertEqual(self.row('SELECT edited_payload FROM question_import_items WHERE id=%s', (primitive['id'],))[0], None)
        self.call('kk_responsible', 'PUT', path, status='413 Payload Too Large',
                  expected_token=primitive['expected_token'],
                  edited_payload={'external_id': 'big', 'question': 'Я' * 17000})
        self.assertIsNone(self.row('SELECT edited_payload FROM question_import_items WHERE id=%s',
                                   (primitive['id'],))[0])
        self.assertEqual(self.row('SELECT count(*) FROM question_imports')[0], 1)
        self.assertEqual(valid['options'][0]['is_correct'], True)
