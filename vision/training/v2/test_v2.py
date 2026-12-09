"""Guard meaningful failure modes: leakage, missing targets, masks and contract compatibility."""
import copy
from pathlib import Path
import shutil
import tempfile
import unittest
import uuid

try:
    import numpy  # noqa: F401
    import torch  # noqa: F401
except ModuleNotFoundError as error:
    raise unittest.SkipTest(
        f'v2 training deps missing ({error.name}): install vision/training/v2/requirements.txt in a separate env')

import numpy as np
from .data import import_packets, join_annotations, split_subjects, validate_split, vector, validate_arrays
from .metrics import agreement, ccc, multilabel
from .schema import FEATURES, annotation, jsonl, read, table
from .smoke import fixture


class MetricsTests(unittest.TestCase):
    def test_multilabel_known_and_unsupported(self):
        r=multilabel([[1,0,0],[1,1,0]],[[.9,.1,.9],[.1,.9,.1]],['a','b','c'])
        self.assertAlmostEqual(r['per_class'][0]['f1'],2/3)
        self.assertEqual(r['per_class'][1]['f1'],1)
        self.assertIsNone(r['per_class'][2]['f1'])
        self.assertEqual(r['per_class'][2]['fp'],1)
        self.assertEqual(r['unsupported_labels'],['c'])

    def test_ccc_constant_undefined_and_identical(self):
        self.assertEqual(ccc([0,1,2],[0,1,2]),1)
        self.assertIsNone(ccc([1,1],[1,1]))
        self.assertIsNone(ccc([1],[1]))

    def test_prefix_compatible_with_legacy_projection(self):
        from ..common import label_ids
        t=table();projection=dict(t,task='single_label_image')
        self.assertEqual(label_ids(projection)[:8],label_ids(read(Path(__file__).parents[1]/'labels.json')))


class DatasetTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.gettempdir())/('clip-v2-test-'+uuid.uuid4().hex);self.root.mkdir()
        packet,annotations=fixture(self.root/'source')
        self.data=self.root/'data';import_packets([packet],self.data)
        self.rows,self.annotations,_=join_annotations(self.data,[annotations]);self.rows=split_subjects(self.rows)

    def tearDown(self):
        # Resolve and constrain before recursively removing only this test's own temp tree.
        resolved=self.root.resolve();parent=Path(tempfile.gettempdir()).resolve()
        if resolved.parent!=parent or not resolved.name.startswith('clip-v2-test-'):
            raise RuntimeError('Unsafe cleanup target')
        shutil.rmtree(resolved)

    def test_real_counts_and_subject_disjoint(self):
        audit=validate_split(self.rows,self.data)
        self.assertEqual(audit['synthetic_clips'],60)
        self.assertEqual(audit['subjects'],5)

    def test_subject_leakage_refused(self):
        self.rows[0]['split']='test' if self.rows[0]['split']!='test' else 'train'
        with self.assertRaisesRegex(ValueError,'Subject leakage'):validate_split(self.rows,self.data)

    def test_frozen_hash_and_path_escape(self):
        row=copy.deepcopy(self.rows[0]);row['feature_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'checksum'):vector(self.data,row)
        row['feature_path']='../../outside.npz'
        with self.assertRaisesRegex(ValueError,'escapes'):vector(self.data,row)

    def test_annotation_neutral_and_missing_va(self):
        row=copy.deepcopy(self.annotations[0]);row['labels']=['neutral','happiness']
        with self.assertRaisesRegex(ValueError,'Neutral'):annotation(row)
        row=copy.deepcopy(self.annotations[0]);row['valence']=None
        with self.assertRaisesRegex(ValueError,'both'):annotation(row)

    def test_uncertain_is_not_negative_neutral(self):
        row=copy.deepcopy(self.annotations[0]);row.update(label_state='uncertain',labels=[],dominant_distribution=None)
        annotation(row)
        from .model import samples
        combined=copy.deepcopy(self.rows[0]);combined.update(label_state='uncertain',labels=[],dominant_distribution=None,valence=None,arousal=None)
        items,_=samples([combined],self.data,table())
        self.assertFalse(items[0]['label_mask']);self.assertFalse(items[0]['va_mask'])

    def test_duplicates_and_independent_judgments(self):
        a=agreement(self.annotations,[r['label_id'] for r in table()['labels']])
        self.assertEqual(a['pairs'][0]['shared_clips'],60)
        self.assertAlmostEqual(a['pairs'][0]['per_class'][0]['kappa'],1)
        with self.assertRaisesRegex(ValueError,'Duplicate annotation'):
            join_annotations(self.data,[self.root/'source/synthetic-annotations.jsonl']*2)

    def test_invalid_frames_do_not_enter_vector(self):
        row=self.rows[0];path=self.data/row['feature_path']
        with np.load(path,allow_pickle=False) as f: arrays={k:f[k] for k in f.files}
        arrays['quality'][0]=0
        with self.assertRaisesRegex(ValueError,'Only good'):validate_arrays(arrays)
        arrays['valid'][:]=False
        from .data import digest
        np.savez_compressed(path,**arrays);row['feature_sha256']=digest(path)
        self.assertIsNone(vector(self.data,row))

    def test_trained_bundle_tampering(self):
        import torch
        from .model import ClipModel,load
        from .data import digest
        from .schema import write
        m=ClipModel(np.zeros(224),np.ones(224));out=m(torch.zeros(2,224))
        self.assertEqual([tuple(x.shape) for x in out],[(2,12),(2,2),(2,12),(2,4)])
        bundle=self.root/'bundle';bundle.mkdir()
        torch.save(m.state_dict(),bundle/'model.pt')
        write(bundle/'labels.v2.json',table());write(bundle/'features.v2.json',read(FEATURES))
        write(bundle/'manifest.json',dict(kind='clip-statistics-mlp',weights=dict(file='model.pt',sha256=digest(bundle/'model.pt')),
              labels_sha256=digest(bundle/'labels.v2.json'),features_sha256=digest(bundle/'features.v2.json')))
        load(bundle/'manifest.json')
        with (bundle/'model.pt').open('ab') as stream:stream.write(b'tampered')
        with self.assertRaisesRegex(ValueError,'checksum'):load(bundle/'manifest.json')


if __name__=='__main__':unittest.main()
