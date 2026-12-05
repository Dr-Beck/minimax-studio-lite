# Pinned RefMod runtime

`vendor/*.py` (except the minimal package initializer) are unmodified Python files from
https://github.com/Adudeguyman/ComfyUI-Fantastic-MiniMaxH3-PromptBuilder
commit `1e8df670cc212c692e422690829731ae403906f4` (MIT, Adudeguyman, 2026).
The original UI, routes and initialization are not registered by Studio.

That runtime credits and adapts ComfyUI-MiniMaxH3Mod by Luisa/luisacaotica
https://github.com/Luisacaotica/ComfyUI-MiniMaxH3Mod (MIT, 2026).
Both licenses are retained in vendor. Studio-specific nodes live in the parent
`__init__.py`; user libraries are stored under Studio data, never in vendor.
