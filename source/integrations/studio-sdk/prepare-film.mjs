import {createHash} from 'node:crypto';

// Stable per-stage receipts let callers retry the entire preparation after a lost reply.
export function createFilmPreparer(call) {
  return async function prepare(options) {
    if (!options || typeof options !== 'object') throw new TypeError('prepare options are required');
    const {requestId, plan:writtenPlan, scenes, approvePlan = false, characters, references, ...fields} = options;
    if (typeof requestId !== 'string' || !/^[a-zA-Z0-9_-]{1,64}$/.test(requestId)) throw new TypeError('requestId must be a Studio identifier');
    const singleImage = ['image_video','keyframes'].includes(fields.recipe) && scenes?.length === 1;
    const plan = singleImage && (writtenPlan === undefined || (typeof writtenPlan === 'string' && !writtenPlan.trim()))
      ? scenes[0]?.description : writtenPlan;
    if (typeof plan !== 'string' || !plan.trim()) throw new TypeError('plan must be a non-empty string');
    if (!Array.isArray(scenes) || !scenes.length || scenes.some(s => !s || typeof s.description !== 'string' || !s.description.trim() || typeof s.prompt !== 'string' || !s.prompt.trim())) throw new TypeError('scenes need a description and a ready prompt');
    if (typeof approvePlan !== 'boolean') throw new TypeError('approvePlan must be boolean');
    if (characters !== undefined && !Array.isArray(characters)) throw new TypeError('characters must be an array');
    if (references !== undefined && (!Array.isArray(references) || references.some(r =>
        !r || typeof r.path !== 'string' || !r.path.trim() ||
        !['reference','first_frame','last_frame'].includes(r.purpose ?? 'reference') ||
        ((r.purpose ?? 'reference') === 'reference' &&
          (typeof r.description !== 'string' || !r.description.trim() || r.frame_fit !== undefined)))))
      throw new TypeError('references require a path and description. Set purpose:first_frame or last_frame for endpoints.');
    const frames = (references ?? []).filter(r => ['first_frame','last_frame'].includes(r.purpose));
    if (frames.length && !['image_video', 'keyframes'].includes(fields.recipe))
      throw new TypeError('First and last frames need recipe image_video or keyframes');
    const slots = new Set();
    for (const frame of frames) {
      const index = frame.scene_index ?? 0;
      const slot = index + ':' + frame.purpose;
      if (!Number.isInteger(index) || index < 0 || index >= scenes.length || slots.has(slot) ||
          (frame.frame_fit !== undefined && !['source','crop','reject','pad'].includes(frame.frame_fit)))
        throw new TypeError('Check endpoint scene_index, frame_fit and duplicate slots');
      slots.add(slot);
    }
    const createKeys = ['recipe','title','idea','aspect_ratio','resolution_mp','steps','generation','face_refine','seed','seed_mode','output_processing'];
    for (const key of Object.keys(fields)) if (!createKeys.includes(key) && !['story_bible','notes'].includes(key)) throw new TypeError(`unknown preparation field: ${key}`);
    const create = Object.fromEntries(createKeys.filter(k => fields[k] !== undefined).map(k => [k, fields[k]]));
    create.recipe ??= 'text_video';
    create.scene_count = scenes.length;
    if (scenes[0].duration !== undefined) create.scene_duration = scenes[0].duration;
    const stage = name => 'film_prep_' + createHash('sha256').update(requestId).update('\0').update(name).digest('hex').slice(0, 40);
    const mutate = (action, payload, projectId) => call('studio_do', {action,request_id:stage(action),...(projectId ? {project_id:projectId} : {}),payload});
    let project = await mutate('create', create);
    const projectId = project.id || project.project_id;
    if (!projectId || !Number.isInteger(project.revision)) throw new Error('Studio create did not return project ID and revision');
    if (characters !== undefined) project = await mutate('refmod_assign', {revision:project.revision,scene_index:0,scope:'project',characters:structuredClone(characters)}, projectId);
    for (const [index, reference] of (references || []).entries()) {
      const {path, purpose = 'reference', description, scene_index = 0, frame_fit} = reference;
      const role = purpose === 'reference' ? {description} : {scene_index,
        ...(frame_fit === undefined ? {} : {frame_fit}), ...(description ? {description} : {})};
      project = await call('studio_do', {action:'import_media',request_id:stage('import_media:'+index),
        project_id:projectId,payload:{revision:project.revision,path,purpose,...role}});
    }
    let inputs;
    if (references?.length) {
      inputs = [];
      for (let scene_index = 0; scene_index < scenes.length; scene_index++)
        inputs.push(await call('studio_read', {kind:'inputs',project_id:projectId,scene_index}));
    }
    const update = {revision:project.revision,plan,scenes:scenes.map((scene,index) => {
      const copy = structuredClone(scene);
      if (inputs && copy.prompt.includes('{{alignment_prefix_shot1}}')) {
        const prefix = inputs[index].alignment_prefix_shot1;
        if (!prefix) throw new TypeError('This scene has no keyframe prefix. Read inputs.prompt_template.');
        copy.prompt = copy.prompt.replaceAll('{{alignment_prefix_shot1}}', prefix);
      }
      return {...copy,index};
    })};
    for (const key of ['story_bible','notes']) if (fields[key] !== undefined) update[key] = fields[key];
    project = await mutate('update', update, projectId);
    if (approvePlan) project = await mutate('approve_plan', {revision:project.revision}, projectId);
    return {projectId,revision:project.revision,project,...(inputs ? {inputs} : {})};
  };
}
