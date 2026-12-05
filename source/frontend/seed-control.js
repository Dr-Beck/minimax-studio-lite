'use strict';
window.StudioSeedControl = function(input, onChange) {
  const box=document.createElement('div');box.className='studio-seed-control';
  const label=document.createElement('label');label.textContent='Seed';
  const mode=document.createElement('select');mode.setAttribute('aria-label',(globalThis.studioEnglish ? "Seed mode" : "Режим Seed"));
  for(const [value,text] of [['random',(globalThis.studioEnglish ? "Random" : "Случайный")],['fixed',(globalThis.studioEnglish ? "Fixed" : "Фиксированный")]]){const o=document.createElement('option');o.value=value;o.textContent=text;mode.append(o);}
  input.type='number';input.min='0';input.max='9007199254740991';input.step='1';input.required=true;input.setAttribute('aria-label','Seed');
  input.title=(globalThis.studioEnglish ? "Seed for the next generation" : "Число для следующей генерации");label.append(mode);box.append(label,input);
  let locked=false;
  const draw=()=>{mode.disabled=locked;input.readOnly=locked;input.disabled=locked||mode.value==='random';input.hidden=mode.value==='random';};
  mode.onchange=()=>{draw();onChange();};input.addEventListener('input',()=>{if(input.validity.valid)onChange();});
  return {box, values:()=>({seed:Number(input.value),seed_mode:mode.value}),set(s={},busy=false){locked=busy;if(document.activeElement!==input)input.value=s.seed??42;mode.value=s.seed_mode||'fixed';draw();},valid:()=>mode.value==='random'||input.reportValidity()};
};
