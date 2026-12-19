"""Local, explicit agent controls over the same Studio services as the UI.

No writer calls, visual inference or generic HTTP proxy. Delegated film selection
requires an explicit bounded film_authorize request.
Mutation receipts deliberately fail closed after an uncertain interrupted call.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import secrets
import threading
from pathlib import Path

from .storage import StudioError, atomic_json, contained, identifier, read_json, uid


from .agent_start import WELCOME, START_TOOL, start
from .agent_prompts import CHECK_TOOL, CHECK_FIELDS, MODES, guide as prompt_guide, template, check
from .agent_image import IMAGE_FIELDS, render_from_image

INSTRUCTIONS = WELCOME + ('You operate MiniMax Studio locally. For a user generation/editing request then call studio_open or SDK open(); '
                'it starts a background host without a desktop. Never ask the user to open a window. '
                'Use studio_catalog(topic="quick") for compact calls and follow each returned next_action. '
                'Read studio_catalog(topic="program") for the installed runtime guide, then the relevant recipe and action contracts. '
                'In ordinary work you author the screenplay and exact H3 prompt; render/reroll do not call a writer. '
                'Use native presets and explicit reference roles; read the current revision before edits. '
                'Before the first video, show the applied megapixels, steps and aspect ratio for all differing scene profiles; ask one concise question for whichever the user has not already specified or agreed, offering 9:16 for Shorts and source aspect when appropriate. Wait for the answer, apply and verify it. Do not ask again for unchanged agreed settings. '
                'Suggest at least 0.6 MP; 0.6 MP and 4 steps is a draft. For higher quality suggest 8 steps, for example 1 MP and 8 steps, without promising results. Honor explicit different choices including lower resolutions; a model preset is not user consent. '
                'Follow pushed job notifications or SSE. Every mutation needs a unique request_id; after an uncertain '
                'transport call retry ONLY with the identical request_id and arguments. Do not automatically retry a failed generation '
                'or accept takes without user authorization. When the user requests inspection or repair, inspect actual media within that scope. '
                'For an explicitly requested continuous video from an idea, use continuous_video with the requested total_duration. '
                'Studio writes the parts, continues each from 22 frames, selects completed takes and exports without artistic review. '
                'If the user requests a complete agent-managed film, film_authorize, film_run, film_select and film_export '
                'operate within its bounded screenplay; delegated selection is not human review. '
                'film_stop revokes future film actions but does not stop an active render: if the user requests cancellation, call cancel separately with the exact owned job_id from film/job. '
                'If the user explicitly asks Studio to direct, visually review and retry a complete film, read the director_film '
                'recipe and director_start contract, then use director_start with confirmed=true and the agreed bounds. '
                'Follow its returned job; its writer plans, visually reviews and may retry within the authorised attempt limit. '
                'The model selection is not user acceptance, and the automatic visual review does not assess audio. '
                'Return the completed local file through the authorised delivery channel and wait for user feedback. '
                'Close an idle agent-mode host with studio_close after delivery. Closing Studio stops its work; reconnecting does not resume it.')

RECIPES = {
    'continuous_video': {'title': 'Непрерывное видео заданной длины',
                         'flow': 'create(text_video or keyframes, idea) → optionally import_media(first_frame and/or last_frame on scene 0) → continuous_video(revision,total_duration) → follow returned project_id and job_id → result',
                         'note': 'One explicit request runs the Studio writer, native 22-frame continuations and export. No visual review or automatic retakes. After interruption read progress and resume the same project explicitly.'},
    'rerender': {'title': 'Новый дубль без сценариста', 'flow': 'render(project_id,payload={scene_index,resolution_mp,seed,steps,generation}) → job events → result(job_id)', 'note': 'Keeps exact saved prompt; optional prompt replaces it explicitly. reroll draws a new seed. Failed-before-submit preparations can be deliberately reused with a NEW request_id. Submitted/uncertain work is never resubmitted.'},
    'lora_sweep': {'title': 'Сравнить LoRA', 'flow': 'read loras → create source projects with inputs if needed → lora_sweep(loras,prompts,common settings) → events → read lora_sweep', 'note': 'prompts may be strings or {prompt,source_project_id,label}; native keyframes, references and intro/outro inherit source inputs. The LoRA page has video gallery and keep/discard marks. No writer.'},
    'character': {'title': 'Создать персонажа из фотографий',
                  'flow': 'refmod_create(name) → refmod_add_photo for each user photo → refmod_build → poll job → read refmods → assign ready character to any video',
                  'note': 'Global library, no video project required. Whole photos are padded without cropping; originals remain. Build is one native VAE job, no writer. Ready character is immutable.'},
    'autonomous_film': {'title': 'Фильм целиком по поручению пользователя',
                        'flow': 'create(text_video/reference_video) → write all scenes and prompts → approve_plan → film_authorize(target_seconds,user_instruction) → for each next scene: read inputs, update/reconfirm prompt, film_run, wait job events, film_select → film_export → wait job events → result → deliver → close',
                        'note': 'Finite user-requested duration; one attempt per new scene, stop on error. Native continuation uses preceding selected video. No artistic auto-review. Read kind=film for progress.'},
    'director_film': {'title':'Фильм с проверкой сценариста',
                      'flow':'create → import_media with character roles → director_start(confirmed=true,target_seconds,max_attempts,until_accepted) → job/events → result',
                      'note':'Only on explicit user request. Studio writer plans, visually reviews and retries within the attempt limit. Audio is not reviewed; selections are not human acceptance. Cancel the returned job_id to stop.'},
    'text_video': {'title': 'Видео по сценарию', 'mode': 'standard', 'inputs': [],
                   'flow': 'create → update (plan, scenes description + prompt) → approve_plan → prepare → run'},
    'reference_video': {'title': 'Видео по референсам / персонажу', 'mode': 'standard',
                        'inputs': ['reference: до 9 фото, 3 видео, 3 аудио; каждому description с ролью'],
                        'flow': 'create → import_media → read inputs → update screenplay and Ref2VA prompt → approve_plan → prepare → run'},
    'image_video': {'title': 'Оживить первый кадр', 'mode': 'keyframes', 'inputs': ['first_frame: изображение'],
                    'flow': 'render_from_image (SDK renderFromImage) or create → import_media purpose=first_frame → read inputs → update plan and scenes together → render'},
    'keyframes': {'title': 'Первый и/или последний кадр', 'mode': 'keyframes',
                  'inputs': ['first_frame и/или last_frame, FL2VA по умолчанию. Можно выбрать keyframe_model=ref2va.'],
                  'flow': 'create → import_media → read inputs → update screenplay and aligned prompt → approve_plan → prepare → run'},
    'intro': {'title': 'Заставка перед исходным видео', 'mode': 'intro', 'inputs': ['source_video: видео до 256 МиБ'],
              'flow': 'create → import_media → read inputs → update screenplay and L2VA prompt → approve_plan → prepare → run; result returns composite',
              'alternative': 'If FL2VA is unavailable, update this scene keyframe_model=ref2va, read inputs and prepare a matching Ref2VA prompt. This uses a different model path and preserves the source.'},
    'outro': {'title': 'Продолжение исходного видео', 'mode': 'outro', 'inputs': ['source_video: видео до 256 МиБ'],
              'flow': 'create → import_media → read inputs → update screenplay and I2VA prompt → approve_plan → prepare → run; result returns composite',
              'continuity': 'Ref2VA uses the source tail as frozen context and guides the first generated frame from the last source frame. If the same source is also a video reference, its tail is used. Picture 1 is the beginning of the frozen tail, not the last source frame. The writer may only have metadata and descriptions; do not assume it saw the video.',
              'alternative': 'If FL2VA is unavailable, update this scene keyframe_model=ref2va, read inputs and prepare a matching Ref2VA prompt. This uses a different model path and preserves the source.'},
    'edit_video': {'title': 'Изменить участок видео', 'inputs': ['source_path: исходник подключается по месту без копирования',
                        'range: начало/конец в секундах', 'reference: исходные фото с description роли'],
                   'flow': 'open_video → select_range → wait job → import_media if needed → read inputs → edit_prompt → prepare(kind=edit) → run',
                   'audio': 'original сохраняет исходный звук, generated создаёт звук участка; native restrictions apply'},
    'voice': {'title': 'Голос', 'inputs': ['reference audio: voice', 'optional reference photo: speaker'],
              'flow': 'audio_create(kind=voice) → audio_save → import_media/audio_role → audio_prepare (deterministic, no writer) → prepare → run'},
    'sound': {'title': 'Звук / музыка', 'inputs': ['optional reference audio: sound'],
              'flow': 'audio_create(kind=sound) → audio_save → audio_prepare → prepare → run'},
    'continue_film': {'title': 'Добавить сцены к принятому фильму', 'inputs': ['все прежние сцены приняты пользователем'],
                      'flow': 'append_scenes → update prompts → approve_plan → prepare/run ONE scene → deliver → user feedback → accept → next scene'},
    'face_refine': {'title': 'Уточнение лица готового дубля', 'inputs': ['take_id готового дубля'],
                    'flow': 'face_refine; original take remains immutable; return new take to user',
                    'note': 'Для сохранения внешности сначала используйте reference_video с описанной ролью персонажа. FaceRefine — отдельная постобработка, не гарантия сходства.'},
}

# Action-specific payload contracts are available on demand to keep tool lists small.
ACTION_FIELDS = {
    'render_from_image': (IMAGE_FIELDS, 'New one-scene project from path, seconds, aspect_ratio, resolution_mp, steps and prompt (plain action or complete H3). Set frame_fit=crop or pad explicitly to change aspect, or use source for both. Optional face_refine, soundscape and music. prepare_only=true returns an unrendered draft and next_action. Otherwise returns job_id. No writer.'),
    'prompt_check': (CHECK_FIELDS, 'Check without rendering. Prefer studio_prompt_check with project_id and scene_index, or pass mode and seconds. Use a fresh request_id to recheck via studio_do.'),
    'workflow_start': ('plan dry_run', 'Validate and start a durable extension workflow.'),
    'workflow_resume': ('workflow_id prompt', 'Resume a paused workflow without duplicating a submitted render.'),
    'workflow_stop': ('workflow_id', 'Stop the workflow and cancel only its own active render.'),
    'exo_prepare': ('revision selection', 'Analyze the exact clip interval and return people and session_id; no render.'),
    'exo_create': ('revision selection session_id person audio_mode steps seed turbo width height', 'Render the full selection from the chosen subject’s perspective with original audio. Longer sections are joined automatically. Width and height default to 640 each. Turbo defaults to 8 steps, standard to 20. Explicit steps and seed are honored. Seed defaults to 42.'),
    'exo_job': ('job_id', 'Read an Exo2Ego job and its result URL.'),
    'exo_cancel': ('job_id', 'Cancel the owned Exo2Ego job.'),
    'exo_results': ('', 'List this project’s saved Exo2Ego fragments.'),
    'exo_install_status': ('', 'Inspect Exo2Ego components and installation progress without downloading.'),
    'exo_install': ('revision accept_terms', 'Install missing Exo2Ego components only after explicit user action and acceptance of the returned terms.'),
    'continuous_video': ('revision total_duration resume context_method', 'Create the requested continuous video from the project idea. Total seconds include all parts. Optional first and last images bound the whole film. Studio writes, renders, selects and exports without review. Follow the returned project_id and job_id. Use resume=true to continue interrupted work. New films use context_method=guides by default; pin explicitly selects pinned context. Resume preserves the original method.'),
    'long_motion_render': ('revision asset_id scene_index resume', 'Render the selected 2–60 second motion reference as a continuous film. Resume an interrupted chain with resume=true. Returns an owned job ID; the final MP4 is in the job result.'),
    'motion_library_trash': ('revision scene_index', 'Move one saved motion track to the separate reversible motion trash; project, scene, files and takes remain.'),
    'motion_library_restore': ('revision scene_index', 'Restore one motion track from the separate motion trash.'),
    'motion_library_duplicate': ('revision scene_index request_id', 'Create an independent project from the saved track, copying only a safe current neutral preview and matching skeleton when available; no H3 videos or takes.'),
    'motion_format': ('revision scene_index aspect_ratio', 'Save the project frame format; recalculate the motion preview before generation.'),
    'motion_story_preview': ('revision scene_index brief duration instruction', 'Prepare the full story with the configured writer, then generate one neutral motion preview. Read motion for status.'),
    'motion_story_edit': ('revision scene_index actions', 'Save Russian action descriptions and edited timing; ask the configured writer only for changed descriptions, then explicitly regenerate the preview.'),
    'motion_story_video': ('revision scene_index request_id approved resume motion_full_steps', 'Set motion_full_steps=true for 20 steps without the Turbo LoRA on a new film. Generate the final multi-part H3 film after explicit approval of the current preview.'),
    'motion_story_video_cancel': ('scene_index', 'Cancel the owned story film job.'),
    'motion_plan': ('scene_index segments', 'Read-only proposal of an editable multi-segment motion plan; preserves explicit segments.'),
    'motion_import_range': ('revision scene_index start end', 'Select a time range from the complete saved source motion, retaining the original take.'),
    'motion_import_select': ('revision scene_index take start end', 'Choose an FBX take and optional source time range after import reports needs_selection.'),
    'motion_import': ('revision scene_index local_path take start end', 'Import a local NPZ, BVH or FBX file. Copies the source into the project and starts background conversion and preview; read motion for progress and use motion_cancel to stop.'),
    'motion_generate': ('revision scene_index scene_id take_id parent_take_id segments prop gpu_index source_text', 'Generate new motion and a preview. Pass the target returned by studio_read(kind=motion); read motion for status and boundary notice.'),
    'motion_cancel': ('revision scene_index scene_id take_id parent_take_id', 'Cancel this scene’s own motion generation or preview.'),
    'motion_mode': ('revision scene_index scene_id take_id parent_take_id mode', 'Switch between free and phone mode, preserving both scenes.'),
    'motion_video': ('revision scene_index scene_id take_id parent_take_id preview_token description prompt duration request_id boundary_frame_fallback motion_full_steps', 'Set motion_full_steps=true for 20 steps without the Turbo LoRA on this take. Render a new scene take with the reviewed preview. If native context exceeds the H3 frame budget, boundary_frame_fallback=true explicitly uses the actual parent last frame with Ref2VA and motion instead, without changing saved scene mode.'),
    'motion_configure': ('root confirm', 'Connect a user-selected local Kimodo installation. Its Python executables will run. Empty root disconnects it.'),
    'motion_install': ('root mode', 'Install an independent Kimodo module. mode=import prepares the CPU import and preview environment without model weights; mode=full or omitted installs full Kimodo. Optional root selects the parent directory. Read motion_config for progress and import_ready.'),
    'motion_save': ('revision scene_index scene_id take_id parent_take_id scene', 'Save the complete editable Studio Motion scene; read motion first.'),
    'motion_patch': ('revision scene_index scene_id take_id parent_take_id patch', 'Apply a partial scene patch to the same state used by the interface. Preserve unrelated fields.'),
    'motion_undo': ('revision scene_index scene_id take_id parent_take_id', 'Restore the previous editable motion scene.'),
    'motion_render': ('revision scene_index scene_id take_id parent_take_id', 'Render the saved motion scene in the background; read motion for the target, progress and preview token.'),
    'motion_apply': ('revision scene_index scene_id take_id parent_take_id preview_token', 'Attach the reviewed neutral motion video to this scene. Pass the target and current preview token.'),
    'motion_use_parent_camera': ('revision scene_index scene_id take_id parent_take_id', 'Copy the saved parent motion preview camera to time zero. Review it against the actual parent video and recalculate the preview.'),
    'motion_analyze_boundary': ('revision scene_index scene_id take_id parent_take_id', 'Estimate visible 2D and approximate 3D body landmarks from the last second of the actual parent video on CPU. Read boundary.observation and compare against the video; no motion or camera is changed.'),
    'seam_smooth': ('revision take_id frames', 'Explicit CPU RIFE derivative of a completed intro/outro. Changes the selected number of generated boundary frames; source part and audio packets are verified unchanged. May distort motion. Original take remains available; read the job for seam_result.'),
    'seam_finalize': ('job_id', 'Verify and publish an already saved seam candidate after a late failure, without repeating RIFE.'),
    'trash_empty': ('confirmed projects', 'Delete confirmed trashed revisions. Deferred requests preserve files and require a fresh explicit confirmation after active work.'),
    'trash_cancel_deferred': ('id', 'Cancel a deferred deletion; project files remain.'),
    'lora_preset': ('name draft preset_id', 'Save LoRA form draft and optionally a named preset; preset_id restores its draft/materials. Read kind=lora_presets to resume it.'),
    'notification_settings': ('on_complete_url on_error_url notify_windows notify_sound', 'Configure completion/error webhooks and Windows/sound notifications. Event files are always saved in runtime/events; no generation is started.'),
    'restore_take': ('revision take_id', 'Load the saved take prompt, screenplay, references and generation recipe into the editor. Does not generate or invoke a writer. Keeps the CURRENT selected GPU. Follow with render/reroll, or edit_apply for clip_edit.'),
    'lora_sweep': ('title loras prompts steps strength resolution_mp duration aspect_ratio seed seed_mode generation_mode keyframe_model generation source_project_id scene_index model turbo_model', 'Queue LoRA × prompt comparisons without a writer. Prompts: text or {prompt,label,source_project_id,scene_index,generation_mode,keyframe_model}. Source project supplies references/endpoints/RefMods. Plain text gets deterministic H3 sections; full H3 text remains exact. One seed across LoRAs by default. Preserves base model cache between items; failed cells recorded, uncertain submitted jobs pause batch. Read kind=lora_sweep.'),
    'reuse_input': ('revision input_id purpose scene_index description frame_fit video_edit', 'Attach an existing Input original without another upload/copy. Get input_id from studio_read(kind=input_library).'),
    'render': ('revision scene_index prompt steps generation resolution_mp seed seed_mode duration confirm_prompt approve_plan fallback_take_id fallback_parent_take_id retake reuse_seed preview', 'One call: save supplied scene controls, keep the exact prompt, confirm it, approve the existing screenplay and queue rendering. retake=true requests a fresh seed for a reshoot; reuse_seed=true explicitly reproduces a seed without retake. Read inputs first: if feedback_needs_review, use user_feedback to author an updated prompt via update. Explicit render remains available. Explicit fallback_take_id runs a saved recipe; fallback_parent_take_id runs the current scene with its accepted predecessor generation profile. Neither changes current project inputs/settings. Starts engine in background. No LLM. Defaults confirm_prompt/approve_plan=true; no automatic second attempt.'),
    'reroll': ('revision scene_index preview', 'Render the same saved scene with a new random seed. Same prompt, LoRA, references, resolution and GPU. No LLM. Returns job_id immediately.'),
    'confirm_prompt': ('revision scene_index prompt', 'Fast local binding of exact ready prompt, no LLM, no GPU, no rewrite. Omit prompt to retain current text.'),
    'reassemble': ('revision take_id', 'Reassemble a completed clip edit into a NEW take using saved H3 material. CPU only, no new sampling. Original take and audio preserved; automatic color matching runs during assembly. Returns job.'),
    'analyze': ('revision take_id kind', 'CPU measurements of completed take: kind=all|audio|frames|brightness. Returns job; analysis_path holds full report. Does not prove subjective visual/audio quality.'),
    'refmod_create': ('name description width height', 'Create a global character draft without a video project. Default 768x1024; optional dimensions 320..2048, multiples of 32. Description is optional; appearance comes from user photos.'),
    'refmod_resize': ('revision width height', 'Resize an empty character draft. Source assignments must first be removed; originals remain.'),
    'refmod_add_video': ('revision path crop start frames', 'Add a local video as character source. Default full-frame padding, start=0, frames=22. Optional crop uses mode=pad|crop and normalized x,y,width,height; frames=22|39|56. Original remains.'),
    'refmod_import': ('revision path preview_path', 'Import a ready visual RefMod safetensors into a draft. Supply preview_path for older files without embedded preview.'),
    'refmod_add_photo': ('revision path', 'Add one user-supplied local PNG/JPG/WebP <=256 MiB to character project_id. Preserve the entire photo with neutral padding, never crop/stretch. Original retained. Up to 32 photos and native token limit.'),
    'refmod_remove_source': ('revision asset_id', 'Remove a photo assignment from a draft character, keeping original files.'),
    'refmod_build': ('revision', 'Encode the draft character once with native VAE. Returns job; poll completed, then read refmods. No internal LLM. Do not retry a failed build automatically.'),
    'film_authorize': ('revision target_seconds user_instruction', 'Authorize agent-managed production of the written approved film, only when the user requests the whole film autonomously. Sum of scene durations must match target_seconds. No render starts. After a host restart or a material change, an explicit new authorization preserves the selected chain and recorded attempts; inspect film before selecting a completed take. Fresh scenes must have no takes.'),
    'film_run': ('revision authorization_id scene_index retry', 'Prepare and run the next authorized scene. For a confirmed failed/cancelled attempt, explicitly set retry=true with a new request_id; previous jobs and takes remain. No automatic retry. Inspect film/job/request after uncertainty.'),
    'film_retake': ('revision authorization_id scene_index take_id reason prompt max_retakes', 'Reshoot the current completed unselected take. Inspect the concrete defect and ambiguities in the prompt; if useful, improve the same attempt by clarifying roles, counts and objects while preserving the user intent. If the prompt has no relevant problem, omit prompt and keep it. A new seed is chosen automatically unless the user explicitly selected another seed. Previous takes and the retake budget are retained; inspect film/job/request after uncertainty.'),
    'film_select': ('revision authorization_id scene_index take_id', 'Select a successful, non-stale take produced by an attempt owned by this authorization for this scene. Omit take_id to select the current attempt; provide take_id to choose another eligible recorded attempt. Never automatically substitute an alternative. Records delegated selection, not user review.'),
    'film_revise': ('revision authorization_id scene_index take_id reshoot_through user_instruction', 'Explicitly select a completed replacement as delegated and authorize reshooting subsequent scenes through the given inclusive index. Preserves previous takes and exports; no render starts. If boundary review is missing, the response offers review.'),
    'film_export': ('revision authorization_id retry fps interpolation rtx', 'Assemble the fully selected authorized film using project output_processing unless overridden with fps, interpolation or rtx. Retry a confirmed failed/cancelled export explicitly with retry=true and a new request_id; existing scenes and export jobs remain. No H3 rerender or automatic retry.'),
    'film_stop': ('authorization_id', 'Revoke delegated film permission. Existing files remain. An active render is not implicitly cancelled; use cancel with its exact owned job_id if requested.'),
    'project_clone': ('revision title resolution_mp steps aspect_ratio authorize', 'Create an independent project with copied plan and inputs; optionally authorize in the same action with authorize={target_seconds,user_instruction} using the exact user instruction. Existing projects and takes remain. No render starts.'),
    'director_start': ('revision confirmed target_seconds max_attempts until_accepted', 'With explicit user authorization, start Studio automatic film direction: plan, render, visually inspect, revise, and assemble. confirmed must be true. until_accepted=true explicitly retries visual rejects until accepted; otherwise max_attempts applies. Errors stop rather than loop. Existing selected scenes and takes are preserved. Read job for status and reviews; cancel the returned job_id to stop. Delegated selection is not user review.'),
    'lora_metadata': ('name title description trigger_words auto_trigger default_strength hidden', 'Save library metadata, including default strength and visibility. Does not select it. Read kind=loras for exact names.'),
    'lora_decision': ('job_id index decision', 'Mark a sweep result keep, discard or null to clear. Read lora_sweep for indexes.'),
    'lora_import': ('path', 'Import local safetensors into the Studio library without replacing or selecting an adapter.'),
    'lora_filters': ('include_external hide_incompatible folders', 'Update library filters and connected folders using the same rules as the UI. Read loras for current filters.'),
    'lora_download_plan': ('url', 'Inspect a public Hugging Face LoRA URL and return a download plan.'),
    'lora_download_start': ('plan_id threads', 'Start a previously inspected download plan. Read loras for download status.'),
    'lora_download_cancel': ('', 'Cancel the current LoRA download.'),
    'project_trash': ('revision', 'Move the specified project to trash using its current revision.'),
    'project_restore': ('revision', 'Restore the specified project from trash using its current revision.'),
    'refmod_assign': ('revision scene_index characters scope', 'Assign ready RefMods. scope=scene(default) or project (all existing/future scenes; preserves the chosen continuation mode). characters=[{id,name,role,clothing}]. Returning to scene scope preserves other scene assignments but stops film-wide inheritance. Read studio_read(kind=refmods), then inputs and prepare a six-section Ref2VA prompt. No generation is started.'),
    'create': ('recipe title idea scene_count scene_duration duration_mode total_duration aspect_ratio resolution_mp steps generation face_refine seed seed_mode output_processing', 'Create using a recipe. output_processing={rtx:boolean,fps:24|48|60|72|96} sets film export policy. duration_mode=total with total_duration seconds splits the OUTPUT clock into connected scenes; scenes(default) uses manual scene_count/scene_duration. seed_mode=fixed(default)|random; seed integer 0..9007199254740991. Random draws at render start, actual seed is in take receipt. image_video/keyframes default to source aspect on first image import; aspect_ratio=source is explicit. reference_video requires role-described references before prepare.'),
    'update': ('revision title idea scene_count scene_duration duration_mode total_duration aspect_ratio resolution_mp story_bible notes plan scenes output_processing', 'Save project and scene patches. output_processing={rtx:boolean,fps:24|48|60|72|96} sets film export policy. scenes require index or stable id; see scene_fields in catalog. Never write media/takes directly.'),
    'approve_plan': ('revision', 'Approve your written screenplay; does not accept video takes.'),
    'video_reference': ('revision path asset_id start end crop role include_audio strict_motion strict_motion_mp long_motion description', 'Prepare and attach a local reference video, or re-edit an existing asset_id from its retained original (omit path): explicit start/end seconds, normalized crop {x,y,width,height} or crop=auto, role=motion|identity|camera|style|general. long_motion=true selects 2–60 seconds for segmented continuation; standard references are up to 15 seconds. strict_motion=true follows reference movement and camera; strict_motion_mp is 0.3–1.0 in steps of 0.1 (new default 0.5; older saved strict defaults 0.3). Original untouched. Audio off by default. Read inputs afterwards for actual Video label.'),
    'import_media': ('revision path purpose scene_index description frame_fit', 'Attach a local file ≤256 MiB. reference requires description and no scene_index, and is never cropped. Keyframes require scene_index. frame_fit=source preserves source aspect in an unused project; crop/pad are explicit choices for a fixed output format; reject refuses mismatch. pad is plain black borders, NOT generated expansion.'),
    'remove_media': ('revision asset_id scene_index slot', 'Remove an assignment, keeping files/history. Reference: asset_id. Scene media: scene_index + slot.'),
    'prepare': ('revision scene_index kind options', 'Validate without rendering. Read inputs first: if feedback_needs_review, use user_feedback to author an updated prompt via update. Explicit prepare remains available. kind=scene(default)|edit. Returns prepared_id, exact prompt, input roles, native effective profile/config. For edit options: steps,resolution_mp,face_refine,seed,seed_mode. Color matching and geometric alignment run automatically during assembly. Random seed is drawn at run, not preview.'),
    'run': ('prepared_id retake reuse_seed preview', 'Queue exact preparation, auto-start engine in background. retake=true requests a fresh seed for a reshoot; reuse_seed=true explicitly reproduces a seed without retake. Reusing a submitted preparation returns its existing job, never another render. Failure before submission permits a deliberate new request with this same prepared_id. No LLM.'),
    'accept': ('revision scene_index take_id user_feedback', 'Only after explicit user acceptance. user_feedback is their acceptance text. Never automatically starts next scene.'),
    'export': ('revision fps interpolation rtx', 'Assemble accepted scenes. Inherits project output_processing unless overridden; fps=24,48,60,72,96; interpolation=none|rife; rtx=true|false.'),
    'append_scenes': ('revision scenes user_feedback', 'Append externally authored scenes after all prior takes are accepted. Each new row: title,description,duration(2..14),control_card(entry_anchor,exit_anchor). Needs user instruction in user_feedback.'),
    'open_video': ('path title', 'Link an existing local video in place, no full source copy. Returns clip project.'),
    'select_range': ('revision start end', 'Prepare edit interval. Wait for returned job before reading inputs or setting prompt.'),
    'edit_prompt': ('revision change prompt', 'Set complete ready H3 prompt from agent and change description for CURRENT prepared interval/roles/audio.'),
    'edit_extend': ('revision side seconds description use_source_reference steps resolution_mp seed seed_mode', 'Prepare a linked beginning/end extension, copy source and references, and return the exact H3 input labels. No writer and no render. Use edit_extend_render with an authored prompt.'),
    'edit_extend_render': ('revision extension_project_id prompt retry_failed', 'Render a prepared extension with the exact agent-authored H3 prompt; no internal writer. Use the parent clip revision and labels returned by edit_extend. For a confirmed failed-before-submit job set retry_failed=true; submitted or checkpointed jobs require reconnect.'),
    'edit_lora': ('revision extra_lora extra_lora_strength extra_loras', 'Set clip-local ordinary LoRA(s), including extra_lora=empty to disable. Uses the native editor setting; does not change global GPU profiles. Invalidates prepared prompt; reread inputs.'),
    'edit_branch': ('revision take_id', 'Create a linked editor branch from a completed full version. Poll the job and read result_project_id.'),
    'edit_extension_check_copy': ('revision extension_project_id', 'Check extension copying and mark it interrupted only if its owning process exited.'),
    'edit_extension_continue': ('revision extension_project_id take_id', 'Copy a completed extension composite into a new editor project, retaining its character and LoRA settings.'),
    'edit_region': ('revision region', 'Spatial edit: region=null clears; otherwise {keyframes:[{time:seconds relative to selection,polygon:[[x,y],...]}]}. Normalized 0..1 coordinates, same vertex count, linearly interpolated. Full source conditions the edit; pixels outside region are copied before encoding. Read inputs and rewrite prompt after changing region. No frozen exit motion. Native audio policy remains separate.'),
    'screen_composite_save': ('revision config', 'Save screen insertion settings. config: program_path, play (seconds), screen [{time,polygon}] with four normalized corners TL/TR/BR/BL (outside frame may be <0 or >1), optional occlusion is a list of independent keyframe lists (or one list of keyframes), occlusion_start/end, output width/height/fps, optional intro_gain/program_gain and take_id (omit for clip editor source). Output fully re-encodes to H.264/AAC; duration is max(intro duration, play + full program duration). Intro sound is mixed with program sound from Play. Returns metadata and estimated output duration.'),
    'screen_composite_start': ('revision', 'Start saved screen insertion as a cancellable background job. Inputs remain untouched; output is a new project video, preserving all previous results. Read project for saved settings and outputs.'),
    'music_mix_save': ('revision config', 'Save a music mix: config={music_path,start,music_gain,original_gain,fade_in,fade_out,take_id?}; times in seconds, gains linear. Omit take_id for clip editor source. Original audio is mixed with music; video stream is copied and mixed audio encoded as AAC. The result ends with the source video.'),
    'music_mix_start': ('revision', 'Start saved music mix as a cancellable background job; original video and previous results are retained. Read project music_mix_outputs for the result.'),
    'edit_audio': ('revision audio_mode', 'audio_mode=original|generated; change invalidates edit prompt agreement.'),
    'reference_role': ('revision asset_id description', 'Set an existing reference role without re-upload; invalidates its prompt. Works for reference video and clip editor. Read inputs and write/confirm the prompt again.'),
    'face_refine': ('revision scene_index take_id face_reference_id face_reference_asset_id face_reference_region', 'Optional face_reference_region={x,y,width,height} is normalized to the EXIF-oriented original image; select an image with both IDs. Native FaceRefine; optional face_reference_id from the frozen take contract (asset/refmod ID), or video for explicit frame fallback. Original take preserved; no internal writer.'),
    'audio_create': ('kind', 'kind=voice|sound'),
    'audio_save': ('revision title audio duration seed seed_mode prompt', 'audio={kind:voice|sound,text,timed:false,segments:[],profile:quality|fast}; seed_mode=fixed|random; optional exact prompt.'),
    'audio_prepare': ('revision', 'Build prompt deterministically from saved text/timing/roles, no writer. Or use audio_save.prompt for agent screenplay.'),
    'audio_role': ('revision asset_id role speaker_asset_id name', 'role=voice|sound. Optional speaker_asset_id references the assigned photo.'),
    'audio_trim': ('revision asset_id start end role', 'Trim/extract a reference to 2..15 seconds.'),
    'audio_reuse': ('revision source_project_id asset_id', 'Reuse an existing voice/sound sample.'),
    'review': ('revision scene_index take_id', 'Rebuild the native Extender boundary review for a completed take without new H3 sampling. Returns job.'),
    'force_stop': ('job_id confirmed', 'Emergency stop of an owned cancelling/interrupted job after the normal cancel. Requires confirmed=true.'),
    'job_discard_recovery': ('job_id', 'Discard recovery payloads for a failed or interrupted job when they are not in use.'),
    'raw_recovery_submit': ('job_id prompt acknowledge_unknown acknowledge_side_effects', 'Submit a reviewed recovery graph using request_id as durable attempt ID. Studio job is not finalized; custom node side effects remain possible.'),
    'direct_raw_recovery_submit': ('prompt_id prompt acknowledge_unknown acknowledge_side_effects', 'Submit a reviewed direct Comfy recovery graph without a Studio job; request_id is durable and custom node side effects remain possible.'),
    'reconnect': ('job_id', 'Reattach to an owned render/export or finish an already completed result. For partial Euler with unverified code use studio_read(job_recovery), then explicitly submit the reviewed graph into a separate take.'),
    'save_output': ('job_id', 'Retry publishing a completed take to Output when its save warning is present. No new sampling.'),
    'upscale': ('revision scene_index take_id rtx fps scale', 'Explicit RTX/RIFE derivative of a completed take. Source and acceptance stay unchanged. scale=2 only.'),
    'preview_revise': ('job_id mode feedback prompt seed retry attempt', 'Revise an owned preview with mode=prompt and an agent-authored prompt, or mode=seed. Read preview_edit first. Poll the original job preview_retake for the new render_job_id. No internal writer is invoked. Replay an uncertain call with the same request_id and payload. Only after a retryable failure, read preview_edit and send retry=true with its failed attempt number and a new request_id.'),
    'preview_decide': ('job_id decision confirm_stale', 'Approve or cancel a ready preview of an owned render; optionally supply project_id.'),
    'cancel': ('job_id', 'Cancel one known owned Studio job. Never global Comfy interrupt.'),
    'engine_start': ('', 'Start or reuse the configured native Studio engine. Returns job_id; read completed command_result.actual_engine for live verified process and GPU UUID before generation.'),
    'engine_stop': ('', 'Stop idle owned engine in background. Returns job_id; completed command_result confirms offline.'),
    'engine_unload': ('scope', 'Unload owned models in background: scope=all(default)|video|writer. Cancels owned work, preserves files. Returns job_id; command_result includes memory before/after.'),
    'face_refine_film': ('revision export_id', 'Refine faces in an already exported whole film, using the existing FaceRefine pass in bounded overlapping windows. No scene generation or writer. Preserves original export, native frame count/fps and audio packets; returns a new export. Face identity comes from each video window. Read completed_segments/total_segments: skipped regions are not successful refinement.'),
    'gpu_settings': ('gpu_execution h3_memory_mode h3_encoder_device h3_ref2va_model h3_fl2va_model h3_video_vae h3_turbo_models text_encoder h3_extra_lora h3_extra_lora_strength', 'Background transactional GPU/model selection. Returns job_id; wait for completion and read command_result. Read status.renderer.actual_engine to identify the live engine; GPU utilization does not identify it. Re-selecting the same verified placement reuses the process. Read hardware first. h3_turbo_models maps normalized model filenames to true/false; omit a key for automatic Turbo detection. The map is global per model, not per GPU. Incoming requests remain queued while switching; changing only GPU preserves the current model and recipe.'),
}

TOOLS = [START_TOOL, CHECK_TOOL,
    {'name': 'studio_close', 'description': 'Close an idle agent-started Studio and its owned processes. Refuses active jobs and desktop instances; call after saving/delivering results.',
     'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False}},
    {'name': 'studio_catalog', 'description': 'Choose NEW TypeScript SDK or CLASSIC MCP/CLI via topic=start. Use topic=quick for compact call templates; discover recipes, presets and exact action contracts. No images or generation.',
     'inputSchema': {'type': 'object', 'properties': {'topic': {'enum': ['start', 'overview', 'quick', 'program', 'recipe', 'action', 'presets', 'hardware', 'prompt', 'geometry', 'motion', 'generation', 'workflow']}, 'name': {'type': 'string'}}, 'additionalProperties': False}},
    {'name': 'studio_read', 'description': 'Read current text state, exact prompt/roles, job or completed local result. Reading does not itself inspect the media.',
     'inputSchema': {'type': 'object', 'properties': {'kind': {'enum': ['status', 'projects', 'project', 'inputs', 'job', 'preview_edit', 'job_recovery', 'direct_recovery', 'motion', 'motion_list', 'motion_trash', 'motion_config', 'result', 'take_recipe', 'lora_presets', 'audio_library', 'reference_library', 'input_library', 'lora_sweep', 'refmods', 'loras', 'request', 'film', 'trash', 'workflow']},
                      'project_id': {'type': 'string'}, 'scene_index': {'type': 'integer', 'minimum': 0}, 'job_id': {'type': 'string'},
                      'take_id': {'type': 'string'}, 'request_id': {'type': 'string'},'prompt_id':{'type':'string'}, 'summary': {'type':'boolean'}, 'wait': {'type':'boolean'}, 'timeout': {'type':'number','exclusiveMinimum':0}}, 'required': ['kind'], 'additionalProperties': False}},
    {'name': 'studio_do', 'description': 'Explicit native action. Before first video show megapixels, steps and aspect ratio; ask once for missing user choices and wait. Suggest at least 0.6 MP; 0.6 MP/4 steps is draft, offer 1 MP/8 steps for higher quality without guarantee. Honor explicit choices. Read studio_catalog(topic=quick). Every mutation needs a unique request_id; retry identically.',
     'inputSchema': {'type': 'object', 'properties': {'action': {'enum': list(ACTION_FIELDS)}, 'request_id': {'type': 'string'},
                      'project_id': {'type': 'string'}, 'payload': {'type': 'object'}, 'summary': {'type': 'boolean'}}, 'required': ['action', 'request_id', 'payload'], 'additionalProperties': False}},
]


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def setup(root, enabled):
    root = Path(root).resolve()
    command = str(root / 'runtime/python/python.exe')
    return {'enabled': enabled, 'transport': 'stdio', 'mcp': {'mcpServers': {'minimax-studio': {
        'command': command, 'args': ['-B', str(root / 'agent.py'), '--mcp']}}},
        'cli': [command, '-B', str(root / 'agent.py')],
        'skill_path': str(root / 'integrations/openclaw/minimax-studio/SKILL.md'),
        'start': start(root), 'instructions': INSTRUCTIONS}


def _touch_preview(service, job_id, project_id):
    # A targeted read counts as presence. Internal job() lookups and status scans do not.
    job = service.jobs.get(job_id)
    if not (job and job.get('owned') and job.get('status') == 'running'
            and (project_id is None or project_id == job.get('project_id'))
            and (job.get('preview') or {}).get('state') == 'ready'):
        return
    from .preview_presence import keepalive
    try:
        # keepalive rechecks ownership, status and the decision file under store.lock.
        keepalive(service, job_id)
    except StudioError as exc:
        if exc.status != 409:  # Approval or cancellation may have won the race.
            raise


class AgentConsole:
    def __init__(self, service):
        self.service = service
        self.store = service.store
        self.lock = threading.RLock()
        self.inflight = {}
        self.private = self.store.data / 'private' / 'agent-console'
        from .agent_workflow import WorkflowManager
        self.workflow = WorkflowManager(self)

    def enabled(self):
        if self.service.settings.get().get('agent_control_enabled') is not True:
            raise StudioError('Управление агентами выключено. Включите его в Настройки → Агенты.', 403)

    def call(self, name, args):
        self.enabled()
        if name == 'studio_ping':
            if args != {}:
                raise StudioError('studio_ping не принимает параметров.')
            if self.service.closing.is_set():
                raise StudioError('Studio завершает работу.', 409)
            return {'launch_mode': 'agent' if getattr(self.service, 'agent_mode', False) else 'desktop',
                    'process_id': os.getpid()}
        spec = next((t for t in TOOLS if t['name'] == name), None)
        if not spec or not isinstance(args, dict) or set(args) - set(spec['inputSchema']['properties']):
            raise StudioError('Неизвестный инструмент или его параметры.')
        if any(k not in args for k in spec['inputSchema'].get('required', [])):
            raise StudioError('Не хватает обязательных параметров инструмента.')
        if name == 'studio_start':
            return start(self.store.root)
        if name == 'studio_prompt_check':
            return check(self, args.get('project_id'), args)
        if name == 'studio_close':
            with self.lock, self.store.lock:
                if not getattr(self.service, 'agent_mode', False):
                    raise StudioError('Обычное окно Studio закрывает пользователь; агент может закрыть только фоновый запуск.', 409)
                if any(j['status'] in ('queued', 'running', 'cancelling') for j in self.service.jobs.values()):
                    raise StudioError('Есть активные задания. Дождитесь завершения или отмените своё задание.', 409)
                if self.workflow.has_active():
                    raise StudioError('Продолжение видео ещё выполняется. Дождитесь его завершения или остановите задание.', 409)
                self.service.closing.set()
                self.shutdown_callback()
                return {'state': 'closing'}
        if name == 'studio_catalog':
            return self.catalog(**args)
        if name == 'studio_read':
            return self.read(**args)
        action, request_id, payload = args['action'], identifier(args['request_id']), args['payload']
        summary = args.get('summary', False)
        if type(summary) is not bool:
            raise StudioError('summary должен быть логическим значением.')
        def present(result):
            if not summary:
                return result
            from .agent_wait import compact
            return compact('action', result, action=action)
        if action not in ACTION_FIELDS or not isinstance(payload, dict) or set(payload) - set(ACTION_FIELDS[action][0].split()):
            raise StudioError('Неизвестное действие/поле. Прочитайте контракт действия в studio_catalog.')
        path = self.private / 'requests' / (request_id + '.json')
        digest = fingerprint({k: v for k, v in args.items() if k != 'summary'})
        # Reserve only the receipt. Dispatch may wait on I/O; cancellation stays available.
        with self.lock:
            self.enabled()
            # A queued writer must not wake just because external rendering
            # finished. A new explicit manual writer action can resume it.
            if action != 'prompt_check' and not (action == 'workflow_start' and payload.get('dry_run') is True):
                self.service.settings.local_writer.automatic_paused_by_agent = True
            if self.service.closing.is_set():
                raise StudioError('Studio завершает работу.', 409)
            old = read_json(path)
            if old:
                if old['digest'] != digest:
                    raise StudioError('request_id уже использован с другими параметрами.', 409)
                if old['state'] == 'completed':
                    if action == 'workflow_start' and not payload.get('dry_run', False):
                        return present(self.workflow.read(request_id))
                    return present(old['result'])
                job=next((j for j in self.service.jobs.values() if j.get('agent_request_id')==request_id),None)
                if job:
                    result = {'job_id':job['id'],'project_id':job['project_id'],'status':job['status']}
                    if ((action,job.get('kind')) in (('director_start','director'),('continuous_video','continuous_video'))
                            and job.get('director_authorized') is True):
                        result['writer_policy'] = 'director_scoped'
                    return present(result)
                if old['state']=='dispatching' and request_id not in self.inflight:
                    if action == 'workflow_start':
                        saved = read_json(self.private/'workflows'/(request_id+'.json'))
                        if saved:
                            result = self.workflow.read(request_id)
                            atomic_json(path, {**old, 'state':'completed', 'result':result})
                            return present(result)
                    if action == 'project_clone':
                        from .project_clone import lookup
                        recovered = lookup(self.service, args.get('project_id'), payload, request_id)
                        if recovered is not None:
                            atomic_json(path, {**old, 'state': 'completed', 'result': recovered})
                            return present(recovered)
                    raise StudioError('Backend завершился во время изменения данных. Прочитайте состояние проекта перед повтором этой операции.',409,request_id=request_id)
                if action == 'render_from_image' and old['state'] == 'failed':
                    raise StudioError(old['error'], old.get('status', 409), **old.get('error_details', {}))
            if getattr(self.service, 'cleanup_pending', False):
                raise StudioError('Назначена очистка Studio.', 409)
            existing=self.inflight.get(request_id)
            if existing is None:
                from concurrent.futures import Future
                pending=Future()
                receipt = {'digest': digest, 'state': 'dispatching', 'action': action, 'project_id': args.get('project_id')}
                atomic_json(path, receipt)
                self.inflight[request_id]=pending
        if existing is not None:return present(existing.result())
        from .author_context import external_author, request_id as request_context
        author_token = external_author.set(True)
        request_token = request_context.set(request_id)
        try:
            result = self.dispatch(action, args.get('project_id'), copy.deepcopy(payload))
            if result is None:result = {'ok': True}
            if action == 'create' and 'generation_review' in result:
                # The full project read retains the legacy alias for older clients.
                result.pop('planned_scene_configs', None)
                result.pop('planned_scene_configs_note', None)
            target = (result.get('project_id') or result.get('id')) if action in ('project_clone', 'create') else args.get('project_id')
            if target and action in ('create', 'update', 'approve_plan', 'film_run', 'film_retake', 'film_export', 'film_stop', 'film_select', 'film_authorize', 'film_revise', 'project_clone'):
                current = self.store.get(target)
                result['revision'] = current['revision']
                if action in ('create', 'update') and not current.get('plan_approved') and current.get('plan', '').strip() and all(x.get('description', '').strip() for x in current['scenes']):
                    result.setdefault('next_action', {'action': 'approve_plan', 'project_id': target, 'request_id': uid(), 'payload': {'revision': current['revision']}})
                elif action == 'update' and (current.get('agent_film') or {}).get('state') == 'active':
                    from .agent_film import view
                    film = view(self.service, target)
                    if not film.get('problem') and film.get('state') == 'active':
                        result['next_action'] = film.get('next_action')
                elif action == 'approve_plan':
                    result.setdefault('authorization_template', {'action': 'film_authorize', 'project_id': target, 'payload': {'revision': current['revision'], 'target_seconds': sum(x['duration'] for x in current['scenes']), 'user_instruction': ''}, 'note': 'Fill in the exact user instruction only when the user explicitly requested a complete agent-managed film; supply a fresh request_id.'})
                elif action in ('film_run', 'film_retake', 'film_export'):
                    from .agent_film import view
                    result.setdefault('next_action', view(self.service, target).get('next_action'))
            atomic_json(path, {**receipt, 'state': 'completed', 'result': result})
            pending.set_result(result)
            return present(result)
        except Exception as exc:
            pending.set_exception(exc)
            atomic_json(path, {**receipt, 'state': 'failed', 'status': getattr(exc, 'status', 500), 'error': str(exc)[:2000], 'error_details': getattr(exc, 'details', {})})
            raise
        finally:
            external_author.reset(author_token)
            request_context.reset(request_token)
            with self.lock:self.inflight.pop(request_id,None)

    def catalog(self, topic='overview', name=None):
        if topic == 'start':
            return start(self.store.root)
        if topic == 'workflow':
            from .agent_workflow import catalog
            return catalog()
        if topic == 'quick':
            return {'schema': 'studio.agent.quick.v1', 'start': START_TOOL['description'],
                    'navigation': 'Follow returned next_action; use its current revision and request_id. Retry uncertain calls only with the identical request_id and payload. Authorization templates need the exact user instruction and a fresh request_id.',
                    'calls': {
                        'start': {'tool': 'studio_start', 'arguments': {}},
                        'image': {'tool': 'studio_catalog', 'arguments': {'topic': 'action', 'name': 'render_from_image'}},
                        'check': {'tool': 'studio_prompt_check', 'arguments': {'project_id': 'PROJECT_ID', 'scene_index': 0, 'prompt': 'H3_PROMPT'}},
                        'project': {'tool': 'studio_read', 'arguments': {'kind': 'project', 'project_id': 'PROJECT_ID', 'summary': True}},
                        'film': {'tool': 'studio_read', 'arguments': {'kind': 'film', 'project_id': 'PROJECT_ID', 'summary': True}},
                        'wait': {'tool': 'studio_read', 'arguments': {'kind': 'job', 'job_id': 'JOB_ID', 'wait': True, 'timeout': 600, 'summary': True}},
                        'clone': {'tool': 'studio_do', 'arguments': {'action': 'project_clone', 'project_id': 'PROJECT_ID', 'request_id': 'NEW_ID', 'payload': {'revision': 'CURRENT_REVISION', 'steps': 8, 'aspect_ratio': '16:9'}}},
                        'stop': {'tool': 'studio_do', 'arguments': {'action': 'film_stop', 'project_id': 'PROJECT_ID', 'request_id': 'NEW_ID', 'payload': {'authorization_id': 'AUTH_ID'}}}},
                    'notes': 'Replace placeholders with actual values. Before the first video show applied megapixels, steps and aspect ratio for all different scene profiles; ask once for missing choices, suggest 9:16 for Shorts or source aspect if appropriate, wait and verify. Suggest at least 0.6 MP: 0.6 MP/4 steps is a draft; offer 1 MP/8 steps for higher quality without a guarantee. Respect explicit other choices, including smaller resolutions; presets are not consent. Do not re-ask agreed unchanged settings. Clone may include authorize={target_seconds,user_instruction} only for explicit full-film delegation. film_stop revokes authorization; it does not cancel rendering. If cancellation was requested, use its separate cancel_if_requested with the exact owned job_id. summary=true also works on studio_do.',
                    'details': {'profiles': 'studio_catalog topic=generation and topic=presets', 'actions': 'studio_catalog topic=action name=ACTION', 'recipes': 'studio_catalog topic=recipe name=RECIPE', 'guide': 'studio_catalog topic=program'}}
        if topic == 'generation':
            from .render_spec import FILMMAKER_PROFILE, KEYFRAME_PROFILE, REF_KEYFRAME_PROFILE
            return {'resolution_mp': 'Target megapixels for output dimensions; aspect ratio and 32-pixel rounding determine actual dimensions. More pixels generally increase memory and rendering cost.',
                    'steps': 'Sampling iterations, integer 1..10000; more steps generally cost more, without a guaranteed quality improvement. A scene steps override takes precedence over model/profile defaults; inspect project planned_scene_configs and completed take config.',
                    'user_choice': 'Before the first video, show the applied megapixels, steps and aspect ratio and ask once for missing user choices. Suggest at least 0.6 MP; 0.6 MP/4 steps is draft, and 1 MP/8 steps is an example for higher quality without guarantee. Respect explicit other values, including smaller resolutions. Offer 9:16 for Shorts or source aspect as appropriate; a preset is not consent.',
                    'continuity': 'Scene continuity accepts none, guide, masked_av, extender. For a continuous film the usual default is none for the first scene and extender for the next, with context_frames=22 by default; inspect studio_read(kind=project) scenes and studio_read(kind=inputs, scene_index=...) before rendering. Inspect completed take config for actual continuity, context and previous_take_id.',
                    'gpu_observation': 'status.renderer.actual_engine describes the current observation: live means reached now, verified means its reported CUDA identity was confirmed. A recorded snapshot has live=false and verified=false; verified_at_observation records whether the identity was verified at its observed_at time, not whether it is live now. A missing observed_at gives no observation time; read current status for a fresh observation.',
                    'baseline_profiles': [FILMMAKER_PROFILE, KEYFRAME_PROFILE, REF_KEYFRAME_PROFILE],
                    'priority': 'Scene explicit steps override effective model/turbo and baseline defaults. Model, turbo and scene generation/LoRA settings can alter the effective profile. topic=presets shows configured profiles; a completed take config records actual generation.'}
        if topic == 'motion':
            from .motion.prompt_rules import RULES, SOURCE
            from .motion.pose_contract import POSE_EDIT_RULES
            return {'pose_edits': POSE_EDIT_RULES, 'model': 'Kimodo SOMA-RP v1.2', 'rules': RULES, 'source': SOURCE,
                    'flow': 'motion_plan proposes editable segments; motion_generate accepts them and source_text. Review preview and save edits. Direct generation does not call the writer.',
                    'camera': 'Free scene motion_patch camera_follow=true follows horizontal hip movement while retaining camera_points framing and orbit. False uses absolute keys; with no keys it fixes the default camera at the first frame. Unspecified legacy scenes keep their old camera behavior. Replacing camera_points by patch defaults to false unless camera_follow is included. motion_use_parent_camera copies an available saved camera as an editable starting point.',
                    'target': 'Read motion with project_id, scene_index and optional take_id. Pass target.scene_id, target.take_id and target.parent_take_id to generate/render/apply/video; pass render.token as preview_token to apply/video. boundary.video_url is the actual parent video; boundary.pose and camera_point are saved preview guides, not verified reconstructions of the H3 result. Review generation.boundary.notice and compare the videos.',
                    'limitations': 'Props and camera are separate; prompt conditioning does not guarantee exact contacts, steps or object interaction.'}
        if topic == 'program':
            root = self.store.root
            guide = root / 'integrations/openclaw/minimax-studio/RUNTIME_GUIDE.md'
            version = root / 'VERSION'
            if not guide.is_file():
                raise StudioError('Руководство агента отсутствует в этой установке. Обновите комплект Studio.', 404)
            return {'schema': 'studio.agent.program.v1',
                    'version': version.read_text(encoding='utf-8').strip() if version.is_file() else None,
                    'guide': guide.read_text(encoding='utf-8'), 'engine_guide_url': '/studio/agent-guide'}
        if topic == 'geometry':
            return {'crop': 'asset.frame_geometry.crop contains normalized x, y, w, h after image orientation. Origin is top left.',
                    'source': 'image_video/keyframes without explicit aspect follow the first imported image. All numeric ratios from 1:4 to 4:1 are supported, including 3:4. Import response returns actual project aspect.',
                    'fixed_format': 'For an explicit output aspect, mismatched endpoints are rejected. Choose frame_fit=crop or pad only when requested; source can adapt an unused project. Other assigned endpoints and existing takes protect against incompatible aspect changes.',
                    'pad': 'Uniform scale plus black borders. Not generative expansion; to expand scenery supply an independently prepared image.',
                    'references': 'reference_video preserves each reference image and uses role descriptions; output aspect may differ. Reference identity is not an exact first-frame promise.',
                    'rounding': 'H3 uses a 32-pixel grid. Endpoints are uniformly scaled/padded to the final grid, never stretched.'}
        if topic == 'overview':
            return {'schema': 'studio.agent.v1', 'start': START_TOOL['description'], 'instructions': INSTRUCTIONS,
                    'recipes': {k: v['title'] for k, v in RECIPES.items()},
                    'editor_capabilities': {'spatial_mask':True,'mask_tracking':'explicit interpolated polygon keyframes','source_video':'whole selected clip with edit_region; boundary contexts otherwise','audio_preservation':'original stream copy with hashes','clip_local_lora':True,'automatic_segmentation':False,'temporal_deflicker':True,'motion_reference_slot':True,'quality_acceptance':'technical completion is not visual acceptance'},
                    'actions': {k: v[1] for k, v in ACTION_FIELDS.items()},
                    'discovery': 'Choose your route with studio_start or topic=start. Use topic=quick for compact calls; read topic=program for the installed full runtime guide; topic=geometry before importing endpoints; recipe/action for contracts; presets/hardware for installed options; prompt name=t2va|i2va|l2va|fl2va|ref2va|audio|base|gold_reference for authoring guidance.',
                    'acceptance': 'technical_success != user_accepted; delegated film_select needs explicit film_authorize; director_start may visually review and retry only within an explicitly requested Studio-directed film and its attempt limit'}
        if topic == 'recipe' and name in RECIPES:
            return copy.deepcopy(RECIPES[name])
        if topic == 'prompt':
            from .h3_prompt import BASE_FIELDS, REFERENCE_FIELDS
            common = ('Write concrete visual and sound timelines in English; preserve user dialogue and visible text in its original language. '
                      'Use [Shot 1] without a timestamp; later cuts use [Shot N] At MM:SS.mmm. '
                      'Describe composition, reference identity, action, light and camera motion. Use causal actions in playback order. '
                      'overall_soundscape is physical/ambient sound; non_diegetic_music is audience-only music or N/A. '
                      'Use only supplied role descriptions; ask the user for missing essential reference details, without automatic vision calls.')
            from .writer_prompts import USER_INTENT_POLICY
            intent_rules = common + '\n\n' + USER_INTENT_POLICY
            name = name.lower() if isinstance(name, str) else name
            if name in ('base', 't2va', 'i2va', 'l2va', 'fl2va'):
                return {**prompt_guide('t2va' if name == 'base' else name), 'modes': MODES, 'rules': intent_rules,
                        'keyframes': 'Use exact alignment_prefix_shot1 returned by inputs, then a blank line. I2VA starts from first_frame; L2VA converges to last_frame; FL2VA connects both. End timestamp is the last sampled frame, not nominal duration. Prefer one continuous shot for two keyframes.'}
            if name == 'ref2va':
                from .writer_prompts import REF2VA_SUMMARY_POLICY
                return {**prompt_guide(name), 'rules': intent_rules + '\n' + REF2VA_SUMMARY_POLICY,
                        'references': 'Define each Subject from the actual Picture/Video/Audio labels, with one stable semantic role. summary starts with [reference generation] or the actual editing/continuation task. retention_analysis states requested preservation per subject and shot, not measured fidelity. detailed_description is normally 350–500 purposeful English words; scale edits to their complexity. Reference identity is not a first/last-frame constraint.',
                        'example': 'topic=prompt,name=gold_reference returns the user-approved reference generation example. Never copy its story into the current request.'}
            if name == 'audio':
                from .audio_workspace import AUDIO_WRITER_RULES
                from .writer_prompts import REF2VA_SUMMARY_POLICY
                return {**prompt_guide(name), 'rules': AUDIO_WRITER_RULES + '\n' + REF2VA_SUMMARY_POLICY, 'default': 'audio_prepare builds the native deterministic template; these Studio audio rules override generic dialogue formatting.'}
            if name == 'gold_reference':
                from .multireference_example import MULTIREFERENCE_PROMPT
                from .writer_prompts import REF2VA_SUMMARY_POLICY
                return {'scope': 'Ref2VA role-mapping example, including references combined with continuation. Keep the actual endpoint and timing contract from inputs.',
                        'rules': common + '\n' + REF2VA_SUMMARY_POLICY, 'prompt': MULTIREFERENCE_PROMPT,
                        'note': 'Locally user-approved example with summary adapted to the current 2–4 word rule. The adapted prompt has not been rendered. Learn its role mapping and causal structure; use current labels/duration/preset and never inherit its characters or success claim.'}
            raise StudioError('Выберите base, t2va, i2va, l2va, fl2va, ref2va, audio или gold_reference.')
        if topic == 'action' and name in ACTION_FIELDS:
            from .storage import PROJECT_FIELDS, SCENE_FIELDS
            from .agent_generation_review import INSTRUCTION as GENERATION_REVIEW_INSTRUCTION
            return {**({'example': start(self.store.root)['choose_one'][1]['example']} if name == 'render_from_image' else {}),
                    'action': name, 'payload_fields': ACTION_FIELDS[name][0].split(), 'description': ACTION_FIELDS[name][1],
                    **({'generation_review_instruction': GENERATION_REVIEW_INSTRUCTION} if name in ('render_from_image', 'render', 'reroll', 'prepare', 'run', 'film_run', 'director_start', 'continuous_video') else {}),
                    'envelope': {'action': name, 'request_id': 'unique-safe-id', 'project_id': 'when action targets a project', 'payload': {}},
                    **({'project_fields': sorted(PROJECT_FIELDS), 'scene_fields': sorted(SCENE_FIELDS | {'index', 'id', 'confirm_prompt'})} if name == 'update' else {})}
        if topic == 'presets':
            from .generation_options import inventory
            return inventory(self.store.root, self.service.settings.get())
        if topic == 'hardware':
            from .gpu_telemetry import snapshot
            from .gpu_policy import resolve
            settings = self.service.settings.get()
            value = snapshot()
            try:
                value['selection'] = resolve(settings, value['gpus'])
            except StudioError as exc:
                value['selection_error'] = str(exc)
            value['requested'] = settings.get('gpu_execution')
            from .h3_models import inventory
            from .gpu_policy import PROFILE_FIELDS
            value['settings'] = {k: settings[k] for k in PROFILE_FIELDS}
            value['models'] = inventory(self.store.root, settings)
            value['gpu_execution_schema'] = {'version': 1, 'mode': 'single|split', 'primary_uuid': 'GPU UUID', 'secondary_uuid': 'second UUID for split; null for single', 'video_vae_role': 'primary|secondary'}
            return value
        raise StudioError('Неизвестный раздел каталога.')

    def project(self, pid):
        p = self.service.project(pid)
        p['jobs'] = [self.job(j['id']) for j in p['jobs']]
        if p.get('workspace') not in ('clip_edit', 'audio', 'refmod'):
            from .agent_generation_review import review
            p['generation_review'] = review(self.service, p)
            p['planned_scene_configs'] = p['generation_review']['scenes']
            p['planned_scene_configs_note'] = 'Current planned settings, not proof of a render. See each completed take config for its actual receipt.'
        if p.get('workspace') == 'clip_edit':
            p['clip_editor'] = self.service.clip_editor.view(pid)
        return p

    def job(self, jid):
        job = self.service.jobs.get(identifier(jid))
        if not job:
            raise StudioError('Задание не найдено.', 404)
        from .job_status import view
        return view(self.service, job)

    def inputs(self, pid, index=0, *, project=None):
        from .media_inputs import input_contract
        from .h3_prompt import BASE_FIELDS, REFERENCE_FIELDS, alignment_prefix, ref_keyframe_anchors
        from .render_spec import render_timing
        p = project if project is not None else self.store.get(pid)
        revision = p['revision']
        if type(index) is not int or not 0 <= index < len(p['scenes']):
            raise StudioError('Нет такой сцены.')
        if project is None and p.get('workspace') == 'clip_edit':
            from .clip_edit import compose_edit_snapshot
            if not p['clip_editor'].get('snapshot'):
                raise StudioError('Сначала select_range и дождитесь подготовки.', 409)
            p = compose_edit_snapshot(p, p['clip_editor']['snapshot'], self.store)
        value = input_contract(p, index)
        from .clip_edit import reference_roles
        roles = reference_roles(p)
        for label in value['labels']:
            role = roles.get(label['asset_id'], {})
            if isinstance(role, dict) and role.get('description'):
                label['description'] = role['description']
        scene = p['scenes'][index]
        context = scene['context_frames'] if value['generation_mode'] in ('intro', 'outro') or (index and (value['generation_mode'] == 'standard' or scene.get('continuous_endpoint') is True) and scene['continuity'] != 'none') else 0
        timing = render_timing(scene['duration'], context)
        edit_context = None
        if p.get('_edit_boundary_context'):
            from .edit_boundary import frame_budget
            from .continuation_contract import video_tokens, audio_tokens
            edit_context = frame_budget(p['_take_edit']['frames'], p['_edit_boundary_context']['policy'])
            total_context = edit_context['sampled_frames']-edit_context['middle_frames']
            timing.update(sampled_frames=edit_context['sampled_frames'], sampled_seconds=edit_context['sampled_frames']/24,
                          last_sampled_frame_seconds=(edit_context['sampled_frames']-1)/24,
                          video_tokens=video_tokens(edit_context['sampled_frames']),
                          audio_tokens=audio_tokens(edit_context['sampled_frames']),
                          context_frames=total_context, context_seconds=total_context/24,
                          delivered_frames=edit_context['middle_frames'], delivered_seconds=edit_context['middle_frames']/24)
        # The exact endpoint timestamp is also checked by the native graph builder.
        seconds = timing['last_sampled_frame_seconds']
        from .lora_activation import context, scene_settings, WRITER_RULES
        active = context(self.store.root, scene_settings(self.service.settings.get(), p['scenes'][index]))
        review = scene.get('intent_review') if isinstance(scene.get('intent_review'), dict) else {}
        review_summary = {key: review[key] for key in ('status', 'message') if key in review}
        feedback_pending = scene.get('feedback_pending') is True
        from .prompt_state import state as prompt_state
        readiness = prompt_state(p, index)
        from .face_refine_estimate import estimate as face_refine_estimate
        face_estimate = face_refine_estimate(self.service, p, scene, timing)
        prefix = alignment_prefix(value['h3_mode'], seconds)
        anchors = ref_keyframe_anchors(seconds, value.get('pictures', [])) if value.get('keyframe_model') == 'ref2va' else None
        mode = 'audio' if p.get('workspace') == 'audio' and value['h3_mode'] == 't2va' else value['h3_mode']
        return {'schema': 'studio.inputs.v2', 'prompt_template': template(mode, prefix, anchors), 'project_id': pid, 'revision': revision, 'scene_index': index,
                'face_refine_estimate': face_estimate,
                'prompt_readiness': readiness,
                'prompt_next': 'Inspect inputs and adapt the prompt; then update or confirm_prompt using this revision.' if readiness != 'ready' else 'Prompt is bound to the current inputs.',
                'user_feedback': scene.get('continuity_guide') or scene.get('feedback') or '',
                'feedback_pending': feedback_pending, 'intent_review': review_summary,
                'feedback_needs_review': feedback_pending or review.get('status') == 'conflict',
                **({'active_lora': active, 'lora_prompt_rules': WRITER_RULES} if active else {}), **value, 'prompt_fields': REFERENCE_FIELDS if value['h3_mode'] == 'ref2va' else BASE_FIELDS,
                'alignment_prefix_shot1': prefix, 'timing': timing,
                'ref_keyframe_anchors': anchors,
                'edit_context': edit_context, 'edit_region': p.get('_edit_region'),
                'edit_preservation': 'source pixels outside region; original audio when selected' if p.get('_edit_region') else 'generative full-frame replacement',
                'notes': 'Use [Shot 1] without At. For multiple shots substitute the actual last shot number in the endpoint prefix. Roles here are authoritative. This input mapping does not inspect media; follow the user-requested visual review.'}

    def read(self, kind, project_id=None, scene_index=0, job_id=None, take_id=None, request_id=None, prompt_id=None, summary=False, wait=False, timeout=600):
        if type(summary) is not bool or type(wait) is not bool:
            raise StudioError('summary и wait должны быть логическими значениями.')
        if kind == 'workflow':
            return self.workflow.read(request_id, wait=wait, timeout=timeout)
        if wait:
            if kind != 'job' or not job_id:
                raise StudioError('wait доступен для kind=job с указанным job_id.')
            from .agent_wait import wait_job
            def current_status(jid):
                job = self.service.jobs.get(identifier(jid))
                if not job:
                    raise StudioError('Задание не найдено.', 404)
                return {'status': job.get('status'), 'preview': job.get('preview')}
            observed = wait_job(current_status, job_id, timeout, events=self.service.events)
            value = self.job(job_id)
            if observed.get('timed_out') and value.get('status') not in ('completed', 'failed', 'cancelled', 'interrupted'):
                value['timed_out'] = True
        else:
            value = self._read(kind, project_id, scene_index, job_id, take_id, request_id,prompt_id)
        if kind in ('job', 'preview_edit') and job_id:
            _touch_preview(self.service, job_id, project_id)
        value.setdefault('schema', 'studio.' + kind + '.v1')
        # Global libraries have no owning project. Every response says so
        # explicitly; project-scoped reads retain their resolved stable ID.
        resolved = project_id
        if not resolved and job_id:
            resolved = self.service.jobs.get(job_id, {}).get('project_id')
        if not resolved and kind in ('project', 'film'):
            resolved = value.get('id') or value.get('project_id')
        value.setdefault('project_id', resolved)
        if kind == 'job' and job_id:
            # Resolve ownership from the job itself, never a caller-supplied project.
            job = self.service.jobs.get(job_id, {})
            owner = job.get('project_id')
            if owner:
                try:
                    project = self.store.get(owner)
                    value['revision'] = project['revision']
                    authorization = project.get('agent_film') or {}
                    if authorization.get('state') in ('active', 'exporting'):
                        index = authorization.get('start_index', 0) + len(authorization.get('selected', []))
                        attempt = authorization.get('attempts', {}).get(str(index), {})
                        export = authorization.get('export_attempt') or {}
                        current_job = (attempt.get('job_id') if index < len(project.get('scenes', []))
                                       else export.get('job_id') or authorization.get('export_job_id'))
                        if current_job == job_id:
                            from .agent_film import view
                            film = view(self.service, owner)
                            for key in ('next_action', 'generation_review', 'prompt_readiness'):
                                if key in film:
                                    value[key] = film[key]
                except (StudioError, OSError):
                    # A deleted/unavailable project must not hide a valid job receipt.
                    pass
        if kind == 'projects':
            for row in value['projects']:
                row.setdefault('project_id', row['id'])
        if summary:
            from .agent_wait import compact
            return compact(kind, value)
        return value

    def _read(self, kind, project_id=None, scene_index=0, job_id=None, take_id=None, request_id=None, prompt_id=None):
        if kind == 'preview_edit':
            if not job_id:
                raise StudioError('Для правки превью укажите job_id.', 400)
            job = self.job(job_id)
            if not job.get('owned') or (project_id is not None and job.get('project_id') != project_id):
                raise StudioError('Превью задания не найдено для этого проекта.', 404)
            from .render_preview import edit_context
            return edit_context(self.service, job_id)
        if kind in ('motion_list','motion_trash'):
            from .motion_workspace import list_motions
            return {'motions': list_motions(self.service,trashed=kind=='motion_trash')}
        if kind == 'motion_config':
            from .motion_config import get
            return get(self.service)
        if kind == 'motion':
            from .motion_workspace import view
            return view(self.service, project_id, scene_index, take_id)
        if kind == 'trash':
            from .deferred_deletion import listing
            return {'projects':self.store.list(trashed=True, public=True), 'deferred':listing(self.service)}
        if kind == 'lora_presets':
            from .lora_presets import read
            return read(self.service)
        if kind == 'take_recipe':
            from .take_recipe import read
            return read(self.service, project_id, take_id)
        if kind == 'input_library':
            from .input_library import catalog
            return catalog(self.store)
        if kind == 'lora_sweep':
            from .lora_sweep import view
            return view(self.service, job_id)
        if not project_id and job_id and job_id in self.service.jobs:
            project_id = self.service.jobs[job_id].get('project_id')
            if kind == 'result' and not take_id:
                take_id = self.service.jobs[job_id].get('result_take_id') or self.service.jobs[job_id].get('take_id')
        if kind in ('project', 'inputs', 'result', 'film') and not project_id:
            projects = self.store.list(public=True)
            if len(projects) == 1:
                project_id = projects[0]['id']
            else:
                raise StudioError('Укажите project_id из списка проектов или job_id нужного задания.', 400,
                                  code='project_required', projects=[{'project_id': p['id'], 'title': p.get('title')} for p in projects])
        if kind == 'film':
            from .agent_film import view
            return view(self.service, project_id)
        if kind == 'loras':
            from .lora_library import library
            from .lora_activation import public_state
            return {**library(self.service), **public_state(self.store.root, self.service.settings.get())}
        if kind == 'refmods':
            from .refmods import card, public_card
            return {'characters': [public_card(self.service, card(self.store, p['id'])) for p in self.store.list() if p.get('workspace') == 'refmod']}
        if kind == 'status':
            from .job_status import blockers, gpu_roles
            version_path = self.store.root / 'VERSION'
            renderer = self.service.engine.status(True)
            gpu = gpu_roles(self.service)
            gpu['actual_engine'] = renderer.get('actual_engine')
            return {'schema': 'studio.status.v2', 'project_id': project_id,
                    'installation_root': str(self.store.root.resolve()), 'connection_source': 'active Studio host',
                    'version': version_path.read_text(encoding='utf-8-sig').strip() if version_path.is_file() else 'unknown',
                    'capabilities': ['autonomous_film', 'character_creation', 'scene_generation', 'safe_cache_release', 'render', 'reroll', 'events', 'external_author'],
                    'launch_mode': 'agent' if getattr(self.service, 'agent_mode', False) else 'desktop', 'process_id': os.getpid(),
                    'writer_policy': 'external_only', 'gpu': gpu, 'blockers': blockers(self.service),
                    'events': {'url': '/api/agent/events', 'cursor': self.service.events.sequence, 'epoch': self.service.events.epoch},
                    'renderer': renderer,
                    'jobs': [self.job(j['id']) for j in self.service.jobs.values() if j['status'] in ('queued', 'running', 'cancelling', 'interrupted') and (not project_id or j.get('project_id') == project_id)],
                    'recent_jobs': [self.job(j['id']) for j in sorted(self.service.jobs.values(), key=lambda j: j.get('updated_at', ''), reverse=True) if j.get('status') not in ('queued', 'running', 'cancelling', 'interrupted') and (not project_id or j.get('project_id') == project_id)][:8],
                    'agent_control_enabled': True}
        if kind == 'projects':
            return {'projects': self.store.list(public=True)}
        if kind == 'project':
            return self.project(project_id)
        if kind == 'inputs':
            return self.inputs(project_id, scene_index)
        if kind == 'job':
            return self.job(job_id)
        if kind == 'job_recovery':
            from .raw_job_recovery import get,attempt_status
            return attempt_status(self.service,job_id,request_id) if request_id else get(self.service, job_id)
        if kind == 'direct_recovery':
            from .raw_job_recovery import direct_get,direct_status
            return direct_status(self.service,prompt_id,request_id) if request_id else direct_get(self.service,prompt_id)
        if kind == 'audio_library':
            return self.service.audio.library()
        if kind == 'reference_library':
            from .reference_library import catalog
            return catalog(self.store)
        if kind == 'request':
            receipt = read_json(self.private / 'requests' / (identifier(request_id) + '.json'))
            if not receipt:
                raise StudioError('Такого запроса нет.', 404)
            return receipt
        if kind == 'result':
            return self.result(project_id, take_id)
        raise StudioError('Неизвестный вид чтения.')

    def result(self, pid, tid):
        p = self.service.project(pid)
        if tid:
            t = next((t for s in p['scenes'] for t in s['takes'] if t['id'] == tid), None)
            if not t or t['status'] != 'completed':
                raise StudioError('Готового дубля нет.', 409)
            name = ('audio.wav' if p.get('workspace') == 'audio' else 'full-video.mp4' if p.get('workspace') == 'clip_edit'
                    else 'composite.mp4' if t.get('composite') else 'video.mp4')
            path = contained(self.store.project_dir(pid), 'takes/' + identifier(tid) + '/' + name)
            stale = bool(t.get('stale'))
        else:
            exp = next((e for e in reversed(p.get('exports', [])) if e.get('url')==p.get('export_url')), None)
            if not exp:
                raise StudioError('Готовой актуальной сборки нет; укажите take_id или выполните export.', 409)
            prefix = f'/media/{pid}/'
            if not exp.get('url', '').startswith(prefix):
                raise StudioError('Некорректный путь сборки.', 409)
            path = contained(self.store.project_dir(pid), exp['url'][len(prefix):])
            stale = bool(exp.get('stale'))
        if not path.is_file() or path.stat().st_size == 0:
            raise StudioError('Итоговый файл отсутствует. Проверьте состояние задания.', 409)
        selected = [s for s in p['scenes'] if not tid or s.get('accepted_take_id') == tid]
        if not tid and exp.get('source_take_id'):
            selected = [s for s in p['scenes'] if s.get('accepted_take_id')==exp['source_take_id']]
        human_reviewed = bool(selected) and all(s.get('selection', {}).get('origin', 'user') == 'user' for s in selected)
        receipt=t.get('clip_result',{}) if tid else {}
        review=path.parent/'review.mp4'
        return {'schema': 'studio.result.v2', 'project_id': pid, 'take_id': tid,
                'path': str(path), 'output_path': str(path), 'download_url': f'/media/{pid}/' + path.relative_to(self.store.project_dir(pid)).as_posix(),
                'bytes': path.stat().st_size, 'stale': stale, 'technical_success': True,
                'review_path':str(review) if review.is_file() else None,
                'audio_preservation':{key:receipt.get(key) for key in ('audio_policy','audio_encoding','original_audio_hash','output_audio_hash')},
                'edit_region':t.get('config',{}).get('render_spec',{}).get('edit_region') if tid else None,
                'quality_warnings':[str(receipt[key].get('reason') or key+' not verified') for key in ('geometry','color_match') if isinstance(receipt.get(key),dict) and receipt[key].get('status') in ('uncertain','skipped','failed')],
                **({'seed': t.get('seed'), 'postprocess': {key: t.get('clip_result', {}).get(key) for key in ('geometry', 'color_match')}} if tid else {}),
                'user_accepted': human_reviewed, 'selected_for_film': bool(selected),
                'visual_review_performed': False, 'next': 'Отправьте файл пользователю средствами вашего агента и дождитесь обратной связи.'}

    def generation_settings(self,project=None,index=0):
        from .lora_activation import context,scene_settings
        settings = self.service.settings.get()
        if project is not None:
            scene=copy.deepcopy(project['scenes'][index])
            if project.get('workspace')=='clip_edit':
                scene.setdefault('generation',{}).update(project['clip_editor'].get('lora',{}))
            settings=scene_settings(settings,scene)
        return {**{k: v for k, v in settings.items() if k.startswith(('h3_', 'gpu_')) or k in ('text_encoder', 'comfy_path', 'python_path', 'comfy_url')},
                'active_lora': context(self.store.root, settings)}

    def prepare(self, pid, payload):
        p = self.service.checked(pid, payload)
        input_project = p
        index, kind = payload.get('scene_index', 0), payload.get('kind', 'scene')
        if type(index) is not int or not 0 <= index < len(p['scenes']) or kind not in ('scene', 'edit'):
            raise StudioError('Некорректная сцена или вид подготовки.')
        duration_override = payload.get('scene_duration_override')
        if duration_override is not None and (kind != 'scene' or type(duration_override) not in (int, float) or not 2 <= duration_override <= 15):
            raise StudioError('Длительность дубля должна быть от 2 до 15 секунд.')
        options = payload.get('options', {})
        if not isinstance(options, dict) or set(options) - {'steps', 'resolution_mp', 'face_refine', 'auto_color', 'seed', 'seed_mode'} or (kind == 'scene' and options):
            raise StudioError('Параметры сцены сначала сохраните через update. options доступны только для edit.')
        if kind == 'edit':
            if p.get('workspace') != 'clip_edit':
                raise StudioError('Нужен проект редактора.')
            state = p['clip_editor']
            prepared = state.get('prepared_prompt') or {}
            if prepared.get('author') != 'external_agent' or prepared.get('agreement') != state.get('agreement') or not prepared.get('prompt'):
                raise StudioError('Сначала задайте edit_prompt для текущего участка.', 409)
            prompt = prepared['prompt']
            from .clip_edit import compose_edit_snapshot, window_megapixels, window_dimensions
            from .generation_options import validate_options
            from .render_spec import FILMMAKER_PROFILE
            from .face_refine import enabled as face_enabled
            options = {'steps': options.get('steps', state.get('generation_steps', FILMMAKER_PROFILE['steps'])),
                       'seed': options.get('seed', p['scenes'][0]['seed']),
                       'seed_mode': options.get('seed_mode', p['scenes'][0].get('seed_mode', 'fixed')),
                       'resolution_mp': window_megapixels(state['source'], options.get('resolution_mp', state.get('resolution_mp'))),
                       'face_refine': face_enabled(options.get('face_refine', False)),
                       'auto_color': True}
            if type(options['steps']) is not int:
                raise StudioError('Число шагов: целое число от 1 до 10000.')
            from .seed_options import validate as validate_seed
            validate_seed(options['seed'], options['seed_mode'])
            validate_options({'steps': options['steps']})
            snap = compose_edit_snapshot(p, state['snapshot'], self.store)
            snap['scenes'][0]['prompt'] = prompt
            snap['scenes'][0]['steps'] = options['steps']
            snap['scenes'][0].update(seed=options['seed'], seed_mode=options['seed_mode'])
            width, height = window_dimensions(state['source'], options['resolution_mp'])
            snap['_take_edit'].update(width=width, height=height, audio_mode=state.get('audio_mode', 'original'))
            graph, config = self.service.engine.graph(snap, 0, 'agent-preview')
            input_project = snap
            from .take_edit import configure_graph
            configure_graph(graph, config, snap)
            config['face_refine'] = options['face_refine']
            config['postprocess'] = {'auto_color': options['auto_color'], 'geometry_alignment': True}
        else:
            if p.get('workspace') == 'clip_edit':
                raise StudioError('Для редактора используйте kind=edit.')
            self.validate_inputs(p, index)
            from .take_dependencies import with_previous
            from .long_motion_worker import references
            prompt = p['scenes'][index]['prompt']
            long_refs = references(p, index) if p['scenes'][index].get('generation_mode', 'standard') == 'standard' else []
            if long_refs:
                from .long_motion import parts_for_duration
                selection = long_refs[0]['video_reference']
                duration = selection['end'] - selection['start']
                config = {'mode': 'long_motion', 'asset_id': long_refs[0]['id'],
                          'source_start': selection['start'], 'source_end': selection['end'],
                          'duration_seconds': duration, 'fps': 24, 'parts': parts_for_duration(duration)}
            else:
                from .take_dependencies import with_historical_parent
                snap = copy.deepcopy(with_historical_parent(p, index, payload.get('motion_target_take_id')))
                if payload.get('motion_full_steps') is True:
                    from .generation_options import motion_overrides
                    snap['scenes'][index].update(motion_overrides(snap['scenes'][index]))
                if duration_override is not None:
                    snap['scenes'][index]['duration'] = duration_override
                graph, config = self.service.graph_with_alternative(snap, index, 'agent-preview')
                input_project = snap
            config['face_refine'] = p['scenes'][index].get('face_refine', False)
        prepared_id = uid()
        row = {'project_id': pid, 'revision': p['revision'], 'scene_index': index, 'kind': kind, 'options': options,
               'settings_digest': fingerprint(self.generation_settings(p,index)), 'consumed': False,
               **({'motion_full_steps': True} if payload.get('motion_full_steps') is True else {}),
               **({'motion_target_take_id': payload['motion_target_take_id']} if payload.get('motion_target_take_id') else {}),
               **({'scene_duration_override': duration_override} if duration_override is not None else {})}
        atomic_json(self.private / 'prepared' / (prepared_id + '.json'), row)
        from .agent_generation_review import INSTRUCTION
        spec = config.get('render_spec', {})
        profile = spec.get('generation_profile', {})
        review = {'instruction': INSTRUCTION, 'scene_index': index, 'resolution_mp': options.get('resolution_mp', p.get('resolution_mp', .6)),
                  'aspect_ratio': p.get('aspect_ratio'), 'width': spec.get('width', config.get('width')),
                  'height': spec.get('height', config.get('height')), 'steps': profile.get('steps', options.get('steps')),
                  'profile_id': profile.get('id'), 'note': 'Prepared native configuration; compare it with the user’s agreed choices.'}
        return {'prepared_id': prepared_id, **row, 'prompt': prompt, 'inputs': self.inputs(pid, index, project=input_project), 'generation_review': review,
                'effective_config': config, 'edit_options': options, 'render_started': False,
                'note': 'No GPU render or visual inspection. run rechecks revision, settings and native preflight.'}

    def validate_inputs(self, p, index, *, require_prompt=True):
        from .media_inputs import input_contract, validate_frame_geometry
        from .clip_edit import reference_roles
        scene = p['scenes'][index]
        mode = scene.get('generation_mode', 'standard')
        inputs = input_contract(p, index, require_complete=True)
        validate_frame_geometry(p, index)
        if p.get('workspace') == 'audio':
            return
        used = {a['asset_id'] for a in inputs['labels']}
        attached = [*p.get('references', []), *[a for a in scene.get('media', {}).values() if a]]
        # Inactive slots are intentionally retained when changing modes. The
        # authoritative input contract already excludes them from the graph.
        if p.get('_agent_recipe') == 'reference_video' and mode == 'standard' and not attached and not scene.get('refmods'):
            raise StudioError('reference_video требует референсы. Загрузите файлы с description или создайте text_video.', 409)

    def dispatch(self, action, pid, d):
        s = self.service
        if action in ('render', 'reroll', 'run', 'render_from_image') and 'preview' in d and type(d['preview']) is not bool:
            raise StudioError('preview должен быть логическим значением.', 400)
        if action == 'prompt_check':
            return check(self, pid, d)
        if action == 'render_from_image':
            if pid is not None:
                raise StudioError('Для существующего проекта используйте render.', code='existing_project')
            return render_from_image(self, d)
        if action.startswith('workflow_'):
            from .author_context import request_id
            if action == 'workflow_start':return self.workflow.start(request_id.get(), d)
            if action == 'workflow_resume':return self.workflow.resume(d)
            if action == 'workflow_stop':return self.workflow.stop(d)
        if action == 'project_clone':
            from .project_clone import clone
            from .author_context import request_id
            return clone(s, pid, d, console=self, request_id=request_id.get())
        if action == 'continuous_video':
            from .continuous_video import start
            return start(s, pid, d)
        if action == 'long_motion_render':
            from .long_motion_worker import start
            return start(s, pid, d)
        if action == 'motion_install':
            from .motion_install import start
            return start(s, d)
        if action == 'motion_configure':
            from .motion_config import set_root
            return set_root(s, d)
        if action == 'motion_import':
            from .motion_import import start
            raw = d.get('local_path')
            if not isinstance(raw, str) or not raw or not Path(raw).is_absolute():
                raise StudioError('Укажите абсолютный путь к локальному файлу движения.')
            path = Path(raw)
            if path.is_symlink() or not path.is_file():
                raise StudioError('Локальный файл движения не найден.', 404)
            with path.open('rb') as stream:
                return start(s, pid, {**d, 'filename':path.name}, stream, path.stat().st_size)
        if action in ('motion_import_range', 'motion_import_select', 'motion_format', 'motion_save', 'motion_patch', 'motion_undo', 'motion_render', 'motion_apply', 'motion_use_parent_camera', 'motion_analyze_boundary', 'motion_generate', 'motion_cancel', 'motion_mode', 'motion_video', 'motion_plan', 'motion_story_preview', 'motion_story_edit', 'motion_story_video', 'motion_story_video_cancel', 'motion_library_trash', 'motion_library_restore', 'motion_library_duplicate'):
            from .motion_workspace import action as motion_action
            return motion_action(s, pid, d, action.removeprefix('motion_'))
        if action in ('screen_composite_save', 'screen_composite_start'):
            from .screen_composite import save, start
            return (save if action.endswith('_save') else start)(s, pid, d)
        if action in ('music_mix_save', 'music_mix_start'):
            from .music_mix import save, start
            return (save if action.endswith('_save') else start)(s, pid, d)
        if action == 'seam_smooth':
            from .seam_smoothing import start
            return start(s,pid,d)
        if action == 'seam_finalize':
            from .seam_smoothing import finalize
            return finalize(s,d.get('job_id'))
        if action == 'trash_empty':
            from .trash import empty
            return empty(s,d)
        if action == 'trash_cancel_deferred':
            from .deferred_deletion import cancel
            return cancel(s,d.get('id'))
        if action == 'lora_preset':
            from .lora_presets import save
            return save(s,d)
        if action == 'notification_settings':
            settings=s.settings.update(d)
            return {k:settings[k] for k in ('on_complete_url','on_error_url','notify_windows','notify_sound')}
        if action == 'restore_take':
            from .take_recipe import restore
            return restore(s, pid, d['take_id'], d)
        if action == 'lora_sweep':
            from .lora_sweep import start
            return start(s, d)
        if action == 'lora_decision':
            from .lora_sweep import decide
            return decide(s, d)
        if action == 'lora_import':
            from .user_loras import install
            value = d.get('path')
            if not isinstance(value, str) or not value.strip():
                raise StudioError('Укажите путь к файлу LoRA.')
            path = Path(value).expanduser().resolve()
            if not path.is_file():
                raise StudioError('Файл LoRA не найден.', 404)
            with path.open('rb') as stream:
                return install(self.store.root, stream, path.stat().st_size, path.name)
        if action == 'lora_filters':
            from .lora_filters import update
            return update(s, d)
        if action in ('lora_download_plan', 'lora_download_start', 'lora_download_cancel'):
            from .lora_library import manager
            downloads = manager(s)
            if action == 'lora_download_plan': return downloads.plan(d.get('url'))
            if action == 'lora_download_start': return downloads.start(d.get('plan_id'), d.get('threads', 16))
            return downloads.stop()
        if action in ('project_trash', 'project_restore'):
            from .project_recovery_cleanup import set_trashed
            return set_trashed(s, pid, d.get('revision'), action == 'project_trash')
        if action == 'reuse_input':
            from .input_library import reuse
            return reuse(s, dict(d, project_id=pid))
        if action in ('render', 'reroll', 'confirm_prompt'):
            from .quick_render import dispatch
            return dispatch(self, action, pid, d)
        if action in ('refmod_create', 'refmod_resize', 'refmod_add_photo', 'refmod_add_video', 'refmod_import', 'refmod_remove_source', 'refmod_build'):
            from .agent_characters import dispatch
            return dispatch(self, action, pid, d)
        if action == 'director_start':
            from .auto_director import start
            return start(s, pid, d)
        if action.startswith('film_'):
            from .agent_film import dispatch
            return dispatch(self, action, pid, d)
        if action == 'lora_metadata':
            from .lora_library import save_metadata
            return save_metadata(s, d)
        if action == 'refmod_assign':
            if self.store.get(pid).get('workspace') == 'clip_edit':
                return s.clip_editor.set_characters(pid, {'revision': d.get('revision'), 'refmods': d.get('characters')})
            from .refmods import select
            return select(s, pid, d.get('scene_index', 0), d)
        if action == 'create':
            recipe = d.pop('recipe', 'text_video')
            if recipe not in RECIPES or 'mode' not in RECIPES[recipe]:
                raise StudioError('Выберите рецепт создания видео из каталога.')
            d.setdefault('scene_count', 1)
            source_aspect = d.get('aspect_ratio') == 'source' or (recipe in ('image_video', 'keyframes') and 'aspect_ratio' not in d)
            if source_aspect:
                if recipe not in ('image_video', 'keyframes'):
                    raise StudioError('aspect_ratio=source применяется к рецептам image_video/keyframes.')
                d['aspect_ratio'] = '1:1'
            p = self.store.create(d)
            p['_agent_recipe'] = recipe
            p['_agent_source_aspect'] = source_aspect
            for scene in p['scenes']:
                scene['generation_mode'] = RECIPES[recipe]['mode']
            self.store.save(p, 'agent_recipe')
            return self.project(p['id'])
        if action == 'update':
            from .storage import SCENE_FIELDS
            if 'scenes' in d and (not isinstance(d['scenes'], list) or any(not isinstance(row, dict) or set(row) - (SCENE_FIELDS | {'index', 'id', 'confirm_prompt'}) for row in d['scenes'])):
                raise StudioError('Неизвестные поля сцены; используйте контракт update.')
            # A single endpoint scene already contains the entire requested story.
            # Never infer a screenplay for a film or overwrite an explicit plan.
            if 'plan' not in d and len(d.get('scenes', [])) == 1 and d.get('scene_count', 1) == 1:
                description = d['scenes'][0].get('description')
                if isinstance(description, str) and description.strip():
                    original = s.checked(pid, d)
                    if (original.get('_agent_recipe') in ('image_video', 'keyframes')
                            and len(original['scenes']) == 1 and not original.get('plan', '').strip()):
                        d = dict(d, plan=description)
            self.store.update(pid, d)
            return self.project(pid)
        if action == 'approve_plan':
            return s.approve(pid, d)
        if action == 'video_reference':
            from .media_inputs import upload_asset
            s.checked(pid,d)
            if d.get('asset_id'):
                from .video_reference import reframe
                if d.get('path'):
                    raise StudioError('Для изменения референса укажите asset_id без path.')
                payload = {'asset_id': d.pop('asset_id'), 'revision': d.pop('revision')}
                if 'description' in d:
                    payload['description'] = d.pop('description')
                payload['video_edit'] = d
                asset = reframe(self.store, pid, payload)
                return {'asset': asset, 'revision': self.store.get(pid)['revision']}
            path=Path(d.pop('path')).expanduser().resolve()
            description=d.pop('description','').strip()
            if not description: description='Use this video as a '+str(d.get('role','motion'))+' reference for the corresponding subject in the current screenplay and user request. Preserve other target attributes.'
            revision=d.pop('revision')
            asset=upload_asset(self.store,pid,revision,path,path.name,'reference',description=description,video_edit=d)
            return {'asset':asset,'revision':self.store.get(pid)['revision']}
        if action in ('reassemble','analyze'):
            from .take_postprocess import start
            return start(s,pid,d,action)
        if action == 'import_media':
            from .media_inputs import MAX_UPLOAD_BYTES, EXTENSIONS, upload_asset
            path = Path(d.pop('path')).expanduser().resolve()
            if not path.is_file():raise StudioError('Файл не найден: ' + str(path))
            if path.stat().st_size == 0:raise StudioError('Файл пуст: ' + path.name)
            if d.get('purpose') != 'source_video' and path.stat().st_size > MAX_UPLOAD_BYTES:
                raise StudioError('Медиафайл больше 256 МиБ. Для исходного видео начала/конца используйте purpose=source_video: файл читается с диска без этого лимита.')
            if path.suffix.lower() not in EXTENSIONS:raise StudioError('Формат медиафайла не поддерживается: ' + path.suffix)
            if d.get('purpose') == 'reference' and not (isinstance(d.get('description'), str) and d['description'].strip()):
                raise StudioError('Для референса явно укажите description: кто/что это и как использовать.')
            p = s.checked(pid, d)
            purpose = d.get('purpose')
            if purpose in ('first_frame', 'last_frame', 'source_video'):
                index = d.get('scene_index')
                if type(index) is not int or not 0 <= index < len(p['scenes']):
                    raise StudioError('Укажите существующую сцену.')
                mode = p['scenes'][index].get('generation_mode', 'standard')
                expected = ('keyframes',) if purpose != 'source_video' else ('intro', 'outro')
                if mode not in expected:
                    raise StudioError('Выбранный режим не использует эту роль файла. Выберите правильный recipe/generation_mode.', 409)
                if purpose != 'source_video':
                    endpoints = [a for scene in p['scenes'] for role, a in scene.get('media', {}).items() if a and role in ('first_frame', 'last_frame')]
                    d.setdefault('frame_fit', 'source' if p.get('_agent_source_aspect') and not endpoints else 'reject')
            elif purpose == 'reference' and p.get('workspace') not in ('clip_edit', 'audio') and all(scene.get('generation_mode', 'standard') != 'standard' and scene.get('keyframe_model') != 'ref2va' and not scene.get('refmods') for scene in p['scenes']):
                raise StudioError('Для дополнительных референсов включите Ref2VA в кадровом режиме; FL2VA принимает только первый/последний кадр.', 409)
            if purpose not in ('first_frame', 'last_frame') and 'frame_fit' in d:
                raise StudioError('Референсы сохраняются целиком; frame_fit относится только к первому/последнему кадру.')
            if purpose == 'source_video':
                content = path
            else:
                with path.open('rb') as f:
                    content = f.read(MAX_UPLOAD_BYTES + 1)
            asset = upload_asset(self.store, pid, content=content, filename=path.name, **d)
            current = self.store.get(pid)
            return {'asset': asset, 'revision': current['revision'], 'aspect_ratio': current['aspect_ratio']}
        if action == 'remove_media':
            self.store.remove_media(pid, **d)
            return self.project(pid)
        if action == 'prepare':
            return self.prepare(pid, d)
        if action == 'run':
            path = self.private / 'prepared' / (identifier(d['prepared_id']) + '.json')
            prep = read_json(path)
            if not prep or prep['project_id'] != pid:
                raise StudioError('Подготовка не найдена для этого проекта.', 409, code='preparation_not_found')
            attempts = [j for j in s.jobs.values() if j.get('prepared_id') == d['prepared_id']]
            previous = max(reversed(attempts), key=lambda j: j.get('created_at', ''), default=None) or s.jobs.get(prep.get('job_id'))
            if prep['consumed'] or previous:
                if previous and not (previous.get('status') in ('failed', 'cancelled') and not previous.get('submit_started_at') and not previous.get('submitted')):
                    return {'job_id': previous['id'], 'project_id': pid, 'status': previous['status'], 'reused': True}
                if not previous:
                    raise StudioError('Исход предыдущего запуска неизвестен. Прочитайте request и status.', 409, code='preparation_uncertain')
            revision = previous.get('prepared_revision', prep['revision']) if previous else prep['revision']
            project=self.service.checked(pid, {**prep, 'revision': revision})
            if fingerprint(self.generation_settings(project,prep['scene_index'])) != prep['settings_digest']:
                raise StudioError('Настройки моделей/GPU изменились. Выполните prepare заново.', 409)
            if d.get('preview') is True:
                if prep['kind'] == 'edit' or project.get('workspace') == 'clip_edit':
                    raise StudioError('Превью правки видео пока недоступно; можно запустить обычную правку.', 409)
                from .long_motion_worker import references
                if project['scenes'][prep['scene_index']].get('generation_mode', 'standard') == 'standard' and references(project, prep['scene_index']):
                    raise StudioError('Превью длинного движения пока недоступно; можно запустить обычную генерацию.', 409)
            from .author_context import prepared_id
            reservation = prepared_id.set(d['prepared_id'])
            try:
                if prep['kind'] == 'edit':
                    result = s.clip_editor.apply(pid, {'revision': revision, **prep['options']}, external_author=True)
                else:
                    result = s.render(pid, prep['scene_index'], {'revision': revision,
                        **({'preview': True} if d.get('preview') is True else {}),
                        **({'retake': True} if d.get('retake') is True else {}),
                        **({'reuse_seed': True} if d.get('reuse_seed') is True else {}),
                        **({'motion_full_steps': True} if prep.get('motion_full_steps') is True else {}),
                        **({'motion_target_take_id': prep['motion_target_take_id']} if prep.get('motion_target_take_id') else {}),
                        **({'scene_duration_override': prep['scene_duration_override']} if 'scene_duration_override' in prep else {})})
            finally:
                prepared_id.reset(reservation)
            atomic_json(path, {**prep, 'revision': result.get('revision', revision), 'consumed': True, 'job_id': result['job_id']})
            if result['job_id'] in s.jobs:
                s.jobs[result['job_id']]['prepared_id'] = d['prepared_id']
                s.persist_job(s.jobs[result['job_id']])
            return result
        if action == 'accept':
            self.require_feedback(d)
            return s.accept(pid, d.pop('scene_index'), d)
        if action == 'export':
            return s.export(pid, d)
        if action == 'append_scenes':
            self.require_feedback(d)
            from .film_extension import append_external
            return append_external(s, pid, d)
        if action in ('exo_prepare','exo_create','exo_job','exo_cancel','exo_results','exo_install_status','exo_install'):
            from .exo2ego import manager
            exo = manager(s)
            if action == 'exo_prepare': return exo.prepare(pid,d)
            if action == 'exo_create': return exo.create(pid,d)
            if action == 'exo_job': return exo.job(pid,d.get('job_id'))
            if action == 'exo_cancel': return exo.cancel(pid,d.get('job_id'))
            if action == 'exo_install_status': return exo.install_status(pid)
            if action == 'exo_install': return exo.install(pid,d)
            return exo.results(pid)
        if action == 'edit_lora':
            return s.clip_editor.set_lora(pid,d)
        if action == 'edit_branch':
            return s.clip_editor.branch(pid, d)
        if action in ('edit_extension_check_copy', 'edit_extension_continue'):
            from .clip_extension import check_copy, continue_from
            return (check_copy if action == 'edit_extension_check_copy' else continue_from)(s, pid, d)
        if action == 'edit_extend':
            from .clip_extension import start
            return start(s, pid, {**d, 'author': 'prepare'})
        if action == 'edit_extend_render':
            from .clip_extension import retry
            return retry(s, pid, {**d, 'author': 'manual'})
        if action == 'edit_region':
            from .edit_region import set_region
            return set_region(s.clip_editor,pid,d)
        if action == 'open_video':
            return s.clip_editor.import_path(d['path'], title=d.get('title'))
        if action == 'reference_role' and self.store.get(pid).get('workspace') != 'clip_edit':
            from .clip_edit import reference_roles, ROLE_START, ROLE_END
            p = self.store.media_project(pid, d.get('revision'))
            asset = next((a for a in p['references'] if a['id'] == d.get('asset_id')), None)
            description = d.get('description')
            if not asset or not isinstance(description, str) or not description.strip() or len(description) > 1500:
                raise StudioError('Выберите существующий референс и задайте непустую роль до 1500 знаков.')
            roles = reference_roles(p)
            roles[asset['id']] = {'file': asset['name'], 'description': description.strip()}
            notes = p.get('notes', '')
            start, end = notes.find(ROLE_START), notes.find(ROLE_END)
            block = ROLE_START + json.dumps(roles, ensure_ascii=False) + ROLE_END
            p['notes'] = notes[:start] + block + notes[end + len(ROLE_END):] if start >= 0 and end > start else notes + block
            self.store.invalidate_media_prompt(p)
            self.store.save(p, 'agent_reference_role')
            return self.project(pid)
        clip = {'select_range': 'select', 'edit_prompt': 'prepare_external', 'edit_audio': 'set_audio', 'reference_role': 'reference_role'}
        if action in clip:
            return getattr(s.clip_editor, clip[action])(pid, d)
        if action == 'face_refine_film':
            from .face_film import start
            return start(s, pid, d)
        if action == 'face_refine':
            return s.refine_face(pid, d.pop('scene_index'), d)
        if action == 'audio_create':
            return s.audio.create(d)
        if action.startswith('audio_'):
            return getattr(s.audio, {'audio_save': 'save', 'audio_prepare': 'prepare', 'audio_role': 'role', 'audio_trim': 'trim', 'audio_reuse': 'reuse'}[action])(pid, d)
        if action == 'review':
            return s.review(pid, d.pop('scene_index'), d)
        if action == 'force_stop':
            return s.force_stop(d.pop('job_id'), d)
        if action == 'job_discard_recovery':
            from .project_recovery_cleanup import discard_recovery
            return discard_recovery(s, d['job_id'])
        if action == 'raw_recovery_submit':
            from .raw_job_recovery import submit
            from .author_context import request_id as current_request_id
            return submit(s, d['job_id'], d['prompt'], current_request_id.get(), d.get('acknowledge_unknown',False),d.get('acknowledge_side_effects',False))
        if action == 'direct_raw_recovery_submit':
            from .raw_job_recovery import direct_submit
            from .author_context import request_id as current_request_id
            return direct_submit(s,d['prompt_id'],d['prompt'],current_request_id.get(),d.get('acknowledge_unknown',False),d.get('acknowledge_side_effects',False))
        if action == 'reconnect':
            return s.reconnect(d['job_id'])
        if action == 'save_output':
            from .output_jobs import retry
            return retry(s, d['job_id'])
        if action == 'upscale':
            from .take_upscale import start
            return start(s, pid, d.pop('scene_index'), d)
        if action == 'preview_revise':
            if not d.get('job_id'):
                raise StudioError('Для правки превью укажите job_id.', 400)
            job = self.job(d['job_id'])
            if not job.get('owned') or (pid is not None and job.get('project_id') != pid):
                raise StudioError('Превью задания не найдено для этого проекта.', 404)
            if d.get('mode') == 'writer':
                raise StudioError('Пульт работает с внешним автором: передайте готовый промпт с mode=prompt.', 409, code='external_author_required')
            from .render_preview import revise
            return revise(s, d['job_id'], {k: v for k, v in d.items() if k != 'job_id'})
        if action == 'preview_decide':
            if 'confirm_stale' in d and type(d['confirm_stale']) is not bool:
                raise StudioError('confirm_stale должен быть логическим значением.', 400)
            job = self.job(d['job_id'])
            if not job.get('owned') or (pid is not None and job.get('project_id') != pid):
                raise StudioError('Превью задания не найдено для этого проекта.', 404)
            from .render_preview import decide
            return decide(s, d['job_id'], d.get('decision'), confirm_stale=d.get('confirm_stale', False))
        if action == 'cancel':
            job = self.job(d['job_id'])
            if not job.get('owned'):
                raise StudioError('Отмена доступна только собственному заданию Studio.', 409)
            return s.cancel(d['job_id'])
        if action in ('engine_start', 'engine_stop', 'engine_unload', 'gpu_settings'):
            from .engine_command import start
            return start(s, d, action=action)
        raise StudioError('Действие не поддерживается.')

    @staticmethod
    def require_feedback(d):
        feedback = d.pop('user_feedback', None)
        if not isinstance(feedback, str) or not feedback.strip() or len(feedback) > 20000:
            raise StudioError('Нужна явная обратная связь пользователя в user_feedback.', 409)


def publish_connection(server):
    server.agent_secret = secrets.token_hex(32)
    server.agent_path = server.service.store.root / 'runtime' / 'agent-connection.json'
    atomic_json(server.agent_path, {'url': f'http://127.0.0.1:{server.server_port}', 'pid': os.getpid(),
                'root': str(server.service.store.root.resolve()), 'secret': server.agent_secret})


def remove_connection(server):
    if getattr(server, 'agent_path', None):
        try:
            row = read_json(server.agent_path, {})
            if row.get('secret') == server.agent_secret:
                server.agent_path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
