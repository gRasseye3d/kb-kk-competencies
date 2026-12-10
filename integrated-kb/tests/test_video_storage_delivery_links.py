import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app import video_storage_io as io
from app.video_storage import StorageError, StorageRoot
from app.video_storage_registry import StorageLocation


class DeliveryLinkTests(unittest.TestCase):
    def test_video_and_hls_reject_hardlinks_in_legacy_and_managed_roots(self):
        for root_class in ('legacy', 'managed'):
            for kind, hls_file in (('video', None), ('hls', 'index.m3u8'), ('hls', 'segment_00001.ts')):
                with self.subTest(root=root_class, kind=kind, hls_file=hls_file), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    key = f'{root_class}_{kind}'
                    if root_class == 'managed':
                        (root / '.kb-storage-id').write_text('a' * 64)
                    stem = uuid4().hex
                    video = {'media_type': 'video/mp4', 'storage_name': stem + '.mp4', 'byte_size': 3,
                             f'{kind}_storage_id': 1}
                    if kind == 'hls':
                        (root / stem).mkdir()
                        target = root / stem / hls_file
                        resolve = lambda: io.hls_uri(video, hls_file)
                    else:
                        target = root / video['storage_name']
                        resolve = lambda: io.original_uri(video)
                    target.write_bytes(b'abc')
                    loc = StorageLocation('location', kind, StorageRoot(key, kind, root, False), '')
                    with patch.object(io, 'get_location', return_value=loc), \
                            patch.dict(os.environ, {f'KB_STORAGE_ID_{key.upper()}': 'a' * 64}):
                        self.assertTrue(resolve().startswith(io.ROUTES[key]))
                        os.link(target, root / 'second-name')
                        with self.assertRaisesRegex(StorageError, 'invalid_storage_file'):
                            resolve()
