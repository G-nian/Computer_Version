"""Bundle re-verification helpers stay path-free and fail loudly."""
import hashlib
import tempfile
import unittest

try:
    import numpy  # noqa: F401
    import torch  # noqa: F401
except ModuleNotFoundError as error:
    raise unittest.SkipTest(
        f'v2 training deps missing ({error.name}): install vision/training/v2/requirements.txt in a separate env')

from pathlib import Path
from .verify_package import metrics, sha, verify


class VerifyTests(unittest.TestCase):
    def test_metrics_on_known_confusion(self):
        r = metrics(['neutral', 'anger'], ['neutral', 'fear'])
        self.assertEqual(r['n'], 2)
        self.assertAlmostEqual(r['accuracy'], 0.5)
        self.assertAlmostEqual(r['macro_f1'], 0.5)

    def test_sha_matches_hashlib(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'x.bin'
            path.write_bytes(b'crema')
            self.assertEqual(sha(path), hashlib.sha256(b'crema').hexdigest())

    def test_missing_package_refused_before_any_model_load(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(FileNotFoundError):
                verify(Path(folder) / 'not-a-package')


if __name__ == '__main__':
    unittest.main()
