"""12 类 -> family 映射、未知类降权、以及「不落用户事实库」的护栏。"""
import json
import tempfile
import unittest
from pathlib import Path
from .label_policy import (FIXTURE_PATH, LABELS_PATH, POLICY_PATH, apply, load_labels, load_policy,
                           replay, validate, validate_payload)


class LabelPolicyTests(unittest.TestCase):
    def test_mapping_covers_every_label_and_family(self):
        report = validate(load_policy(), load_labels())
        self.assertTrue(report['ok'])
        self.assertEqual(report['labels'], 12)
        self.assertEqual(report['families'], 4)
        self.assertEqual(report['per_family'], {'resting': 1, 'positive': 2, 'tension': 6, 'orienting': 3})

    def test_all_twelve_labels_map_to_the_documented_family(self):
        meta = load_labels()
        expected = {'neutral': 'resting', 'happiness': 'positive', 'surprise': 'orienting',
                    'sadness': 'tension', 'anger': 'tension', 'disgust': 'tension', 'fear': 'tension',
                    'contempt': 'tension', 'amusement': 'positive', 'confusion': 'orienting',
                    'engagement': 'orienting', 'frustration': 'tension'}
        self.assertEqual(meta['table'], expected)

    def test_twelve_class_replay_passes(self):
        report = replay(FIXTURE_PATH)
        self.assertTrue(report['passed'], report['failures'])
        self.assertEqual(report['cases'], 17)
        known = [row for row in report['results'] if row['case_id'].startswith('known-')]
        self.assertEqual(len(known), 12)

    def test_unknown_class_is_downweighted_not_dropped(self):
        result = apply([{'label_id': 'excitement', 'score': 0.8}])
        self.assertEqual(len(result['labels']), 1)
        row = result['labels'][0]
        self.assertEqual((row['label_id'], row['family'], row['known']), ('excitement', 'unknown', False))
        self.assertAlmostEqual(row['score'], 0.4)
        self.assertEqual(result['status'], 'uncertain')
        self.assertEqual(result['unknown']['count'], 1)

    def test_unknown_class_never_removes_known_labels(self):
        result = apply([{'label_id': 'happiness', 'score': 0.55},
                        {'label_id': 'excitement', 'score': 0.61}])
        ids = [row['label_id'] for row in result['labels']]
        self.assertIn('happiness', ids)
        self.assertIn('excitement', ids)
        self.assertEqual(result['labels'][0]['label_id'], 'happiness')
        self.assertEqual(result['status'], 'ok')
        self.assertGreater(result['families']['positive'], 0)

    def test_empty_input_is_valid_and_not_an_error(self):
        result = apply([])
        self.assertEqual(result['labels'], [])
        self.assertEqual(result['status'], 'uncertain')
        self.assertEqual(result['counts'], {'input': 0, 'kept': 0, 'dropped': 0})
        validate_payload(result)

    def test_low_scores_drop_and_long_list_capped(self):
        result = apply([{'label_id': 'anger', 'score': 0.02}])
        self.assertEqual(result['labels'], [])
        self.assertEqual(result['dropped'][0]['reason'], 'below_min_score')
        many = apply([{'label_id': name, 'score': 0.9 - 0.1 * i} for i, name in
                      enumerate(['anger', 'sadness', 'fear', 'neutral', 'happiness'])])
        self.assertEqual(len(many['labels']), 3)
        self.assertEqual(sum(1 for row in many['dropped'] if row['reason'] == 'beyond_max_labels'), 2)

    def test_fact_sinks_are_refused(self):
        with self.assertRaises(ValueError):
            apply([{'label_id': 'anger', 'score': 0.9}], sink='memory')
        with self.assertRaises(ValueError):
            apply([{'label_id': 'anger', 'score': 0.9}], sink='FACTS')
        result = apply([{'label_id': 'anger', 'score': 0.9}], sink='panel')
        self.assertEqual(result['status'], 'ok')

    def test_payload_is_volatile_and_whitelisted(self):
        result = apply([{'label_id': 'anger', 'score': 0.9}])
        self.assertIs(result['volatile'], True)
        self.assertEqual(result['ttl_ms'], 1500)
        self.assertTrue(validate_payload(result))
        broken = dict(result, memory={'anger': 0.9})
        with self.assertRaises(ValueError):
            validate_payload(broken)
        row_broken = dict(result)
        row_broken['labels'] = [dict(result['labels'][0], note='写进档案')]
        with self.assertRaises(ValueError):
            validate_payload(row_broken)

    def test_policy_file_rejects_bad_weight_and_version_mismatch(self):
        policy = json.loads(Path(POLICY_PATH).read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / 'policy.json'
            policy['unknown']['weight'] = 1.5
            bad.write_text(json.dumps(policy), encoding='utf-8')
            with self.assertRaises(ValueError):
                load_policy(bad)
            policy['unknown']['weight'] = 0.5
            policy['label_version'] = 'cv-clip-v1-old'
            bad.write_text(json.dumps(policy), encoding='utf-8')
            with self.assertRaises(ValueError):
                validate(load_policy(bad), load_labels(LABELS_PATH))


if __name__ == '__main__':
    unittest.main()
