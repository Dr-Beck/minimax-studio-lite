(() => {
  const acceptButton = document.getElementById('accept');
  if (acceptButton) {
    acceptButton.onclick = async () => {
      const message = document.getElementById('message');
      try {
        const response = await fetch('/api/h3-terms/accept', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({accept:true,version:'h3-2026-08-02-v1'})});
        const result = await response.json();
        if (!response.ok) throw Error(result.error);
        location.href = '/';
      } catch (error) { message.textContent = error.message; }
    };
    return;
  }
  window.openH3Terms = async () => {
    const statusResponse = await fetch('/api/h3-terms');
    if (!statusResponse.ok) throw Error('Не удалось получить условия H3.');
    const status = await statusResponse.json();
    if (status.accepted) return true;
    return new Promise(resolve => {
      const previousFocus = document.activeElement;
      const dialog = document.createElement('dialog');
      dialog.setAttribute('aria-labelledby', 'h3-dialog-title');
      dialog.style.cssText = 'box-sizing:border-box;width:min(42rem,calc(100vw - 2rem));max-height:calc(100vh - 2rem);overflow:hidden;padding:0;border:1px solid var(--line,#777);border-radius:12px;color:var(--ink,#202020);background:var(--surface,#fff)';
      const english = !!window.studioEnglish;
      const title = english ? 'MiniMax H3 terms' : 'Условия MiniMax H3';
      const confirmation = english ? 'By accepting, you confirm that you are entitled to use H3 in your territory and agree to the MiniMax H3 license, including section V and Exhibit A, including their application to outputs.' : 'Принимая условия, вы подтверждаете, что имеете право использовать H3 на своей территории и принимаете лицензию MiniMax H3, включая § V и Exhibit A, в том числе в отношении результатов.';
      const territories = english ? 'Excluded territories: the European Union, the United Kingdom, the Republic of Korea and the United States. The license restrictions also cover use and display of outputs in these territories.' : 'Исключённые территории: Европейский союз, Великобритания, Республика Корея и США. Ограничения лицензии распространяются также на использование и показ результатов на этих территориях.';
      dialog.innerHTML = `<div style="display:flex;flex-direction:column;max-height:calc(100vh - 2rem);min-height:0">
        <div style="padding:1.2rem 1.4rem;overflow:auto;min-height:0">
          <h2 id="h3-dialog-title">${title}</h2>
          <p>${confirmation}</p>
          <p>${territories}</p>
          <p><a href="/h3-terms/license" target="_blank" rel="noopener">${english ? 'Full original license' : 'Полный оригинальный текст лицензии'}</a></p>
          <p role="status" data-message></p>
        </div><div style="display:flex;flex-wrap:wrap;gap:.6rem;padding:1rem 1.4rem;border-top:1px solid #ccc">
          <button type="button" data-accept>${english ? 'I accept' : 'Принимаю'}</button>
          <button type="button" data-close>${english ? 'Later' : 'Позже'}</button>
        </div></div>`;
      document.body.append(dialog);
      let accepted = false;
      dialog.addEventListener('close', () => { dialog.remove(); previousFocus?.focus(); resolve(accepted); }, {once:true});
      dialog.querySelector('[data-close]').onclick = () => dialog.close();
      dialog.querySelector('[data-accept]').onclick = async event => {
        const button = event.currentTarget;
        button.disabled = true;
        try {
          const response = await fetch('/api/h3-terms/accept', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({accept:true,version:status.version})});
          const result = await response.json();
          if (!response.ok || !result.accepted) throw Error(result.error || 'Не удалось сохранить согласие.');
          accepted = true; dialog.close();
        } catch (error) { dialog.querySelector('[data-message]').textContent = error.message; button.disabled = false; }
      };
      dialog.showModal();
      dialog.querySelector('[data-close]').focus();
    });
  };
  fetch('/api/h3-terms').then(r => r.json()).then(s => {
    if (s.accepted) return;
    const bar = document.createElement('div');
    bar.style.cssText = 'position:fixed;bottom:12px;right:12px;z-index:9999;background:#fff;color:#202020;padding:12px;border:1px solid #777;border-radius:8px;box-shadow:0 2px 12px #0005';
    const link = document.createElement('a'); link.href='/h3-terms.html'; link.textContent='Условия H3 / H3 terms';
    link.onclick = async event => { event.preventDefault(); try { if (await window.openH3Terms()) bar.remove(); } catch (_) { location.href=link.href; } };
    bar.append(link); document.body.append(bar);
  }).catch(() => {});
})();
