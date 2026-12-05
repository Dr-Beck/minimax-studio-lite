'use strict';
(() => {
  const input=$('seed'),oldLabel=input.closest('label');
  const widget=window.StudioSeedControl(input,()=>remember(state.project?'scene':'idea'));
  oldLabel.remove();widget.box.id='seed-options';widget.box.insertAdjacentHTML('beforeend',("<studio-help label=\"" + (globalThis.studioEnglish ? "What is a seed?" : "Зачем нужен Seed?") + "\" text=\"" + (globalThis.studioEnglish ? "The seed controls random variation. Changing settings can change the result even with the same seed." : "Число задаёт случайный вариант следующей генерации. Одинаковый Seed не гарантирует совпадения при изменении настроек.") + "\" example=\"" + (globalThis.studioEnglish ? "keep 42 when comparing settings or choose a random seed for a new take." : "оставьте 42 при сравнении двух настроек или выберите случайный вариант для нового дубля.") + "\"></studio-help>"));$('creation-options').append(widget.box);
  const roll=document.createElement('button');roll.id='seed-randomize';roll.type='button';roll.textContent='🎲';roll.title=(globalThis.studioEnglish ? "Pick a new seed without starting generation" : "Новый сид — без запуска генерации");roll.setAttribute('aria-label',(globalThis.studioEnglish ? "New seed" : "Новый сид"));
  const label=widget.box.querySelector('label'),heading=document.createElement('div'),help=widget.box.querySelector('studio-help');heading.className='seed-heading';heading.append(label.firstChild,help,roll);label.before(heading);
  roll.onclick=()=>{input.value=String(Math.floor(Math.random()*Number.MAX_SAFE_INTEGER));const mode=widget.box.querySelector('select');mode.value='fixed';mode.dispatchEvent(new Event('change'));};
  window.studioSeed=widget;
  const update=window.studioUX.update;
  window.studioUX.update=()=>{update();const s=state.project?(draft('scene')?.values||sceneObject()):(draft('idea')?.values||{seed:42,seed_mode:'random'});widget.set(s,state.busy||!state.online);roll.disabled=state.busy||!state.online;};
  window.studioUX.update();
})();
