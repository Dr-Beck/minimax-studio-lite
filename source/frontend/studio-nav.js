'use strict';

// Compact help is shared by every workspace and survives DOM redraws.
if (!customElements.get('studio-help')) {
  let helpSequence = 0;
  customElements.define('studio-help', class extends HTMLElement {
    connectedCallback() {
      if (this._button) return;
      const button = document.createElement('button'), panel = document.createElement('span');
      const id = this.getAttribute('help-id') || `studio-help-${++helpSequence}`;
      button.type = 'button'; button.className = 'studio-help-button'; button.textContent = '?';
      if (this.hasAttribute('button-id')) button.id = this.getAttribute('button-id');
      button.setAttribute('aria-label', this.getAttribute('label') || (globalThis.studioEnglish?"More information":'Подробнее'));
      button.setAttribute('aria-expanded', 'false'); button.setAttribute('aria-controls', id);
      panel.id = id; panel.className = 'studio-help-panel'; panel.hidden = true;
      // Popovers live above backdrop-filter, clipping and modal dialog layers.
      if (typeof panel.showPopover === 'function') panel.setAttribute('popover', 'manual');
      const text = document.createElement('span'); text.textContent = this.getAttribute('text') || ''; panel.append(text);
      if (this.hasAttribute('example')) { const example = document.createElement('span'); example.textContent = (globalThis.studioEnglish?"For example, ":'Например, ') + this.getAttribute('example'); panel.append(example); }
      this.append(button, panel); this._button = button; this._panel = panel;
      this._position = () => {
        const r = button.getBoundingClientRect(), width = Math.min(320, window.innerWidth - 24);
        if(typeof button.getClientRects==='function' && (!button.getClientRects().length || r.bottom<0 || r.top>window.innerHeight)){this._close();return;}
        panel.style.width = width + 'px'; panel.style.left = Math.max(12, Math.min(r.left, window.innerWidth - width - 12)) + 'px';
        const below=r.bottom+8, above=(r.top??r.bottom)-panel.offsetHeight-8;
        panel.style.top = (below+panel.offsetHeight<=window.innerHeight-12?below:Math.max(12,above)) + 'px';
      };
      this._outside = event => { if (!this.contains(event.target) && !panel.contains(event.target)) this._close(); };
      this._key = event => { if (event.key === 'Escape' && !panel.hidden) { event.preventDefault(); event.stopPropagation(); this._close(); button.focus(); } };
      this._pagehide = () => this._close();
      button.addEventListener('click', () => { if (panel.hidden) this._open(); else this._close(); });
      this.addEventListener('keydown', this._key);
    }
    _open() {
      const panel=this._panel;
      panel.hidden=false;
      if(typeof panel.showPopover==='function')panel.showPopover();
      else if(document.body&&typeof this.closest==='function'){
        // Older Chromium: place the panel inside the current modal or document.
        panel.setAttribute('data-help-portal','');
        (this.closest('dialog[open]')||document.body).append(panel);
      }
      this._button.setAttribute('aria-expanded','true');this._position();
      if(panel.hidden)return;
      document.addEventListener('pointerdown',this._outside);document.addEventListener('keydown',this._key);window.addEventListener('resize',this._position);window.addEventListener('scroll',this._position,true);window.addEventListener('pagehide',this._pagehide);
      if(typeof MutationObserver==='function'){
        this._visibility=new MutationObserver(()=>{if(!this.isConnected||!this._button.getClientRects().length||this.closest('dialog:not([open])'))this._close();});
        for(let node=this;node;node=node.parentElement)this._visibility.observe(node,{attributes:true,attributeFilter:['hidden','style','class','open']});
      }
    }
    _close() {
      const panel=this._panel;
      if(typeof panel.hidePopover==='function'&&panel.matches(':popover-open'))panel.hidePopover();
      panel.hidden=true;
      if(panel.hasAttribute('data-help-portal')){panel.removeAttribute('data-help-portal');this.append(panel);}
      this._button.setAttribute('aria-expanded','false');
      this._visibility?.disconnect();this._visibility=null;
      document.removeEventListener('pointerdown',this._outside);document.removeEventListener('keydown',this._key);window.removeEventListener('resize',this._position);window.removeEventListener('scroll',this._position,true);window.removeEventListener('pagehide',this._pagehide);
    }
    disconnectedCallback() { if (this._button) this._close(); }
  });
}
(() => {
  const pages=[['/',(globalThis.studioEnglish?"Video":'Видео')],['/clip-editor.html',(globalThis.studioEnglish?"AI video editor":'АИ-видеоредактор')],['/audio.html',(globalThis.studioEnglish?"Audio":'Аудио')],['/characters.html',(globalThis.studioEnglish?"Characters":'Персонажи')],['/loras.html','LoRA'],['/motion.html','Kimodo']];
  const current=location.pathname==='/index.html'?'/':location.pathname;
  const header=document.querySelector('body > header');
  header.classList.add('studio-header');
  const brand=header.querySelector('.brand');
  if(brand)brand.setAttribute('aria-label',(globalThis.studioEnglish?"MiniMax Studio — Video":'MiniMax Studio — Видео'));
  const nav=document.querySelector('body > nav.studio-nav')||document.createElement('nav');nav.className='studio-nav';nav.setAttribute('aria-label',(globalThis.studioEnglish?"Studio sections":'Разделы студии'));
  for(const [href,title] of pages){
    const existing=nav.querySelector(`a[href="${href}"]`);if(existing){if(href==='/motion.html'){existing.title=(globalThis.studioEnglish?"Character and camera motion for video":'Движение персонажа и камеры для видео');existing.setAttribute('aria-label',(globalThis.studioEnglish?"Kimodo — character and camera motion for video":'Kimodo — движение персонажа и камеры для видео'));}continue;}
    const link=document.createElement('a');link.href=href;link.textContent=title;if(href==='/motion.html'){link.title=(globalThis.studioEnglish?"Character and camera motion for video":'Движение персонажа и камеры для видео');link.setAttribute('aria-label',(globalThis.studioEnglish?"Kimodo — character and camera motion for video":'Kimodo — движение персонажа и камеры для видео'));}
    if(href===current)link.setAttribute('aria-current','page');
    nav.append(link);
  }
  header.after(nav);
})();
