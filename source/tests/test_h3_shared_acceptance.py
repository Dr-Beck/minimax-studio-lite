import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import h3_terms


class SharedTermsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.local = self.root / 'one'
        self.other = self.root / 'two'
        sharing = patch.object(h3_terms, 'shared_acceptance_path', side_effect=self.shared_path)
        sharing.start()
        self.addCleanup(sharing.stop)
        self.account = 'alice'

    def shared_path(self):
        return self.root / self.account / (h3_terms.VERSION + '.json')

    def test_explicit_acceptance_reaches_another_installation_of_same_version_and_user(self):
        self.assertFalse(h3_terms.accepted(self.other))
        h3_terms.accept(self.local, {'accept': True, 'version': h3_terms.VERSION})
        self.assertTrue(h3_terms.accepted(self.other))
        self.assertFalse(h3_terms.acceptance_path(self.other).exists())
        with patch.object(h3_terms, 'VERSION', 'new-test-version'):
            self.assertFalse(h3_terms.accepted(self.local))
            self.assertFalse(h3_terms.accepted(self.other))
        self.account = 'bob'
        self.assertFalse(h3_terms.accepted(self.other))

    def test_loading_old_installation_preserves_its_current_acceptance(self):
        old = h3_terms.acceptance_path(self.local)
        old.parent.mkdir(parents=True)
        old.write_text(h3_terms.VERSION, encoding='utf-8')
        self.assertFalse(h3_terms.accepted(self.other))
        self.assertTrue(h3_terms.status(self.local)['accepted'])
        self.assertTrue(h3_terms.accepted(self.other))

    def test_unavailable_profile_keeps_local_acceptance(self):
        with patch.object(h3_terms, 'atomic_json', side_effect=PermissionError):
            self.assertTrue(h3_terms.accept(self.local, {'accept': True, 'version': h3_terms.VERSION})['accepted'])
        self.assertFalse(h3_terms.accepted(self.other))
