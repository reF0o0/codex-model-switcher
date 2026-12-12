from io import BytesIO
from pathlib import Path
import hashlib
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).parents[1] / 'src'))
from switcher import updates


class UpdateTests(unittest.TestCase):
    def test_only_newer_stable_releases_are_offered(self):
        for current, tag, newer in [
            ('1.9.0', 'v1.10.0', True), ('1.10.0', 'v1.10.0', False), ('1.10.0', 'v1.8.1', False)
        ]:
            with self.subTest(tag=tag), patch.object(updates, 'fetch', return_value=updates.RELEASES + '/tag/' + tag):
                self.assertEqual(updates.check_update(current)['newer'], newer)
        for tag in ['v1.11.0-beta.1', 'local-build-archive-2026-11-17', 'v1.2.3/extra']:
            with patch.object(updates, 'fetch', return_value=updates.RELEASES + '/tag/' + tag):
                with self.assertRaises(ValueError):
                    updates.check_update('1.9.0')

    def test_published_checksum_is_bound_to_the_archive(self):
        data = b'zip'
        checksum = hashlib.sha256(data).hexdigest().encode() + b'  Codex-Model-Switcher-v1.10.0.zip\n'
        with patch.object(updates, 'fetch', side_effect=[checksum, data]):
            self.assertEqual(updates.download('1.10.0'), data)
        with patch.object(updates, 'fetch', side_effect=[checksum, b'changed']):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                updates.download('1.10.0')
        with patch.object(updates, 'fetch', return_value=checksum):
            with self.assertRaises(ValueError):
                updates.download('1.10.1')

    def test_paths_and_links_stay_out_of_the_install(self):
        for path, mode in [('other.app/file', 0o100644), (updates.APP_NAME + '/../escape', 0o100644),
                           (updates.APP_NAME + '/link', 0o120777)]:
            with self.subTest(path=path), tempfile.TemporaryDirectory() as temp:
                data = BytesIO()
                with zipfile.ZipFile(data, 'w') as archive:
                    entry = zipfile.ZipInfo(path)
                    entry.external_attr = mode << 16
                    archive.writestr(entry, b'file')
                with self.assertRaises(ValueError):
                    updates.extract_archive(data.getvalue(), Path(temp))
                self.assertEqual(list(Path(temp).iterdir()), [])

    def test_reject_downgrade_before_staging(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(updates, 'bundle_version', return_value='1.10.0'):
            folder = Path(temp)
            with self.assertRaises(ValueError):
                updates.install_archive(folder / updates.APP_NAME, '1.9.0', b'', folder)
            self.assertEqual(list(folder.iterdir()), [])

    def test_signature_failure_or_post_install_failure(self):
        requirement = f'identifier "{updates.BUNDLE_ID}" and certificate leaf = H"' + 'a' * 40 + '"'
        for fail_before_swap in (True, False):
            with self.subTest(before=fail_before_swap), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                target = folder / updates.APP_NAME
                candidate = folder / 'backup' / updates.APP_NAME
                checks = [ValueError('invalid')] if fail_before_swap else [None, ValueError('invalid')]
                with patch.object(updates, 'bundle_version', return_value='1.9.0'), \
                     patch.object(updates, 'requirement_for', return_value=requirement), \
                     patch.object(updates, 'extract_archive', return_value=candidate), \
                     patch.object(updates, 'verify_bundle', side_effect=checks), \
                     patch.object(updates, 'exchange_apps') as swap:
                    with self.assertRaisesRegex(ValueError, 'invalid'):
                        updates.install_archive(target, '1.10.0', b'', folder)
                    if fail_before_swap:
                        swap.assert_not_called()
                    else:
                        self.assertEqual([call.args for call in swap.call_args_list], [(target, candidate)] * 2)
