"""Opt-in real-model search diagnostics on a private SQLite COPY. No catalogue import.

--case NAME:PHOTO_ID:SOURCE_ID uses a saved private photo; expected SOURCE_ID is
only a report label and never supplied to ranking. --control SOURCE_ID:FILENAME
uses a pre-existing dataset view, explicitly excluded from the copied index.
"""
import argparse
import base64
import hashlib
from http.cookies import SimpleCookie
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from PIL import Image,ImageOps,ImageDraw
from backend.engines import NeuralEngine,cosine
from backend.store import Store
from tests.test_bagvision import http
from tools.import_catalog import image_payload


def save_json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n');path.chmod(0o600)


class Client:
    def __init__(self,store):self.store=store;self.jar={};self.counter=0
    def request(self,path,payload=None):
        code,body,head=http(self.store,'POST' if payload is not None else 'GET',path,payload=payload,cookie='; '.join(k+'='+v for k,v in self.jar.items()))
        for line in head.decode().split('\r\n'):
            if line.lower().startswith('set-cookie:'):
                for k,v in SimpleCookie(line.split(':',1)[1]).items():self.jar[k]=v.value
        if code!=200:raise RuntimeError(f'{path}: HTTP {code}')
        return body
    def event(self,**payload):self.counter+=1;return {'event_id':'diagnostic-'+str(self.counter),**payload}


def rank(features,refs,names):
    grouped={}
    for bag_id,other in refs:
        value=round(max(0,cosine(features['embedding'],other['embedding'])),4)
        grouped[bag_id]=max(grouped.get(bag_id,0),value)
    return [{'rank':index+1,'bag_id':identity,'name':names[identity],'score':score}
            for index,(identity,score) in enumerate(sorted(grouped.items(),key=lambda r:(-r[1],r[0])))]


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--db',type=Path,default=Path('data/neural.sqlite3'))
    p.add_argument('--out',type=Path,required=True);p.add_argument('--case',action='append',default=[])
    p.add_argument('--control',action='append',default=[])
    p.add_argument('--unknown-control',action='append',default=[],help='SOURCE_ID:FILENAME; omit the entire object only from the copied test index')
    args=p.parse_args()
    if not (args.case or args.control or args.unknown_control):p.error('Specify at least one --case, --control or --unknown-control.')
    args.out.mkdir(parents=True,exist_ok=False,mode=0o700)
    with sqlite3.connect('file:'+str(args.db.resolve())+'?mode=ro',uri=True) as live,sqlite3.connect(args.out/'state-before.sqlite3') as saved:live.backup(saved)
    (args.out/'state-before.sqlite3').chmod(0o600)
    before=sqlite3.connect(args.out/'state-before.sqlite3');before.row_factory=sqlite3.Row
    jobs=[]
    for spec in args.case:
        label,photo_id,expected=spec.split(':',2);row=before.execute('SELECT * FROM photos WHERE id=?',(photo_id,)).fetchone()
        if not row:raise ValueError('Missing photo: '+photo_id)
        jobs.append({'name':label,'raw':bytes(row['data']),'historical_photo_id':photo_id,
                     'old_features':json.loads(row['features']),'expected_source':expected,'exclude_photo_id':None})
    for spec in args.control+args.unknown_control:
        source,filename=spec.rsplit(':',1)
        key='catalog:catalog_'+hashlib.sha256(source.encode()).hexdigest()[:24]
        info=json.loads(before.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()[0])
        photos=before.execute('SELECT id FROM photos WHERE bag_id=? ORDER BY rowid',(key[8:],)).fetchall()
        index=info['files'].index(filename);raw=base64.b64decode(image_payload((Path('experiments/five-bags/images')/filename).read_bytes())['data'])
        unknown=spec in args.unknown_control
        jobs.append({'name':('unknown-object-' if unknown else 'holdout-')+filename,'raw':raw,'expected_source':source,
                     'exclude_photo_id':None if unknown else photos[index]['id'],'exclude_object_id':key[8:] if unknown else None})
    # Honest negative control from a real photograph: left room region, no luggage.
    # This is NOT an independently photographed unknown bag.
    if args.case:
        with Image.open(io.BytesIO(jobs[0]['raw'])) as im:
            part=im.crop((0,0,int(im.width*.23),im.height));stream=io.BytesIO();part.save(stream,'JPEG',quality=90)
        jobs.append({'name':'negative-room-not-a-bag','raw':stream.getvalue(),'expected_source':None,'exclude_photo_id':None})
    names={r['id']:r['name'] for r in before.execute('SELECT id,name FROM bags')}
    engine=NeuralEngine(device='cpu',allow_auto=False,allow_download=False)
    detector=engine.detector;predictions=[];active={}
    def capture_detector(tensors):
        result=detector(tensors);predictions[:]=result;return result
    engine.detector=capture_detector;extract=engine.extract
    def capture(image):
        features=extract(image);folder=active['folder'];image.save(folder/'oriented.jpg')
        selected=image.rotate(features.get('rotation',0),expand=True).crop(features['crop_box']) if features.get('crop_method')=='detector' else image
        selected.save(folder/'model-region.jpg')
        fill=tuple(round(v*255) for v in engine.processor.image_mean)
        sheet=Image.new('RGB',(engine.resolution*4,engine.resolution),fill)
        for i,angle in enumerate((0,90,180,270)):
            view=ImageOps.pad(selected.rotate(angle,expand=True),(engine.resolution,engine.resolution),method=Image.Resampling.LANCZOS,color=fill);sheet.paste(view,(i*engine.resolution,0))
        sheet.save(folder/'model-inputs.jpg');details=[];panels=[]
        for angle,pred in zip((0,90,180,270),predictions):
            panel=image.rotate(angle,expand=True);panel.thumbnail((640,640));draw=ImageDraw.Draw(panel);boxes=[]
            for box,label,score in zip(pred['boxes'],pred['labels'],pred['scores']):
                category=engine.categories[int(label)]
                if category not in ('backpack','handbag','suitcase'):continue
                coords=box.tolist();boxes.append({'category':category,'score':float(score),'box':coords})
                if float(score)>=.05:
                    draw.rectangle(coords,outline='red' if float(score)>=.5 else 'orange',width=3)
                    draw.text((coords[0],coords[1]),category+' '+str(round(float(score),3)),fill='red')
            details.append({'angle':angle,'boxes':boxes,'detector_image_size':list(panel.size)})
            canvas=Image.new('RGB',(660,680),'white');canvas.paste(panel,(10,30));ImageDraw.Draw(canvas).text((10,8),str(angle)+' degrees; red >=0.5, orange <0.5',fill='black');panels.append(canvas)
        grid=Image.new('RGB',(1320,1360),'white')
        for i,panel in enumerate(panels):grid.paste(panel,((i%2)*660,(i//2)*680))
        grid.save(folder/'detections.jpg');save_json(folder/'detector.json',details)
        return features
    engine.extract=capture
    reports=[];ui=[]
    with tempfile.TemporaryDirectory() as temporary:
        working=Path(temporary)/'working.sqlite3'
        with sqlite3.connect(working) as copy:before.backup(copy)
        store=Store(working,engine=engine);client=Client(store);client.request('/api/session',{})
        original_references=store.references
        for index,job in enumerate(jobs):
            folder=args.out/(str(index+1)+'-'+job['name']);folder.mkdir(mode=0o700);active['folder']=folder
            raw=job['raw'];(folder/'received.jpg').write_bytes(raw)
            bag=client.request('/api/user/bags',client.event(name=job['name'],images=[{'type':'image/jpeg','data':base64.b64encode(raw).decode()}]))['bag_id']
            with store.db() as db:
                photo=db.execute('SELECT * FROM photos WHERE bag_id=?',(bag,)).fetchone();features=json.loads(photo['features'])
                # Leave-one-view-out only in the copied test state; never change the catalogue.
                refs=original_references(db)
                if job.get('exclude_object_id'):refs=[(b,f) for b,f in refs if b!=job['exclude_object_id']]
                if job['exclude_photo_id']:
                    excluded=json.loads(db.execute('SELECT features FROM photos WHERE id=?',(job['exclude_photo_id'],)).fetchone()[0])
                    refs=[(b,f) for b,f in refs if not (f['embedding']==excluded['embedding'] and b=='catalog_'+hashlib.sha256(job['expected_source'].encode()).hexdigest()[:24])]
                all_ranks=rank(features,refs,names)
                historical=rank(job['old_features'],original_references(db),names) if job.get('old_features') else None
                old_queries=[json.loads(r[0]) for r in before.execute("SELECT value FROM meta WHERE key LIKE 'query:%'") if json.loads(r[0])['bag_id']==before.execute('SELECT bag_id FROM photos WHERE id=?',(job['historical_photo_id'],)).fetchone()[0]] if job.get('historical_photo_id') else []
            store.references=lambda db,refs=refs:refs
            try:
                result=client.request('/api/user/search',client.event(bag_id=bag));query=client.request('/api/user/queries/'+result['query_id'])
            finally:store.references=original_references
            assert query['selected'] is None
            expected='catalog_'+hashlib.sha256(job['expected_source'].encode()).hexdigest()[:24] if job['expected_source'] else None
            report={'name':job['name'],'historical_photo_id':job.get('historical_photo_id'),'query_id':query['id'],
                'input_sha256':hashlib.sha256(raw).hexdigest(),'source':query['source'],'index':query['index'],
                'result':query['result'],'reason':query.get('reason'),'api_candidates':[{'bag_id':c['bag_id'],'score':c['score']} for c in query['candidates']],
                'expected_provisional':expected,'expected_rank':next((r for r in all_ranks if r['bag_id']==expected),None),
                'excluded_object_control':job.get('exclude_object_id'),
                'full_ranking':all_ranks,'historical_full_ranking':historical,'historical_queries':old_queries,
                'extraction_info':{k:v for k,v in features.items() if k!='embedding'},
                'old_vs_new_cosine':cosine(job['old_features']['embedding'],features['embedding']) if job.get('old_features') else None}
            assert query['source']['input_sha256']==hashlib.sha256(raw).hexdigest()
            state=client.request('/api/state');ui.append({'name':job['name'],'mode':'user','selectedBag':bag,'query_id':query['id'],'state':state})
            reports.append(report);save_json(folder/'report.json',report)
            for path in folder.iterdir():path.chmod(0o600)
            print(job['name'],query['id'],query['source']['input_sha256'],'objects='+str(query['index']['objects']),
                  'candidates='+str(report['api_candidates']),'expected='+str(report['expected_rank']),flush=True)
    save_json(args.out/'report.json',{'engine':engine.status(),'transport':'local HTTP parser over byte transport; no network socket','items':reports})
    save_json(args.out/'ui-fixtures.json',ui)


if __name__=='__main__':main()
