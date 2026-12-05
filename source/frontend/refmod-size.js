'use strict';
(function(root){
 const aspects=['3:4','4:3','9:16','16:9','1:1','2:3','3:2'],budgets=[.5,1,1.5,2];
 function dimensions(aspect,mp){
  if(!aspects.includes(aspect)||!budgets.includes(Number(mp)))throw Error((globalThis.studioEnglish ? "Choose the photo size and aspect ratio." : "Выберите формат и размер фото."));
  const [a,b]=aspect.split(':').map(Number),ratio=a/b;let best,score=Infinity;
  for(let w=320;w<=2048;w+=32){const h=Math.round(w/ratio/32)*32;if(h<320||h>2048)continue;
   const cost=Math.abs(Math.log(w*h/(Number(mp)*1e6)))+5*Math.abs(Math.log((w/h)/ratio));
   if(cost<score){score=cost;best=[w,h];}
  }return best;
 }
 function matching(w,h){for(const aspect of aspects)for(const mp of budgets){const [x,y]=dimensions(aspect,mp);if(x===w&&y===h)return {aspect,mp};}return null;}
 function photoLoad(w,h,count){
  if(![w,h,count].every(Number.isInteger)||w<320||h<320||w>2048||h>2048||w%32||h%32||count<0||count>32)return null;
  const tokensPerPhoto=w*h/1024;
  return {tokensPerPhoto,totalTokens:tokensPerPhoto*count,equivalentPerPhoto:w*h/(672*1024),equivalentTotal:w*h*count/(672*1024),overBudget:tokensPerPhoto*count>65536};
 }
 const api={aspects,budgets,dimensions,matching,photoLoad};
 if(typeof module==='object'&&module.exports)module.exports=api;else root.studioRefmodSize=api;
})(typeof window==='undefined'?globalThis:window);
