// Development-only in-memory contract fixture. Never used by the application.
// Run: node frontend/qa-server.cjs. No disk writes, external API or GPU calls.
const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
let project=null, firstConflict=true;
const send=(r,code,data)=>{r.writeHead(code,{'Content-Type':'application/json; charset=utf-8'});r.end(JSON.stringify(data));};
const server=http.createServer(async(q,r)=>{
 try {
  const url=new URL(q.url,'http://127.0.0.1');
  if(!url.pathname.startsWith('/api/')){
   const file=path.resolve(__dirname,'.'+decodeURIComponent(url.pathname==='/'?'/index.html':url.pathname));
   if(!file.startsWith(__dirname+path.sep))return send(r,403,{error:'Forbidden'});
   const bytes=fs.readFileSync(file);r.writeHead(200,{'Content-Type':file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html; charset=utf-8'});r.end(bytes);return;
  }
  const chunks=[];for await(const chunk of q)chunks.push(chunk);const body=chunks.length?JSON.parse(Buffer.concat(chunks).toString()):{};
  if(url.pathname==='/api/status')return send(r,200,{online:true,engine_online:false,message:'Изолированная UI-проверка; движок не запускается',jobs:[]});
  if(url.pathname==='/api/settings')return send(r,200,{provider:'compatible',base_url:'http://127.0.0.1:9999/v1',model:'',has_api_key:false,renderer_url:'http://127.0.0.1:8189'});
  if(url.pathname==='/api/projects'&&q.method==='GET')return send(r,200,{projects:project?[project]:[]});
  if(url.pathname==='/api/projects'&&q.method==='POST'){project={...body,id:'qa-project',revision:1,plan:'',plan_approved:false,scenes:[],jobs:[],references:[],status:'idea'};return send(r,201,project);}
  if(url.pathname==='/api/projects/qa-project'&&q.method==='GET')return send(r,200,project);
  if(url.pathname==='/api/projects/qa-project'&&q.method==='PUT'){
   if(firstConflict&&body.plan){firstConflict=false;project.revision++;project.plan='Серверная версия для сравнения.';console.log('QA: forced conflict, incoming revision',body.revision);return send(r,409,{error:'Тестовый конфликт версий'});}
   if(body.revision!==project.revision)return send(r,409,{error:'Revision mismatch'});
   const allowed=['title','idea','scene_count','duration','aspect_ratio','plan','scenes','revision'];
   if(Object.keys(body).some(k=>!allowed.includes(k)))return send(r,400,{error:'Unexpected field'});
   for(const s of body.scenes||[])if(['takes','accepted_take_id','jobs','status'].some(k=>k in s))return send(r,400,{error:'Server-owned scene field'});
   const {revision,scenes,...edit}=body;Object.assign(project,edit);
   if(scenes)for(const s of scenes){const old=project.scenes.find(x=>x.index===s.index);if(old)Object.assign(old,s);else project.scenes.push({...s,status:'pending',takes:[],accepted_take_id:null});}
   project.revision++;console.log('QA: saved editable fields',Object.keys(edit),'scenes',scenes?.length||0,'revision',project.revision);return send(r,200,project);
  }
  return send(r,501,{error:'Это изолированная проверка интерфейса. Генерация, принятие, загрузка и экспорт не исполняются.'});
 }catch(e){send(r,500,{error:e.message});}
});server.listen(18770,'127.0.0.1',()=>console.log('QA fixture http://127.0.0.1:18770 — memory only'));
