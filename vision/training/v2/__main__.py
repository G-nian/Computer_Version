"""python -m vision.training.v2 --help"""
import argparse
from pathlib import Path
import sys
from . import data
from .schema import LABELS, jsonl, read, table, write, write_jsonl


def parser():
    p=argparse.ArgumentParser(description='Guo Ziyi clip-feature research pipeline v2')
    sub=p.add_subparsers(dest='command',required=True)
    check=sub.add_parser('check-labels');check.add_argument('--legacy-output')
    imp=sub.add_parser('import');imp.add_argument('--input',nargs='+',required=True);imp.add_argument('--output',required=True)
    prepare=sub.add_parser('prepare');prepare.add_argument('--data-root',required=True);prepare.add_argument('--annotations',nargs='+',required=True);prepare.add_argument('--output',required=True);prepare.add_argument('--seed',type=int,default=20261202)
    agree=sub.add_parser('agreement');agree.add_argument('--data-root',required=True);agree.add_argument('--annotations',nargs='+',required=True);agree.add_argument('--output',required=True)
    train=sub.add_parser('train')
    for name in ('split','data-root','output','model-version'):train.add_argument('--'+name,required=True)
    train.add_argument('--epochs',type=int,default=100);train.add_argument('--lr',type=float,default=.003);train.add_argument('--seed',type=int,default=20261202)
    train.add_argument('--va',action='store_true');train.add_argument('--soft',action='store_true');train.add_argument('--family',action='store_true')
    train.add_argument('--va-source',choices=['observer','self_report'],default='observer');train.add_argument('--smoke-test',action='store_true');train.add_argument('--data-license',default='')
    evaluate=sub.add_parser('evaluate')
    for name in ('manifest','split','data-root','output'):evaluate.add_argument('--'+name,required=True)
    evaluate.add_argument('--rule-baseline',action='store_true')
    export=sub.add_parser('export');export.add_argument('--manifest',required=True);export.add_argument('--output',required=True)
    smoke=sub.add_parser('smoke');smoke.add_argument('--output',required=True);smoke.add_argument('--onnx',action='store_true')
    return p


def main():
    args=parser().parse_args()
    if args.command=='check-labels':
        value=table()
        if args.legacy_output:
            write(args.legacy_output,dict(label_version=value['label_version']+'-image-projection',task='single_label_image',
                  status='Schema compatibility only; not a model or training dataset',labels=[dict(label_id=r['label_id'],name_zh=r['name_zh']) for r in value['labels']]))
        result=dict(valid=True,labels=12,original_eight_prefix=True)
    elif args.command=='import':result=dict(imported=len(data.import_packets(args.input,args.output)))
    elif args.command in ('prepare','agreement'):
        rows,annotations,pending=data.join_annotations(args.data_root,args.annotations)
        if args.command=='agreement':
            from .metrics import agreement
            result=agreement(annotations,[r['label_id'] for r in table()['labels']]);write(args.output,result)
        else:
            if Path(args.output).exists():raise ValueError('Split output already exists; do not overwrite a frozen split')
            rows=data.split_subjects(rows,args.seed);result=data.validate_split(rows,args.data_root)
            result.update(unadjudicated_clips=pending,seed=args.seed)
            write_jsonl(args.output,rows);write(str(args.output)+'.audit.json',result)
    elif args.command=='train':
        from .model import train
        result=train(args)
    elif args.command=='evaluate':
        from .evaluate import evaluate
        report=evaluate(args);result=dict(test_clips=report['test_clips'],synthetic_pipeline_test=report['synthetic_pipeline_test'],output=args.output)
    elif args.command=='export':
        from .evaluate import export_onnx
        result=export_onnx(args)
    else:
        from .smoke import smoke
        result=smoke(args.output,args.onnx)
    import json
    print(json.dumps(result,ensure_ascii=True,allow_nan=False))


if __name__=='__main__':
    try: main()
    except (ValueError,KeyError,OSError) as error:
        print(f'clip-v2: {error}',file=sys.stderr);sys.exit(1)
