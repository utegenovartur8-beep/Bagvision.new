"""One preselected, visually checked pair; explicit disjoint index; no Store/DB writes."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import time

from PIL import Image, ImageOps, ImageChops, ImageStat
from backend.engines import NeuralEngine

ROOT=Path(__file__).resolve().parents[1]

def pixel_hash(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image=ImageOps.exif_transpose(image).convert('RGB')
        return hashlib.sha256(str(image.size).encode()+image.tobytes()).hexdigest()

def main():
    base=ROOT/'experiments/five-bags'
    manifest=json.loads((base/'manifest.json').read_text())
    # Fixed before this run, not chosen by score. Labels from the existing manifest.
    query={'bag_id':'bag_1','path':'images/IMG_4349.jpeg'}
    assert query in manifest['queries']
    refs=manifest['references']
    assert refs[0]=={'bag_id':'bag_1','path':'images/IMG_4345.jpeg'}
    raw=(base/query['path']).read_bytes()
    query_hash=hashlib.sha256(raw).hexdigest()
    query_pixels=pixel_hash(raw)
    report={'scope':'One case, real local DINOv2 small/mobile CPU. No HTTP or application writes.',
            'selection':'IMG_4345 + IMG_4349 fixed before inference; no score-based pair selection.',
            'identity_basis':'Existing manifest bag_1; visual check of front/lower pocket, zipper pulls, mesh side pockets, handle and stitching. No people or personal labels visible.',
            'independent_accuracy_test':False,'dataset_previously_used_in_development':True,
            'query':{**query,'sha256':query_hash,'pixel_sha256':query_pixels},'references':[]}
    engine=NeuralEngine(model='small',detector='mobile',device='cpu',allow_auto=False,allow_download=False)
    prepared=[];ref_image=None
    for item in refs:
        source=(base/item['path']).read_bytes()
        digest=hashlib.sha256(source).hexdigest();pixels=pixel_hash(source)
        assert digest!=query_hash and pixels!=query_pixels
        data,features=engine.decode({'type':'image/jpeg','data':base64.b64encode(source).decode()})
        engine.validate_reference(features)
        prepared.append((item['bag_id'],features))
        report['references'].append({**item,'sha256':digest,'pixel_sha256':pixels,'stored_sha256':hashlib.sha256(data).hexdigest()})
        if item['bag_id']=='bag_1':ref_image=data
    started=time.perf_counter()
    query_image,features=engine.decode({'type':'image/jpeg','data':base64.b64encode(raw).decode()})
    extraction_seconds=time.perf_counter()-started
    assert all(r['stored_sha256']!=hashlib.sha256(query_image).hexdigest() for r in report['references'])
    assert not features.get('multiple_objects'),'Fixed pair requires explicit ROI; do not invent an automatic result'
    started=time.perf_counter();decision,ranked=engine.retrieve(features,prepared,.8,.06);search_seconds=time.perf_counter()-started
    report.update(model=engine.status(),threshold=.8,margin=.06,decision=decision,object_found=features['object_found'],ranked=ranked,
                  expected_rank=next((i+1 for i,r in enumerate(ranked) if r['bag_id']==query['bag_id']),None),
                  extraction_seconds=extraction_seconds,feature_search_seconds=search_seconds,
                  index_objects=len(prepared),automatic_confirmation=False,
                  exclusion='Index contains only the four explicit original reference files. All queries, other views, copies and recompressions are absent; no general folder/working DB import.')
    # Read-only historical check; never load or modify the actual application Store.
    database=ROOT/'data/neural.sqlite3'
    if database.exists():
        with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as db:
            rows=db.execute('SELECT id,data,features FROM photos WHERE bag_id IS NOT NULL AND demo=0').fetchall()
        report['query_original_input_sha256_matches']=sum(json.loads(r[2]).get('image',{}).get('input_sha256')==query_hash for r in rows)
        with Image.open(io.BytesIO(raw)) as image:query_thumb=ImageOps.exif_transpose(image).convert('RGB').resize((64,64))
        copies=[]
        for identity,photo,_ in rows:
            try:
                with Image.open(io.BytesIO(photo)) as image:thumb=ImageOps.exif_transpose(image).convert('RGB').resize((64,64))
            except OSError:continue
            difference=sum(ImageStat.Stat(ImageChops.difference(query_thumb,thumb)).mean)/3
            if difference<1:copies.append({'photo_id':identity,'rgb_mae_64':difference})
        report['historical_visual_duplicate_check']={'rows_checked':len(rows),'near_duplicates':copies}
        report['query_previously_reference']=bool(copies)
    output=ROOT/'data/landing-search-example';output.mkdir(parents=True,exist_ok=True)
    (output/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    if report['expected_rank']!=1:
        print('Fixed pair did not rank first; see',output/'result.json');return
    public=ROOT/'frontend/public-assets';public.mkdir(exist_ok=True)
    (public/'example-query.jpg').write_bytes(query_image)
    (public/'example-reference.jpg').write_bytes(ref_image)
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
