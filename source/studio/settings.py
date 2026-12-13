from __future__ import annotations

import base64
import ctypes
import os
from pathlib import Path
from urllib.parse import urlsplit

from .storage import StudioError, atomic_json, read_json


DEFAULTS = {"provider": "openai", "base_url": "https://api.openai.com/v1", "model": "", "api_style": "chat",
            "comfy_url": "http://127.0.0.1:8189", "comfy_path": "../ComfyUI", "python_path": "../python_embeded/python.exe",
            "allow_cloud_images": False, "default_attention": "sla", "export_fps": 24, "codex_model": "", "codex_effort": "low",
            "text_encoder": "", "auto_discover": True, "h3_extra_lora": "", "h3_extra_lora_strength": 1.0,
            "h3_ref2va_model": "", "h3_fl2va_model": "", "h3_video_vae": "", "h3_memory_mode": "auto", "h3_encoder_device": "default",
            "h3_turbo_models": {},
            "gpu_execution": None, "gpu_profiles": {}, "agent_control_enabled": False, "auto_color": True, "continuous_context_method": "guides",
            "on_complete_url": "", "on_error_url": "", "notify_windows": False, "notify_sound": False,
            "unload_video": True, "unload_writers": True,
            "builtin_model": "", "builtin_runtime": "auto", "builtin_runtime_policy_version": 0, "builtin_kv_cache": "q8_0", "builtin_kv_auto": True, "builtin_reasoning": True, "builtin_keep_loaded": False, "builtin_reasoning_budget": 1000,
            "builtin_reasoning_effort": "low", "local_reasoning_effort": "low", "builtin_prompt_reasoning_budget": 1500,
            "builtin_context": 32768, "builtin_context_auto": True, "builtin_devices": "auto", "default_generation_pipeline":"standard"}


def writer_context_patch(patch):
    patch = dict(patch)
    if 'builtin_context' in patch:
        value = patch['builtin_context']
        if type(value) is int and value == 0:
            patch['builtin_context'] = 32768
            patch['builtin_context_auto'] = True
        elif 'builtin_context_auto' not in patch:
            patch['builtin_context_auto'] = False
    return patch


def local_address(host):
    import ipaddress
    if (host or '').lower() in ('localhost', '127.0.0.1', '::1'):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or (ip.version == 4 and any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')))
    except ValueError:
        return False


def secret_recipient(settings):
    prefix = 'local:' if settings['provider'] == 'local' else 'openrouter:' if settings['provider'] == 'openrouter' else ''
    return prefix + settings['base_url']


def validate_url(value, local_only=False, allow_lan=False):
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except (ValueError, AttributeError):
        raise StudioError("Некорректный адрес сервера.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise StudioError("Адрес не должен содержать пароль, query или fragment.")
    local = parsed.hostname.lower() in ("127.0.0.1", "localhost", "::1") or (allow_lan and local_address(parsed.hostname))
    if parsed.scheme not in ("https", "http") or (parsed.scheme == "http" and not local):
        raise StudioError("Удалённый API должен использовать HTTPS; HTTP разрешён только localhost.")
    if local_only and not local:
        raise StudioError("Движок Studio должен быть локальным.")
    return value.rstrip("/")


def validate_webhook(value):
    # Callback URLs often contain a routing query or end in '/'. Preserve both.
    if not isinstance(value, str):raise StudioError('Webhook должен быть URL.')
    if not value:return value
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        raise StudioError('Некорректный адрес webhook.') from None
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise StudioError('Webhook: укажите HTTP(S) URL без пароля и fragment.')
    return value


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data, decrypt=False):
    if os.name != "nt":
        raise StudioError("Защищённое сохранение ключа доступно в Windows.")
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    destination = Blob()
    operation = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(destination)):
        raise StudioError("Не удалось прочитать/сохранить ключ Windows. На новом компьютере введите ключ заново.")
    try:
        return ctypes.string_at(destination.data, destination.size)
    finally:
        ctypes.windll.kernel32.LocalFree(destination.data)


class Settings:
    def __init__(self, store):
        self.store = store
        self.path = store.data / "settings.json"
        self.secret_path = store.data / "private" / "credentials.json"
        from .codex_bridge import CodexBridge
        self.codex = CodexBridge(store.root)
        from .local_writer import LocalWriter
        self.local_writer = LocalWriter(self)

    def get(self):
        saved = read_json(self.path, {})
        result = DEFAULTS | saved
        # Legacy on-disk false remains untouched until an ordinary settings save.
        result['auto_color'] = True
        # Old installations saved the factory Q8 value without a separate
        # preference flag. Preserve non-default caches and manual profiles.
        if 'builtin_kv_auto' not in saved:
            result['builtin_kv_auto'] = (result['builtin_kv_cache']=='q8_0' and
                                         saved.get('builtin_context_auto', True))
        if result.get('provider') == 'openrouter':
            from .openrouter import BASE_URL
            result.update(base_url=BASE_URL, api_style='chat')
        if saved.get('builtin_runtime') == 'standard' and saved.get('builtin_runtime_policy_version') != 1:
            result['builtin_runtime'] = 'auto'
        if result.get('default_generation_pipeline') == 'deno_7_1':
            result['default_generation_pipeline'] = 'standard'
        if 'builtin_context_auto' not in saved and 'builtin_context' in saved:
            if saved['builtin_context'] == 16384:
                result.update(builtin_context=32768, builtin_context_auto=True)
            else:
                result['builtin_context_auto'] = True
        if 'builtin_prompt_reasoning_budget' not in saved and 'builtin_reasoning_budget' in saved:
            # Existing installations retain their explicitly chosen shared budget until edited.
            result['builtin_prompt_reasoning_budget'] = saved['builtin_reasoning_budget']
        return result

    def public(self):
        output = self.get()
        secret = read_json(self.secret_path, {})
        secret_id = secret_recipient(output)
        output["has_api_key"] = bool(secret.get(secret_id))
        from .openrouter import BASE_URL
        output["has_openrouter_key"] = bool(secret.get(secret_recipient({'provider':'openrouter','base_url':BASE_URL})))
        output["writer_catalog_version"] = self.codex.models_version
        if output['provider'] == 'chatgpt':
            # Only inspect the last complete snapshot. Never start Codex or wait for a catalog request here.
            cached = self.codex.models_cache
            output['cached_writer_models'] = (cached[1]['models'] if cached and
                cached[0] == output['writer_catalog_version'] else [])
        return output

    def key(self):
        return self.key_for(self.get())

    def key_for(self, settings):
        if settings['provider'] == 'builtin':
            return ''
        if settings['provider'] == 'openrouter':
            from .openrouter import BASE_URL
            settings={**settings,'base_url':BASE_URL}
        secret_id = secret_recipient(settings)
        secret = read_json(self.secret_path, {}).get(secret_id)
        return dpapi(base64.b64decode(secret), True).decode("utf-8") if secret else ""

    def update(self, patch, *, persist=True):
        with self.store.lock:
            current = self.get()
            patch = writer_context_patch(patch)
            if 'builtin_kv_cache' in patch and 'builtin_kv_auto' not in patch:
                current['builtin_kv_auto'] = False
            if 'builtin_kv_auto' in patch and type(patch['builtin_kv_auto']) is not bool:
                raise StudioError('Укажите режим выбора KV-кеша.')
            if 'builtin_runtime' in patch:
                current['builtin_runtime_policy_version'] = 1
            old_recipient = (current['provider'], current['base_url'])
            if 'gpu_profiles' in patch:
                raise StudioError('Аппаратные профили обновляются через выбор GPU и настройки моделей.')
            if 'gpu_execution' in patch or current.get('gpu_execution'):
                from .gpu_policy import prepare_profiles
                current = prepare_profiles(self.store.root, current, patch)
            for key in DEFAULTS:
                if key in patch and key not in ('gpu_execution', 'auto_color'):
                    current[key] = patch[key]
            if current['provider'] == 'openrouter':
                from .openrouter import BASE_URL
                current['base_url'] = BASE_URL
                current['api_style'] = 'chat'
            current["base_url"] = validate_url(current["base_url"], allow_lan=current['provider']=='local')
            if type(current.get('allow_cloud_images')) is not bool:
                raise StudioError('Разрешение передачи изображений должно быть включено или выключено.')
            if (current['provider'], current['base_url']) != old_recipient and 'allow_cloud_images' not in patch:
                current['allow_cloud_images'] = False
            for name in ('on_complete_url','on_error_url'):
                if name in patch:current[name] = validate_webhook(current[name])
            for name in ('notify_windows','notify_sound'):
                if type(current[name]) is not bool:raise StudioError('Некорректная настройка уведомлений.')
            current["comfy_url"] = validate_url(current["comfy_url"], local_only=True)
            if current["provider"] not in ("openai", "deepseek", "compatible", "chatgpt", "local", "builtin", "openrouter"):
                raise StudioError("Неизвестный провайдер.")
            if current['provider'] == 'local':
                validate_url(current['base_url'], local_only=True, allow_lan=True)
            from .gguf_catalog import validate_settings
            validate_settings(current)
            if current['default_generation_pipeline'] != 'standard':
                raise StudioError('Для новых видео доступен стандартный метод генерации.')
            if current['continuous_context_method'] not in ('guides', 'pin'):
                raise StudioError('Метод продолжения должен быть guides или pin.')
            if type(current['auto_color']) is not bool:
                raise StudioError('Автокоррекция цвета должна быть включена или выключена.')
            if type(current['agent_control_enabled']) is not bool:
                raise StudioError('Управление агентами должно быть включено или выключено.')
            if type(current['auto_discover']) is not bool:
                raise StudioError('Некорректная настройка автоматического поиска.')
            from .h3_models import FIELDS, validate_name, selected_model, selected_vae
            from .h3_models import validate_turbo_models
            current['h3_turbo_models'] = validate_turbo_models(current['h3_turbo_models'])
            if any(key in patch for key in ('h3_extra_lora', 'h3_extra_lora_strength', 'comfy_path')):
                from .user_loras import selected
                selected(self.store.root, current)
            if current['h3_memory_mode'] not in ('auto', 'lowvram', 'normal'):
                raise StudioError('Выберите автоматическое управление памятью, обычный режим или Low VRAM.')
            if current['h3_encoder_device'] not in ('default', 'cpu'):
                raise StudioError('Выберите автоматическое устройство энкодера или CPU.')
            if current.get('gpu_execution'):
                from .gpu_policy import resolve
                resolve(current)
            for mode, field in FIELDS.items():
                current[field] = validate_name(current[field])
                if current[field] and (field in patch or 'comfy_path' in patch):
                    selected_model(self.store.root / current['comfy_path'], current[field], mode, studio_root=self.store.root)
            current['h3_video_vae'] = validate_name(current['h3_video_vae'])
            if current['h3_video_vae'] and ('h3_video_vae' in patch or 'comfy_path' in patch):
                from .h3_models import VIDEO_VAES
                from .model_paths import resolve_model
                if current['h3_video_vae'].replace('\\', '/').split('/')[-1] not in VIDEO_VAES:
                    raise StudioError('Выберите поддерживаемый видео-VAE MiniMax H3: FP16 или INT8 ConvRot.')
                if resolve_model(self.store.root / current['comfy_path'], 'vae', current['h3_video_vae'], studio_root=self.store.root):
                    selected_vae(self.store.root / current['comfy_path'], current['h3_video_vae'], studio_root=self.store.root)
            for field in ('comfy_path', 'python_path', 'text_encoder'):
                if not isinstance(current[field], str) or len(current[field]) > 2048 or '\x00' in current[field]:
                    raise StudioError('Некорректный путь.')
            if current['text_encoder']:
                name = current['text_encoder'].replace('\\', '/')
                local_encoder = self.store.root / 'engine/models/text_encoders' / name
                local_encoder = local_encoder.resolve().is_relative_to((self.store.root / 'engine/models/text_encoders').resolve()) and local_encoder.is_file()
                if Path(name).is_absolute() or ':' in name or '..' in Path(name).parts or not name.lower().endswith('.safetensors') or (not local_encoder and not all(x in name.lower() for x in ('minimax', 'h3'))):
                    raise StudioError('Выберите совместимый H3-энкодер из списка.')
                from .model_paths import resolve_model
                if 'text_encoder' in patch and not resolve_model(self.store.root / current['comfy_path'], 'text_encoders', name, studio_root=self.store.root):
                    raise StudioError('Выбранный энкодер не найден в установленном MiniMax.')
            if current["api_style"] not in ("chat", "responses"):
                raise StudioError("Неизвестный протокол LLM.")
            if not isinstance(current["model"], str) or len(current["model"]) > 200:
                raise StudioError("Некорректное имя модели.")
            if not isinstance(current["codex_model"], str) or len(current["codex_model"]) > 200:
                raise StudioError("Некорректная модель Codex.")
            if current["codex_effort"] not in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"):
                raise StudioError("Некорректный уровень рассуждения.")
            if current["default_attention"] not in ("sla", "sage") or current["export_fps"] not in (24, 48, 60, 72, 96):
                raise StudioError("Некорректный профиль экспорта/attention.")
            if not persist:
                return current
            if "api_key" in patch and patch["api_key"]:
                if not isinstance(patch["api_key"], str) or len(patch["api_key"]) > 4096:
                    raise StudioError("Некорректный ключ.")
                if current['provider'] == 'openrouter' and (not patch['api_key'].strip() or any(ord(c)<33 or ord(c)>126 for c in patch['api_key'].strip())):
                    raise StudioError('Некорректный ключ OpenRouter.')
                secrets = read_json(self.secret_path, {})
                secret_id = secret_recipient(current)
                secrets[secret_id] = base64.b64encode(dpapi(patch["api_key"].strip().encode("utf-8"))).decode("ascii")
                atomic_json(self.secret_path, secrets)
            if patch.get("clear_api_key") is True:
                secrets = read_json(self.secret_path, {})
                secret_id = secret_recipient(current)
                secrets.pop(secret_id, None)
                atomic_json(self.secret_path, secrets)
            atomic_json(self.path, current)
            return self.public()
