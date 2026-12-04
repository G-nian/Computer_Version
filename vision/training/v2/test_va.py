"""Valence -> emotion: prior behaviour, ambiguity accounting, and fitted-mode gates."""
import json
import unittest

try:
    import numpy  # noqa: F401
    import torch  # noqa: F401
except ModuleNotFoundError as error:
    raise unittest.SkipTest(
        f'v2 training deps missing ({error.name}): install vision/training/v2/requirements.txt in a separate env')

import numpy as np
from .va_map import (PRIOR, fit, identifiability, load_prior, posterior,
                     predict_proba, recovery, roundtrip)
from .schema import table


class PriorTests(unittest.TestCase):
    def setUp(self):
        self.prior = load_prior(PRIOR)

    def test_prior_matches_declared_labels(self):
        self.assertEqual([c['label_id'] for c in self.prior['classes']],
                         [r['label_id'] for r in table()['labels']])
        self.assertEqual(self.prior['status'], 'uncalibrated_design_prior')

    def test_posterior_is_a_distribution_and_marks_itself_untrained(self):
        r = posterior(0.8, 0.3, self.prior)
        self.assertAlmostEqual(sum(c['probability'] for c in r['candidates']), 1.0, places=9)
        self.assertEqual(r['status'], 'prior_untrained')
        self.assertIn('no accuracy', r['note'])
        self.assertEqual(r['candidates'], sorted(r['candidates'], key=lambda c: -c['probability']))
        self.assertAlmostEqual(posterior(0.8, 0.3, self.prior)['top'], r['top'])

    def test_obvious_regions(self):
        self.assertIn(posterior(0.8, 0.3, self.prior)['top'], {'happiness', 'amusement'})
        self.assertIn(posterior(-0.1, 0.0, self.prior)['top'], {'neutral'})
        self.assertIn(posterior(-0.55, 0.7, self.prior)['top'], {'anger', 'fear', 'frustration'})
        self.assertIn(posterior(-0.6, -0.35, self.prior)['top'], {'sadness'})

    def test_ambiguous_region_is_flagged(self):
        tension = posterior(-0.5, 0.7, self.prior)
        self.assertTrue(tension['ambiguous'])
        self.assertLess(tension['margin'], 0.10)
        self.assertGreater(tension['entropy_normalized'], 0.5)

    def test_invalid_input_refused(self):
        for v, a in [(1.2, 0.0), (0.0, -2.0), (float('nan'), 0.0)]:
            with self.assertRaises(ValueError):
                posterior(v, a, self.prior)
        with self.assertRaises(ValueError):
            posterior(0.0, 0.0, self.prior, temperature=0)

    def test_identifiability_partition_and_known_collapses(self):
        r = identifiability(self.prior)
        confusable = r['confusable_with']
        self.assertIn('anger', confusable['fear'])
        self.assertIn('frustration', confusable['fear'])
        self.assertIn('amusement', confusable['happiness'])
        self.assertNotIn('fear', confusable.get('surprise', []))
        self.assertNotIn('happiness', confusable.get('sadness', []))
        self.assertEqual(sum(1 for g in r['regions'] for _ in g['members']), 12)
        sweep = r['regions_vs_threshold']
        counts = [row['regions'] for row in sweep]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertLess(counts[-1], 12)
        self.assertGreaterEqual(counts[0], 3)

    def test_roundtrip_reports_what_va_cannot_recover(self):
        r = roundtrip(['neutral', 'happiness', 'amusement', 'sadness', 'anger', 'fear'], self.prior)
        by = {row['label_id']: row for row in r['per_class']}
        self.assertTrue(by['neutral']['recovered'])
        self.assertTrue(by['sadness']['recovered'])
        self.assertIn('happiness', by['amusement']['confused_with'])
        self.assertIn('anger', by['fear']['confused_with'])
        self.assertEqual(r['summary']['n'], 6)
        self.assertLess(r['summary']['mean_prototype_probability'], 1.0)

    def test_recovery_is_deterministic_and_declares_its_simulation(self):
        a = recovery(['neutral', 'anger'], self.prior, noise=0.2, draws=200, seed=1)
        b = recovery(['neutral', 'anger'], self.prior, noise=0.2, draws=200, seed=1)
        self.assertEqual(a, b)
        self.assertEqual(a['status'], 'prior_internal_simulation')
        self.assertIn('no face', a['method'])
        self.assertGreater(a['per_class'][0]['recovery_rate'], a['per_class'][1]['recovery_rate'])
        self.assertTrue(all(0 <= r['recovery_rate'] <= 1 for r in a['per_class']))
        with self.assertRaises(ValueError):
            recovery(['not-a-label'], self.prior)
        with self.assertRaises(ValueError):
            recovery(['neutral'], self.prior, noise=-0.1)


def synthetic(subjects=5, per_class=12):
    """Fixture only: separable VA, never evidence about real faces."""
    labels = ['neutral', 'happiness', 'sadness', 'anger']
    centres = {'neutral': (0.0, -0.1), 'happiness': (0.8, 0.3), 'sadness': (-0.8, -0.4), 'anger': (-0.8, 0.8)}
    rng = np.random.default_rng(7)
    rows = []
    for s in range(subjects):
        for name in labels:
            for k in range(per_class):
                v, a = centres[name]
                rows.append(dict(clip_id=f'syn-{s}-{name}-{k}', subject_id=f'S{s}', session_id=f'ses{s}',
                                 label_state='labeled', labels=[name], va_source='observer', synthetic=True,
                                 valence=float(np.clip(v + rng.normal(0, 0.08), -1, 1)),
                                 arousal=float(np.clip(a + rng.normal(0, 0.08), -1, 1))))
    return rows


class FitTests(unittest.TestCase):
    def setUp(self):
        self.prior = load_prior(PRIOR)

    def test_fit_learns_separable_va_and_labels_as_synthetic(self):
        report = fit(synthetic(), self.prior, min_clips=60, min_subjects=3)
        self.assertEqual(report['status'], 'trained_on_synthetic_fixture')
        self.assertGreater(report['metrics']['accuracy'], 0.8)
        self.assertGreaterEqual(report['metrics']['ece_top_label'], 0.0)
        self.assertTrue(set(report['split']['test_subjects']).isdisjoint(report['split']['train_subjects']))
        self.assertEqual(sum(1 for _ in json.dumps(report)), sum(1 for _ in json.dumps(report)))

    def test_unobserved_classes_are_absent_not_negative(self):
        report = fit(synthetic(), self.prior, min_clips=60, min_subjects=3)
        self.assertEqual(report['classes'], ['neutral', 'happiness', 'sadness', 'anger'])
        for name in ('surprise', 'contempt', 'amusement', 'confusion', 'engagement', 'frustration', 'disgust', 'fear'):
            self.assertIn(name, report['unobserved_labels'])
            self.assertNotIn(name, report['model']['label_order'])
        r = predict_proba(report['model'], -0.8, 0.8)
        self.assertAlmostEqual(sum(c['probability'] for c in r['candidates']), 1.0, places=9)
        self.assertEqual({c['label_id'] for c in r['candidates']}, set(report['model']['label_order']))

    def test_fit_refuses_without_enough_real_va(self):
        rows = synthetic(subjects=2, per_class=12)
        with self.assertRaises(ValueError):
            fit(rows, self.prior, min_clips=60, min_subjects=3)
        with self.assertRaises(ValueError):
            fit([], self.prior, min_clips=60, min_subjects=3)
        stripped = [{k: v for k, v in r.items() if k not in ('valence', 'arousal')} for r in synthetic()]
        with self.assertRaises(ValueError):
            fit(stripped, self.prior, min_clips=60, min_subjects=3)


if __name__ == '__main__':
    unittest.main()
