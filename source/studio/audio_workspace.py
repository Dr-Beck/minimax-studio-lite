"""Audio drafts, explicit reference roles and direct WAV completion. No model imports."""
import copy
import json
import math
import wave
from .storage import StudioError, contained, identifier, read_json
from .media_inputs import upload_asset, run_media, input_contract
from .prompt_state import bind
from .render_spec import render_timing

AUDIO_WRITER_RULES = '''AUDIO REFERENCE WORKFLOW (user-approved Studio convention):
Use the explicit audio_role and speaker_asset_id in input_contract labels. An image asset ID
identifies the visible speaker, not its mutable Picture number. Map it to the current labels.
Use Audio N as a reference for new sound, not as a copied soundtrack. Do not invent words from
the recording: the writer receives role metadata, not audible evidence of its contents.
For speech use short quoted phrases: (S1) says: "...". Preserve the user's exact words.
The audio reference defines the voice; omit additional timbre descriptions.
Use positive descriptions; omit language tags, <d> tags, requests to remain silent and negative
instructions. Keep separate Visual timeline and Audio timeline within detailed_description
(integrated_multimodal_description for base modes). Allocate adjacent intervals for continuous
speech, respecting requested pauses instead of inventing filler. Put N/A in non_diegetic_music
unless music is requested. Never describe a voice as non-diegetic music. For sound effects,
describe sound events and their development; do not invent a speaker or dialogue.
Audio-only output uses an internal neutral small image; the deliverable is sound.
These rules override conflicting generic dialogue-format examples for this request.'''


def has_audio_roles(project):
    return project.get('workspace') == 'audio' or any(a.get('audio_role') for a in project.get('references', []))


class AudioWorkspace:
    def __init__(self, service):
        self.service = service
        self.store = service.store

    def create(self, payload):
        kind = payload.get('kind', 'voice')
        if kind not in ('voice', 'sound'):
            raise StudioError('Выберите голос или звук.')
        p = self.store.create({'title': 'Новый голос' if kind == 'voice' else 'Новый звук', 'scene_count': 1, 'aspect_ratio': '1:1'})
        p.update(workspace='audio', audio={'kind': kind, 'text': '', 'timed': False, 'segments': [], 'profile': 'quality'},
                 plan_approved=True, plan='Самостоятельная аудиозапись', status='scenes')
        p['scenes'][0].update(attention='sage', steps=20, generation={**p['scenes'][0]['generation'],'lora_enabled': False}, quality='final', seed=427619)
        self.store.save(p, 'audio_created')
        return self.service.project(p['id'])

    def checked(self, pid, payload):
        p = self.service.checked(pid, payload)
        if p.get('workspace') != 'audio':
            raise StudioError('Это не аудиопроект.')
        return p

    def save(self, pid, payload):
        with self.store.lock:
            p = self.checked(pid, payload)
            d = payload.get('audio', p['audio'])
            if not isinstance(d, dict) or d.get('kind') not in ('voice', 'sound'):
                raise StudioError('Некорректный аудиочерновик.')
            text = d.get('text', '')
            if not isinstance(text, str) or len(text) > 12000:
                raise StudioError('Текст должен быть короче 12000 символов.')
            duration = payload.get('duration', p['scenes'][0]['duration'])
            timing = render_timing(duration)
            seed = payload.get('seed', p['scenes'][0]['seed'])
            if type(seed) is not int or not 0 <= seed < 2**53:
                raise StudioError('Некорректный seed.')
            if d.get('profile', 'quality') not in ('quality', 'fast') or type(d.get('timed', False)) is not bool:
                raise StudioError('Некорректный режим аудио.')
            segments = d.get('segments', [])
            if not isinstance(segments, list) or len(segments) > 40:
                raise StudioError('Допускается до 40 реплик.')
            end = 0
            for seg in segments:
                if not isinstance(seg, dict) or not isinstance(seg.get('text'), str) or len(seg['text']) > 2000:
                    raise StudioError('Некорректная реплика.')
                start, stop = seg.get('start'), seg.get('end')
                if any(type(v) not in (int, float) or not math.isfinite(v) for v in (start, stop)) or not end <= start < stop <= timing['delivered_seconds']:
                    raise StudioError('Реплики должны идти по порядку, не пересекаться и помещаться в длительность.')
                end = stop
            p['audio'] = {k: copy.deepcopy(d.get(k, default)) for k, default in
                          [('kind', 'voice'), ('text', ''), ('timed', False), ('segments', []), ('profile', 'quality')]}
            title = payload.get('title', p['title'])
            if not isinstance(title, str) or not title.strip() or len(title) > 200:
                raise StudioError('Название должно содержать от 1 до 200 символов.')
            p.update(title=title, scene_duration=duration)
            s = p['scenes'][0]
            fast = p['audio']['profile'] == 'fast'
            from .seed_options import validate
            seed_mode=payload.get('seed_mode',s.get('seed_mode','fixed'))
            validate(seed,seed_mode)
            s.update(duration=duration, seed=seed, seed_mode=seed_mode, description=text, steps=8 if fast else 20,
                     generation={**s.get('generation',{}),'lora_enabled': fast}, attention='sage')
            if 'prompt' in payload:
                if not isinstance(payload['prompt'], str) or len(payload['prompt']) > 60000:
                    raise StudioError('Некорректный промпт.')
                s['prompt'] = payload['prompt']
                bind(p, 0, 'manual')
            self.store.save(p, 'audio_draft_saved')
            return self.service.project(pid)

    def prepare(self, pid, payload):
        with self.store.lock:
            p = self.checked(pid, payload)
            s, d = p['scenes'][0], p['audio']
            if not d['text'].strip() and not (d['timed'] and d['segments']):
                raise StudioError('Введите текст речи или описание звука.')
            inputs = input_contract(p, 0)
            refs = inputs['labels']
            if inputs['video_count']:
                raise StudioError('Выберите звуковой участок видео кнопкой «Обрезать / извлечь звук».')
            if d['kind'] == 'voice' and (inputs['audio_count'] > 1 or inputs['picture_count'] > 1):
                raise StudioError('Для одной записи голоса выберите один аудиообразец и не более одного фото.')
            if any(not 2 <= a['duration'] <= 15.01 for a in inputs['audios']):
                raise StudioError('Обрежьте аудиообразец до 2–15 секунд.')
            if payload.get('writer') is True:
                return self.service.prepare_prompt(pid, 0, payload)
            definitions = []
            for ref in refs:
                if ref['kind'] == 'image':
                    definitions.append(f"<Subject 1> is speaker (S1), the person in <{ref['label']}>.")
                elif ref['kind'] == 'audio':
                    definitions.append(f"<{ref['label']}> provides {'the voice of speaker (S1)' if d['kind']=='voice' else 'a reference for the requested sound'}.")
            duration = render_timing(s['duration'])['delivered_seconds']
            if d['kind'] == 'voice':
                segments = d['segments'] if d['timed'] else [{'start': 0, 'end': duration, 'text': d['text']}]
                if not segments or any(not t['text'].strip() for t in segments):
                    raise StudioError('Добавьте непустые реплики.')
                lines = [f"[{t['start']:g}–{t['end']:g} seconds] (S1) says: {json.dumps(t['text'], ensure_ascii=False)}" for t in segments]
                sound = 'A close, clear recording of the speaker’s natural voice.'
            else:
                lines = [f"[0–{duration:g} seconds] {d['text']}"]
                sound = d['text']
            visual = 'The person looks at the camera with natural lip movements.' if inputs['picture_count'] else 'A fixed neutral frame.'
            body = '[Shot 1]\nVisual timeline:\n' + f'[0–{duration:g} seconds] {visual}\n\nAudio timeline:\n' + '\n'.join(lines)
            if refs:
                task = 'reference generation' + (' + audio reference' if inputs['audio_count'] else '')
                subject = 'Requested voice.' if d['kind'] == 'voice' else 'Requested sound.'
                prompt = 'subject_definitions:\n' + '\n'.join(definitions) + f'\n\nsummary:\n[{task}] {subject}\n\nretention_analysis:\nUse the provided references for their assigned roles.\n\ndetailed_description:\n' + body
            else:
                prompt = 'integrated_multimodal_description:\n' + body
            s['prompt'] = prompt + '\n\noverall_soundscape:\n' + sound + '\n\nnon_diegetic_music:\nN/A'
            bind(p, 0, 'audio_constructor')
            self.store.save(p, 'audio_prompt_prepared')
            return self.service.project(pid)

    def role(self, pid, payload):
        with self.store.lock:
            p = self.service.checked(pid, payload)
            a = next((a for a in p['references'] if a['id'] == payload.get('asset_id') and a['kind'] == 'audio'), None)
            role = payload.get('role')
            target = payload.get('speaker_asset_id') or None
            if not a or role not in ('voice', 'sound'):
                raise StudioError('Выберите аудио и назначение: голос или звук.')
            if target and not any(x['id'] == target and x['kind'] == 'image' for x in p['references']):
                raise StudioError('Картинка героя больше не назначена проекту.')
            a.update(audio_role=role, speaker_asset_id=target if role == 'voice' else None)
            name = payload.get('name', a.get('name', 'Образец'))
            if not isinstance(name, str) or not name.strip() or len(name) > 200:
                raise StudioError('Укажите короткое имя образца.')
            a['name'] = name
            self.store.invalidate_media_prompt(p)
            self.store.save(p, 'audio_reference_role')
            return self.service.project(pid)

    def trim(self, pid, payload):
        with self.store.lock:
            p = self.service.checked(pid, payload)
            a = next((x for x in p['references'] if x['id'] == payload.get('asset_id') and x['kind'] in ('audio', 'video')), None)
            start, end = payload.get('start'), payload.get('end')
            if not a or any(type(v) not in (float, int) or not math.isfinite(v) for v in (start, end)) or not 0 <= start < end <= a['duration'] + .01 or not 2 <= end-start <= 15:
                raise StudioError('Выберите участок исходной записи длиной 2–15 секунд.')
            from .media_inputs import asset_path
            source = asset_path(self.store, pid, a)
        pcm = run_media(['ffmpeg.exe', '-v', 'error', '-ss', start, '-i', source, '-t', end-start,
                         '-vn', '-ac', 1, '-ar', 32000, '-c:a', 'pcm_s16le', '-f', 'wav', 'pipe:1'], root=self.store.root)
        with self.store.lock:
            p = self.service.checked(pid, payload)
            # Replace the assignment atomically; original asset and file remain on disk.
            from .media_inputs import import_asset
            staging = {**p, 'references': [x for x in p['references'] if x['id'] != a['id']]}
            derived = import_asset(self.store, staging, pcm, 'Образец.wav', 'reference')
            role = payload.get('role', a.get('audio_role', 'voice'))
            derived.update(audio_role=role if role in ('voice', 'sound') else 'voice',
                           speaker_asset_id=a.get('speaker_asset_id') if role == 'voice' else None,
                           source_asset_id=a['id'], trim={'start': start, 'end': end})
            p['references'] = [derived if x['id'] == a['id'] else x for x in p['references']]
            self.store.invalidate_media_prompt(p)
            self.store.save(p, 'audio_reference_trimmed')
            return self.service.project(pid)

    def library(self):
        rows = []
        for item in self.store.list():
            if item.get('status') == 'corrupt':
                continue
            p = self.store.get(item['id'])
            for a in p.get('references', []):
                if a['kind'] == 'audio' and (a.get('audio_role') or p.get('workspace') == 'audio'):
                    rows.append({'project_id': p['id'], 'asset_id': a['id'], 'name': a['name'], 'role': a.get('audio_role', 'voice'), 'url': a['url'], 'duration': a['duration']})
        return {'items': rows[:200]}

    def reuse(self, pid, payload):
        source = self.store.get(identifier(payload.get('source_project_id', '')))
        if source.get('trashed_at'):
            raise StudioError('Источник находится в корзине.')
        a = next((a for a in source['references'] if a['id'] == payload.get('asset_id') and a['kind'] == 'audio'), None)
        if not a:
            raise StudioError('Образец не найден.')
        from .media_inputs import asset_path
        path = asset_path(self.store, source['id'], a)
        with self.store.lock:
            self.service.checked(pid, payload)
            from .input_library import InputAsset, publish
            shared = publish(self.store, dict(a), path)
            new = upload_asset(self.store, pid, payload['revision'], InputAsset(self.store, shared['input_id']), a['name'], 'reference', upload_id=payload.get('upload_id'))
            p = self.store.get(pid)
            return self.role(pid, {'revision': p['revision'], 'asset_id': new['id'], 'role': a.get('audio_role', 'voice'), 'name': a['name']})

    def complete(self, job):
        folder = self.store.project_dir(job['project_id']) / 'takes' / job['take_id']
        meta = read_json(folder / 'complete.json')
        spec = read_json(folder / 'request.json').get('config', {}).get('render_spec', {})
        if meta.get('output_kind') != 'audio' or spec.get('output_kind') != 'audio':
            raise StudioError('Аудиорезультат не сохранён полностью.')
        with wave.open(str(folder / 'audio.wav'), 'rb') as f:
            if f.getnframes() != meta['samples'] or f.getframerate() != meta['sample_rate'] or f.getnchannels() != meta['channels'] or abs(f.getnframes()/f.getframerate()-spec['timing']['delivered_seconds']) > 1/f.getframerate():
                raise StudioError('Длина или формат аудио не совпадает с запросом.')
        with self.store.lock:
            p = self.store.get(job['project_id'])
            take = next(t for t in p['scenes'][0]['takes'] if t['id'] == job['take_id'])
            take.update(status='completed', metadata=meta)
            if job.get('execution_profile'):
                take['config']['execution_profile'] = job['execution_profile']
            p['scenes'][0]['status'] = 'review'
            p['status'] = 'review'
            self.store.save(p, 'audio_completed')
        self.service.finish(job, 'completed', 'Аудио готово к прослушиванию.')
