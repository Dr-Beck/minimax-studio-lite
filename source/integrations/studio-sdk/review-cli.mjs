import {readFile, readdir, stat, writeFile, rename, unlink, open} from 'node:fs/promises';
import {resolve, basename, join, dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {createHash, randomUUID} from 'node:crypto';

const usage = `Показать: node review.mts show <файл.review.json|каталог> [--media [--at секунды [--window секунды]]]
Решить: node review.mts decide <путь> --nonce <код из show> --decision accept|retake|reject|pause --visual "что видно относительно цели" --audio "что слышно относительно цели" [--audio-status heard|not_checked|unknown] [--audio-listener "кто слушал"] [--reason "дефект"] [--prompt "полный исправленный промпт"]
Сначала просмотрите именно этот ролик и прослушайте звук. При невозможности проверки оставьте решение pending или выберите pause. После каждого нового дубля повторите show.`;
function fail(message) { throw new Error(message); }
async function reviewPath(input) {
  if (!input) fail(usage);
  const path=resolve(input), info=await stat(path);
  if (!info.isDirectory()) {
    if (!path.endsWith('.review.json')) fail('Укажите файл *.review.json.');
    return path;
  }
  const entries=(await readdir(path,{withFileTypes:true})).filter(e=>e.isFile() && e.name.endsWith('.review.json'));
  const pending=[];
  for (const entry of entries) {
    const candidate=join(path,entry.name), {review}=await load(candidate);
    if (!await hasDecision(candidate,review)) pending.push(candidate);
  }
  if (pending.length!==1) fail(`В каталоге найдено ${pending.length} просмотров без решения; укажите точный путь к нужному файлу.`);
  return pending[0];
}
async function load(path) {
  const raw=await readFile(path,'utf8'), review=JSON.parse(raw);
  if (!review || typeof review!=='object' || typeof review.projectId!=='string' || !review.projectId || !Number.isSafeInteger(review.sceneIndex) || review.sceneIndex<0 || typeof review.takeId!=='string' || !/^[a-zA-Z0-9_-]+$/.test(review.takeId) || typeof review.reviewId!=='string' || !review.reviewId || basename(path)!==review.takeId+'.review.json') fail('Некорректный файл review или имя не соответствует дублю.');
  return {review, nonce:createHash('sha256').update(raw).digest('hex').slice(0,16)};
}
function decisionPath(path) { return path.slice(0,-'.review.json'.length)+'.decision.json'; }
async function hasDecision(path, review) {
  let choice;
  try { choice=JSON.parse(await readFile(decisionPath(path),'utf8')); }
  catch (error) { if (error?.code==='ENOENT' || error instanceof SyntaxError) return false; throw error; }
  return choice && ['projectId','sceneIndex','takeId','reviewId'].every(key=>choice[key]===review[key]) &&
    ['accept','reject','retake','pause'].includes(choice.decision) &&
    (choice.reason===undefined || typeof choice.reason==='string') &&
    (choice.prompt===undefined || typeof choice.prompt==='string') &&
    (choice.decision!=='retake' || (typeof choice.reason==='string' && choice.reason.trim() && (choice.prompt===undefined || choice.prompt.trim())));
}
function options(args) {
  const result={};
  for (let i=0;i<args.length;i+=2) {
    const key=args[i];
    if (!['--nonce','--decision','--visual','--audio','--audio-status','--audio-listener','--reason','--prompt'].includes(key) || result[key]!==undefined || !args[i+1] || args[i+1].startsWith('--')) fail('Неверные или повторяющиеся параметры.\n'+usage);
    result[key]=args[i+1];
  }
  return result;
}
async function main(args) {
  const [action,input,...rest]=args;
  if (!action || action==='--help' || action==='-h') { console.log(usage); return; }
  const path=await reviewPath(input), current=await load(path);
  if (action==='show') {
    let mediaRequested=false, at, window;
    for (let i=0;i<rest.length;i++) {
      const flag=rest[i];
      if (flag==='--media' && !mediaRequested) { mediaRequested=true; continue; }
      if ((flag==='--at' && at===undefined) || (flag==='--window' && window===undefined)) {
        const raw=rest[++i], n=Number(raw);
        if (!raw || !Number.isFinite(n) || (flag==='--at' ? n<0 : n<=0)) fail('Некорректное время просмотра. '+usage);
        if (flag==='--at') at=raw; else window=raw;
        continue;
      }
      fail(usage);
    }
    if ((at!==undefined || window!==undefined) && !mediaRequested || window!==undefined && at===undefined) fail('Для --at нужен --media; для --window нужны --media и --at.');
    let media;
    if (mediaRequested) {
      const sdk=dirname(fileURLToPath(import.meta.url));
      const root=resolve(process.env.STUDIO_ROOT || join(sdk,'../..'));
      const primary=join(root,'runtime','python','python.exe');
      let python=primary;
      try { await stat(primary); } catch (error) {
        if (error?.code!=='ENOENT') throw error;
        if (!process.env.STUDIO_PYTHON) fail('Python Studio не найден: задайте STUDIO_ROOT или STUDIO_PYTHON. Обычный show доступен без --media.');
        python=process.env.STUDIO_PYTHON;
      }
      const out=join(dirname(path),basename(path,'.review.json')+'.review-media-'+randomUUID());
      const executable=join(sdk,'review_media.py'), binDir=join(root,'runtime','bin');
      let stdout;
      try { ({stdout}=await promisify(execFile)(python,['-B','-X','utf8',executable,path,'--output',out,'--bin-dir',binDir,...(at!==undefined ? ['--at',at] : []),...(window!==undefined ? ['--window',window] : [])],{encoding:'utf8',maxBuffer:4*1024*1024,timeout:600000,windowsHide:true})); }
      catch (error) { fail('Не удалось подготовить материалы: '+String(error.stderr || error.message).trim()+'. Обычный show доступен без --media.'); }
      const evidence=JSON.parse(stdout);
      if ((await load(path)).nonce!==current.nonce) fail('Просмотр изменился во время подготовки. Материалы сохранены в '+out+'; выполните show заново.');
      media={report:join(out,'evidence.json'),overview:evidence.overview,motion:evidence.motion ?? null,motionNote:evidence.motion_note ?? null,detail:evidence.detail ?? null,audio:evidence.audio,sceneGoal:evidence.sceneGoal,frames:evidence.frames,diagnostics:evidence.diagnostics,note:evidence.note};
    }
    console.log(JSON.stringify({reviewFile:path,nonce:current.nonce,review:current.review,...(media ? {media} : {}),audioNotice:'Наличие WAV и техническая диагностика не означают, что агент прослушал звук. Если аудиовход недоступен, отметьте звук как не проверенный или укажите, кто прослушал запись.',help:'Проверьте цель, промпт, весь ролик и звук. Код действителен только для этого просмотра; следующий дубль требует отдельного решения.'},null,2));
    return;
  }
  if (action!=='decide') fail(usage);
  const o=options(rest), decision=o['--decision'];
  if (!o['--nonce'] || o['--nonce']!==current.nonce) fail('Код просмотра устарел или отсутствует. Снова выполните show и проверьте текущий дубль.');
  if (!['accept','retake','reject','pause'].includes(decision)) fail('Укажите --decision accept, retake, reject или pause.');
  const audioStatus=o['--audio-status'] ?? 'unknown';
  if (!['heard','not_checked','unknown'].includes(audioStatus)) fail('Допустимые --audio-status: heard, not_checked, unknown.');
  if (decision!=='pause' && (!o['--visual']?.trim() || (!o['--audio']?.trim() && audioStatus!=='not_checked'))) fail('Укажите --visual и --audio либо явно отметьте --audio-status not_checked; при необходимости выберите pause.');
  if (decision==='retake' && !o['--reason']?.trim()) fail('Для пересъёмки укажите наблюдаемый дефект через --reason.');
  if (o['--prompt']!==undefined && (!o['--prompt'].trim() || decision!=='retake')) fail('--prompt допустим только для retake и должен содержать полный исправленный промпт.');
  const r=current.review;
  const result={projectId:r.projectId,sceneIndex:r.sceneIndex,takeId:r.takeId,reviewId:r.reviewId,decision,
    ...(o['--reason']!==undefined?{reason:o['--reason']}:{}),...(o['--prompt']!==undefined?{prompt:o['--prompt']}:{}),
    assessment:{sceneGoal:r.sceneGoal ?? null,outputPath:r.outputPath ?? null,downloadUrl:r.downloadUrl ?? null,visual:o['--visual'] ?? null,audio:o['--audio'] ?? null,audioStatus,audioListener:o['--audio-listener'] ?? null}};
  const target=decisionPath(path), temp=target+'.'+randomUUID()+'.tmp', lock=target+'.lock';
  let lockHandle;
  try {
    try { lockHandle=await open(lock,'wx'); }
    catch (error) { if (error?.code==='EEXIST') fail('Для этого дубля уже записывается решение.'); throw error; }
    if (await hasDecision(path,r)) fail('Решение для этого просмотра уже записано; повторная запись запрещена.');
    await writeFile(temp,JSON.stringify(result,null,2)+'\n',{encoding:'utf8',flag:'wx'});
    if ((await load(path)).nonce!==current.nonce) fail('Просмотр изменился во время записи. Решение не отправлено; снова выполните show.');
    await rename(temp,target);
  } finally {
    await unlink(temp).catch(()=>{});
    if (lockHandle) { await lockHandle.close(); await unlink(lock).catch(()=>{}); }
  }
  console.log(JSON.stringify({decisionFile:target,decision,takeId:r.takeId,message:'Решение записано для этого просмотра. Следующий дубль проверьте отдельно.'}));
}
main(process.argv.slice(2)).catch(error=>{console.error(error.message);process.exitCode=1;});
