"""Reusable H3 encoder with an explicit, measured pre-sampling memory barrier."""
import gc
import weakref

_handles = weakref.WeakSet()


def encoder_cache_state():
    rows = []
    for handle in list(_handles):
        row = dict(handle.cache_state, cache_id=hex(id(handle)), load_count=handle.load_count)
        patcher = getattr(handle._clip, 'patcher', None)
        if patcher is not None:
            row['loaded_bytes'] = int(patcher.loaded_size())
            row['weights_bytes'] = int(patcher.model_size())
            row['load_device'] = str(patcher.load_device)
            # Retained means reloadable weights, not a promise of GPU residency;
            # native smart memory can offload them during sampling/decoding.
        rows.append(row)
    return rows


def retention_budget(free_bytes, pending_model_bytes, inference_bytes, available_ram_bytes=None):
    """A reservation is a floor, not a claim that every resolution fits VRAM.

    Native Comfy smart memory remains responsible for allocations during
    sampling and decoding. A low host budget drops the encoder instead of
    first copying its GPU weights into RAM.
    """
    reserve = max(2 * 1024**3, inference_bytes)
    required = max(0, pending_model_bytes) + reserve
    enough_ram = available_ram_bytes is None or available_ram_bytes >= 2 * 1024**3
    return {'retained': free_bytes >= required and enough_ram,
            'free_vram_bytes': int(free_bytes), 'required_vram_bytes': int(required),
            'available_ram_bytes': available_ram_bytes,
            'reason': 'available_budget' if free_bytes >= required and enough_ram else 'memory_pressure'}


class TransientH3Encoder:
    """Native H3 tokenizes then encodes; keep weights only with a retention policy.

    Dropping the last owner lets ModelPatcher destroy weights on their current
    device. Calling unload first would allocate a large, unnecessary CPU copy.
    A reused graph reuses the live encoder, or reloads through the same native
    loader after pressure has required releasing it.
    """
    def __init__(self, load, cleanup, retain=None):
        self._load = load
        self._cleanup = cleanup
        self._retain = retain
        self._clip = None
        self.load_count = 0
        self.cache_state = {'retained': False, 'reason': 'not_loaded'}
        _handles.add(self)

    def _get(self):
        if self._clip is None:
            self._clip = self._load()
            self.load_count += 1
        return self._clip

    @property
    def tokenizer(self):
        # The vendored H3 adapter inspects clip.tokenizer for native support and
        # voice entries; the proxy must expose it without a second load path.
        return self._get().tokenizer

    def tokenize(self, *args, **kwargs):
        try:
            return self._get().tokenize(*args, **kwargs)
        except BaseException:
            self.release_encoder()
            raise

    def encode_from_tokens_scheduled(self, *args, **kwargs):
        try:
            result = self._get().encode_from_tokens_scheduled(*args, **kwargs)
        except BaseException:
            self.release_encoder()
            raise
        if self._retain is None:
            self.release_encoder()
        else:
            self.cache_state = {'retained': True, 'reason': 'awaiting_memory_barrier'}
        return result

    def finish_conditioning(self, model=None):
        if self._clip is None:
            return
        try:
            decision = self._retain(self._clip, model) if self._retain else {'retained': False, 'reason': 'explicit_unload'}
        except (RuntimeError, OSError, ValueError, TypeError):
            decision = {'retained': False, 'reason': 'memory_measurement_unavailable'}
        self.cache_state = decision
        if not decision['retained']:
            self.release_encoder(reason=decision['reason'])

    def release_encoder(self, reason='explicit_unload'):
        if self._clip is None:
            return
        self._clip = None
        self.cache_state.update(retained=False, reason=reason)
        gc.collect()
        self._cleanup()
