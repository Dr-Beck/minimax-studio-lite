import {readFile, writeFile, rename, unlink, mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {randomUUID} from 'node:crypto';

// A fresh nonce prevents a decision left by an earlier review from being reused.
export function createReviewAgent({directory, projectId, scenes, timeoutSeconds=300, pollMs=500, notify=()=>{}, getContext}) {
  if (!directory || !projectId || !Number.isFinite(timeoutSeconds) || timeoutSeconds <= 0) throw new TypeError('A review directory, project ID and positive timeout are required');
  return async function reviewTake(review, {signal} = {}) {
    if (signal?.aborted) return undefined;
    if (!/^[a-zA-Z0-9_-]+$/.test(review.takeId)) throw new Error('Небезопасный идентификатор дубля для файла проверки.');
    await mkdir(directory,{recursive:true});
    const reviewId=randomUUID();
    const base=join(directory, review.takeId);
    const path=base+'.review.json', temp=path+'.'+randomUUID()+'.tmp';
    const scene=scenes[review.sceneIndex] || {};
    let context={};
    if (getContext) try { context=await getContext(review) || {}; }
    catch (error) { notify({stage:'review_context_warning',message:'Не удалось прочитать фактические настройки дубля.',error:String(error)}); }
    const envelope={projectId,sceneIndex:review.sceneIndex,takeId:review.takeId,reviewId,outputPath:review.outputPath,downloadUrl:review.downloadUrl,sceneGoal:scene.description,...context,prompt:context.prompt ?? null};
    try { await writeFile(temp,JSON.stringify(envelope,null,2),{encoding:'utf8',flag:'wx'}); await rename(temp,path); }
    finally { await unlink(temp).catch(()=>{}); }
    notify({stage:'review_wait',message:'Проверьте изображение и звук дубля и запишите решение в локальную папку.',reviewFile:path,decisionFile:base+'.decision.json',reviewId,timeoutSeconds});
    const until=Date.now()+timeoutSeconds*1000;
    while (Date.now()<until && !signal?.aborted) {
      let choice;
      try { choice=JSON.parse(await readFile(base+'.decision.json','utf8')); }
      catch (error) { if (error?.code && error.code !== 'ENOENT') throw error; }
      if (signal?.aborted) return undefined;
      if (choice && choice.projectId===projectId && choice.sceneIndex===review.sceneIndex && choice.takeId===review.takeId && choice.reviewId===reviewId &&
          ['accept','reject','retake','pause'].includes(choice.decision) && (choice.reason===undefined || typeof choice.reason==='string') && (choice.prompt===undefined || typeof choice.prompt==='string') &&
          (choice.decision!=='retake' || (typeof choice.reason==='string' && choice.reason.trim() && (choice.prompt===undefined || choice.prompt.trim())))) {
        if (choice.decision==='pause') return undefined;
        return {sceneIndex:review.sceneIndex,takeId:review.takeId,decision:choice.decision,reason:choice.reason,prompt:choice.prompt};
      }
      await new Promise(resolve=>{
        let timer;
        const done=()=>{clearTimeout(timer);signal?.removeEventListener('abort',done);resolve();};
        timer=setTimeout(done,Math.min(pollMs,Math.max(1,until-Date.now())));
        signal?.addEventListener('abort',done,{once:true});
        if (signal?.aborted) done();
      });
    }
    if (signal?.aborted) return undefined;
    notify({stage:'review_timeout',message:'Время ожидания решения истекло; дубль остаётся без решения.'});
    return undefined;
  };
}
