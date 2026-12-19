export type StudioTransport = (name: string, args: Record<string, unknown>) => Promise<Record<string, unknown>>;
export type Source = {path:string; title?:string} | {project_id:string; revision:number};
export interface Extension {
  side:'outro'; seconds:number; prompt:string; steps:number; resolution_mp:number;
  description?:string; seed?:number; seed_mode?:string; use_source_reference?:boolean;
}
export interface WorkflowPlan {version:1; source:Source; extend:Extension}
export interface BatchPlan {version:1; items:WorkflowPlan[]}
export type AnyWorkflowPlan = WorkflowPlan | BatchPlan;
export type WorkflowStatus = 'queued'|'running'|'needs_input'|'interrupted'|'failed'|'cancelled'|'completed'|'validated';
export interface WorkflowState {
  workflow_id:string; status:WorkflowStatus; stage:string; job_id?:string; project_id?:string;
  extension_project_id?:string; output_path?:string; message?:string; inputs?:unknown;
  job_stage?:string; step?:number; steps?:number;
  total?:number; completed_count?:number; current_index?:number; output_paths?:string[];
  [key:string]:unknown;
}
export interface Progress {workflow_id:string; status:WorkflowStatus; stage:string; message?:string; job_id?:string; job_stage?:string; step?:number; steps?:number; project_id?:string; extension_project_id?:string; output_path?:string; total?:number; completed_count?:number; current_index?:number; output_paths?:string[]}
export interface ReadOptions {wait?:boolean; timeout?:number; onProgress?:(progress:Progress)=>void}
declare const sourceRef: unique symbol;
declare const resultRef: unique symbol;
export interface SourceRef {readonly [sourceRef]:true}
export interface ResultRef {readonly [resultRef]:true}
export interface PlanBuilder {
  openVideo(path:string,title?:string):SourceRef;
  existingProject(projectId:string,revision:number):SourceRef;
  extend(source:SourceRef,options:Extension):ResultRef;
  output(result:ResultRef):WorkflowPlan;
}
export class StudioError extends Error {constructor(message:string,details?:Record<string,unknown>); details:Record<string,unknown>; status:unknown}
export function createCliTransport(options?:{root?:string;python?:string}):StudioTransport;
export function plan():PlanBuilder;
export function batch(items:WorkflowPlan[]):BatchPlan;
export interface FilmCharacter {id:string; name?:string; role?:string; clothing?:string}
export interface FilmScene {description:string; prompt:string; duration?:number; steps?:number; face_refine?:boolean; [key:string]:unknown}
export type FrameFit = 'crop'|'pad'|'source'|'reject';
export type PromptMode = 't2va'|'i2va'|'l2va'|'fl2va'|'ref2va'|'audio';
export interface ImageRenderOptions {
  requestId:string; path:string; prompt:string; seconds:number; aspect_ratio:string; resolution_mp:number; steps:number;
  frame_fit?:FrameFit; face_refine?:boolean; title?:string; plan?:string; description?:string; generation?:unknown;
  seed?:number; seed_mode?:'fixed'|'random'; prepare_only?:boolean; soundscape?:string; music?:string;
}
export interface RunPrepared {action:'run'; project_id:string; request_id:string; payload:{prepared_id:string}}
export type ImageResult = {project_id:string; prepared_id:string; revision:number; frame_geometry:Record<string,unknown>; generation_review:Record<string,unknown>} &
  ({render_started:true; job_id:string} | {render_started:false; next_action:RunPrepared});
export interface PromptCheck {prompt:string; mode?:PromptMode; seconds?:number; project_id?:string; scene_index?:number; picture_count?:number; video_count?:number; audio_count?:number}
export interface PromptReport {ok:boolean; errors:Array<{code:string;message:string;[key:string]:unknown}>; warnings:Record<string,unknown>[]; prompt_template:string; normalized_prompt:string|null; alignment_prefix:string; expected_fields:string[]}
export interface FilmPrepareOptions {
  requestId:string; plan?:string; scenes:FilmScene[]; approvePlan?:boolean; characters?:FilmCharacter[];
  recipe?:string; title?:string; idea?:string; aspect_ratio?:string; resolution_mp?:number; steps?:number;
  generation?:unknown; face_refine?:boolean; seed?:number; seed_mode?:string; output_processing?:unknown;
  story_bible?:string; notes?:string;
  references?:Array<{path:string;description:string;purpose?:'reference'} |
    {path:string;purpose:'first_frame'|'last_frame';scene_index?:number;frame_fit?:FrameFit;description?:string}>;
}
export interface FilmPrepared {projectId:string; revision:number; project:Record<string,unknown>; inputs?:Record<string,unknown>[]}
export type FilmReviewDecision = {sceneIndex:number; takeId:string; prompt?:string} & ({decision:'accept'|'reject'; reason?:string} | {decision:'retake'; reason:string});
export interface FilmReview {sceneIndex:number; takeId:string; jobId:string; outputPath:string; downloadUrl?:string; result:Record<string,unknown>}
export interface FilmRunResult {status:'completed'|'needs_input'|'interrupted'|'failed'; result?:Record<string,unknown>; film?:Record<string,unknown>; message?:string; jobId?:string; warnings?:Array<{jobId:string;message:string}>; review?:FilmReview; reviewDecision?:FilmReviewDecision}
export interface FilmClient {
  prepare(options:FilmPrepareOptions):Promise<FilmPrepared>;
  authorize(options:{projectId:string; revision:number; targetSeconds:number; userInstruction:string; requestId:string}):Promise<Record<string,unknown>>;
  stop(options:{projectId:string; authorizationId:string; requestId:string}):Promise<Record<string,unknown>>;
  run(options:{projectId:string; authorizationId:string; requestId:string; selection:'current'|'manual'|'review'; reviewDecision?:FilmReviewDecision; reviewTake?:(review:FilmReview,options:{signal:AbortSignal})=>FilmReviewDecision|undefined|Promise<FilmReviewDecision|undefined>; maxRetakes?:number; retryJobId?:string; previousWarnings?:Array<{jobId:string;message:string}>; confirmPrompts:boolean; onProgress?:(progress:Record<string,unknown>)=>void|Promise<void>; signal?:AbortSignal; timeout?:number}):Promise<FilmRunResult>;
}
export interface Studio {
  start():Promise<{choose_one:Record<string,unknown>[];version:string;next:string}>;
  open():Promise<Record<string,unknown>>;
  promptTemplate(mode:PromptMode):Promise<{template:string;example_prompt:string;fields:string[];rules:string}>;
  promptCheck(input:PromptCheck):Promise<PromptReport>;
  renderFromImage(options:ImageRenderOptions):Promise<ImageResult>;
  runPrepared(next:RunPrepared):Promise<{job_id:string}>;
  waitForJob(jobId:string,options?:{timeout?:number}):Promise<{status:string;timed_out?:boolean;[key:string]:unknown}>;
  previewEdit(jobId:string,options?:{projectId?:string}):Promise<{
    project_id:string;scene_index:number;take_id:string;prompt:string;seed:number;
    attempt?:number;retryable?:boolean;error?:string;
    draft?:{mode:'prompt'|'seed'|'writer';feedback?:string;prompt?:string;seed?:number|null};
  }>;
  previewRevise(jobId:string,options:{
    requestId:string;projectId?:string;mode:'prompt'|'seed';prompt?:string;feedback?:string;seed?:number;
  } & ({retry:true;attempt:number}|{retry?:false;attempt?:never})):Promise<{
    job_id:string;revision_job_id:string|null;attempt:number;
  } & ({status:'revising'}|{status:'failed';error:string;retryable:boolean})>;
  film:FilmClient;
  plan():PlanBuilder;
  batch(items:WorkflowPlan[]):BatchPlan;
  catalog():Promise<Record<string,unknown>>;
  submit(plan:AnyWorkflowPlan,options:{requestId:string;dryRun?:boolean}):Promise<WorkflowState>;
  status(workflowId:string,options?:ReadOptions):Promise<WorkflowState>;
  wait(workflowId:string,options?:Omit<ReadOptions,'wait'>):Promise<WorkflowState>;
  resume(workflowId:string,options:{requestId:string;prompt?:string}):Promise<WorkflowState>;
  stop(workflowId:string,options:{requestId:string}):Promise<WorkflowState>;
}
export function createStudio(transport:StudioTransport):Studio;
