'use strict';
// Presentation cache only. Never restores API keys, readiness or model selection.
(() => {
  // Share only simultaneous reads, with independent cancellation per caller.
  function sharedRead(path){
    let pending=null;
    return {
      invalidate(){pending=null;},
      get(signal){
        if(signal?.aborted)return Promise.reject(signal.reason);
        if(!pending){
          const request=fetch(path,{cache:'no-store',signal:AbortSignal.timeout(30000)});
          pending=request;
          request.then(()=>{if(pending===request)pending=null;},()=>{if(pending===request)pending=null;});
        }
        const response=pending.then(value=>value.clone());
        if(!signal)return response;
        return new Promise((resolve,reject)=>{
          const abort=()=>reject(signal.reason);signal.addEventListener('abort',abort,{once:true});
          response.then(value=>{signal.removeEventListener('abort',abort);resolve(value);},error=>{signal.removeEventListener('abort',abort);reject(error);});
        });
      }
    };
  }
  const settings=sharedRead('/api/settings'),viewStatus=sharedRead('/api/status?view=1');
  window.studioSettingsInvalidate=()=>settings.invalidate();
  window.studioSettingsRead=signal=>settings.get(signal);
  window.studioViewStatusRead=signal=>viewStatus.get(signal);
  const key='minimax:chrome:v1';let cached={};
  try{cached=JSON.parse(sessionStorage.getItem(key)||'{}');}catch{}
  const write=()=>{try{sessionStorage.setItem(key,JSON.stringify(cached));}catch{}};
  const summary=document.querySelector('#flowers-writer>summary');
  const isModel = name => typeof name === 'string' && !!name.trim() && !['Выбрать сценариста', 'Choose a writer', 'Choose scriptwriter'].includes(name);
  if(summary&&isModel(cached.writer?.name)){
    summary.querySelector('.writer-model-name').textContent=cached.writer.name.slice(0,180);
    const chip=summary.querySelector('.writer-effort-chip');chip.textContent=String(cached.writer.effort||'').slice(0,12);chip.hidden=!chip.textContent;
  }
  window.studioChromeCache={
    saveWriter(name,effort,status){
      if(!status||!isModel(name)){
        if(cached.writer){delete cached.writer;write();}
        return;
      }
      cached.writer={name,effort};write();
    }
  };
  // Measure the shared chrome once for every workspace and every theme.
  const chromeObserver=new ResizeObserver(measureChrome);
  function measureChrome(){
    let sticky=0;
    for(const element of document.querySelectorAll('body>header.studio-header,body>nav.studio-nav,#studio-progress')){
      chromeObserver.observe(element);
      const height=element.getBoundingClientRect().height,position=getComputedStyle(element).position;
      if(element.matches('header'))document.documentElement.style.setProperty('--studio-header-height',height+'px');
      if(position==='sticky'||position==='fixed')sticky+=height;
    }
    document.documentElement.style.setProperty('--studio-sticky-top',(sticky+16)+'px');
  }
  document.addEventListener('DOMContentLoaded',measureChrome,{once:true});
  new MutationObserver(measureChrome).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
  measureChrome();
})();
