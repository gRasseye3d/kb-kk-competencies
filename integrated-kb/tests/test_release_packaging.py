"""Offline packaging checks: no dependencies, services, database or LLM calls."""
import json
from pathlib import Path
import re
import unittest


APP = Path(__file__).resolve().parents[1]


class ReleasePackagingTests(unittest.TestCase):
    def test_repository_application_entrypoint(self):
        self.assertEqual(APP.name, 'integrated-kb')
        self.assertTrue((APP.parent / 'docs').is_dir())
        self.assertIn('integrated-kb/', (APP.parent / 'README.md').read_text())

    def test_llm_is_opt_in_in_both_compose_entrypoints(self):
        for relative in ('compose.yaml', 'deploy/poc/compose.yaml'):
            with self.subTest(relative=relative):
                content = (APP / relative).read_text()
                app = content.split('  app:', 1)[1].split('  tls:', 1)[0]
                self.assertIn('KB_LLM_BASE_URL: ${KB_LLM_BASE_URL:-}', app)
        lines = (APP / '.env.example').read_text().splitlines()
        self.assertEqual([x for x in lines if x.startswith('KB_LLM_BASE_URL=')],
                         ['KB_LLM_BASE_URL='])

    def test_docker_context_and_copy_sources(self):
        self.assertIn('context: .', (APP / 'compose.yaml').read_text())
        poc = APP / 'deploy/poc'
        self.assertIn('context: ../..', (poc / 'compose.yaml').read_text())
        self.assertEqual((poc / '../..').resolve(), APP)
        for line in (poc / 'Dockerfile').read_text().splitlines():
            if line.startswith('COPY '):
                self.assertTrue((APP / line.split()[1]).exists(), line)

    def test_seedless_fresh_install_manifest(self):
        sql = APP / 'sql'
        manifest = json.loads((sql / 'fresh_install.json').read_text())
        self.assertEqual(manifest['excluded'], ['01_schema.sql', '02_seed.sql'])
        order = [manifest['base'], *manifest['migrations']]
        self.assertEqual(len(order), len(set(order)))
        self.assertNotIn('02_seed.sql', order)
        for name in order:
            self.assertTrue((sql / name).is_file(), name)
        self.assertEqual(order[-9:], ['09_pdf_uploads.sql', '10_question_imports.sql',
                                     '11_article_competency.sql', '12_pdf_imports.sql',
                                     '13_pdf_import_file_gc.sql',
            '14_tree_preferences.sql', '15_article_types.sql', '16_password_management.sql', '17_video_storage.sql'])

    def test_llm_endpoint_contract_is_documented(self):
        readme = (APP / 'README.md').read_text()
        self.assertIn('KB_LLM_BASE_URL', readme)
        self.assertIn('/questions/generate', readme)
        self.assertIn('Пустое значение', readme)

    def test_compose_empty_db_init_uses_canonical_order_and_required_reference_rows(self):
        manifest = json.loads((APP / 'sql/fresh_install.json').read_text())
        expected = [manifest['base'], *manifest['migrations']]
        for compose in (APP / 'compose.yaml', APP / 'deploy/poc/compose.yaml'):
            with self.subTest(compose=compose):
                matches = re.findall(r'^\s*-\s+(\S+\.sql):/docker-entrypoint-initdb\.d/(\S+\.sql):ro$',
                                     compose.read_text(), re.MULTILINE)
                self.assertEqual([(compose.parent / source).resolve() for source, _ in matches],
                                 [APP / 'sql' / name for name in expected])
                targets = [target for _, target in matches]
                self.assertEqual(targets, ['00_' + expected[0], *expected[1:]])
                self.assertEqual(targets, sorted(targets))
        self.assertIn('INSERT INTO public.article_types', (APP / 'sql/15_article_types.sql').read_text())
        storage = (APP / 'sql/17_video_storage.sql').read_text()
        self.assertIn('INSERT INTO public.video_storage_locations', storage)
        self.assertIn('INSERT INTO public.video_storage_settings', storage)

    def test_media_workers_and_docker_context_are_separated(self):
        for relative in ('compose.yaml', 'deploy/poc/compose.yaml'):
            with self.subTest(relative=relative):
                compose = (APP / relative).read_text()
                app, rest = compose.split('  app:', 1)[1].split('  pdf-worker:', 1)
                worker, tls = rest.split('  tls:', 1)
                self.assertIn('build: &app-build', app)
                self.assertIn('build: *app-build', worker)
                self.assertIn('app.pdf_import_runner', worker)
                self.assertNotIn('KB_LLM_BASE_URL', worker)
                self.assertIn('/srv/kb/uploads/pdf-images:ro', tls)
                self.assertNotIn('/srv/kb/uploads/pdf-images:ro', app + worker)
                self.assertNotIn('app.video_storage_worker', compose)
        dockerfile = (APP / 'deploy/poc/Dockerfile').read_text()
        self.assertEqual([x for x in dockerfile.splitlines() if x.startswith('COPY deploy/')],
                         ['COPY deploy/create_admin.py ./deploy/create_admin.py'])
        self.assertIn('COPY requirements-pdf-converter.txt', dockerfile)
        self.assertIn('tesseract-ocr-rus', dockerfile)
        self.assertEqual((APP / 'deploy/poc/Dockerfile.nginx.dockerignore').read_text().strip(), '**')

    def test_poc_and_root_use_same_guarded_bootstrap_without_sql_replay(self):
        helper = (APP / 'deploy/poc/local.sh').read_text()
        readme = (APP / 'README.md').read_text()
        for contents in (helper, readme):
            self.assertIn('run --rm --no-deps app python -m deploy.create_admin', contents)
        self.assertNotIn('deploy.poc.bootstrap', helper)
        self.assertIn('compose up -d --wait db', helper)
        self.assertIn('BEGIN READ ONLY; SELECT NOT EXISTS', helper)
        self.assertNotIn('< "$sql"', helper)
        self.assertNotIn('compose down', helper)

if __name__ == '__main__':
    unittest.main()
