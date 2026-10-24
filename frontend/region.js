'use strict';
/* A selection is normalized to the displayed, server-normalized photo. No upload. */
class BagVisionRegion {
 close(){this.cancel?.();}
 async open(url,regions=[]) {
  const dialog=document.createElement('dialog');dialog.className='region-dialog';dialog.setAttribute('aria-label','Выберите сумку на фото');
  dialog.innerHTML='<div class="modal-head"><h2>Выберите сумку на фото</h2><button type="button" data-region-close aria-label="Закрыть">Закрыть</button></div><p>Нажмите найденную рамку или обведите свою сумку мышью либо пальцем. Проверьте область перед поиском.</p><p data-region-error role="alert"></p><canvas data-region-canvas aria-label="Фото для выделения сумки"></canvas><div data-region-options class="button-row"></div><details><summary>Задать границы с клавиатуры</summary><div class="region-fields"></div></details><p>Выбранная область · ручной выбор</p><canvas data-region-preview aria-label="Предпросмотр выбранной области"></canvas><div class="button-row"><button type="button" class="primary" data-region-use disabled>Искать по выбранной области</button><button type="button" data-region-close>Отмена</button></div>';
  document.body.append(dialog);dialog.showModal();
  const canvas=dialog.querySelector('[data-region-canvas]'),ctx=canvas.getContext('2d'),preview=dialog.querySelector('[data-region-preview]'),use=dialog.querySelector('[data-region-use]'),message=dialog.querySelector('[data-region-error]');
  preview.hidden=true;
  const image=new Image();let chosen=null,start=null,pointer=null,previous=null,closed=false,ready=false,resolveResult;
  message.textContent='Загружаем фотографию…';
  const result=new Promise(resolve=>resolveResult=resolve);
  const close=value=>{if(closed)return;closed=true;this.cancel=null;dialog.close();dialog.remove();resolveResult(value);};
  this.cancel=()=>close(null);
  dialog.addEventListener('cancel',event=>{event.preventDefault();close(null);});
  dialog.querySelectorAll('[data-region-close]').forEach(button=>button.onclick=()=>close(null));
  const fields=['Слева, %','Сверху, %','Справа, %','Снизу, %'].map(label=>{
   const item=document.createElement('label');item.textContent=label;const input=document.createElement('input');input.type='number';input.disabled=true;input.min=0;input.max=100;input.step=.1;item.append(input);dialog.querySelector('.region-fields').append(item);return input;
  });
  const draw=()=>{
   ctx.drawImage(image,0,0,canvas.width,canvas.height);
   const outline=(box,color,width)=>{ctx.strokeStyle=color;ctx.lineWidth=width;ctx.strokeRect(box[0]*canvas.width,box[1]*canvas.height,(box[2]-box[0])*canvas.width,(box[3]-box[1])*canvas.height);};
   regions.forEach((r,i)=>{outline(r.box,'#ffd166',2);ctx.fillStyle='#ffd166';ctx.font='bold 20px sans-serif';ctx.fillText(String(i+1),r.box[0]*canvas.width+5,r.box[1]*canvas.height+23);});if(chosen)outline(chosen,'#008c82',5);
  };
  const select=(box,updateFields=true)=>{
   if(!ready)return;chosen=box;draw();if(updateFields)fields.forEach((f,i)=>f.value=(box[i]*100).toFixed(1));
   const width=(box[2]-box[0])*image.naturalWidth,height=(box[3]-box[1])*image.naturalHeight;
   use.disabled=!(width>=32&&height>=32&&box.every(v=>Number.isFinite(v)&&v>=0&&v<=1));
   if(use.disabled){message.textContent='Выделите сумку целиком: область слишком мала или выходит за фото.';preview.hidden=true;preview.width=1;preview.height=1;return;}
   message.textContent='';preview.hidden=false;const scale=Math.min(1,320/width,240/height);preview.width=Math.ceil(width*scale);preview.height=Math.ceil(height*scale);
   preview.getContext('2d').drawImage(image,box[0]*image.naturalWidth,box[1]*image.naturalHeight,width,height,0,0,preview.width,preview.height);
  };
  fields.forEach(f=>f.oninput=()=>select(fields.map(v=>v.value.trim()===''?NaN:Number(v.value)/100),false));
  const point=event=>{const b=canvas.getBoundingClientRect();return [Math.max(0,Math.min(1,(event.clientX-b.left)/b.width)),Math.max(0,Math.min(1,(event.clientY-b.top)/b.height))];};
  canvas.onpointerdown=event=>{if(!ready||event.isPrimary===false||(event.button!=null&&event.button!==0))return;if(start)return;pointer=event.pointerId;previous=chosen?.slice()||null;start=point(event);canvas.setPointerCapture(event.pointerId);};
  canvas.onpointermove=event=>{if(!start||(event.pointerId!=null&&event.pointerId!==pointer))return;const p=point(event);if(Math.abs(p[0]-start[0])+Math.abs(p[1]-start[1])>.015)select([Math.min(start[0],p[0]),Math.min(start[1],p[1]),Math.max(start[0],p[0]),Math.max(start[1],p[1])]);};
  canvas.onpointerup=event=>{if(!start||(event.pointerId!=null&&event.pointerId!==pointer))return;const p=point(event);if(Math.abs(p[0]-start[0])+Math.abs(p[1]-start[1])<=.015){const hit=regions.find(r=>p[0]>=r.box[0]&&p[0]<=r.box[2]&&p[1]>=r.box[1]&&p[1]<=r.box[3]);if(hit)select(hit.box);}else select([Math.min(start[0],p[0]),Math.min(start[1],p[1]),Math.max(start[0],p[0]),Math.max(start[1],p[1])]);start=null;};
  canvas.onpointercancel=event=>{if(!start||(event?.pointerId!=null&&event.pointerId!==pointer))return;start=null;if(previous)select(previous);else{chosen=null;draw();use.disabled=true;preview.hidden=true;preview.width=1;preview.height=1;fields.forEach(f=>f.value='');message.textContent='Выделение отменено. Выберите сумку ещё раз.';}};use.onclick=()=>{if(!use.disabled)close(chosen);};
  image.src=url;
  void (async()=>{try{await image.decode();if(closed)return result;const scale=Math.min(1,800/image.naturalWidth,650/image.naturalHeight);canvas.width=Math.round(image.naturalWidth*scale);canvas.height=Math.round(image.naturalHeight*scale);ready=true;message.textContent='';draw();fields.forEach(f=>f.disabled=false);
   regions.forEach((r,i)=>{const b=document.createElement('button');b.type='button';b.textContent='Объект '+(i+1);b.onclick=()=>select(r.box);dialog.querySelector('[data-region-options]').append(b);});
  }catch{if(!closed)message.textContent='Не удалось загрузить фото. Закройте окно и повторите.';}})();
  return result;
 }
}
