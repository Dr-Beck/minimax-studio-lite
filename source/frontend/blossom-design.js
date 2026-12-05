'use strict';
// Decoration-only companion of blossom-design.css: petals, sparkles, soft clouds, heart burst.
// Never touches controls, requests or saves; only the blossom theme renders it.
(() => {
  const blossom=()=>['blossom','blossom-dark'].includes(document.documentElement.dataset.theme);
  const PETALS=['🌸','💗','🩷','✨','🫧','💮','🎀','💕'];
  const rand=(a,b)=>a+Math.random()*(b-a);
  let backdrop, bursts;
  const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
  function build(){
    backdrop=document.createElement('div');backdrop.className='blossom-backdrop';backdrop.setAttribute('aria-hidden','true');
    const clouds=[
      ['left:-8rem;top:6rem;width:24rem;height:24rem;background:#ffc9dc73'],
      ['right:-6rem;top:33%;width:24rem;height:24rem;background:#e6d4ff8a'],
      ['bottom:0;left:33%;width:20rem;height:20rem;background:#ffdfc773'],
      ['right:25%;top:0;width:16rem;height:16rem;background:#c4f0df66'],
    ];
    for(const style of clouds){const d=document.createElement('div');d.className='blossom-cloud';d.style.cssText=style;backdrop.append(d);}
    for(let i=0;i<26;i++){
      const s=document.createElement('span');s.className='blossom-sparkle';s.textContent='✦';
      s.style.left=rand(0,100)+'%';s.style.top=rand(0,100)+'%';s.style.fontSize=rand(8,22)+'px';
      s.style.setProperty('--delay',rand(0,3)+'s');backdrop.append(s);
    }
    for(let i=0;i<16;i++){
      const p=document.createElement('span');p.className='blossom-petal';
      p.textContent=PETALS[Math.floor(Math.random()*PETALS.length)];
      p.style.left=rand(0,100)+'%';p.style.fontSize=rand(14,32)+'px';
      p.style.setProperty('--dur',rand(14,30)+'s');p.style.setProperty('--delay',rand(0,20)+'s');
      p.style.setProperty('--petal-opacity',rand(.35,.75).toFixed(2));
      p.style.setProperty('--petal-sway',rand(-60,60).toFixed(0)+'px');
      p.style.setProperty('--petal-spin',(Math.random()>.5?1:-1)*rand(120,360).toFixed(0)+'deg');
      backdrop.append(p);
    }
    document.body.append(backdrop);
  }
  function apply(){
    if(blossom()){if(!backdrop||!backdrop.isConnected)build();}
    else {
      if(backdrop){backdrop.remove();backdrop=null;}
      if(bursts){bursts.remove();bursts=null;}
    }
  }
  new MutationObserver(apply).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
  if(document.body)apply();else document.addEventListener('DOMContentLoaded',apply,{once:true});
  // Hearts burst only visually when the user already presses a primary action.
  document.addEventListener('click',e=>{
    if(!blossom()||reducedMotion.matches||document.hidden)return;
    const btn=e.target.closest('button.primary,#new-project');if(!btn||btn.disabled)return;
    const r=btn.getBoundingClientRect();
    if(!bursts||!bursts.isConnected){
      bursts=document.createElement('div');bursts.className='blossom-bursts';
      bursts.setAttribute('aria-hidden','true');document.body.append(bursts);
    }
    const flowers=btn.id==='new-project';
    const count=flowers?8:12;
    // Keep repeated clicks light; decoration never blocks the actual action.
    while(bursts.childElementCount>24-count)bursts.firstElementChild.remove();
    for(let i=0;i<count;i++){
      const s=document.createElement('span');s.className='blossom-heart';
      s.textContent=(flowers?['🌸','✨','💮','💗']:['💗','🩷','✨','💕'])[i%4];
      s.style.left=r.left+r.width/2+'px';s.style.top=r.top+'px';
      s.style.fontSize=rand(12,24)+'px';
      s.style.setProperty('--dx',rand(flowers?-55:-90,flowers?55:90).toFixed(0)+'px');
      s.style.setProperty('--dy',rand(flowers?-95:-180,-35).toFixed(0)+'px');
      bursts.append(s);
      setTimeout(()=>s.remove(),1650);
    }
  },{capture:true});
})();
