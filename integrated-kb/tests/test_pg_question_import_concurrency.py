"""Separate empty kb_it_* database: real two-backend stage-3 approval race."""
import os
import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import test_pg_testing_integration as integration
import test_pg_testing_concurrency as concurrency
import test_pg_question_imports as imports_pg


@unittest.skipUnless(os.environ.get('DATABASE_URL') and os.environ.get('KB_IT_CONCURRENCY') == '1',
                     'Requires a separate new kb_it_* database and KB_IT_CONCURRENCY=1')
class ImportApprovalRacePGTests(unittest.TestCase):
    setUpClass = classmethod(integration.PublishedTestApiIntegration.setUpClass.__func__)
    row = concurrency.RealConnectionConcurrencyTests.row
    seed = concurrency.RealConnectionConcurrencyTests.seed
    call = concurrency.RealConnectionConcurrencyTests.call
    api = concurrency.RealConnectionConcurrencyTests.api
    request = concurrency.RealConnectionConcurrencyTests.request
    competency_snapshot = imports_pg.QuestionImportPGTests.competency_snapshot
    published_source = imports_pg.QuestionImportPGTests.published_source
    test_import_double_approval_independent_connections = concurrency.RealConnectionConcurrencyTests.import_double_approval_independent_connections

    def test_role_edit_and_real_generation_take_department_before_source_page(self):
        from app.handlers import question_imports

        self.conn = integration.psycopg2.connect(self.dsn)
        self.addCleanup(self.conn.close)
        observer = integration.psycopg2.connect(self.dsn)
        self.addCleanup(observer.close)
        observer.autocommit = True
        reply = json.dumps({'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}).encode()
        original = question_imports.generation_source

        for paused_call in (1, 2):
            with self.subTest(paused_call=paused_call):
                self.seed()
                pid, rid, _ = self.published_source()
                self.conn.commit()
                reached = threading.Event()
                proceed = threading.Event()
                http_called = threading.Event()
                http_reply = threading.Event()
                phase_calls, stub_requests = [], []

                def pause_after_department(conn, *args):
                    phase_calls.append(conn.get_backend_pid())
                    if len(phase_calls) == paused_call:
                        reached.set()
                        if not proceed.wait(12):
                            raise AssertionError('Coordinator did not let generation lock the page')
                    return original(conn, *args)

                class Stub(BaseHTTPRequestHandler):
                    def do_POST(self):
                        stub_requests.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                        http_called.set()
                        if not http_reply.wait(12):
                            self.send_error(504)
                            return
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Length', str(len(reply)))
                        self.end_headers()
                        self.wfile.write(reply)

                    def log_message(self, *args):
                        pass

                server = ThreadingHTTPServer(('127.0.0.1', 0), Stub)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                pool = ThreadPoolExecutor(max_workers=2)
                if paused_call == 2:
                    http_reply.set()
                try:
                    with (patch.dict(os.environ, {'KB_LLM_BASE_URL': f'http://127.0.0.1:{server.server_port}'}),
                          patch.object(question_imports, 'generation_source', side_effect=pause_after_department)):
                        generated = pool.submit(self.request, 'kk_responsible', 'POST', '/api/testing/imports/generate',
                                                dict(source_page_id=pid, source_revision_id=rid, settings={'questions_count': 1}))
                        self.assertTrue(reached.wait(10))
                        writer = pool.submit(self.request, 'admin', 'PUT', f'/api/pages/{pid}',
                                             dict(title='Concurrent role edit', expected_version=1,
                                                  additional_competency_ids=[str(self.comps[1])]))
                        deadline = time.monotonic() + 8
                        while time.monotonic() < deadline:
                            with observer.cursor() as cur:
                                cur.execute('''SELECT pid FROM pg_stat_activity
                                    WHERE datname=current_database() AND state='active' AND wait_event_type='Lock'
                                      AND query LIKE %s AND %s=ANY(pg_blocking_pids(pid))''',
                                    (f'%FROM departments WHERE id=%{self.dept}%', phase_calls[-1]))
                                if cur.fetchone():
                                    break
                            time.sleep(0.02)
                        else:
                            self.fail('Writer did not reach the real department lock behind generation')

                        # Old page→department order deadlocks as soon as the
                        # paused transaction tries to lock its source page.
                        proceed.set()
                        self.assertTrue(http_called.wait(8))
                        saved, save_body, _ = writer.result(timeout=12)
                        self.assertEqual((saved, save_body), ('200 OK', {'ok': True, 'current_version': 2}))
                        http_reply.set()
                        status, body, _ = generated.result(timeout=12)
                    if paused_call == 1:  # Writes during HTTP make the source stale on recheck.
                        self.assertEqual((status, body), ('409 Conflict', {'error': 'Selected source page unavailable'}))
                    else:  # The second source check and import commit precede the writer.
                        self.assertEqual(status, '200 OK', body)
                        self.assertEqual(body['total'], 1)
                    self.assertEqual(self.row('SELECT count(*) FROM question_imports WHERE department_id=%s', (self.dept,))[0],
                                     int(paused_call == 2))
                    self.assertEqual(stub_requests, [('/questions/generate', {
                        'page_ids': [pid], 'questions_count': 1, 'answers_count': 4, 'topics': []
                    })])
                    self.assertEqual(self.row('SELECT current_version FROM pages WHERE id=%s', (pid,))[0], 2)
                finally:
                    proceed.set()
                    http_reply.set()
                    pool.shutdown(wait=True)
                    server.shutdown()
                    server.server_close()
                    thread.join(2)

    def test_generation_profile_switch_and_source_changes_use_independent_commits_without_network_locks(self):
        from app import llm_client
        self.conn = integration.psycopg2.connect(self.dsn)
        self.addCleanup(self.conn.close)
        response = {'questions': [{'question': 'Q', 'options': ['A', 'B'], 'correct_answer': 0}]}
        generated = llm_client.GeneratedResponse(response, json.dumps(response), 'http://llm.invalid' + llm_client.PATH)
        for kind in ('profile', 'profile_switch', 'code', 'snapshot'):
            with self.subTest(change=kind):
                self.seed()
                pid, rid, _ = self.published_source()
                self.conn.commit()
                self.conn.autocommit = True
                mutator = integration.psycopg2.connect(self.dsn)
                try:
                    def network(body):
                        self.assertEqual(body['page_ids'], [pid])
                        self.assertEqual(body['topics'], [])
                        with mutator.cursor() as cur:
                            # Any application lock retained across HTTP makes
                            # these independently committed changes time out.
                            cur.execute("SET LOCAL lock_timeout='2s'")
                            if kind in ('profile', 'profile_switch'):
                                cur.execute('UPDATE competency_profiles SET is_active=FALSE WHERE department_id=%s', (self.dept,))
                                if kind == 'profile_switch':
                                    cur.execute('''INSERT INTO competency_profiles(department_id,name,status,is_active,version,
                                        prepared_by,approved_by,approved_at)
                                        VALUES(%s,'Replacement','approved',TRUE,2,%s,%s,now()) RETURNING id''',
                                        (self.dept, self.users['kk_responsible'][0], self.users['manager'][0]))
                                    profile = cur.fetchone()[0]
                                    cur.execute('INSERT INTO profile_competencies(profile_id,competency_id,target_level) VALUES(%s,%s,2)',
                                                (profile, self.comps[0]))
                            elif kind == 'code':
                                cur.execute("UPDATE competencies SET code=code||'_new' WHERE id=%s", (self.comps[0],))
                            else:
                                cur.execute('''UPDATE page_revisions SET content=jsonb_set(content,'{competency,name}',
                                    '"Changed snapshot"'::jsonb) WHERE id=%s''', (rid,))
                        mutator.commit()
                        return generated

                    with patch.object(llm_client, 'generate', side_effect=network) as network_call:
                        self.call('kk_responsible', 'POST', '/api/testing/imports/generate', status='409 Conflict',
                                  source_page_id=pid, source_revision_id=rid, settings={})
                    network_call.assert_called_once()
                    self.assertEqual(self.row('SELECT count(*) FROM question_imports WHERE department_id=%s', (self.dept,))[0], 0)
                    self.assertEqual(self.row('SELECT count(*) FROM questions WHERE bank_department_id=%s', (self.dept,))[0], 0)
                finally:
                    mutator.rollback()
                    mutator.close()
