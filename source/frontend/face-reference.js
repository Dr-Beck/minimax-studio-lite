'use strict';
window.studioFaceReference = {
  choose(take) {
    const contract = take?.config?.render_spec?.input_contract || {};
    const mods = contract.refmods || [];
    const assets = [...(contract.pictures || []), ...(contract.videos || [])];
    const rows = mods.map(x => ({id:x.id, asset:x, text:`${(globalThis.studioEnglish?"Character photo from mod: ":"Фото персонажа из мода: ")}${x.name}`}));
    for (const x of assets) if (['image','video'].includes(x.kind) && !rows.some(r=>r.id===x.id)) {
      rows.push({id:x.id, asset:x, text:`${x.kind==='image'?(globalThis.studioEnglish?"Photo":"Фото"):(globalThis.studioEnglish?"Video":"Видео")}: ${x.name || x.id}`});
    }
    rows.push({id:'video', text:take?.config?.clip_replacement ? (globalThis.studioEnglish?"Face from source video":"Лицо из исходного видео") : (globalThis.studioEnglish?"Face from finished take (without source photos)":"Лицо из готового дубля (без исходных фото)")});
    return new Promise(resolve => {
      const dialog=document.createElement('dialog'), title=document.createElement('h2'), label=document.createElement('label');
      title.textContent=(globalThis.studioEnglish?"Which reference should be used to refine the face?":"По какому образцу уточнять лицо?");
      label.textContent=(globalThis.studioEnglish?"Appearance source":"Источник внешности");
      const select=document.createElement('select');
      for(const row of rows){const option=document.createElement('option');option.value=row.id;option.textContent=row.text;select.append(option);}
      label.append(select);
      const photoLabel=document.createElement('label'), photo=document.createElement('select');photoLabel.textContent=(globalThis.studioEnglish?"Photo in mod":"Фото внутри мода");photoLabel.append(photo);photoLabel.hidden=true;
      const help=document.createElement('p');help.textContent=(globalThis.studioEnglish?"A clear face photo is taken from the selected mod. This pass is intended for a video with one person. The original take is preserved.":"Из выбранного мода берётся чёткое фото лица. Этот проход предназначен для ролика с одним человеком. Исходный дубль сохранится.");
      const actions=document.createElement('div');actions.className='actions';
      const cancel=document.createElement('button'), run=document.createElement('button');
      cancel.textContent=(globalThis.studioEnglish?"Cancel":"Отмена");run.textContent=(globalThis.studioEnglish?"Refine face":"Уточнить лицо");run.className='primary';
      const area=document.createElement('div'), chooseArea=document.createElement('button'), clearArea=document.createElement('button'), canvas=document.createElement('canvas'), areaStatus=document.createElement('p');
      chooseArea.type=clearArea.type='button';chooseArea.textContent=(globalThis.studioEnglish?"Select face region":"Выбрать область лица");clearArea.textContent=(globalThis.studioEnglish?"Clear region":"Сбросить область");
      cancel.title=(globalThis.studioEnglish?"Close without processing":"Закрыть выбор без обработки");run.title=(globalThis.studioEnglish?"Use the selected reference to process the face":"Использовать выбранный образец для обработки лица");chooseArea.title=(globalThis.studioEnglish?"Open photo to select a face region":"Открыть фото для выбора области лица");clearArea.title=(globalThis.studioEnglish?"Clear the selected face region":"Убрать выделение области лица");
      canvas.style.cssText='max-width:100%;max-height:45vh;touch-action:none;cursor:crosshair';canvas.hidden=true;
      areaStatus.setAttribute('role','status');area.append(chooseArea,clearArea,canvas,areaStatus);area.hidden=true;
      let chosenAsset=null, region=null, image=null, startPoint=null;
      const safeURL=url=>typeof url==='string'&&/^\/(?:media|api)\//.test(url)&&!/[\\\r\n]/.test(url)?url:'';
      const updateArea=()=>{region=null;image=null;canvas.hidden=true;areaStatus.textContent='';clearArea.hidden=true;
        const mod=mods.find(x=>x.id===select.value), asset=mod?photo.selectedOptions[0]?._asset:rows.find(x=>x.id===select.value)?.asset;
        chosenAsset=asset?.original?.kind==='image'?asset.original:asset;
        area.hidden=!(chosenAsset?.kind==='image'&&safeURL(chosenAsset.url));
      };
      function draw(){if(!image)return;const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0,canvas.width,canvas.height);if(region){ctx.strokeStyle='#ffed28';ctx.lineWidth=3;ctx.strokeRect(region.x*canvas.width,region.y*canvas.height,region.width*canvas.width,region.height*canvas.height);}}
      chooseArea.onclick=async()=>{try{const current=chosenAsset, img=new Image();img.src=safeURL(current.url);await img.decode();if(current!==chosenAsset)return;image=img;const scale=Math.min(1,900/img.naturalWidth,500/img.naturalHeight);canvas.width=Math.max(1,Math.round(img.naturalWidth*scale));canvas.height=Math.max(1,Math.round(img.naturalHeight*scale));canvas.hidden=false;areaStatus.textContent=(globalThis.studioEnglish?"Outline one portrait with a mouse or finger. The original reference remains intact.":"Обведите мышью или пальцем один портрет. Исходный референс останется целым.");draw();}catch{areaStatus.textContent=(globalThis.studioEnglish?"Could not open the source photo for region selection.":"Не удалось открыть исходное фото для выбора области.");}};
      const point=e=>{const b=canvas.getBoundingClientRect();return {x:Math.max(0,Math.min(1,(e.clientX-b.left)/b.width)),y:Math.max(0,Math.min(1,(e.clientY-b.top)/b.height))};};
      canvas.onpointerdown=e=>{startPoint=point(e);canvas.setPointerCapture(e.pointerId);e.preventDefault();};
      canvas.onpointermove=e=>{if(!startPoint)return;const end=point(e);region={x:Math.min(startPoint.x,end.x),y:Math.min(startPoint.y,end.y),width:Math.abs(end.x-startPoint.x),height:Math.abs(end.y-startPoint.y)};draw();};
      canvas.onpointerup=e=>{if(!startPoint)return;canvas.onpointermove(e);startPoint=null;if(!region.width||!region.height){region=null;draw();return;}clearArea.hidden=false;areaStatus.textContent=(globalThis.studioEnglish?"Region selected for FaceRefine; the full photo remains the H3 reference.":"Область выбрана для FaceRefine; полное фото остаётся референсом H3.");};
      canvas.onpointercancel=()=>{startPoint=null;region=null;draw();};
      clearArea.onclick=()=>{region=null;clearArea.hidden=true;areaStatus.textContent=(globalThis.studioEnglish?"Region cleared.":"Область сброшена.");draw();};
      photo.onchange=updateArea;
      let loadVersion=0;
      const loadPhotos=async()=>{
        area.hidden=true;region=null;chosenAsset=null;
        const version=++loadVersion, mod=mods.find(x=>x.id===select.value);photo.replaceChildren();photoLabel.hidden=!mod;
        help.textContent=select.value==='video'?(globalThis.studioEnglish?"The face reference comes from a video frame; source photographs are not used. A separate take is saved.":"Образец лица берётся из кадра видео, исходные фотографии не используются. Сохраняется отдельный дубль."):mod?(globalThis.studioEnglish?"Choose a photo inside the mod or automatic selection of a clear face. Photo-based processing is intended for one person. The original take is preserved.":"Выберите фото внутри мода или автоматический поиск чёткого лица. Проход по фото рассчитан на одного человека. Исходный дубль сохранится."):(globalThis.studioEnglish?"The face comes from the selected reference. Photo-based processing is intended for one person. The original take is preserved.":"Лицо берётся из выбранного референса. Проход по фото рассчитан на одного человека. Исходный дубль сохранится.");
        if(!mod){updateArea();run.disabled=false;return;}
        const auto=document.createElement('option');auto.value='';auto.textContent=(globalThis.studioEnglish?"Automatically select a clear face":"Автоматически выбрать чёткое лицо");photo.append(auto);run.disabled=true;
        try{
          const response=await fetch('/api/refmods/'+encodeURIComponent(mod.id));if(!response.ok)throw new Error((globalThis.studioEnglish?"Could not read the character photo.":"Не удалось прочитать фото персонажа."));
          const card=await response.json();if(version!==loadVersion)return;
          for(const asset of card.sources||[]){const original=asset.original||asset,option=document.createElement('option');option.value=original.id;option.textContent=original.name||original.id;option._asset=asset;photo.append(option);}
          updateArea();run.disabled=false;
        }catch(error){if(version===loadVersion)help.textContent=error.message;}
      };
      let answered=false;
      const finish=value=>{if(answered)return;answered=true;dialog.close();dialog.remove();resolve(value);};
      cancel.onclick=()=>finish(null);run.onclick=()=>finish({face_reference_id:select.value,...(!photoLabel.hidden&&photo.value?{face_reference_asset_id:photo.value}:{}),...(region&&chosenAsset?{face_reference_asset_id:chosenAsset.id,face_reference_region:region}:{})});
      select.onchange=loadPhotos;
      dialog.addEventListener('cancel',event=>{event.preventDefault();finish(null);});
      actions.append(cancel,run);dialog.append(title,label,photoLabel,help,area,actions);document.body.append(dialog);dialog.showModal();select.focus();loadPhotos();
    });
  },
  description(take) {
    const ref=take?.face_refine?.report?.reference;
    if(!ref)return '';
    if(ref.kind==='refmod')return `${(globalThis.studioEnglish?"Face refined using photo “":"Лицо уточнено по фото «")}${ref.source_name}${(globalThis.studioEnglish?"” from mod “":"» из мода «")}${ref.name}»`;
    if(ref.kind==='asset')return `${(globalThis.studioEnglish?"Face refined using reference “":"Лицо уточнено по референсу «")}${ref.name}»`;
    return ref.kind==='source_video'?(globalThis.studioEnglish?"Face refined using the source video":"Лицо уточнено по исходному видео"):(globalThis.studioEnglish?"Face refined using a frame from the finished take":"Лицо уточнено по кадру готового дубля");
  }
};
