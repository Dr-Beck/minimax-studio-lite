"""Versioned public model choices, shipped with Studio; no weights are included."""

CATALOG_VERSION = 2
PRESETS = [
    {'repo':'bartowski/Qwen_Qwen3.5-9B-GGUF', 'name':'bartowski · Qwen 3.5 9B · Q4_K_M · стандартная · MTP', 'file':'Qwen_Qwen3.5-9B-Q4_K_M.gguf', 'projector':'mmproj-Qwen_Qwen3.5-9B-bf16.gguf'},
    {'repo':'unsloth/Qwen3.8-27B-GGUF', 'name':'Unsloth · Qwen 3.8 27B · UD-IQ3_S · стандартная · MTP', 'file':'Qwen3.8-27B-UD-IQ3_S.gguf', 'projector':'mmproj-BF16.gguf'},
    {'repo':'HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF', 'name':'HauhauCS · Qwen 3.8 27B · IQ3_M · ослабленные ограничения · MTP', 'file':'Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-IQ3_M.gguf', 'projector':'mmproj-Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-BF16.gguf'},
]

# Keep vision pairing for earlier installations without recommending these downloads.
LEGACY_PAIRS = [
    {'repo':'unsloth/Qwen3.5-9B-GGUF', 'name':'Unsloth · Qwen 3.5 9B · Q4_K_M · стандартная', 'file':'Qwen3.5-9B-Q4_K_M.gguf', 'projector':'mmproj-BF16.gguf'},
    {'repo':'llmfan46/Qwen3.5-9B-Ultra-Uncensored-Heretic-GGUF', 'name':'llmfan46 · Qwen 3.5 9B · Q4_K_M · ослабленные ограничения', 'file':'Qwen3.5-9B-Ultra-Uncensored-Heretic-Q4_K_M.gguf', 'projector':'Qwen3.5-9B-mmproj-BF16.gguf'},
]
