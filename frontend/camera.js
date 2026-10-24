'use strict';
/* Local capture only. This component has no network or persistence API. */
class BagVisionCamera {
 constructor(dialog) {
  this.dialog=dialog;this.video=dialog.querySelector('video');this.image=dialog.querySelector('[data-camera-image]');
  this.message=dialog.querySelector('[data-camera-message]');this.nativeInput=dialog.querySelector('[data-camera-native]');
  this.active=false;this.generation=0;this.stream=null;this.file=null;this.url=null;this.facing='environment';
  dialog.addEventListener('click',event=>{
   const button=event.target.closest('[data-camera-action]');if(!button)return;
   const action=button.dataset.cameraAction;
   if(action==='cancel')this.close();
   if(action==='retry')void this.start();
   if(action==='retake'){if(this.captureMethod==='native')this.chooseNative();else void this.start();}
   if(action==='switch'){this.facing=this.facing==='environment'?'user':'environment';void this.start();}
   if(action==='shoot')void this.shoot();
   if(action==='use')this.use();
   if(action==='native')this.chooseNative();
   if(action==='files'){const callback=this.onFiles;this.close();callback?.();}
  });
  this.nativeInput.addEventListener('change',()=>{
   const file=this.nativeInput.files?.[0];this.nativeInput.value='';
   if(file&&this.active){this.generation++;this.stop();this.review(file);}
  });
  this.nativeInput.addEventListener('cancel',()=>{if(this.active)this.view('error','Съёмка отменена. Можно повторить или выбрать готовый файл.');});
  dialog.addEventListener('cancel',()=>this.close());
  dialog.addEventListener('close',()=>{if(!dialog.open)this.dispose();});
  this.image.addEventListener('error',()=>{if(this.active&&this.file){this.clearPhoto();this.view('error','Не удалось прочитать снимок. Сделайте новый или выберите другой файл.');}});
 }
 button(action){return this.dialog.querySelector(`[data-camera-action="${action}"]`);}
 view(mode,message='') {
  this.mode=mode;this.message.textContent=message;
  this.video.hidden=mode!=='live'&&mode!=='loading';this.image.hidden=mode!=='review';
  this.button('shoot').hidden=mode!=='live';this.button('shoot').disabled=mode!=='live';
  this.button('switch').hidden=mode!=='live';
  this.button('use').hidden=mode!=='review';this.button('retake').hidden=mode!=='review';
  this.button('retry').hidden=!['error','native'].includes(mode);
  this.dialog.setAttribute('aria-busy',String(['loading','encoding'].includes(mode)));
 }
 open(onUse,onFiles) {
  this.dispose();this.onUse=onUse;this.onFiles=onFiles;this.active=true;this.facing='environment';
  this.dialog.showModal();void this.start();
 }
 stop() {
  if(this.stream){for(const track of this.stream.getTracks()){track.onended=null;track.stop();}this.stream=null;}
  this.video.onloadeddata=null;this.video.pause();this.video.srcObject=null;
 }
 clearPhoto(){if(this.url)URL.revokeObjectURL(this.url);this.url=null;this.file=null;this.image.removeAttribute('src');}
 dispose(){this.active=false;this.generation++;this.stop();this.clearPhoto();this.nativeInput.value='';this.onUse=null;this.onFiles=null;}
 close(){this.dispose();if(this.dialog.open)this.dialog.close();}
 chooseNative(){
  if(!this.active)return;
  this.generation++;this.stop();this.clearPhoto();this.captureMethod='native';
  this.view('native','Сделайте снимок в камере устройства. Затем проверьте его здесь.');
  this.nativeInput.value='';this.nativeInput.click();
 }
 async start() {
  if(!this.active)return;
  this.captureMethod='web';
  const generation=++this.generation;this.stop();this.clearPhoto();this.view('loading','Разрешите доступ к камере. Микрофон не запрашивается.');
  if(!globalThis.isSecureContext){this.view('error','Камера в приложении доступна через HTTPS или localhost. Откройте опубликованный HTTPS-адрес либо localhost на этом компьютере. Можно выбрать готовый файл.');return;}
  if(!navigator.mediaDevices?.getUserMedia){this.view('error','Браузер не поддерживает съёмку в приложении. Используйте системную камеру устройства или выберите готовый файл.');return;}
  try {
   const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:this.facing},width:{ideal:1280},height:{ideal:960}}});
   if(!this.active||generation!==this.generation){stream.getTracks().forEach(track=>track.stop());return;}
   this.stream=stream;this.video.srcObject=stream;
   for(const track of stream.getTracks())track.onended=()=>{
    if(this.active&&generation===this.generation){this.generation++;this.stop();this.view('error','Камера отключилась. Подключите её и повторите или выберите файл.');}
   };
   const ready=()=>{if(this.active&&generation===this.generation&&this.video.videoWidth&&this.video.readyState>=2)this.view('live','Поместите сумку целиком в кадр.');};
   this.video.onloadeddata=ready;await this.video.play();ready();
  }catch(error){
   if(!this.active||generation!==this.generation)return;
   this.stop();
   const messages={NotAllowedError:'Доступ к камере запрещён. Разрешите камеру в настройках сайта браузера или выберите файл.',SecurityError:'Браузер запретил доступ к камере. Проверьте разрешение сайта или выберите файл.',NotFoundError:'Камера не найдена. Подключите веб-камеру или выберите файл.',DevicesNotFoundError:'Камера не найдена. Выберите готовый файл.',NotReadableError:'Камера занята или недоступна. Закройте другие приложения с камерой и повторите либо выберите файл.',TrackStartError:'Камера занята или недоступна. Выберите файл или повторите позже.',OverconstrainedError:'Эта камера не поддерживает выбранный режим. Попробуйте другую камеру или выберите файл.',AbortError:'Не удалось включить камеру. Повторите или выберите файл.'};
   this.view('error',messages[error?.name]||'Не удалось открыть камеру. Повторите или выберите готовый файл.');
  }
 }
 async shoot() {
  if(!this.active||this.mode!=='live')return;
  if(!this.video.videoWidth||!this.video.videoHeight){this.message.textContent='Камера ещё готовится. Подождите и нажмите «Снять».';return;}
  const generation=++this.generation;
  this.view('encoding','Подготавливаем снимок…');
  try{
   const scale=Math.min(1,1000/Math.max(this.video.videoWidth,this.video.videoHeight));
   const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(this.video.videoWidth*scale));canvas.height=Math.max(1,Math.round(this.video.videoHeight*scale));
   const context=canvas.getContext('2d');if(!context)throw new Error();context.drawImage(this.video,0,0,canvas.width,canvas.height);
   this.stop();
   const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.85));
   if(!this.active||generation!==this.generation)return;
   if(!blob)throw new Error();
   this.review(new File([blob],'bag-photo-'+Date.now()+'.jpg',{type:'image/jpeg'}));
  }catch{if(this.active&&generation===this.generation){this.stop();this.view('error','Не удалось подготовить снимок. Переснимите или выберите файл.');}}
 }
 review(file){
  this.stop();this.clearPhoto();
  if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>5*1024*1024){this.view('error','Нужен JPEG, PNG или WebP до 5 МБ. Измените формат в камере устройства или выберите другой файл.');return;}
  this.file=file;this.url=URL.createObjectURL(file);this.image.src=this.url;
  this.view('review','Проверьте снимок. Он ещё не добавлен в форму и не отправлен.');this.button('use').focus();
 }
 use(){
  if(!this.active||this.mode!=='review'||!this.file)return;
  try{this.onUse(this.file);this.close();}catch(error){this.message.textContent=error.message||'Не удалось добавить фото в форму. Выберите другой файл.';}
 }
}
