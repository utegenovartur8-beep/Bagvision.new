"""Real local weights, disjoint manifest references/queries; no application writes."""
import argparse,base64,hashlib,io,json,time
from pathlib import Path
from PIL import Image
from backend.engines import NeuralEngine,cosine


def run(manifest_path,output,model_dir=Path('models'),model='small'):
    manifest_path=Path(manifest_path);manifest=json.loads(manifest_path.read_text());output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    engine=NeuralEngine(device='cpu',model=model,model_dir=model_dir,allow_download=False,allow_auto=False)
    reference_hashes=set();references=[];reference_results=[];rows=[];unknown_controls=[]
    def decode(item):
        raw=(manifest_path.parent/item['path']).read_bytes();digest=hashlib.sha256(raw).hexdigest()
        data,features=engine.decode({'type':'image/jpeg','data':base64.b64encode(raw).decode()})
        return digest,data,features
    for item in manifest['references']:
        digest,data,features=decode(item);reference_hashes.add(digest)
        try:engine.validate_reference(features);ready=True;reason=None
        except ValueError as exc:ready=False;reason=str(exc)
        if ready:references.append((item['bag_id'],features))
        reference_results.append({**item,'ready':ready,'reason':reason,'sha256':digest})
    for item in manifest['queries']:
        started=time.monotonic();digest,data,features=decode(item)
        if digest in reference_hashes:raise ValueError('Query duplicates a reference: '+item['path'])
        decision,ranked=engine.retrieve(features,references,.8,.06)
        required=bool(features.get('multiple_objects'));candidates=[] if required else ranked[:3]
        target=next((i+1 for i,c in enumerate(ranked) if c['bag_id']==item['bag_id']),None)
        rows.append({**item,'sha256':digest,'object_found':features['object_found'],'selection_required':required,
                     'candidates':candidates,'raw_rank':target,'correct_rank':None if required else target,'decision':decision,
                     'seconds':round(time.monotonic()-started,3),'automatic_assignment':False})
        if item['bag_id'] is not None:
            _,foreign=engine.retrieve(features,[(b,f) for b,f in references if b!=item['bag_id']],.8,.06)
            unknown_controls.append({'path':item['path'],'withheld_object':item['bag_id'],'selection_required':required,'candidates':[] if required else foreign[:3], 'automatic_assignment':False})
        print(item['path'],'rank',rows[-1]['correct_rank'],'candidates',candidates,flush=True)
    known=[r for r in rows if r['bag_id'] is not None];unknown=[r for r in rows if r['bag_id'] is None]
    report={'scope':'Real DINOv2/detector on disjoint files. Manifest labels; no browser, HTTP, live Supabase or application writes.',
            'unknown_controls':unknown_controls,'model':engine.status(),'references':reference_results,'index_objects':len({b for b,_ in references}),'queries':rows,
            'metrics':{'known':len(known),'unknown':len(unknown),'top1_correct':sum(r['correct_rank']==1 for r in known),
                       'top3_correct':sum(r['correct_rank'] is not None and r['correct_rank']<=3 for r in known),
                       'detection_failures':sum(not r['object_found'] for r in rows),
                       'human_region_required':sum(r['selection_required'] for r in rows),
                       'unknown_with_suggestions':sum(bool(r['candidates']) for r in unknown),
                       'unknown_top_score_at_least_080':sum(bool(r['candidates']) and r['candidates'][0]['score']>=.8 for r in unknown),
                       'automatic_assignments':0}}
    # Recoverable screenshot inputs: physical identity is unlabelled in this index.
    extra=[];base=Path('data/search-investigation/20261021-multi-bag')
    for name,box in [('far',[85/485,130/652,350/485,465/652]),('close',[10/485,20/642,465/485,640/642])]:
        path=base/(name+'-screen-crop.jpg')
        if not path.exists():continue
        raw=path.read_bytes();data,auto=engine.decode({'type':'image/jpeg','data':base64.b64encode(raw).decode()})
        manual=engine.extract_region(data,box)
        _,ranked=engine.retrieve(manual,references,.8,.06)
        image=Image.open(io.BytesIO(data)).convert('RGB');bounds=manual['crop_box'];image.crop(bounds).save(output.parent/(name+'-selected-region.png'))
        extra.append({'case':name,'source':'screenshot-derived, unlabelled target absent in local catalogue',
                      'selection_required':auto['multiple_objects'],'regions':auto.get('regions'),
                      'manual_box':bounds,'manual_method':manual['crop_method'],'manual_candidates':ranked[:3]})
    report['multi_object_cases']=extra
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');output.chmod(0o600)
    print(json.dumps(report['metrics'],ensure_ascii=False),flush=True)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--manifest',default='experiments/five-bags/manifest.json');p.add_argument('--output',default='data/audit-20261021/search-quality.json');p.add_argument('--model-dir',default='models');p.add_argument('--model',default='small');a=p.parse_args();run(a.manifest,a.output,Path(a.model_dir),a.model)

if __name__=='__main__':main()
