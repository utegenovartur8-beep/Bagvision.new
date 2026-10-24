"""Manual ROI check fixed from visual annotation, with real model; no live data writes."""
import json,base64,io
from pathlib import Path
from PIL import Image,ImageDraw
from backend.engines import NeuralEngine

def main():
    Path('data/audit-20261021').mkdir(parents=True,exist_ok=True)
    engine=NeuralEngine(device='cpu',allow_download=False)
    root=Path('experiments/five-bags');manifest=json.loads((root/'manifest.json').read_text());refs=[]
    def decode(path):
     raw=Path(path).read_bytes();return engine.decode({'type':'image/jpeg','data':base64.b64encode(raw).decode()})
    for ref in manifest['references']:
     _,f=decode(root/ref['path'])
     try:engine.validate_reference(f)
     except ValueError:continue
     refs.append((ref['bag_id'],f))
    data,f=decode(root/'images/IMG_4348.jpeg')
    box=[.115,.005,1,.935];manual=engine.extract_region(data,box);_,before=engine.retrieve(f,refs,.8,.06);_,after=engine.retrieve(manual,refs,.8,.06)
    im=Image.open(io.BytesIO(data)).convert('RGB');mark=im.copy();draw=ImageDraw.Draw(mark)
    for region in f.get('regions',[]):
     b=region['box'];draw.rectangle([b[0]*im.width,b[1]*im.height,b[2]*im.width,b[3]*im.height],outline='orange',width=4)
    draw.rectangle(manual['crop_box'],outline='turquoise',width=6);mark.save('data/audit-20261021/bag2-regions.png')
    result={'scope':'Real weights; one manually annotated new view, labels from existing manifest. No reference changes.',
     'case':'IMG_4348.jpeg','expected':'bag_2','selection_required_before':f['multiple_objects'],'regions':f.get('regions'),
     'before_diagnostic_ranking':before,'manual_region':box,'after_ranking':after,'selected_pixels':manual['crop_box']}
    Path('data/audit-20261021/manual-known.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":main()
