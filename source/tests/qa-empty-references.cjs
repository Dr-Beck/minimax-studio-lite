const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(require('node:path').join(__dirname,'../frontend/app.js'),'utf8');
const state={newProjectMode:'references',selected:null,project:null,drafts:new Map(),scene:0};
const calls=[];
const context=vm.createContext({state,window:{},$:()=>({reportValidity:()=>true}),readIdea:()=>({scene_count:3}),changedIdea:()=>true,mediaMode:()=> 'standard',draftKey:()=>'',api:async(path,method,payload)=>{calls.push({path,method,payload});if(path==='/api/projects'&&method==='POST')return {id:'p',revision:1,plan:''};if(path==='/api/projects')return {projects:[]};throw Error('Unexpected request: '+path);},projectPost:async(path)=>calls.push({path}),localStorage:{setItem(){}}});
vm.runInContext(source.slice(source.indexOf('async function submitIdea('),source.indexOf("$('idea-form').onsubmit=")),context);
(async()=>{await vm.runInContext('submitIdea()',context);assert.equal(calls[0].payload.scene_count,3);assert.equal(calls.some(c=>c.method==='PUT'),false);assert.equal(calls.at(-1).path,'/plan');console.log('PASS: empty references creates text project with all requested scenes');})().catch(e=>{console.error(e);process.exitCode=1;});
