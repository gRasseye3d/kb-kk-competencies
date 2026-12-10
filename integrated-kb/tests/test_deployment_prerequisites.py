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

    def test_nonroot_video_mount_setup_and_hls_scope_are_documented(self):
        readme = (ROOT / 'README.md').read_text()
        self.assertIn('chown 10001:10001 /srv/kb/uploads/videos', readme)
        self.assertIn('chmod 755 /srv/kb/uploads/videos', readme)
        self.assertIn('FFmpeg/worker в стек не входят', readme)
        self.assertIn('./uploads/hls:/srv/kb/uploads/hls:ro', (ROOT / 'compose.yaml').read_text())


if __name__ == '__main__':
    unittest.main()
