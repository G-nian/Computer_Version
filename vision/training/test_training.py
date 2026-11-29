"""Run: python -m unittest vision.training.test_training -v"""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid

from PIL import Image
from .common import metrics, result, sha256
from .data import subject_split, validate
from .ferplus import choose_label, EMOTIONS
from .predict import predict

HERE = Path(__file__).parent

# 推理链路依赖 requirements-cv.txt 里的 torchvision；基础环境与 CI 只装
# requirements.txt，缺它时跳过这两条而不是让整个套件变红。
needs_torchvision = unittest.skipUnless(
    importlib.util.find_spec("torchvision") is not None,
    "需要 torchvision（pip install -r requirements-cv.txt）",
)


class ContractTests(unittest.TestCase):
    @needs_torchvision
    def test_fixture_matches_contract(self):
        self.assertEqual(predict(HERE / "manifest.json", HERE / "demo.png"), json.loads((HERE / "expected.json").read_text()))

    def test_cli_error_has_empty_stdout(self):
        run = subprocess.run([sys.executable, "-m", "vision.training.predict", "--manifest", str(HERE / "manifest.json"),
                              "--input", "does-not-exist.png"], capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "")
        self.assertIn("predict:", run.stderr)

    @needs_torchvision
    def test_cli_single_json(self):
        run = subprocess.run([sys.executable, "-m", "vision.training.predict", "--manifest", str(HERE / "manifest.json"),
                              "--input", str(HERE / "demo.png")], capture_output=True, text=True, check=True)
        self.assertEqual(len(run.stdout.strip().splitlines()), 1)
        self.assertEqual(json.loads(run.stdout)["status"], "unknown")

    def test_threshold_and_label_order(self):
        manifest = dict(model_version="test", label_version="v1", threshold=0.8, label_order=["a", "b"])
        self.assertEqual(result([0.2, 0.8], manifest)["labels"][0]["label_id"], "b")
        self.assertEqual(result([0.3, 0.7], manifest)["status"], "unknown")
        with self.assertRaises(ValueError):
            result([float("nan"), 0.5], manifest)

    def test_metrics_known_values(self):
        report = metrics(["a", "a", "b", "b"], ["a", "b", "b", "b"], ["a", "b"])
        self.assertEqual(report["confusion_matrix"], [[1, 1], [0, 2]])
        self.assertAlmostEqual(report["macro_f1"], (2 / 3 + 0.8) / 2)
        with self.assertRaises(ValueError):
            metrics(["a"], [], ["a"])

    def test_ferplus_majority(self):
        row = {label: 0 for label in EMOTIONS + ["unknown", "NF"]}
        row.update(neutral=6, happiness=4)
        self.assertEqual(choose_label(row), ("neutral", None))
        row.update(neutral=5, happiness=5)
        self.assertIsNone(choose_label(row)[0])
        row.update(neutral=0, happiness=0, NF=10)
        self.assertIsNone(choose_label(row)[0])

    def test_split_deterministic_disjoint(self):
        rows = [dict(sample_id=f"s-{i}-{j}", subject_id=f"p-{i}") for i in range(10) for j in range(3)]
        one, two = subject_split(rows), subject_split(list(reversed(rows)))
        self.assertEqual(one, two)
        self.assertEqual({r["split"] for r in one}, {"train", "val", "test"})
        for subject in {r["subject_id"] for r in one}:
            self.assertEqual(len({r["split"] for r in one if r["subject_id"] == subject}), 1)

    def test_missing_subject_refused(self):
        with self.assertRaises(ValueError):
            subject_split([dict(sample_id="s", subject_id=None)])


class DataTests(unittest.TestCase):
    def setUp(self):
        # Inherit the writable temp parent's ACL on sandboxed Windows hosts.
        # TemporaryDirectory's private 0700 ACL can exclude the sandbox token.
        self.root = Path(tempfile.gettempdir()) / ("cv-training-test-" + uuid.uuid4().hex)
        self.root.mkdir()
        self.rows = []
        for i, split in enumerate(["train", "val", "test"]):
            path = self.root / f"{i}.png"
            Image.new("RGB", (32, 32), (i * 70, 10, 20)).save(path)
            self.rows.append(dict(sample_id=str(i), subject_id=f"p{i}", label_id="a", unit="image", split=split,
                                  annotation_version="test", path=path.name, sha256=sha256(path)))

    def tearDown(self):
        # Only remove the known files created by this test; no recursive delete.
        for i in range(3):
            (self.root / f"{i}.png").unlink(missing_ok=True)
        self.root.rmdir()

    def test_valid(self):
        self.assertTrue(validate(self.rows, self.root, ["a"])["subject_disjoint_verified"])

    def test_subject_leakage(self):
        self.rows[1]["subject_id"] = self.rows[0]["subject_id"]
        with self.assertRaisesRegex(ValueError, "Subject leakage"):
            validate(self.rows, self.root, ["a"])

    def test_hash_corruption(self):
        self.rows[0]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "checksum"):
            validate(self.rows, self.root, ["a"])

    def test_duplicate_content(self):
        self.rows[1].update(path=self.rows[0]["path"], sha256=self.rows[0]["sha256"])
        with self.assertRaisesRegex(ValueError, "Duplicate image"):
            validate(self.rows, self.root, ["a"])

    def test_no_subject_is_explicit(self):
        self.rows[0]["subject_id"] = None
        with self.assertRaisesRegex(ValueError, "subject_id"):
            validate(self.rows, self.root, ["a"])
        self.assertFalse(validate(self.rows, self.root, ["a"], allow_missing_subjects=True)["subject_disjoint_verified"])

    def test_path_escape(self):
        self.rows[0]["path"] = "../outside.png"
        with self.assertRaisesRegex(ValueError, "escapes"):
            validate(self.rows, self.root, ["a"])


if __name__ == "__main__":
    unittest.main()
