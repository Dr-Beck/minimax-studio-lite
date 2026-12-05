// Read-only regression checks against the frontend functions; no HTTP/GPU/project writes.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(require('node:path').join(__dirname,'app.js'),'utf8');
const elements=new Map();
function element(id){if(!elements.has(id))elements.set(id,{hidden:false,dataset:{},attrs:{},textContent:'',children:[],setAttribute(k,v){this.attrs[k]=v;},removeAttribute(k){delete this.attrs[k];if(k==='value')delete this.value;},append(...children){this.children.push(...children);for(const child of children)child.parentElement=this;},prepend(...children){this.children.unshift(...children);},replaceChildren(...children){this.children=[];this.append(...children);},addEventListener(){},closest(){return null;}});return elements.get(id);}
const state={selected:'p',scene:1,take:'alternative',online:true,busy:false,project:{jobs:[]}};
const context=vm.createContext({state,$:element,activeStatuses:['queued','running','cancelling'],label:v=>v,safeMedia:v=>v&&v.startsWith('/media/')?v:null});
vm.runInContext(source.slice(source.indexOf('function renderJob()'),source.indexOf('function renderTakes()')),context);
state.project.jobs=[{id:'old',status:'failed'},{id:'new',status:'completed'}];vm.runInContext('renderJob()',context);assert.equal(element('job-panel').hidden,true);
state.project.jobs=[{id:'active',status:'running',kind:'render',stage:'sampling',node_title:'Sampler',node_id:'27',step:2,steps:6,progress:null,progress_scope:'node'}];vm.runInContext('renderJob()',context);assert.match(element('job-stage').textContent,/Шаг 2\/6/);assert.match(element('job-stage').textContent,/не всего фильма/);assert.equal(element('job-progress').value,undefined);
state.project.jobs[0].progress=.5;vm.runInContext('renderJob()',context);assert.equal(element('job-progress').value,.5);
state.project.jobs[0].progress=null;vm.runInContext('renderJob()',context);assert.equal(element('job-progress').value,undefined);
state.project.jobs=[{id:'interrupted',status:'interrupted',submitted:true,kind:'export'}];vm.runInContext('renderJob()',context);assert.equal(element('reconnect-job').hidden,false);
const start=source.indexOf('  const completed = take =>');const end=source.indexOf('  const durationText =',start);vm.runInContext(source.slice(start,end),context);
const scene={index:1,accepted_take_id:'accepted',takes:[{id:'accepted',status:'completed',video_url:'/media/a.mp4'},{id:'alternative',status:'completed',video_url:'/media/b.mp4'}]};context.testScene=scene;
assert.equal(vm.runInContext('viewedTake(testScene).id',context),'alternative');assert.equal(vm.runInContext('acceptedTake(testScene).id',context),'accepted');
state.take='missing';assert.equal(vm.runInContext('viewedTake(testScene).id',context),'accepted');
state.take='alternative';scene.takes[1].status='failed';assert.equal(vm.runInContext('viewedTake(testScene).id',context),'accepted');
console.log('PASS: latest job, node steps, null indeterminate, reconnect, viewed vs accepted take, missing/failed take fallback. No external requests.');

// Exercise the real controls with accepted media and stale/new prompt states.
for(const id of ['idea-form','settings-form'])element(id).querySelector=()=>element(id+'-submit');
for(const id of ['prompt','continuity','plan-text'])element(id).value='test text';
Object.assign(state,{scene:0,take:'accepted',tab:'scenes',drafts:new Map(),conflicts:new Set(),status:{},settingsLoaded:true});
state.project={plan:'A complete film',plan_approved:true,jobs:[],scenes:[{index:0,status:'review',accepted_take_id:'accepted',prompt:'test text',prompt_state:'stale',takes:[{id:'accepted',status:'completed',video_url:'/media/a.mp4'}]}]};
context.sceneObject=()=>state.project.scenes[state.scene];context.draft=kind=>state.drafts.get(kind);context.hasActiveJob=()=>state.project.jobs.some(j=>['queued','running','cancelling'].includes(j.status));context.document={querySelectorAll:()=>[]};
element('export-fps').value='24';element('export-interpolation').querySelector=()=>element('rife-option');
vm.runInContext(source.slice(source.indexOf('function hasCompositeExport()'),source.indexOf("$('export-fps').onchange=")),context);
vm.runInContext(source.slice(source.indexOf('function mediaMode()'),source.indexOf('const mediaPanel=')),context);
vm.runInContext(source.slice(source.indexOf('function missingMedia()'),source.indexOf('const referenceLimits=')),context);
vm.runInContext(source.slice(source.indexOf('function controls()'),source.indexOf('function render()')),context);
vm.runInContext('controls()',context);
assert.equal(element('render-scene').disabled,true);assert.equal(element('confirm-prompt').hidden,false);assert.equal(element('export-film').disabled,false);
state.project.scenes[0].prompt_state='ready';vm.runInContext('controls()',context);
assert.equal(element('render-scene').disabled,false);assert.equal(element('confirm-prompt').hidden,true);
state.drafts.set('scene',{});vm.runInContext('controls()',context);assert.equal(element('render-scene').disabled,true);
state.drafts.clear();state.project.scenes.unshift({index:0,accepted_take_id:null});state.scene=1;state.project.scenes[1].index=1;
vm.runInContext('controls()',context);assert.equal(element('render-scene').disabled,true);assert.equal(element('confirm-prompt').disabled,true);
console.log('PASS: stale prompt blocks render but preserves accepted export; ready/manual controls; unsaved edits and missing predecessor block render.');

// Minimal DOM fixture for real media render functions; no browser/server required.
let nodeNumber=0;
const modeRadios=['standard','keyframes','intro','outro'].map(value=>Object.assign(element('mode-'+value),{value}));
const mediaButtons=['first_frame-file','last_frame-file','source_video-file','first_frame-remove','last_frame-remove','source_video-remove','reference-file','idea-reference-file'].map(element);
context.document={createElement:tag=>Object.assign(element('node-'+nodeNumber++),{tagName:tag.toUpperCase()}),querySelectorAll:selector=>selector.includes('[name="generation-mode"]')?[...modeRadios,...mediaButtons]:[]};
context.mediaPanel={querySelectorAll:()=>modeRadios};
context.referenceControls=element('reference-controls');context.continuityControls=element('continuity-controls');context.sourceContext=element('source-context');context.originalContextParent=element('original-context');
const contextLabel=element('context-label');element('context-frames').closest=()=>contextLabel;
element('media-slots').querySelector=selector=>element('slot-'+selector.match(/"([^"]+)"/)[1]);
context.empty=(parent,text)=>{const p=element('empty-'+nodeNumber++);p.textContent=text;parent.append(p);};
vm.runInContext(source.slice(source.indexOf('const mediaModes='),source.indexOf('function mediaMode()')),context);
vm.runInContext(source.slice(source.indexOf('const slotDefinitions='),source.indexOf('for(const [slot,')),context);
vm.runInContext(source.slice(source.indexOf('const referenceHint='),source.indexOf("for(const inputId of ['reference-file'")),context);
vm.runInContext(source.slice(source.indexOf('function assetPreview('),source.indexOf('function missingMedia()')),context);
vm.runInContext(source.slice(source.indexOf('const referenceLimits='),source.indexOf("$('reference-file').onchange=")),context);
vm.runInContext(source.slice(source.indexOf('function projectHasDrafts()'),source.indexOf('function assetPreview(')),context);
const run=code=>vm.runInContext(code,context);
state.scene=0;state.project.id='p';state.project.revision=10;state.project.references=[];
state.project.scenes=[{index:0,prompt:'test text',prompt_state:'ready',media:{},takes:[]}];
const target=state.project.scenes[0];
function checkMode(mode,visibleSlots){target.generation_mode=mode;run('renderMediaInputs();controls()');assert.equal(modeRadios.filter(r=>r.checked).length,1);assert.equal(modeRadios.find(r=>r.checked).value,mode);assert.equal(context.referenceControls.hidden,mode!=='standard');for(const slot of ['first_frame','last_frame','source_video'])assert.equal(element('slot-'+slot).hidden,!visibleSlots.includes(slot),mode+': '+slot);}
checkMode('standard',[]);assert.equal(element('render-scene').disabled,false);
checkMode('keyframes',['first_frame','last_frame']);assert.equal(element('render-scene').disabled,true);
target.media.first_frame={id:'first',kind:'image',name:'Первый',preview_url:'/media/first.png'};
run('renderMediaInputs();controls()');assert.equal(element('render-scene').disabled,false);
delete target.media.first_frame;target.media.last_frame={id:'last',kind:'image',name:'Последний'};
run('renderMediaInputs();controls()');assert.equal(element('render-scene').disabled,false);
target.media.first_frame={id:'first',kind:'image',name:'Первый'};
const preserved=JSON.stringify(target.media);checkMode('intro',['source_video']);assert.equal(element('render-scene').disabled,true);
checkMode('outro',['source_video']);assert.equal(element('render-scene').disabled,true);assert.equal(JSON.stringify(target.media),preserved);
target.media.source_video={id:'clip',name:'Исходник',kind:'video',duration:90};
for(const mode of ['intro','outro']){checkMode(mode,['source_video']);assert.equal(element('render-scene').disabled,false);assert.equal(contextLabel.parentElement,context.sourceContext);}
checkMode('keyframes',['first_frame','last_frame']);assert.equal(target.media.source_video.duration,90);
for(const status of ['empty','stale','unverified']){target.prompt_state=status;run('controls()');assert.equal(element('render-scene').disabled,true);}target.prompt_state='ready';
state.project.jobs=[{status:'running'}];run('controls()');assert.equal(element('scene-form').inert,true);assert.ok([...modeRadios,...mediaButtons].every(e=>e.disabled));state.project.jobs=[];
state.drafts.set('p:scene:0',{});run('controls()');assert.ok(mediaButtons.every(e=>e.disabled));state.drafts.clear();
delete target.generation_mode;run('renderMediaInputs()');assert.equal(run('mediaMode()'),'standard');assert.equal(context.referenceControls.hidden,false);
const refs=['заяц','комната','машина'].map((name,i)=>({id:'r'+i,kind:'image',name,preview_url:'/media/'+i+'.png'}));state.project.references=refs;
run('renderMediaInputs()');assert.equal(element('reference-list').children.length,3);assert.match(element('reference-file-count').textContent,/3\/9/);
const firstCard=element('reference-list').children[0];run('renderMediaInputs()');assert.equal(element('reference-list').children[0],firstCard,'poll must retain preview nodes');
const testFiles=(kind,count)=>Array.from({length:count},(_,i)=>({name:kind+i,type:kind+'/test'}));
context.files=[...testFiles('image',9),...testFiles('video',3),...testFiles('audio',3)];run("validateMediaFiles(files,'reference',[])");
for(const kind of ['image','video','audio']){context.files=testFiles(kind,1);context.assets=Array.from({length:{image:9,video:3,audio:3}[kind]},()=>({kind}));assert.throws(()=>run("validateMediaFiles(files,'reference',assets)"),/9 изображений, 3 видео и 3 аудио/);}
context.files=[{name:'frame.png',type:''}];run("validateMediaFiles(files,'first_frame')");run("validateMediaFiles(files,'last_frame')");
assert.throws(()=>run("validateMediaFiles(files,'source_video')"),/выберите видео/);
context.files=testFiles('video',1);assert.throws(()=>run("validateMediaFiles(files,'first_frame')"),/выберите изображение/);
const help=run('Object.values(mediaModes).map(value=>value[1])');assert.equal(help.length,4);help.forEach(text=>assert.ok(text.length>60));assert.match(help[0],/заяц \+ комната \+ машина/);assert.match(help[1],/оба кадра/);assert.ok(help.slice(2).every(text=>/склеивает/.test(text)&&/Просмотрите/.test(text)));
assert.match(run('referenceHint'),/только в режиме/);assert.match(run('referenceHint'),/15 секунд/);assert.match(source,/input\.multiple=true/);assert.match(source,/radio\.setAttribute\('aria-describedby'/);assert.match(source,/help\.setAttribute\('role','tooltip'\)/);
const css=fs.readFileSync(require('node:path').join(__dirname,'styles.css'),'utf8');assert.match(css,/:focus-within \.media-tooltip/);
// Dispatch the actual input handler: uploads and mode selection must not create drafts.
let remembered=0,inputHandler;context.remember=()=>remembered++;element('scene-form').addEventListener=(name,fn)=>inputHandler=fn;
run(source.split('\n').find(line=>line.includes("$('scene-form').addEventListener('input'")));
inputHandler({target:{type:'file'}});inputHandler({target:{type:'radio',name:'generation-mode'}});assert.equal(remembered,0);inputHandler({target:{type:'textarea'}});assert.equal(remembered,1);
console.log('PASS: four modes, slot visibility/preservation, first/last/both endpoints, required source, refs visibility/counts/9-3-3, preview stability, active locks, help and file-input events.');

// Composite playback uses immutable viewed-take metadata, not the current mode.
run(source.slice(source.indexOf('function compositeInfo('),source.indexOf('const compositeBox=')));
element('composite-marker').style={};element('video').pause=()=>{};
const compositeTake={id:'composite',status:'completed',video_url:'/media/composite.mp4',generated_video_url:'/media/new.mp4',composite:{seam_frame:192,source_frames:240,generated_frames:192,fps:24,duration:18}};
target.takes=[compositeTake];state.take=compositeTake.id;context.compositeTake=compositeTake;
Object.assign(element('video'),{readyState:1,duration:18,currentTime:0,error:null});
run('renderComposite(compositeTake)');assert.equal(element('composite-review').hidden,false);assert.match(element('composite-summary').textContent,/18 с.*10 с.*8 с.*8 с/);assert.equal(element('generated-only').href,'/media/new.mp4');assert.equal(element('composite-seek').disabled,false);
run('seekComposite()');assert.equal(element('video').currentTime,8);run('seekComposite(2)');assert.equal(element('video').currentTime,6);
compositeTake.composite.seam_frame=240;run('renderComposite(compositeTake);seekComposite()');assert.equal(element('video').currentTime,10,'outro seam');
element('video').error={code:4};run('renderComposite(compositeTake)');assert.equal(element('composite-seek').disabled,true);element('video').error=null;
element('video').readyState=0;run('renderComposite(compositeTake)');assert.equal(element('composite-before').disabled,true);element('video').readyState=1;
run('renderComposite(null)');assert.equal(element('composite-review').hidden,true);
compositeTake.generated_video_url='https://untrusted.test/new.mp4';run('renderComposite(compositeTake)');assert.equal(element('generated-only').hidden,true);
compositeTake.composite.seam_frame=9999;run('renderComposite(compositeTake)');assert.equal(element('composite-marker').hidden,true);assert.equal(element('composite-seek').disabled,true);compositeTake.composite.seam_frame=240;
element('export-fps').value='60';element('export-interpolation').value='rife';target.accepted_take_id='other';run('controls()');assert.equal(element('export-fps').disabled,false,'unaccepted composite does not restrict export');
target.accepted_take_id=compositeTake.id;run('controls()');assert.equal(element('export-fps').value,'24');assert.equal(element('export-interpolation').value,'none');assert.equal(element('export-fps').disabled,true);assert.equal(element('rife-option').disabled,true);assert.match(element('export-settings-hint').textContent,/только 24 fps/);
target.takes=[];delete target.accepted_take_id;run('controls()');assert.equal(element('export-fps').disabled,false);element('export-fps').value='60';run('describeExportSettings()');assert.equal(element('rife-option').disabled,false);
assert.match(source,/По умолчанию 22 крайних кадра/);
console.log('PASS: composite intro/outro seam seek, full/new duration labels, safe new-only link, metadata/media errors, accepted-only 24fps restriction and normal-export restoration.');

// In-memory upload transport verifies batch payloads and fresh optimistic revisions.
context.FormData=class{constructor(){this.fields={};}append(k,v){this.fields[k]=v;}};
context.apiPath=()=>'/api/projects/p';context.mutation=async task=>task();
let requests=[],failAt=0;
context.api=async(path,method,data)=>{if(method==='POST'){requests.push(data.fields);if(failAt&&requests.length===failAt)throw new Error('Upload failed');return {id:'asset'};}return {...state.project,revision:state.project.revision+1};};
(async()=>{
 state.project.references=[];element('reference-file').files=['заяц','комната','машина'].map(name=>({name:name+'.png',type:'image/png'}));
 await run("uploadReference('reference-file')");assert.equal(requests.length,3);assert.deepEqual(requests.map(r=>r.revision),[10,11,12]);assert.ok(requests.every(r=>r.purpose==='reference'&&!('scene_index' in r)));assert.equal(element('reference-file').value,'');
 requests=[];element('first_frame-file').files=[{name:'first.png',type:'image/png'}];await run("uploadReference('first_frame-file','first_frame')");assert.equal(requests[0].scene_index,0);assert.equal(requests[0].purpose,'first_frame');
 for(const slot of ['last_frame','source_video']){requests=[];element(slot+'-file').files=[{name:slot+(slot==='source_video'?'.mp4':'.png'),type:slot==='source_video'?'video/mp4':'image/png'}];await run(`uploadReference('${slot}-file','${slot}')`);assert.equal(requests[0].purpose,slot);assert.equal(requests[0].scene_index,0);}
 requests=[];failAt=2;await assert.rejects(()=>run("uploadReference('reference-file')"),/Сохранено файлов: 1 из 3/);assert.equal(requests.length,2);
 requests=[];failAt=0;state.project.references=Array.from({length:9},()=>({kind:'image'}));await assert.rejects(()=>run("uploadReference('reference-file')"),/Слишком много/);assert.equal(requests.length,0);
 state.project.references=[];state.project.jobs=[{status:'running'}];await assert.rejects(()=>run("uploadReference('reference-file')"),/Дождитесь завершения/);assert.equal(requests.length,0);state.project.jobs=[];
 state.drafts.set('p:scene:0',{});await assert.rejects(()=>run("uploadReference('reference-file')"),/Сохраните правки/);assert.equal(requests.length,0);state.drafts.clear();
 console.log('PASS: multi-file uploads, revision refresh, endpoint purpose/index, partial failure stops batch, over-limit batch rejected before transport. No external requests.');
})().catch(error=>{console.error(error);process.exitCode=1;});
