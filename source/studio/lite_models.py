"""Explicit public Lite model dependencies; never part of a code-only patch."""
LITE_BUNDLED_MODELS = {
    'MiniMaxRuntime/ComfyUI/models/loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors': (1956193000, '2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e'),
    'MiniMaxRuntime/ComfyUI/models/loras/minimax_h3_turbo_v4_step600_pruned_comfyui.safetensors': (620285592, '4f95afb2ab503eac876ae5571f4d78b0e0fd0198b626a89f4b7727018ed198a9'),
    'MiniMaxRuntime/ComfyUI/models/vae/minimax_h3_video_vae_int8_convrot.safetensors': (2811065184, '52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e'),
    'MiniMaxRuntime/ComfyUI/models/vae/minimax_h3_audio_vae_fp32.safetensors': (605254808, '8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48'),
}
LITE_ACCELERATORS = {name: value for name, value in LITE_BUNDLED_MODELS.items() if '/loras/' in name}
