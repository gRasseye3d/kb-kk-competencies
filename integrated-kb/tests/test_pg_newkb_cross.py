"""PDF/video/competency regression tests: NEW guarded kb_it_* DB only."""
import json
import secrets
import unittest
import test_pg_testing_integration as integration


@unittest.skipUnless(integration.os.environ.get('DATABASE_URL'), 'Requires a new kb_it_* database')
class NewKbCrossIntegration(unittest.TestCase):
    setUpClass = classmethod(integration.PublishedTestApiIntegration.setUpClass.__func__)
    setUp = integration.PublishedTestApiIntegration.setUp
    _rollback_and_close = integration.PublishedTestApiIntegration._rollback_and_close
    row = integration.PublishedTestApiIntegration.row
    api = integration.PublishedTestApiIntegration.api
    seed = integration.PublishedTestApiIntegration.seed
    call = integration.PublishedTestApiIntegration.call

    def fixtures(self):
        self.seed()
        uid = self.users['admin'][0]
        sid = self.row('INSERT INTO spaces(space_key,name,owner_id) VALUES(%s,%s,%s) RETURNING id',
                       ('cross_' + secrets.token_hex(5), 'Cross regression', uid))[0]
        pdf = self.row('''INSERT INTO pdf_uploads(uploaded_by,filename,storage_name,byte_size,checksum_sha256)
            VALUES(%s,'fixture.pdf',%s,12,%s) RETURNING id''',
                       (uid, secrets.token_hex(16) + '.pdf', 'a' * 64))[0]
        video = self.row('''INSERT INTO video_uploads(uploaded_by,filename,storage_name,media_type,byte_size)
            VALUES(%s,'fixture.mp4',%s,'video/mp4',12) RETURNING id''',
                         (uid, secrets.token_hex(16) + '.mp4'))[0]
        html = f'<div data-pdf-id="{pdf}"></div><video src="/api/videos/{video}" controls></video>'
        return sid, pdf, video, html

    def create(self, sid, html, **extra):
        result, _ = self.call('admin', 'POST', '/api/pages', space_id=str(sid),
            title='PDF and video', content=html, competency_id=str(self.comps[0]), **extra)
        return result['id']

    def test_create_update_restore_preserve_pdf_video_and_competency(self):
        sid, pdf, video, html = self.fixtures()
        pid = self.create(sid, html, additional_competency_ids=[str(self.comps[1])])
        rid, original = self.row('SELECT id,content FROM page_revisions WHERE page_id=%s AND version=1', (pid,))
        for table, mid in [('pdf_uploads', pdf), ('video_uploads', video)]:
            self.assertEqual(str(self.row(f'SELECT page_id FROM {table} WHERE id=%s', (mid,))[0]), pid)
        self.call('admin', 'PUT', '/api/pages/' + pid, content='<p>Changed</p>', competency_id=None,
                  additional_competency_ids=[], expected_version=1)
        self.call('admin', 'POST', f'/api/pages/{pid}/restore/{rid}')
        content, comp = self.row('SELECT content,competency_id FROM page_revisions WHERE page_id=%s AND version=3', (pid,))
        self.assertEqual(str(comp), str(self.comps[0]))
        self.assertEqual(content['competency']['id'], str(self.comps[0]))
        self.assertEqual(content['additional_competencies'], original['additional_competencies'])
        self.assertIn(f'data-pdf-id="{pdf}"', content['html'])
        self.assertIn(f'/api/videos/{video}', content['html'])
        self.call('admin', 'PUT', '/api/pages/' + pid, content=html)
        self.assertEqual(self.row('SELECT current_version FROM pages WHERE id=%s', (pid,))[0], 4)

    def test_foreign_pdf_rolls_back_page_revision_video_binding_and_audit(self):
        sid, pdf, video, html = self.fixtures()
        self.row('UPDATE pdf_uploads SET uploaded_by=%s WHERE id=%s RETURNING id',
                 (self.users['employee'][0], pdf))
        before = [self.row(f'SELECT count(*) FROM {t}')[0] for t in ('pages','page_revisions','audit_log')]
        self.call('admin', 'POST', '/api/pages', status='403 Forbidden',
                  space_id=str(sid), title='Must roll back', content=html, competency_id=str(self.comps[0]),
                  additional_competency_ids=[str(self.comps[1])])
        after = [self.row(f'SELECT count(*) FROM {t}')[0] for t in ('pages','page_revisions','audit_log')]
        self.assertEqual(before, after)
        self.assertIsNone(self.row('SELECT page_id FROM video_uploads WHERE id=%s', (video,))[0])
        self.assertIsNone(self.row('SELECT page_id FROM pdf_uploads WHERE id=%s', (pdf,))[0])

    def test_import_type_roles_and_revision_checks_then_restore_old_materials(self):
        sid, old_pdf, video, html = self.fixtures()
        uid = self.users['admin'][0]
        kind = self.row("SELECT id FROM article_types WHERE code='instruction'")[0]
        pdf = self.row('''INSERT INTO pdf_uploads(uploaded_by,filename,storage_name,byte_size,checksum_sha256)
            VALUES(%s,'imported.pdf',%s,12,%s) RETURNING id''',
                       (uid, secrets.token_hex(16) + '.pdf', 'b' * 64))[0]
        marker = f'<div data-pdf-id="{pdf}"></div>'
        iid = self.row('''INSERT INTO pdf_imports(pdf_id,space_id,status,revision,title,preview_html,page_count,finished_at)
            VALUES(%s,%s,'ready',3,'Imported',%s,1,now()) RETURNING id''', (pdf, sid, marker))[0]
        image = self.row('''INSERT INTO pdf_import_images(import_id,source_filename,storage_name,
            width,height,byte_size,checksum_sha256) VALUES(%s,%s,%s,2,2,12,%s) RETURNING id''',
                         (iid, secrets.token_hex(32) + '.png', secrets.token_hex(16) + '.png', 'c' * 64))[0]
        body = marker + f'<img src="/api/pdf-images/{image}" alt="Фигура">'
        self.row('UPDATE pdf_imports SET preview_html=%s WHERE id=%s RETURNING id', (body, iid))
        pid = self.create(sid, html)
        endpoint = f'/api/pages/{pid}'
        payload = dict(title='New typed article', content=html + body, article_type_id=str(kind),
                       additional_competency_ids=[str(self.comps[1])])

        self.call('admin', 'PUT', endpoint, title='Newer tab')
        protected_counts = [self.row(f'SELECT count(*) FROM {table}')[0]
                            for table in ('page_revisions', 'pdf_uploads', 'pdf_import_images', 'audit_log')]
        stale, _ = self.call('admin', 'PUT', endpoint, status='409 Conflict', expected_version=1,
                             pdf_import_revisions={str(iid): 3}, title='Stale tab', content=html + body)
        self.assertEqual(stale['code'], 'article_revision_conflict')
        self.assertEqual([self.row(f'SELECT count(*) FROM {table}')[0]
                          for table in ('page_revisions', 'pdf_uploads', 'pdf_import_images', 'audit_log')],
                         protected_counts)
        self.row('UPDATE pdf_imports SET preview_html=%s WHERE id=%s RETURNING id', (marker, iid))
        stale_pdf, _ = self.call('admin', 'PUT', endpoint, status='409 Conflict', expected_version=2,
                                 pdf_import_revisions={str(iid): 2}, **payload)
        self.assertEqual(stale_pdf['code'], 'pdf_import_conflict')
        alien, _ = self.call('admin', 'PUT', endpoint, status='403 Forbidden', expected_version=2,
                             pdf_import_revisions={str(iid): 3}, **payload)
        self.assertNotIn('code', alien)
        self.assertEqual(self.row('SELECT title,current_version FROM pages WHERE id=%s', (pid,)), ('Newer tab', 2))
        self.assertEqual(self.row('SELECT status,revision FROM pdf_imports WHERE id=%s', (iid,)), ('ready', 3))
        self.assertIsNone(self.row('SELECT page_id FROM pdf_uploads WHERE id=%s', (pdf,))[0])

        self.row('UPDATE pdf_imports SET preview_html=%s WHERE id=%s RETURNING id', (body, iid))
        saved, _ = self.call('admin', 'PUT', endpoint, expected_version=2,
                             pdf_import_revisions={str(iid): 3}, **payload)
        self.assertEqual(saved, {'ok': True, 'current_version': 3})
        self.assertEqual(self.row('SELECT status,revision FROM pdf_imports WHERE id=%s', (iid,)), ('saved', 4))
        rid, old = self.row('SELECT id,content FROM page_revisions WHERE page_id=%s AND version=3', (pid,))
        self.call('admin', 'PUT', endpoint, expected_version=3, content='<p>Not restored yet</p>',
                  additional_competency_ids=[], article_type_id=None)
        self.call('admin', 'POST', f'{endpoint}/restore/{rid}')
        result, _ = self.call('admin', 'GET', endpoint)
        self.assertEqual(result['current_version'], 5)
        self.assertEqual(result['article_type_id'], str(kind))
        self.assertEqual(result['competency_id'], str(self.comps[0]))
        self.assertEqual(result['additional_competencies'], old['additional_competencies'])
        for material in (f'data-pdf-id="{old_pdf}"', f'data-pdf-id="{pdf}"', f'/api/pdf-images/{image}', f'/api/videos/{video}'):
            self.assertIn(material, result['content'])
        self.assertEqual(self.row('SELECT content FROM page_revisions WHERE id=%s', (rid,))[0], old)

    def test_pdf_only_submit_and_invalid_parent(self):
        sid, pdf, _, _ = self.fixtures()
        html = f'<div data-pdf-id="{pdf}"></div>'
        before = self.row('SELECT count(*) FROM pages')[0]
        self.call('admin', 'POST', '/api/pages', status='403 Forbidden',
                  space_id=str(sid), title='Invalid parent', content=html, parent_id='not-a-uuid')
        self.assertEqual(self.row('SELECT count(*) FROM pages')[0], before)
        pid = self.create(sid, html)
        submitted, _ = self.call('admin', 'POST', '/api/moderation/submit/' + pid)
        self.assertTrue(submitted['request_id'])
        self.assertEqual(self.row('SELECT status FROM pages WHERE id=%s', (pid,))[0], 'pending_review')
