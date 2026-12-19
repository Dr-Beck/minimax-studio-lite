const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');let stopped=0;
const videos=['scene','film','preview'].map(name=>({name,paused:0,matches:selector=>selector==='#studio-preview-panel [data-video]'&&name==='preview',pause(){this.paused++}}));
const ctx=vm.createContext({window:{studioReview:{stop:()=>stopped++}},document:{querySelectorAll:()=>videos}});
vm.runInContext(src.slice(src.indexOf('function pauseMedia()'),src.indexOf("document.addEventListener('play'")),ctx);vm.runInContext('pauseMedia()',ctx);
assert.equal(stopped,1);assert.deepEqual(videos.map(v=>v.paused),[1,1,0]);console.log('PASS: navigation pauses project videos while preview continues');
