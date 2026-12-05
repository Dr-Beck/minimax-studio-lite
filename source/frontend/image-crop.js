/* A crop is a new image file. The original is retained only for re-editing. */
(() => {
  const dialog=document.createElement('dialog');dialog.id='image-crop-dialog';
  dialog.setAttribute('aria-labelledby','crop-title');
  dialog.innerHTML=`<h2 id="crop-title">${(globalThis.studioEnglish?"Choose a frame area":"Выберите область кадра")}</h2><p id="crop-description">${(globalThis.studioEnglish?"Move the box. Drag its lower-right corner or use the slider to resize it.":"Перемещайте рамку. Потяните за нижний правый угол или измените её размер ползунком.")}</p><canvas id="crop-canvas" tabindex="0" aria-label="${(globalThis.studioEnglish?"Crop box. Use the arrow keys to move it.":"Рамка обрезки. Стрелки перемещают рамку.")}"></canvas><label>${(globalThis.studioEnglish?"Box size":"Размер рамки")}<input id="crop-size" type="range" min="1" max="5" step="0.01" value="1"></label><p id="crop-output" role="status"></p><p id="crop-error" role="alert"></p><div class="button-row"><button type="button" id="crop-reset">${(globalThis.studioEnglish?"Center":"По центру")}</button><button type="button" id="crop-cancel">${(globalThis.studioEnglish?"Cancel":"Отмена")}</button><button type="button" class="primary" id="crop-ok">${(globalThis.studioEnglish?"OK · save frame":"ОК · сохранить кадр")}</button></div>`;
  dialog.querySelector('#crop-reset').title=(globalThis.studioEnglish?"Reset the crop box":"Вернуть исходное положение рамки");dialog.querySelector('#crop-cancel').title=(globalThis.studioEnglish?"Close without selecting a frame":"Закрыть без выбора кадра");dialog.querySelector('#crop-ok').title=(globalThis.studioEnglish?"Use the selected image area":"Использовать выбранную область изображения");
  document.body.append(dialog);
  dialog.querySelector('#crop-description').insertAdjacentHTML('afterend',`<label id="crop-fit-label" hidden>${(globalThis.studioEnglish?"Fit to the common size":"Как привести к общему размеру")}<select id="crop-fit"><option value="crop">${(globalThis.studioEnglish?"Crop to box":"Обрезать по рамке")}</option><option value="pad">${(globalThis.studioEnglish?"Fit entire image with gray borders":"Вписать целиком с серыми полями")}</option></select></label>`);
  const el=id=>document.getElementById(id),canvas=el('crop-canvas'),ctx=canvas.getContext('2d');
  let active=null,drag=null;
  const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
  function fit(w,h,ratio){let rw=w,rh=w/ratio;if(rh>h){rh=h;rw=h*ratio;}return {x:(w-rw)/2,y:(h-rh)/2,w:rw,h:rh};}
  function bounded(){const a=active,r=a.rect;r.w=clamp(r.w,Math.min(a.base.w,32),a.base.w);r.h=r.w/a.ratio;r.x=clamp(r.x,0,a.image.naturalWidth-r.w);r.y=clamp(r.y,0,a.image.naturalHeight-r.h);}
  function draw(){
    if(!active)return;const a=active,r=a.rect,w=a.image.naturalWidth,h=a.image.naturalHeight;
    const padded=a.outputSize&&a.fit==='pad';el('crop-size').disabled=!!padded;el('crop-reset').disabled=!!padded;
    if(padded){
      const ow=a.outputSize.width,oh=a.outputSize.height,viewScale=Math.min(1,900/ow,Math.max(160,window.innerHeight*.46)/oh);
      canvas.width=Math.round(ow*viewScale);canvas.height=Math.round(oh*viewScale);
      const scale=Math.min(canvas.width/w,canvas.height/h),dw=w*scale,dh=h*scale;
      ctx.fillStyle='#808080';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(a.image,(canvas.width-dw)/2,(canvas.height-dh)/2,dw,dh);
      el('crop-output').textContent=`${(globalThis.studioEnglish?"Reference size: ":"Размер референса: ")}${ow} × ${oh}${(globalThis.studioEnglish?". Full photo, without cropping or stretching. Gray borders will also appear in the reference; they are not generated content.":". Фото целиком, без обрезки и растягивания. Серые поля тоже попадут в референс; это не дорисовка.")}`;return;
    }
    const scale=Math.min(1,900/w,Math.max(160,window.innerHeight*.46)/h);
    canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
    const sx=canvas.width/w,sy=canvas.height/h,x=r.x*sx,y=r.y*sy,rw=r.w*sx,rh=r.h*sy;
    ctx.drawImage(a.image,0,0,canvas.width,canvas.height);ctx.fillStyle='#0009';
    ctx.fillRect(0,0,canvas.width,y);ctx.fillRect(0,y+rh,canvas.width,canvas.height-y-rh);ctx.fillRect(0,y,x,rh);ctx.fillRect(x+rw,y,canvas.width-x-rw,rh);
    ctx.strokeStyle='#e1f7aa';ctx.lineWidth=2;ctx.strokeRect(x,y,rw,rh);
    ctx.lineWidth=.6;for(let i=1;i<3;i++){ctx.beginPath();ctx.moveTo(x+rw*i/3,y);ctx.lineTo(x+rw*i/3,y+rh);ctx.moveTo(x,y+rh*i/3);ctx.lineTo(x+rw,y+rh*i/3);ctx.stroke();}
    ctx.fillStyle='#e1f7aa';ctx.fillRect(x+rw-7,y+rh-7,14,14);
    el('crop-output').textContent=a.outputSize?`${(globalThis.studioEnglish?"Reference size: ":"Размер референса: ")}${a.outputSize.width} × ${a.outputSize.height}${(globalThis.studioEnglish?". Selected area ":". Выбранная область ")}${Math.round(r.w)} × ${Math.round(r.h)}${(globalThis.studioEnglish?"; aspect ratio is preserved.":"; пропорции сохраняются.")}`:`${(globalThis.studioEnglish?"Video aspect ratio ":"Формат видео ")}${a.aspect}${(globalThis.studioEnglish?" · selected area ":" · выбранная область ")}${Math.round(r.w)} × ${Math.round(r.h)}${(globalThis.studioEnglish?". Only this area will be sent to MiniMax.":". В MiniMax попадёт только эта область.")}`;
    el('crop-size').value=String(a.base.w/r.w);
  }
  function point(e){const b=canvas.getBoundingClientRect();return {x:(e.clientX-b.left)/b.width*active.image.naturalWidth,y:(e.clientY-b.top)/b.height*active.image.naturalHeight};}
  canvas.onpointerdown=e=>{if(!active||active.fit==='pad')return;const p=point(e),r=active.rect,b=canvas.getBoundingClientRect(),t=20*active.image.naturalWidth/b.width;drag={p,r:{...r},resize:Math.abs(p.x-r.x-r.w)<t&&Math.abs(p.y-r.y-r.h)<t};canvas.setPointerCapture(e.pointerId);e.preventDefault();};
  canvas.onpointermove=e=>{if(!drag||!active)return;const p=point(e),r=active.rect;if(drag.resize){r.w=clamp(drag.r.w+p.x-drag.p.x,Math.min(32,active.base.w),Math.min(active.image.naturalWidth-r.x,(active.image.naturalHeight-r.y)*active.ratio));r.h=r.w/active.ratio;}else{r.x=drag.r.x+p.x-drag.p.x;r.y=drag.r.y+p.y-drag.p.y;}bounded();draw();};
  canvas.onpointerup=canvas.onpointercancel=()=>drag=null;
  canvas.onkeydown=e=>{if(!active||active.fit==='pad'||!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))return;e.preventDefault();const step=(e.shiftKey?10:1)*active.image.naturalWidth/canvas.width;active.rect.x+=e.key==='ArrowLeft'?-step:e.key==='ArrowRight'?step:0;active.rect.y+=e.key==='ArrowUp'?-step:e.key==='ArrowDown'?step:0;bounded();draw();};
  el('crop-fit').onchange=()=>{if(active){active.fit=el('crop-fit').value;drag=null;draw();}};
  el('crop-size').oninput=()=>{const r=active.rect,cx=r.x+r.w/2,cy=r.y+r.h/2;r.w=active.base.w/Number(el('crop-size').value);r.h=r.w/active.ratio;r.x=cx-r.w/2;r.y=cy-r.h/2;bounded();draw();};
  el('crop-reset').onclick=()=>{active.rect={...active.base};draw();};
  function finish(value){if(!active)return;const a=active;active=null;drag=null;dialog.close();if(a.localURL)URL.revokeObjectURL(a.localURL);a.resolve(value);}
  el('crop-cancel').onclick=()=>finish(null);dialog.oncancel=e=>{e.preventDefault();finish(null);};
  el('crop-ok').onclick=async()=>{
    if(!active)return;const a=active;el('crop-ok').disabled=true;
    try{const r=a.rect,[aw,ah]=a.aspect.split(':').map(Number),factor=Math.min(1,4096/Math.max(r.w,r.h));
      const output=document.createElement('canvas');output.width=a.outputSize?.width||Math.max(1,Math.round(r.w*factor));output.height=a.outputSize?.height||Math.max(1,Math.round(output.width*ah/aw));
      const out=output.getContext('2d');
      if(a.outputSize&&a.fit==='pad'){
        const scale=Math.min(output.width/a.image.naturalWidth,output.height/a.image.naturalHeight),w=a.image.naturalWidth*scale,h=a.image.naturalHeight*scale;
        out.fillStyle='#808080';out.fillRect(0,0,output.width,output.height);out.drawImage(a.image,(output.width-w)/2,(output.height-h)/2,w,h);
      }else out.drawImage(a.image,r.x,r.y,r.w,r.h,0,0,output.width,output.height);
      const blob=await new Promise(resolve=>output.toBlob(resolve,'image/png'));if(!blob)throw new Error((globalThis.studioEnglish?"Could not save the frame.":"Не удалось сохранить кадр."));
      const crop={aspect_ratio:a.aspect,x:r.x/a.image.naturalWidth,y:r.y/a.image.naturalHeight,width:r.w/a.image.naturalWidth,height:r.h/a.image.naturalHeight};
      if(a.outputSize&&a.fit==='pad')Object.assign(crop,{mode:'pad',x:0,y:0,width:1,height:1});
      if(active===a)finish({file:new File([blob],a.name.replace(/\.[^.]+$/,'')+'-crop.png',{type:'image/png'}),original:a.original,crop});
    }catch(e){el('crop-error').textContent=e.message;}finally{el('crop-ok').disabled=false;}
  };
  window.addEventListener('resize',draw);
  window.studioCrop={
    async open(source,aspect,previous=null,name='image.png',outputSize=null){
      if(active)throw new Error((globalThis.studioEnglish?"Finish the current crop first.":"Сначала завершите текущую обрезку."));
      if(!/^[1-9]\d{0,4}:[1-9]\d{0,4}$/.test(aspect))throw new Error((globalThis.studioEnglish?"Select the video aspect ratio.":"Выберите формат видео."));
      const [aw,ah]=aspect.split(':').map(Number);if(aw/ah<.25||aw/ah>4)throw new Error((globalThis.studioEnglish?"Aspect ratios from 1:4 to 4:1.":"Пропорции от 1:4 до 4:1."));
      const inputURL=window.studioInputLibrary?.describe(source)?.url;
      const localURL=source instanceof Blob&&!inputURL?URL.createObjectURL(source):null,image=new Image();
      image.src=inputURL||localURL||source;
      try{await image.decode();}catch{if(localURL)URL.revokeObjectURL(localURL);throw new Error((globalThis.studioEnglish?"Could not open the image. Select PNG, JPEG or WebP.":"Не удалось открыть изображение. Выберите PNG, JPEG или WebP."));}
      if(image.naturalWidth*image.naturalHeight>64000000){if(localURL)URL.revokeObjectURL(localURL);throw new Error((globalThis.studioEnglish?"The image is too large: maximum 64 megapixels.":"Изображение слишком большое: максимум 64 мегапикселя."));}
      const ratio=aspect.split(':').map(Number).reduce((a,b)=>a/b),base=fit(image.naturalWidth,image.naturalHeight,ratio);
      return new Promise(resolve=>{active={image,ratio,base,rect:{...base},aspect,resolve,localURL,outputSize,fit:outputSize&&previous?.mode==='pad'?'pad':'crop',original:source instanceof File?source:null,name:source.name||name};
        el('crop-fit-label').hidden=!outputSize;el('crop-fit').value=active.fit;
        el('crop-description').textContent=outputSize?(globalThis.studioEnglish?"Crop to the box or fit the whole photo with borders. Set the common aspect ratio on the character card; cancel cropping to change it.":"Обрежьте по рамке или впишите фото целиком с полями. Общий формат задаётся в карточке персонажа; для его изменения отмените обрезку."):(globalThis.studioEnglish?"Move the box. Drag its lower-right corner or use the slider to resize it.":"Перемещайте рамку. Потяните за нижний правый угол или измените её размер ползунком.");
        if(previous?.aspect_ratio===aspect){active.rect={x:previous.x*image.naturalWidth,y:previous.y*image.naturalHeight,w:previous.width*image.naturalWidth,h:previous.height*image.naturalHeight};bounded();}
        el('crop-error').textContent='';el('crop-title').textContent=(globalThis.studioEnglish?"Select frame · ":"Выберите кадр · ")+aspect;dialog.showModal();draw();canvas.focus();});
    },
    append(form,item){form.append('file',item.file||item);if(item.crop){form.append('crop',JSON.stringify(item.crop));if(item.original)form.append('original_file',item.original);}},
    get isOpen(){return !!active;}
  };
})();
