import tempfile
import unittest
from pathlib import Path

from studio import data_cleanup, h3_terms
from studio.storage import atomic_json


class TermsCleanupTests(unittest.TestCase):
    def test_new_and_old_cleanup_snapshots_preserve_explicit_acceptance(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            h3_terms.accept(root, {'accept': True, 'version': h3_terms.VERSION})
            agreement = h3_terms.acceptance_path(root)
            project = root / 'data/projects/test/project.json'
            project.parent.mkdir(parents=True)
            project.write_text('{}', encoding='utf-8')
            self.assertNotIn(agreement, data_cleanup.roots(root))
            for attempt in range(2):
                # Simulate a snapshot made by the older release, including the marker.
                files = [[p.relative_to(root).as_posix(), data_cleanup._identity(p)]
                         for p in (agreement, project) if p.exists()]
                atomic_json(root / data_cleanup.MARKER, {'confirmed': True, 'schema': 'snapshot-v1',
                            'files': files, 'directories': []})
                self.assertTrue(data_cleanup.run_pending(root)['completed'])
                self.assertTrue(h3_terms.accepted(root))
                self.assertFalse(project.exists())
            agreement.write_text('different-version', encoding='utf-8')
            self.assertFalse(h3_terms.accepted(root))


if __name__ == '__main__':
    unittest.main()
