# Optional Deno 7+1 Sol profile

The ordinary Studio profile remains the default. Select the additional method in scene generation settings. It supports an independent Ref2VA scene with ordinary references or RefMods; keyframes, audio-only work, editing and continuation use their existing profiles.

The recipe uses seven Euler/simple steps at half the final width and height, the denoised output, the learned 3D video-latent upscaler, unchanged sampled audio, and one final Sol step. Native precision is preserved. The four pinned model files and the two upstream node packages are listed in `pins.json`. Full builds include these installed weights through `bundled_models.py`; lite builds include the code and disable the unavailable method until the files are installed under `engine/models/<category>/` or a connected model library.

Studio bridge nodes implement the managed text-encoder unload and the pre-decode model unload using ComfyUI's own model manager. A third node scopes full DiT residency to the optional large variant. Full Deno/KJ helper packs are not required by the permanent recipe. Upstream package pins and notices are retained in their SOURCE.json/readme files; no third-party code is installed globally.

The default memory option follows the author: 2048-row MLP chunks and Kitchen Lower VRAM. The experimental 48 GB option uses 8192-row chunks, Kitchen Standard, and ComfyUI's `force_full_load` for the DiT through a cloned-model PREPARE_SAMPLING wrapper. It does not change the process-wide memory policy. It requires at least 45 GiB physical CUDA memory; the encoder still unloads before sampling, and models unload before decoding. Precision, QKV streaming, the seven-plus-one split and final Sol settings are preserved. This option is never selected automatically.

Local benchmark, 2026-10-09: 10.125 seconds at 1152×2048, one 14-photo RefMod, same prompt/seed and extra effect adapter, a 48-GiB primary GPU. Author memory: 460.32 seconds / 32.47 GiB whole-device peak; resident variant: 390.23 seconds / 36.46 GiB. Final high-resolution sampling step: 125.41 versus 64.80 seconds. One pair establishes this local improvement, not universal performance. Both videos decoded and played to completion. Foreground shoes still sometimes cross the bottom edge. The separate FaceRefine took 240.38 seconds / 38.73 GiB and did not establish a clear overall likeness improvement. A physical 16-GB card was not tested. Detailed private evidence is retained in the development checkout rather than included in transfer kits.

FaceRefine remains a separately selected post-pass; it creates a separate version and retains the original audio and source take.

Local vendor patch: 2D/3D upscaler model enumeration and resolution use ComfyUI's registered filename list/full-path API across all connected roots. Upstream consulted only the first folder, hiding an installed H3 model behind an unrelated LTX model library. Architecture, weights and inference math are unchanged.
