"""Native H3 conditioning with the selected Studio video canvases left intact."""
import json
import types

from comfy_api.latest import io
from comfy_extras.nodes_minimax_h3 import MiniMaxH3ReferenceToVideo


class StudioStrictH3ReferenceToVideo(MiniMaxH3ReferenceToVideo):
    @classmethod
    def define_schema(cls):
        schema = super().define_schema()
        schema.node_id = 'StudioStrictH3ReferenceToVideo'
        schema.display_name = 'Studio H3 Reference to Video'
        schema.inputs.append(io.String.Input('strict_video_slots', default='[]'))
        return schema

    @classmethod
    def execute(cls, clip, prompt, width, height, length, strict_video_slots, ref_image_size='match',
                vae=None, audio_vae=None, ref_images=None, ref_videos=None,
                ref_video_audios=None, ref_audios=None):
        slots = set(json.loads(strict_video_slots))
        # The upstream node calls adapt_canvas once per nonempty video in input
        # order. Clone its function with private globals: no global monkeypatch,
        # and the installed native node remains authoritative for all else.
        method = MiniMaxH3ReferenceToVideo.execute.__func__
        namespace = dict(method.__globals__)
        native_adapt = namespace['adapt_canvas']
        order = iter(name for name, value in (ref_videos or {}).items() if value is not None)
        def adapt_canvas(w, h):
            return (w, h) if next(order) in slots else native_adapt(w, h)
        namespace['adapt_canvas'] = adapt_canvas
        native = types.FunctionType(method.__code__, namespace, method.__name__, method.__defaults__, method.__closure__)
        native.__kwdefaults__ = method.__kwdefaults__
        return native(cls, clip, prompt, width, height, length, ref_image_size, vae, audio_vae,
                      ref_images, ref_videos, ref_video_audios, ref_audios)


NODE_CLASS_MAPPINGS = {'StudioStrictH3ReferenceToVideo': StudioStrictH3ReferenceToVideo}
