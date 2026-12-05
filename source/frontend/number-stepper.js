'use strict';
// Explicit controls stay visible in every browser/theme, unlike native spin buttons.
for(const id of ['quick-steps','generation-steps']){
  const input=document.getElementById(id);if(!input||input.closest('.number-stepper'))continue;
  const wrapper=document.createElement('span');wrapper.className='number-stepper';input.before(wrapper);
  const button=(label,delta)=>{const b=document.createElement('button');b.type='button';b.textContent=delta<0?'−':'+';b.setAttribute('aria-label',label);b.onclick=()=>{if(input.disabled)return;delta<0?input.stepDown():input.stepUp();input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));sync();};return b;};
  const minus=button((globalThis.studioEnglish ? "Decrease steps" : "Уменьшить число шагов"),-1),plus=button((globalThis.studioEnglish ? "Increase steps" : "Увеличить число шагов"),1);wrapper.append(minus,input,plus);
  function sync(){minus.disabled=input.disabled||Number(input.value)<=Number(input.min);plus.disabled=input.disabled||Number(input.value)>=Number(input.max);}
  input.addEventListener('input',sync);input.addEventListener('change',sync);new MutationObserver(sync).observe(input,{attributes:true,attributeFilter:['disabled','min','max']});sync();
}
