import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch


PUBLISHER = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'publish-github-packages.py'))
BATCHES = PUBLISHER['batches']
PUBLISH = PUBLISHER['publish']


class GitHubPackagesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.manifest = root / 'manifest.json'
        relative = 'com/guicedee/service.api/2.6.0/service.api-2.6.0.pom'
        self.pom = root / 'boms' / relative
        self.pom.parent.mkdir(parents=True)
        self.pom.write_bytes(b'<project/>')
        self.manifest.write_text(json.dumps({'boms': {
            'components': [{'groupId': 'com.guicedee', 'artifactId': 'service.api',
                            'version': '2.6.0', 'packaging': 'pom'}],
            'files': [{'path': relative, 'sha256': hashlib.sha256(b'<project/>').hexdigest()}],
        }}), encoding='utf-8')

    def test_rejects_changed_release_bytes(self):
        self.pom.write_bytes(b'<changed/>')
        with self.assertRaisesRegex(ValueError, 'Release checksum mismatch'):
            list(BATCHES(self.manifest, '2.6.0'))

    def test_rejects_snapshots(self):
        with self.assertRaisesRegex(ValueError, 'Maven release version'):
            list(BATCHES(self.manifest, '2.6.0-SNAPSHOT'))

    def test_existing_component_is_not_redeployed(self):
        component = next(BATCHES(self.manifest, '2.6.0'))[1][0]
        with patch.dict(PUBLISH.__globals__, {'registry_opener': lambda _: None,
                                             'missing_files': lambda *_: []}):
            with patch('subprocess.run') as deploy:
                PUBLISH(component, Path('settings.xml'), False)
        deploy.assert_not_called()


if __name__ == '__main__':
    unittest.main()
