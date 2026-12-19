import { createFilmClient } from './film.mjs';
import { createFilmPreparer } from './prepare-film.mjs';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { resolve, join } from 'node:path';

const defaultRoot = fileURLToPath(new URL('../../', import.meta.url));
const safeId = (value, label) => {
  if (typeof value !== 'string' || !/^[a-zA-Z0-9_-]+$/.test(value)) throw new TypeError(`${label} must be a non-empty Studio identifier`);
  return value;
};
const nonempty = (value, label) => {
  if (typeof value !== 'string' || !value.trim()) throw new TypeError(`${label} must be a non-empty string`);
  return value;
};
const positive = (value, label) => {
  if (!Number.isFinite(value) || value <= 0) throw new TypeError(`${label} must be a positive number`);
  return value;
};

export class StudioError extends Error {
  constructor(message, details = {}) { super(message); this.name = 'StudioError'; this.details = details; this.status = details.status; }
}

// A failed revision is a valid receipt. Its error describes the earlier attempt.
function isPreviewFailure(name,args,value) {
  if (!Number.isSafeInteger(value.attempt) || value.attempt < 1 || typeof value.retryable !== 'boolean') return false;
  return (name==='studio_read' && args.kind==='preview_edit' && value.status===undefined) ||
    (name==='studio_do' && args.action==='preview_revise' && value.status==='failed');
}

// Every call is a separate CLI process. JSON goes through stdin, never shell arguments.
export function createCliTransport({root = defaultRoot, python} = {}) {
  root = resolve(root);
  const executable = python || join(root, 'runtime', 'python', 'python.exe');
  const agent = join(root, 'agent.py');
  return (name, args) => new Promise((resolveCall, reject) => {
    let child;
    try { child = spawn(executable, ['-B', agent, '--root', root, name, '--input', '-'], {shell:false, windowsHide:true, stdio:['pipe','pipe','pipe']}); }
    catch (error) { reject(error); return; }
    let out = '', err = '', settled = false;
    const fail = error => { if (!settled) { settled = true; reject(error); } };
    child.stdout.setEncoding('utf8'); child.stderr.setEncoding('utf8');
    child.stdout.on('data', chunk => { out += chunk; });
    child.stderr.on('data', chunk => { err += chunk; });
    child.on('error', fail);
    child.stdin.on('error', fail);
    child.on('close', code => {
      if (settled) return;
      let value;
      try { value = JSON.parse(out.replace(/^\uFEFF/, '')); }
      catch { fail(new StudioError(`Studio CLI returned invalid JSON (exit ${code})`, {stderr:err.slice(0,2000)})); return; }
      if (code !== 0 || (value?.error && !isPreviewFailure(name,args,value))) { fail(new StudioError(value?.error || `Studio CLI exited with ${code}`, value)); return; }
      settled = true; resolveCall(value);
    });
    try { child.stdin.end(JSON.stringify(args)); } catch (error) { fail(error); child.kill(); }
  });
}

function validateSource(source) {
  if (!source || typeof source !== 'object' || Array.isArray(source)) throw new TypeError('source is required');
  if ('path' in source && !('project_id' in source)) {
    nonempty(source.path, 'source.path');
    if (source.title !== undefined && typeof source.title !== 'string') throw new TypeError('source.title must be a string');
  } else if ('project_id' in source && !('path' in source)) {
    safeId(source.project_id, 'source.project_id');
    if (!Number.isInteger(source.revision) || source.revision < 0) throw new TypeError('source.revision must be a non-negative integer');
  } else throw new TypeError('source must specify a path or an existing project and revision');
}
function validateExtension(ext) {
  if (!ext || typeof ext !== 'object' || Array.isArray(ext)) throw new TypeError('extend is required');
  if (ext.side !== 'outro') throw new TypeError('this pilot supports side=outro');
  positive(ext.seconds, 'extend.seconds'); nonempty(ext.prompt, 'extend.prompt');
  if (!Number.isInteger(ext.steps) || ext.steps < 1) throw new TypeError('extend.steps must be a positive integer');
  positive(ext.resolution_mp, 'extend.resolution_mp');
  for (const key of ['use_source_reference', 'auto_color']) if (ext[key] !== undefined && typeof ext[key] !== 'boolean') throw new TypeError(`extend.${key} must be boolean`);
  if (ext.description !== undefined && typeof ext.description !== 'string') throw new TypeError('extend.description must be a string');
  if (ext.seed !== undefined && !Number.isSafeInteger(ext.seed)) throw new TypeError('extend.seed must be a safe integer');
  if (ext.seed_mode !== undefined && typeof ext.seed_mode !== 'string') throw new TypeError('extend.seed_mode must be a string');
}
function validateSinglePlan(plan) {
  if (!plan || typeof plan !== 'object' || Array.isArray(plan) || plan.version !== 1) throw new TypeError('plan.version must be 1');
  if ('items' in plan) throw new TypeError('batch items must be single plans');
  validateSource(plan.source); validateExtension(plan.extend); return plan;
}
function validatePlan(plan) {
  if (!plan || typeof plan !== 'object' || Array.isArray(plan) || plan.version !== 1) throw new TypeError('plan.version must be 1');
  if ('items' in plan) {
    if ('source' in plan || 'extend' in plan) throw new TypeError('batch plan cannot have source or extend');
    if (!Array.isArray(plan.items) || plan.items.length === 0) throw new TypeError('plan.items must be a non-empty array');
    for (const item of plan.items) validateSinglePlan(item);
    return plan;
  }
  return validateSinglePlan(plan);
}
export function batch(items) {
  return structuredClone(validatePlan({version:1,items}));
}
export function plan() {
  const sources = new WeakSet(), results = new WeakSet();
  return {
    openVideo(path, title) { const ref = {source:{path, ...(title === undefined ? {} : {title})}}; validateSource(ref.source); sources.add(ref); return ref; },
    existingProject(project_id, revision) { const ref = {source:{project_id,revision}}; validateSource(ref.source); sources.add(ref); return ref; },
    extend(ref, options) { if (!sources.has(ref)) throw new TypeError('source reference belongs to a different plan'); validateExtension(options); const result = {source:structuredClone(ref.source),extend:structuredClone(options)}; results.add(result); return result; },
    output(ref) { if (!results.has(ref)) throw new TypeError('result reference belongs to a different plan'); return structuredClone(validatePlan({version:1,source:ref.source,extend:ref.extend})); }
  };
}
function unwrap(result,name,args) {
  if (result?.isError) throw new StudioError(result.structuredContent?.error || 'MCP tool failed', result.structuredContent || result);
  const value = result?.structuredContent ?? result;
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new StudioError('Studio returned an invalid response');
  if (value.error && !isPreviewFailure(name,args,value)) throw new StudioError(value.error, value);
  return value;
}
export function createStudio(transport) {
  if (typeof transport !== 'function') throw new TypeError('transport must be a function');
  const call = async (name, args) => unwrap(await transport(name, args),name,args);
  return {
    start: () => call('studio_start', {}),
    open: () => call('studio_open', {}),
    promptTemplate: mode => call('studio_catalog', {topic:'prompt', name:mode}),
    promptCheck: input => call('studio_prompt_check', structuredClone(input)),
    renderFromImage: ({requestId, ...payload}) => call('studio_do', {
      action:'render_from_image', request_id:safeId(requestId,'requestId'), payload:structuredClone(payload)
    }),
    runPrepared: next => {
      if (next?.action !== 'run' || !next.payload?.prepared_id) throw new TypeError('Expected a prepared run action');
      safeId(next.request_id,'request_id'); safeId(next.project_id,'project_id');
      return call('studio_do', structuredClone(next));
    },
    waitForJob: (jobId, {timeout = 600} = {}) => call('studio_read', {
      kind:'job', job_id:safeId(jobId,'jobId'), wait:true, timeout:positive(timeout,'timeout'), summary:true
    }),
    previewEdit: (jobId, {projectId} = {}) => call('studio_read', {
      kind:'preview_edit', job_id:safeId(jobId,'jobId'), ...(projectId === undefined ? {} : {project_id:safeId(projectId,'projectId')})
    }),
    previewRevise: (jobId, {requestId, projectId, mode, prompt, feedback, seed, retry, attempt} = {}) => {
      safeId(jobId,'jobId'); safeId(requestId,'requestId');
      if (projectId !== undefined) safeId(projectId,'projectId');
      if (!['prompt','seed'].includes(mode)) throw new TypeError('mode must be prompt or seed; the agent is the external author');
      if (mode === 'prompt') nonempty(prompt,'prompt');
      if (feedback !== undefined && typeof feedback !== 'string') throw new TypeError('feedback must be a string');
      if (seed !== undefined && !Number.isSafeInteger(seed)) throw new TypeError('seed must be a safe integer');
      if (retry !== undefined && typeof retry !== 'boolean') throw new TypeError('retry must be boolean');
      if (retry ? !Number.isSafeInteger(attempt) || attempt < 1 : attempt !== undefined)
        throw new TypeError('retry requires retry=true and a positive failed attempt number');
      return call('studio_do', {action:'preview_revise',request_id:requestId,...(projectId === undefined ? {} : {project_id:projectId}),
        payload:{job_id:jobId,mode,...(prompt === undefined ? {} : {prompt}),...(feedback === undefined ? {} : {feedback}),...(seed === undefined ? {} : {seed}),
          ...(retry ? {retry:true,attempt} : {})}});
    },
    film: {...createFilmClient(call), prepare:createFilmPreparer(call)},
    plan,
    batch,
    catalog: () => call('studio_catalog', {topic:'workflow'}),
    submit: (value, {requestId, dryRun = false} = {}) => {
      validatePlan(value); safeId(requestId,'requestId');
      if (typeof dryRun !== 'boolean') throw new TypeError('dryRun must be boolean');
      return call('studio_do', {action:'workflow_start',request_id:requestId,payload:{plan:structuredClone(value), ...(dryRun ? {dry_run:true} : {})}});
    },
    status: async (workflowId, {wait = false, timeout, onProgress} = {}) => {
      safeId(workflowId,'workflowId'); if (typeof wait !== 'boolean') throw new TypeError('wait must be boolean');
      if (timeout !== undefined) positive(timeout,'timeout');
      if (onProgress !== undefined && typeof onProgress !== 'function') throw new TypeError('onProgress must be a function');
      const state = await call('studio_read', {kind:'workflow',request_id:workflowId,...(wait?{wait:true}:{}),...(timeout===undefined?{}:{timeout})});
      onProgress?.({workflow_id:state.workflow_id,status:state.status,stage:state.stage,message:state.message,job_id:state.job_id,job_stage:state.job_stage,step:state.step,steps:state.steps,project_id:state.project_id,extension_project_id:state.extension_project_id,output_path:state.output_path,total:state.total,completed_count:state.completed_count,current_index:state.current_index,output_paths:state.output_paths}); return state;
    },
    wait(workflowId, options = {}) { return this.status(workflowId, {...options,wait:true}); },
    resume: (workflowId, {requestId, prompt} = {}) => {
      safeId(workflowId,'workflowId'); safeId(requestId,'requestId');
      if (prompt !== undefined) nonempty(prompt,'prompt');
      return call('studio_do', {action:'workflow_resume',request_id:requestId,payload:{workflow_id:workflowId,...(prompt===undefined?{}:{prompt})}});
    },
    stop: (workflowId, {requestId} = {}) => {
      safeId(workflowId,'workflowId'); safeId(requestId,'requestId');
      return call('studio_do', {action:'workflow_stop',request_id:requestId,payload:{workflow_id:workflowId}});
    }
  };
}
