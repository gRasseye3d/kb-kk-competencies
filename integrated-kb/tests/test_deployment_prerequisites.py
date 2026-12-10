"""Offline regression checks for explicitly documented root-stack prerequisites."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DeploymentPrerequisiteTests(unittest.TestCase):
    def test_image_has_explicit_runtime_only_context_and_no_bootstrap(self):
        allowlist = (ROOT / 'deploy/poc/Dockerfile.dockerignore').read_text().splitlines()
        self.assertIn('!app/**', allowlist)
        self.assertNotIn('!tests/**', allowlist)
        self.assertIn('!deploy/create_admin.py', allowlist)
        self.assertNotIn('!deploy/**', allowlist)
        dockerfile = (ROOT / 'deploy/poc/Dockerfile').read_text()
        self.assertIn('COPY app ./app', dockerfile)
        self.assertIn('"app.wsgi:application"', dockerfile)
        self.assertNotIn('bootstrap.py', dockerfile)
        self.assertNotIn('seed.py', dockerfile)
        self.assertEqual([x for x in dockerfile.splitlines() if x.startswith('COPY deploy/')],
                         ['COPY deploy/create_admin.py ./deploy/create_admin.py'])

    def test_both_compose_readmes_prepare_new_nonroot_media_before_start(self):
        for directory, host_media, start in (
                (ROOT, './uploads', 'docker compose up -d --build'),
                (ROOT / 'deploy/poc', './deploy/poc/uploads', 'sh deploy/poc/local.sh prepare')):
            with self.subTest(readme=directory / 'README.md'):
                readme = (directory / 'README.md').read_text()
                setup = readme.split(start, 1)[0]
                self.assertIn(start, readme)
                self.assertIn(f'media_root={host_media}', setup)
                guard = 'mkdir -m 0755 -- "$media_root" ||'
                writable = 'install -d -m 0700 -o 10001 -g 10001 --'
                self.assertIn(guard, setup)
                self.assertIn(writable, setup)
                self.assertLess(setup.index(guard), setup.index(writable))
                self.assertIn('"$media_root/pdfs" "$media_root/pdf-images" "$media_root/videos"', setup)
                self.assertIn('install -d -m 0750 -o 0 -g 10001 -- "$media_root/hls"', setup)
                self.assertIn('userns-remap', setup)
                self.assertIn('./uploads/hls:/srv/kb/uploads/hls:ro', (directory / 'compose.yaml').read_text())


if __name__ == '__main__':
    unittest.main()
