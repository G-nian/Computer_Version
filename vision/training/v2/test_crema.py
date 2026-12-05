"""Verify the real pilot uses 6 categorical targets and exactly the shared feature contract."""
import unittest

try:
    import numpy  # noqa: F401
    import torch  # noqa: F401
except ModuleNotFoundError as error:
    raise unittest.SkipTest(
        f'v2 training deps missing ({error.name}): install vision/training/v2/requirements.txt in a separate env')

import numpy as np
import torch
from .crema_baseline import LABELS, SixClassModel, score, summarize


def arrays():
    return dict(t_ms=np.asarray([0.,85.,170.]),blendshapes=np.asarray([[.1]*52,[.9]*52,[.3]*52],dtype=np.float32),
                yaw=np.zeros(3,dtype=np.float32),pitch=np.zeros(3,dtype=np.float32),gaze=np.zeros((3,2),dtype=np.float32),
                quality=np.full(3,2,dtype=np.uint8),valid=np.ones(3,dtype=bool))


class CremaTests(unittest.TestCase):
    def test_six_class_head_and_normalization(self):
        model=SixClassModel(np.ones(224),np.full(224,2));model.eval()
        self.assertEqual(tuple(model(torch.ones(3,224)).shape),(3,6))
        self.assertEqual(LABELS,['neutral','happiness','sadness','anger','disgust','fear'])
        self.assertNotIn('amusement',LABELS)
        self.assertTrue(torch.equal(model.mean,torch.ones(224)))

    def test_quality_mask_shared_stats(self):
        a=arrays();a['valid'][1]=False;a['quality'][1]=1
        x=summarize(a)
        self.assertEqual(len(x),224)
        self.assertAlmostEqual(float(x[0]),.2,places=6)
        self.assertAlmostEqual(float(x[56]),.1,places=6)
        self.assertAlmostEqual(float(x[112]),.3,places=6)
        self.assertAlmostEqual(float(x[168]),.2,places=6)
        a['valid'][0]=False;a['quality'][0]=0
        self.assertIsNone(summarize(a))

    def test_categorical_metrics_known_confusion(self):
        probabilities=np.eye(6,dtype=np.float32)
        r=score(np.arange(6),probabilities)
        self.assertEqual(r['macro_f1'],1);self.assertEqual(r['accuracy'],1)
        self.assertEqual(r['confusion_matrix'],np.eye(6,dtype=int).tolist())
        self.assertEqual(r['confidence_rejection_rate'],0)


if __name__=='__main__':unittest.main()
