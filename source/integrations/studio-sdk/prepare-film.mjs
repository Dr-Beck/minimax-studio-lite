import {createHash} from 'node:crypto';

// Stable per-stage receipts let callers retry the entire preparation after a lost reply.
export function createFilmPreparer(call) {
  return async function prepare(options) {
    if (!options || typeof options !== 'object') throw new TypeError('prepare options are required');
    const {requestId, plan, scenes, approvePlan = false, characters, references, ...fields} = options;
    if (typeof requestId !== 'string' || !/^[a-zA-Z0-9_-]{1,64}$/.test(requestId)) throw new TypeError('requestId must be a Studio identifier');
    if (typeof plan !== 'string' || !plan.trim()) throw new TypeError('plan must be a non-empty string');
    if (!Array.isArray(scenes) || !scenes.length || scenes.some(s => !s || typeof s.description !== 'string' || !s.description.trim() || typeof s.prompt !== 'string' || !s.prompt.trim())) throw new TypeError('scenes need a description and a ready prompt');
    if (typeof approvePlan !== 'boolean') throw new TypeError('approvePlan must be boolean');
    if (characters !== undefined && !Array.isArray(characters)) throw new TypeError('characters must be an array');
    if (references !== undefined && (!Array.isArray(references) || references.some(r => !r || typeof r.path !== 'string' || !r.path.trim() || typeof r.description !== 'string' || !r.description.trim()))) throw new TypeError('references require a path and description');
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
    for (const [index, reference] of (references || []).entries())
      project = await call('studio_do', {action:'import_media',request_id:stage(`import_media:${index}`),project_id:projectId,payload:{revision:project.revision,path:reference.path,purpose:'reference',description:reference.description}});
    let inputs;
    if (references?.length) {
      inputs = [];
      for (let scene_index = 0; scene_index < scenes.length; scene_index++)
        inputs.push(await call('studio_read', {kind:'inputs',project_id:projectId,scene_index}));
    }
    const update = {revision:project.revision,plan,scenes:scenes.map((scene,index) => ({...structuredClone(scene),index}))};
    for (const key of ['story_bible','notes']) if (fields[key] !== undefined) update[key] = fields[key];
    project = await mutate('update', update, projectId);
    if (approvePlan) project = await mutate('approve_plan', {revision:project.revision}, projectId);
    return {projectId,revision:project.revision,project,...(inputs ? {inputs} : {})};
  };
}
