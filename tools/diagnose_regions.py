"""Private, opt-in manual-region experiment. No API mutation or catalogue import.

Annotations are fixed in a JSON file before inference. A null expected_source
remains unlabelled: nearest candidate and colour are never used as ground truth.
The same NeuralEngine.extract/processor/pooling is used for automatic and manual
regions; only region selection is replaced, explicitly within this offline tool.
"""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
from PIL import Image,ImageDraw
from backend.engines import NeuralEngine,cosine
from tools.diagnose_search import rank,save_json


def validate_box(box,size):
    if not isinstance(box,list) or len(box)!=4 or any(type(v) is not int for v in box):raise ValueError('Box must contain four integer pixel coordinates.')
    x1,y1,x2,y2=box
    if not (0<=x1<x2<=size[0] and 0<=y1<y2<=size[1]):raise ValueError('Box is outside the photograph.')
    return tuple(box)


def manual_features(engine,image,box):
    bounds=validate_box(box,image.size);selected=image.crop(bounds)
    # Offline, serial experiment only. Restore the detector path even on failure.
    original=engine.crop
    engine.crop=lambda im:(im,{'object_found':False,'multiple_objects':False,'crop_method':'manual-diagnostic',
                              'manual_region':True,'manual_box':list(bounds)})
    try:return engine.extract(selected)
    finally:engine.crop=original


def metrics(ranking,expected):
    if not expected:return {'label':'unconfirmed','top':ranking[0] if ranking else None}
    correct=next((r for r in ranking if r['bag_id']==expected),None)
    foreign=next((r for r in ranking if r['bag_id']!=expected),None)
    return {'correct':correct,'nearest_foreign':foreign,
            'gap':round(correct['score']-foreign['score'],4) if correct and foreign else None}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--db',type=Path,default=Path('data/neural.sqlite3'))
    p.add_argument('--annotations',type=Path,required=True);p.add_argument('--out',type=Path,required=True);args=p.parse_args()
    config=json.loads(args.annotations.read_text());args.out.mkdir(parents=True,mode=0o700,exist_ok=False)
    save_json(args.out/'annotations.json',config)
    with sqlite3.connect('file:'+str(args.db.resolve())+'?mode=ro',uri=True) as live,sqlite3.connect(args.out/'state-before.sqlite3') as saved:live.backup(saved)
    (args.out/'state-before.sqlite3').chmod(0o600)
    db=sqlite3.connect(args.out/'state-before.sqlite3');db.row_factory=sqlite3.Row
    meta={k:json.loads(v) for k,v in db.execute('SELECT key,value FROM meta')}
    names={r['id']:r['name'] for r in db.execute('SELECT id,name FROM bags')}
    photo_refs=[]
    for row in db.execute('SELECT p.*,b.owner,b.demo bd FROM photos p JOIN bags b ON b.id=p.bag_id'):
        info=meta.get('catalog:'+row['bag_id'],{});f=json.loads(row['features'])
        if row['owner'].startswith('guest:') or row['bd'] or row['demo'] or info.get('status')!='ready':continue
        if 'reference_audit' in info and row['id'] not in info['reference_audit']['accepted_photo_ids']:continue
        if not f.get('object_found') or f.get('multiple_objects'):continue
        photo_refs.append((row['id'],row['bag_id'],f))
    engine=NeuralEngine(device='cpu',allow_auto=False,allow_download=False);results=[]
    for case in config['cases']:
        folder=args.out/case['name'];folder.mkdir(mode=0o700)
        row=db.execute('SELECT * FROM photos WHERE id=?',(case['photo_id'],)).fetchone()
        raw=bytes(row['data']);image=Image.open(io.BytesIO(raw)).convert('RGB')
        if case.get('sha256') and hashlib.sha256(raw).hexdigest()!=case['sha256']:raise ValueError('Original photo changed.')
        (folder/'original.jpg').write_bytes(raw)
        expected='catalog_'+hashlib.sha256(case['expected_source'].encode()).hexdigest()[:24] if case.get('expected_source') else None
        excluded_object=expected if case.get('exclude')=='object' else None
        exclude_photo=case['photo_id'] if case.get('exclude')=='view' else None
        refs=[(bid,f) for pid,bid,f in photo_refs if bid!=excluded_object and pid!=exclude_photo]
        original_count=len({b for b,_ in refs})
        full=engine.extract(image);variants={'full':full};bounds=validate_box(case['box'],image.size)
        marked=image.copy();ImageDraw.Draw(marked).rectangle(bounds,outline='turquoise',width=4);marked.save(folder/'selection.jpg')
        image.crop(bounds).save(folder/'manual-region.png');variants['manual']=manual_features(engine,image,case['box'])
        if case.get('detail_box'):
            details=validate_box(case['detail_box'],image.size);image.crop(details).save(folder/'visible-detail.png')
            variants['visible_detail']=manual_features(engine,image,case['detail_box'])
        comparisons={}
        for label,features in variants.items():
            ranking=rank(features,refs,names)
            comparisons[label]={'metrics':metrics(ranking,expected),'ranking':ranking,
                'above_threshold':[r for r in ranking if r['score']>=engine.default_threshold][:3],
                'signature':features['signature'],'dimension':len(features['embedding']),
                'norm':math.sqrt(sum(v*v for v in features['embedding'])),
                'detection':{k:v for k,v in features.items() if k not in ('embedding','signature')}}
        result={**case,'expected_id':expected,'original_sha256':hashlib.sha256(raw).hexdigest(),
                'index_objects':original_count,'reference_views':len(refs),'comparison':comparisons,
                'unknown_control':bool(excluded_object),'original_in_index':any(pid==case['photo_id'] for pid,_,_ in photo_refs)}
        results.append(result);save_json(folder/'result.json',result)
        for path in folder.iterdir():path.chmod(0o600)
        print(case['name'],{k:v['metrics'] for k,v in comparisons.items()},flush=True)
    # Check that selecting the detector's exact pixels manually produces the same
    # embedding. This verifies compatibility independently of object ranking.
    compatibility=[]
    for pid in config.get('compatibility_photos',[]):
        row=db.execute('SELECT data,features FROM photos WHERE id=?',(pid,)).fetchone()
        raw=bytes(row['data']);stored=json.loads(row['features']);image=Image.open(io.BytesIO(raw)).convert('RGB')
        auto=engine.extract(image)
        if auto.get('crop_method')!='detector':raise ValueError('Compatibility control was not detected.')
        rotated=image.rotate(auto['rotation'],expand=True);manual=manual_features(engine,rotated,auto['crop_box'])
        similarity=cosine(auto['embedding'],manual['embedding']);assert similarity>.99999
        compatibility.append({'photo_id':pid,'cosine_auto_vs_exact_manual_region':similarity,
                              'stored_signature_matches':stored['signature']==engine.signature,
                              'cosine_stored_vs_recomputed_auto':cosine(stored['embedding'],auto['embedding'])})
    save_json(args.out/'report.json',{'engine':engine.status(),'threshold':engine.default_threshold,'margin':engine.default_margin,
                                    'cases':results,'compatibility':compatibility,'runtime_changed':False})


if __name__=='__main__':main()
