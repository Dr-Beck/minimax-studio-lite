# FaceRefine vendored source

`vendor/nodes.py` and `vendor/LICENSE` are from Carasibana/ComfyUI-H3-FaceRefine,
commit `d8521d14fe0d721d80cd9417fff5a559cbc21aba` (reviewed September 16, 2026).
Repository: https://github.com/Carasibana/ComfyUI-H3-FaceRefine

Rechecked September 16, 2026 against GitHub main: same commit, upstream version
1.1.2. The vendored nodes.py is byte-identical (SHA256
0a52d39a0830e353c8ed6918f1ce23592d52dc41a493c17987040ae7be11c377).
No replacement or package upgrade was necessary. The Studio graph already routes
MODEL through H3PerFrameDenoise to both guider and scheduler, as required since 1.1.

Only four processing nodes are registered. No upstream web extension, picker API,
automatic InsightFace download or package installation is enabled. Studio tracks
the largest visible face; the H3 image reference is separate from face tracking.
The user explicitly approved executing the test and then requested this feature.

Detector: Bingsu/adetailer face_yolov8m.pt, SHA256
717923c19b3f4bbf5250b728f1fa6b2cb72a33aed1d236ea9caf0e21ad943e5f.
Private dependencies and detector are in `runtime/face_refine/`; caches stay in
`runtime/face_refine_cache/` and are excluded from distribution.

Local reviewed patch, 2026-10-10: optional generate_preview (default true) skips only the unused debug-video clone and drawing when Studio explicitly passes false. Crops, transforms, tracking and inference are unchanged. Patched vendor/nodes.py SHA256: 40015260b0a3c0d046bc022002ecdbfa744e219ffa23eb97bc2b2b76652110dc. The byte-identical statement above describes the September snapshot, before this patch.
