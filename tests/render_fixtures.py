"""Real server snapshots for optional JS template checks, not browser emulation."""
import base64
import io
import json
import tempfile
from pathlib import Path
from PIL import Image, ImageDraw
from backend.store import Store


def main():
    with tempfile.TemporaryDirectory() as folder:
        store=Store(Path(folder)/'state.db', seed_demo=True)
        staff=store.session(store.login('staff')['token'])
        passenger=store.session(store.login('passenger')['token'])
        fixtures=[]
        def capture(name):
            for session in (passenger,staff):
                fixtures.append({'name':name+'-'+session['role'],'session':dict(session),'state':store.snapshot(session)})
        capture('initial')
        store.demo_control({'command':'start'},staff);store.tick(4)
        capture('sorting')
        store.demo_control({'command':'wrong'},staff)
        capture('wrong')
        alert=next(a for a in store.snapshot(staff)['alerts'] if a['kind']=='route')
        store.perform({'event_id':'fixture-claim-1','alert_id':alert['id'],'kind':'claim'},staff)
        store.demo_control({'command':'correct'},staff)
        store.perform({'event_id':'fixture-restore-1','alert_id':alert['id'],'kind':'restore'},staff)
        capture('restored')
        store.perform({'event_id':'fixture-close-1','alert_id':alert['id'],'kind':'close'},staff)
        store.demo_control({'command':'start'},staff);store.tick(4)
        capture('loaded')
        store.demo_control({'command':'delay'},staff)
        capture('delay')
        store.demo_control({'command':'ambiguous'},staff)
        capture('ambiguous')
        im=Image.new('RGB',(150,190),'white');draw=ImageDraw.Draw(im);draw.rectangle((25,30,125,170),fill='red');draw.line((55,35,55,165),fill='black',width=4)
        out=io.BytesIO();im.save(out,'PNG');image={'type':'image/png','data':base64.b64encode(out.getvalue()).decode()}
        store.register({'event_id':'fixture-register-1','name':'Проверка <script> и кавычек "','flight':'BV101','images':[image]},passenger)
        capture('registration')
        store.observe({'event_id':'fixture-upload-1','source':'upload','zone':'checkin','image':image},staff)
        capture('uploaded-synthetic-image')
        store.demo_control({'command':'reset'},staff)
        store.demo_control({'command':'correct'},staff)
        capture('missing-stage')
        print(json.dumps(fixtures,ensure_ascii=False))


if __name__=='__main__':main()
