'use strict';
(() => {
  const en = globalThis.studioEnglish;
  const text = (ru, english) => en ? english : ru;
  const themes = [
    ['dark',text('Тёмная','Dark')], ['light',text('Светлая','Light')],
    ['flowers',text('Розовая','Pink')], ['ocean',text('Морская','Ocean')],
    ['blossom',text('Кавайная','Kawaii')], ['blossom-dark',text('Кавайная тёмная','Kawaii dark')]
  ];
  let sequence=0;
  const apply=async value=>{const current=++sequence;value=themes.some(x=>x[0]===value)?value:'flowers';if(['blossom','blossom-dark'].includes(value))await window.studioPrepareBlossomFonts?.();if(current===sequence)document.documentElement.dataset.theme=value;};
  const section=document.createElement('section');
  section.className='theme-settings';
  section.innerHTML='<h3>'+text('Внешний вид','Appearance')+'</h3><label>'+text('Тема','Theme')+'<select id="studio-theme"></select></label>';
  const select=section.querySelector('select');
  for(const [value,title] of themes)select.append(new Option(title,value));
  select.value=document.documentElement.dataset.theme;
  select.onchange=()=>{apply(select.value);try{localStorage.setItem('minimax:theme',select.value);}catch{}};
  window.addEventListener('storage',e=>{if(e.key==='minimax:theme'){select.value=themes.some(x=>x[0]===e.newValue)?e.newValue:'flowers';apply(select.value);}});

  const root = document.documentElement;
  let saved = root.dataset.language || 'auto';
  const system = root.dataset.systemLanguage === 'en' ? 'English' : 'Русский';
  const controls = [];
  function languageControl(id) {
    const row = document.createElement('div');
    row.className = 'interface-language';
    row.innerHTML = '<label>'+text('Язык интерфейса / Language','Language / Язык')+
      '<select></select></label><button type="button" hidden></button><small role="status"></small>';
    const field = row.querySelector('select'), reload = row.querySelector('button'), note = row.querySelector('small');
    field.id = id;
    field.add(new Option(text('Как в Windows','Use Windows language')+' · '+system,'auto'));
    field.add(new Option('Русский','ru'));
    field.add(new Option('English','en'));
    field.value = saved;
    reload.textContent = text('Обновить страницу','Reload page');
    reload.onclick = () => location.reload();
    controls.push({field, reload, note});
    field.onchange = async () => {
      const language = field.value;
      for (const c of controls) c.field.disabled = true;
      note.textContent = text('Сохраняем…','Saving…');
      try {
        const response = await fetch('/api/interface-language', {
          method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({language})
        });
        if (!response.ok) throw new Error();
        const prefs = await response.json();
        saved = prefs.language;
        root.dataset.language = saved;
        for (const c of controls) {
          c.field.value = saved;
          c.reload.hidden = prefs.effective === root.lang;
          c.note.textContent = c.reload.hidden ? text('Сохранено','Saved') :
            text('Язык сохранён. Сохраните правки перед обновлением страницы.','Language saved. Save your edits before reloading the page.');
          if (!c.reload.hidden) c.reload.textContent = prefs.effective === 'en' ? 'Switch to English' : 'Перейти на русский';
        }
      } catch {
        field.value = saved;
        note.textContent = text('Не удалось сохранить язык. Повторите выбор.','Could not save the language. Please try again.');
      } finally {
        for (const c of controls) c.field.disabled = false;
      }
    };
    return row;
  }
  section.querySelector('h3').after(languageControl('studio-language'));
  function attach() {
    document.getElementById('studio-settings-links')?.after(section);
    const heading = document.querySelector('#connections-dialog .section-heading');
    if (heading && !document.getElementById('setup-language')) heading.querySelector('#connections-close')?.before(languageControl('setup-language'));
  }
  attach();
  document.addEventListener('DOMContentLoaded',attach,{once:true});
})();
