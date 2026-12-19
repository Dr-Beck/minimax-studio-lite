const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
const notices=[],calls=[],state={selected:'one',busy:false};let release;
const context=vm.createContext({state,notify:m=>notices.push(m),uploadReferenceFilesNow:async(files)=>{calls.push([state.selected,files[0].name]);if(files[0].name==='first')await new Promise(r=>release=r);},console});
vm.runInContext(source.slice(source.indexOf('let referenceUploadBatch=null;'),source.indexOf('async function uploadReferenceFilesNow(')),context);
const run=s=>vm.runInContext(s,context);context.a=[{name:'first'}];context.b=[{name:'second'}];context.empty=[];
(async()=>{
 const first=run('uploadReferenceFiles(a)');await Promise.resolve();state.busy=true;const second=run('uploadReferenceFiles(b)');state.busy=false;release();await Promise.all([first,second]);assert.deepEqual(calls,[['one','first'],['one','second']]);assert(notices.some(s=>s.includes('очередь')));
 calls.length=0;const third=run('uploadReferenceFiles(a)');await Promise.resolve();const fourth=run('uploadReferenceFiles(b)');state.selected='two';release();await Promise.all([third,fourth]);assert.deepEqual(calls,[['one','first']]);assert(notices.some(s=>s.includes('Проект изменился')));
 await run('uploadReferenceFiles(empty)');assert(notices.some(s=>s.includes('не получены')));state.busy=true;await run('uploadReferenceFiles(b)');assert(notices.some(s=>s.includes('Дождитесь')));
 console.log('PASS: queued drops, project switch, empty files and unrelated busy operation');
})().catch(e=>{console.error(e);process.exitCode=1;});
