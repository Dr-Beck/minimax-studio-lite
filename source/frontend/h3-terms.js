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
  fetch('/api/h3-terms').then(r => r.json()).then(s => {
    if (s.accepted) return;
    const bar = document.createElement('div');
    bar.style.cssText = 'position:fixed;bottom:12px;right:12px;z-index:9999;background:#fff;color:#202020;padding:12px;border:1px solid #777;border-radius:8px;box-shadow:0 2px 12px #0005';
    const link = document.createElement('a'); link.href='/h3-terms.html'; link.textContent='Условия H3 / H3 terms';
    bar.append(link); document.body.append(bar);
  }).catch(() => {});
})();
