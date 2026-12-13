import { createHash } from 'node:crypto';

// IDs describe one exact mutation, so a resumed caller can safely reuse its run ID.
function actionId(requestId, projectId, authorizationId, action, payload) {
  const digest = createHash('sha256').update(JSON.stringify([requestId, projectId, authorizationId, action, payload])).digest('hex');
  return `film_${digest.slice(0, 59)}`;
}

export function createFilmClient(call) {
  if (typeof call !== 'function') throw new TypeError('call must be a function');
  const mutation = (action, projectId, requestId, payload) => call('studio_do', { action, project_id: projectId, request_id: requestId, payload });
  return {
    authorize({ projectId, revision, targetSeconds, userInstruction, requestId }) {
      return mutation('film_authorize', projectId, requestId, { revision, target_seconds: targetSeconds, user_instruction: userInstruction });
    },
    stop({ projectId, authorizationId, requestId }) {
      return mutation('film_stop', projectId, requestId, { authorization_id: authorizationId });
    },
    async run({ projectId, authorizationId, requestId, selection, reviewDecision, reviewTake, retryJobId, maxRetakes = 1, previousWarnings = [], confirmPrompts, onProgress, signal, timeout }) {
      if (!projectId || !authorizationId || !requestId || (retryJobId !== undefined && (typeof retryJobId !== 'string' || !/^[a-zA-Z0-9_-]{1,128}$/.test(retryJobId))) || !['current', 'manual', 'review'].includes(selection) || typeof confirmPrompts !== 'boolean' || (timeout !== undefined && (!(timeout > 0) || !Number.isFinite(timeout))) || (reviewDecision !== undefined && (selection !== 'review' || !Number.isInteger(reviewDecision?.sceneIndex) || reviewDecision.sceneIndex < 0 || !reviewDecision.takeId || !['accept', 'reject', 'retake'].includes(reviewDecision.decision) || (reviewDecision.reason !== undefined && typeof reviewDecision.reason !== 'string') || (reviewDecision.decision === 'retake' && (typeof reviewDecision.reason !== 'string' || !reviewDecision.reason.trim() || (reviewDecision.prompt !== undefined && (typeof reviewDecision.prompt !== 'string' || !reviewDecision.prompt.trim())))))) || (reviewTake !== undefined && (selection !== 'review' || typeof reviewTake !== 'function')) || !Number.isSafeInteger(maxRetakes) || maxRetakes < 0 || !Array.isArray(previousWarnings) || previousWarnings.some(w => typeof w?.jobId !== 'string' || typeof w?.message !== 'string')) {
        throw new TypeError('projectId, authorizationId, requestId, selection, confirmPrompts and a positive timeout are required');
      }
      const deadline = timeout === undefined ? Infinity : Date.now() + timeout * 1000;
      let film, jobId;
      const issued = new Set();
      const completedJobs = new Map(), warnings = previousWarnings.map(w => ({ jobId: w.jobId, message: w.message }));
      let decision = reviewDecision;
      let previousState, retryPending = retryJobId !== undefined;
      const interrupted = () => signal?.aborted || Date.now() >= deadline;
      const invoke = async (name, args) => {
        if (interrupted()) throw Object.assign(new Error('Ожидание прервано; проверьте состояние фильма перед продолжением.'), { interrupted: true });
        let timer, abort;
        const end = new Promise((_, reject) => {
          const stop = () => reject(Object.assign(new Error('Ожидание прервано; операция могла продолжиться. Проверьте состояние фильма.'), { interrupted: true }));
          if (Number.isFinite(deadline)) timer = setTimeout(stop, Math.max(1, deadline - Date.now()));
          if (signal) { abort = stop; signal.addEventListener('abort', abort, { once: true }); if (signal.aborted) stop(); }
        });
        try { return await Promise.race([Promise.resolve().then(() => { if (interrupted()) throw Object.assign(new Error('Ожидание прервано.'), { interrupted: true }); return call(name, args); }), end]); }
        finally { clearTimeout(timer); if (abort) signal.removeEventListener('abort', abort); }
      };
      const reviewWithDeadline = async review => {
        if (interrupted()) throw Object.assign(new Error('Ожидание прервано.'), { interrupted: true });
        const controller = new AbortController();
        let timer, abort;
        const end = new Promise((_, reject) => {
          const stop = () => {
            reject(Object.assign(new Error('Ожидание проверки прервано.'), { interrupted: true }));
            controller.abort();
          };
          if (Number.isFinite(deadline)) timer = setTimeout(stop, Math.max(1, deadline - Date.now()));
          if (signal) { abort = stop; signal.addEventListener('abort', abort, { once: true }); if (signal.aborted) stop(); }
        });
        try {
          return await Promise.race([Promise.resolve().then(() => {
            if (interrupted()) throw Object.assign(new Error('Ожидание проверки прервано.'), { interrupted: true });
            return reviewTake(review, { signal: controller.signal });
          }), end]);
        } finally {
          clearTimeout(timer);
          if (abort) signal.removeEventListener('abort', abort);
        }
      };
      const read = args => invoke('studio_read', args);
      const invokeDelay = ms => new Promise((resolve, reject) => {
        if (interrupted()) return reject(Object.assign(new Error('Ожидание прервано.'), { interrupted: true }));
        const abort = () => { clearTimeout(timer); signal?.removeEventListener('abort', abort); reject(Object.assign(new Error('Ожидание прервано.'), { interrupted: true })); };
        const timer = setTimeout(() => { signal?.removeEventListener('abort', abort); interrupted() ? reject(Object.assign(new Error('Ожидание прервано.'), { interrupted: true })) : resolve(); }, Math.min(ms, Math.max(1, deadline - Date.now())));
        signal?.addEventListener('abort', abort, { once: true });
        if (signal?.aborted) abort();
      });
      const act = (action, payload, retryScope) => {
        const id = actionId(retryScope ? requestId + ':' + retryScope : requestId, projectId, authorizationId, action, payload);
        if (issued.has(id)) throw Object.assign(new Error('Состояние фильма не изменилось после действия; проверьте его перед продолжением.'), { needsInput: true });
        issued.add(id);
        return invoke('studio_do', { action, project_id: projectId, request_id: id, payload });
      };
      const finish = (status, message, extra = {}) => ({ status, ...(film ? { film } : {}), ...(jobId ? { jobId } : {}), ...(message ? { message } : {}), ...(warnings.length ? { warnings } : {}), ...extra });
      const observeJob = async (id, args = {}) => {
        const job = await read({ kind: 'job', job_id: id, ...args });
        if (onProgress) await onProgress({ ...job, sceneIndex: film.next_scene_index });
        if (job.status === 'completed') {
          completedJobs.set(id, job);
          const messages = [...(Array.isArray(job.warnings) ? job.warnings : job.warnings ? [job.warnings] : []), ...(job.save_warning ? [job.save_warning] : [])];
          if (typeof job.message === 'string' && /предупреж|пропущ|пропуск|не обнаруж|не найден|не удалось|ошиб|skipp?ed|not found|warning|failed/i.test(job.message)) messages.push(job.message);
          for (const value of messages) {
            const message = typeof value === 'string' ? value : JSON.stringify(value);
            if (message && !warnings.some(w => w.jobId === id && w.message === message)) warnings.push({ jobId: id, message });
          }
        }
        return job;
      };
      try {
        while (true) {
          film = await read({ kind: 'film', project_id: projectId });
          if (onProgress) await onProgress(film);
          if (!film.authorized || film.authorization_id !== authorizationId || film.problem || film.next === 'blocked')
            return finish('needs_input', film.problem || 'Требуется действующее разрешение на фильм или повторная авторизация.');
          const next = film.next;
          if (retryPending && next !== 'retry') return finish('needs_input', 'Указанный повтор применим только к текущему состоянию retry; ничего не запущено.');
          const state = JSON.stringify([film.revision, next, film.job_id, film.job_status, film.export_job_id, film.export_attempt?.job_id, film.next_scene_index]);
          if (state === previousState) return finish('needs_input', 'Состояние фильма не изменилось; проверьте его перед продолжением.');
          previousState = state;
          if (next === 'result') {
            const exportId = film.export_attempt?.job_id || film.export_job_id;
            if (exportId && !completedJobs.has(exportId)) await observeJob(exportId);
            const result = await read({ kind: 'result', project_id: projectId });
            const exported = film.exports?.find(item => (item.job_id === exportId || item.id === exportId) && item.url === result.download_url);
            if (!exportId || !exported || exported.stale || result.stale || result.project_id !== projectId || result.technical_success !== true)
              return finish('needs_input', 'Не удалось подтвердить актуальный результат экспорта этой авторизации.');
            return finish('completed', undefined, { result });
          }
          if (next === 'inspect_inputs') {
            const index = film.next_scene_index;
            const inputs = await read({ kind: 'inputs', project_id: projectId, scene_index: index });
            if (!confirmPrompts || inputs.prompt_readiness === 'empty' || inputs.feedback_needs_review || inputs.feedback_pending || inputs.intent_review?.status === 'conflict')
              return finish('needs_input', 'Проверьте входные данные и подтвердите или исправьте промпт сцены.');
            await act('update', { revision: inputs.revision, scenes: [{ index, confirm_prompt: true }] });
            continue;
          }
          if (next === 'retry' && retryPending) {
            const command = film.next_action, payload = command?.payload, index = film.next_scene_index;
            const job = await read({kind:'job',job_id:retryJobId});
            if (film.job_id !== retryJobId || film.attempt?.job_id !== retryJobId || film.job_status !== 'failed' ||
                !Number.isSafeInteger(film.revision) || !Number.isSafeInteger(index) || index < 0 ||
                command?.action !== 'film_run' || command.project_id !== projectId || !payload ||
                Object.keys(payload).sort().join(',') !== 'authorization_id,retry,revision,scene_index' ||
                payload.authorization_id !== authorizationId || payload.revision !== film.revision || payload.scene_index !== index || payload.retry !== true ||
                (job.id ?? job.job_id) !== retryJobId || job.project_id !== projectId || job.scene_index !== index || job.kind !== 'render' || job.status !== 'failed' ||
                job.submitted !== false || job.submit_started_at || job.engine_prompt_completed || job.sample_recovery_available)
              return finish('needs_input', 'Не подтверждены задание, сцена или безопасное состояние до отправки; повтор не запущен.');
            retryPending = false;
            const result = await act('film_run', payload, retryJobId);
            jobId = result.job_id || undefined;
            continue;
          }
          if (next === 'retry' || next === 'retry_export' || next === 'reconnect' || next === 'reconnect_export')
            return finish('needs_input', 'Задание требует явного решения о восстановлении или повторном запуске.');
          if (next === 'select') {
            const candidate = film.eligible_takes?.find(item => item.current === true);
            const currentJobId = candidate?.job_id || film.job_id || film.attempt?.job_id;
            if (currentJobId && !completedJobs.has(currentJobId)) await observeJob(currentJobId);
            if (selection === 'manual') return finish('needs_input', 'Выберите дубль вручную.');
            if (selection === 'review') {
              if (!candidate?.take_id || !candidate.job_id || !Number.isInteger(film.next_scene_index)) return finish('needs_input', 'Не удалось определить текущий дубль для просмотра.');
              const take = await read({ kind: 'result', project_id: projectId, take_id: candidate.take_id });
              const outputPath = take.output_path || take.path;
              if (take.project_id !== projectId || take.take_id !== candidate.take_id || take.technical_success !== true || take.stale || typeof outputPath !== 'string' || !/\.mp4$/i.test(outputPath))
                return finish('needs_input', 'Не удалось подтвердить актуальный MP4 текущего дубля.');
              const review = { sceneIndex: film.next_scene_index, takeId: candidate.take_id, jobId: candidate.job_id, outputPath, downloadUrl: take.download_url, result: take };
              if (!decision && reviewTake) decision = await reviewWithDeadline(review);
              if (!decision) return finish('needs_input', 'Просмотрите дубль и передайте решение для него.', { review });
              if (!['accept', 'reject', 'retake'].includes(decision.decision) || (decision.reason !== undefined && typeof decision.reason !== 'string') || (decision.decision === 'retake' && (typeof decision.reason !== 'string' || !decision.reason.trim() || (decision.prompt !== undefined && (typeof decision.prompt !== 'string' || !decision.prompt.trim())))))
                return finish('needs_input', 'Передайте корректное решение; для пересъёмки нужна причина; исправленный промпт необязателен.', { review });
              if (decision.sceneIndex !== review.sceneIndex || decision.takeId !== review.takeId)
                return finish('needs_input', 'Решение относится к другому дублю; просмотрите текущий дубль.', { review });
              if (decision.decision === 'reject') return finish('needs_input', 'Дубль отклонён. Исправьте промпт или настройки и явно согласуйте пересъёмку.', { review, reviewDecision: decision });
              if (decision.decision === 'retake') {
                if (!maxRetakes || (Number.isSafeInteger(film.retake_count) && film.retake_count >= maxRetakes)) return finish('needs_input', 'Бюджет пересъёмок исчерпан.', { review, reviewDecision: decision });
                const retake = await act('film_retake', { authorization_id: authorizationId, revision: film.revision, scene_index: review.sceneIndex, take_id: review.takeId, reason: decision.reason, ...(decision.prompt === undefined ? {} : { prompt: decision.prompt }), max_retakes: maxRetakes });
                jobId = retake.job_id || undefined;
                decision = undefined;
                continue;
              }
              decision = undefined;
              const command = film.next_action;
              if (command?.action !== 'film_select' || command.project_id !== projectId || command.payload?.authorization_id !== authorizationId || command.payload?.scene_index !== review.sceneIndex || command.payload?.retry)
                return finish('needs_input', 'Не удалось безопасно определить действие выбора дубля.', { review });
              await act('film_select', { ...command.payload, take_id: review.takeId });
              continue;
            }
          }
          if (['run', 'select', 'export'].includes(next)) {
            const command = film.next_action;
            const expected = { run: 'film_run', select: 'film_select', export: 'film_export' }[next];
            if (command?.action !== expected || command.project_id !== projectId || command.payload?.authorization_id !== authorizationId || command.payload?.retry)
              return finish('needs_input', 'Не удалось безопасно определить следующее действие фильма.');
            const result = await act(expected, command.payload);
            jobId = result.job_id || undefined;
            continue;
          }
          if (next === 'wait' || next === 'wait_export') {
            const args = film.next_action?.arguments;
            if (film.next_action?.tool !== 'studio_read' || args?.kind !== 'job' || !args.job_id)
              return finish('needs_input', 'Не удалось определить задание для ожидания.');
            jobId = args.job_id;
            while (true) {
              const remaining = Math.min(3, Math.max(0.001, (deadline - Date.now()) / 1000));
              const started = Date.now();
              const job = await observeJob(jobId, { wait: true, timeout: remaining });
              if (job.timed_out || ['queued', 'running', 'cancelling'].includes(job.status)) {
                const pause = Math.max(0, 250 - (Date.now() - started));
                if (pause) await invokeDelay(pause);
                continue;
              }
              if (['failed', 'cancelled', 'interrupted'].includes(job.status)) return finish('needs_input', job.message || 'Задание завершилось без результата; требуется решение пользователя.');
              if (job.status !== 'completed') return finish('needs_input', 'Проверьте состояние задания.');
              break;
            }
            continue;
          }
          return finish('needs_input', film.problem || `Требуется действие пользователя: ${next || 'неизвестное состояние'}.`);
        }
      } catch (error) {
        return finish(error?.interrupted || signal?.aborted ? 'interrupted' : error?.needsInput ? 'needs_input' : 'failed', error?.message || String(error));
      }
    }
  };
}
