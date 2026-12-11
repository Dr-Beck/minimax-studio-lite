"""CPU-only live writer check on disposable synthetic film; no H3 or user data."""
import json, os, socket, subprocess, sys, time, urllib.request
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(sys.argv[1]).resolve();SOURCE=Path(sys.argv[2]).resolve()
sys.path[:0]=[str(SOURCE),str(ROOT)]
from scripts.qa_runtime import bootstrap, qa_root, report_root
from studio.storage import Store
from studio.llm import Planner
from studio.film_extension import proposal
bootstrap(ROOT)
work=qa_root(ROOT)/'live-writer-cpu';work.mkdir(parents=True,exist_ok=True)
binary=ROOT/'Full/runtime/bin/local-writer/b12177/cpu/llama-server.exe'
weights=next((ROOT/'Full/models/writer').rglob('Qwen3.5-9B-ultra-uncensored-heretic-v2-Q4_K_M.gguf'))
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
url=f'http://127.0.0.1:{port}';env=os.environ.copy();env['CUDA_VISIBLE_DEVICES']='-1'
args=[str(binary),'--model',str(weights),'--alias','studio-writer','--host','127.0.0.1','--port',str(port),'--ctx-size','8192','--parallel','1','--threads','4','--threads-batch','4','--gpu-layers','0','--jinja','--no-webui','--reasoning','off','--n-predict','1500']
with (work/'server.log').open('wb') as log:
 proc=subprocess.Popen(args,cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
 try:
  print('CPU writer started, pid',proc.pid,'model',weights.name,flush=True)
  for i in range(180):
   if proc.poll() is not None:raise RuntimeError('CPU writer exited '+str(proc.returncode))
   try:
    with urllib.request.urlopen(url+'/health',timeout=1) as response:
     if response.status==200:break
   except OSError:pass
   time.sleep(1)
  else:raise TimeoutError('CPU writer did not become ready')
  print('CPU writer ready; generating continuation',flush=True)
  settings={'provider':'local','base_url':url+'/v1','model':'studio-writer','api_style':'chat','local_reasoning_effort':'none'}
  planner=Planner(SimpleNamespace(get=lambda:settings,key=lambda:''))
  parse=planner.parse
  def observed_parse(content):
   try:return parse(content)
   except Exception:
    report=report_root(ROOT)/'writer-continuation-cpu-parse-error-20261211.json'
    report.write_text(json.dumps({'model':weights.name,'content':content},ensure_ascii=False,indent=2),encoding='utf8')
    print('Writer format diagnostic:',report,repr(content[:350]),flush=True)
    raise
  planner.parse=observed_parse
  store=Store(work/'fixture');project=store.create({'scene_count':1,'idea':'Девушка ложится на кровать.'})
  parent=project['scenes'][0];parent.update(title='На кровати',description='Девушка ложится на кровать.',prompt='A woman lies down on the bed.',accepted_take_id='parent',takes=[{'id':'parent','status':'completed','prompt':'A woman lies down on the bed.','config':{}}]);project['plan']='Девушка ложится на кровать.'
  text='Она укрывается одеялом и засыпает.'
  report=report_root(ROOT)/'writer-continuation-cpu-20261211.json'
  if '--review-only' in sys.argv:
   from studio.storage import new_scene
   previous=json.loads(report.read_text(encoding='utf8'))
   scene=new_scene(1,8);scene.update(title='Продолжение',description=previous['description'])
   original_validated_call=planner.validated_call
   def review_only(project,stage,*args,**kwargs):
    if stage=='h3_prompt':return {'prompt':previous['prompt']}
    try:return original_validated_call(project,stage,*args,**kwargs)
    except Exception as exc:
     print('LIVE_REVIEW_STAGE_ERROR',stage,type(exc).__name__,str(exc),flush=True)
     raise
   planner.validated_call=review_only
   report=report_root(ROOT)/'writer-review-cpu-20261211.json'
   print('Reviewing the previously generated live prompt; no synthetic replacement for review',flush=True)
  else:
   scenes=proposal(planner,project,{'count':1,'duration':8,'idea':text,'user_input':text},lambda:False)
   scene=scenes[0]
   print('Continuation created:',scene['description'],flush=True)
   report.write_text(json.dumps({'model':weights.name,'device':'cpu','request':text,'description':scene['description'],'status':'continuation_created'},ensure_ascii=False,indent=2),encoding='utf8')
  scene['user_request']={'kind':'extension','text':text,'parent_scene_id':parent['id'],'parent_take_id':'parent'}
  project['scenes'].append(scene);project['scene_count']=2;project['plan']+='\n\n'+scene['description'];project['plan_approved']=True
  print('Preparing H3 prompt and optional intent review on CPU',flush=True)
  result=planner.prompt(project,1,feedback='',cancelled=lambda:False)
  output={'model':weights.name,'device':'cpu','request':text,'description':scene['description'],'prompt':result.get('prompt'),
          'intent_review':result.get('intent_review'),'feedback_assessment':result.get('feedback_assessment')}
  report.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf8')
  print('RESULT',json.dumps(output,ensure_ascii=False),flush=True);print('REPORT',report,flush=True)
 finally:
  proc.terminate()
  try:proc.wait(timeout=10)
  except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=10)
  print('CPU writer stopped, exit',proc.returncode,flush=True)
