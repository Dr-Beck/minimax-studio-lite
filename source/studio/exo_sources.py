"""Immutable optional component sources for the first-person editor."""
REVISION = 'e792f71323f488ec0744756e2df82d7a1e5faf1d'
PI3X_REV = 'bb1deea4d7423de5b30691739cb451a3f57dc1d5'
PACKAGE = ('https://codeload.github.com/ShihMengLi/casual_exo2ego/zip/'+REVISION,
           30599796, 'e50cb51dda8ae30cd9dc4fe8341d257f8052626e0b2e4209a6dc9f4d4a8601df')
YOLO = ('https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11m-pose.pt',
        42459307, '29b17eaf3a3117cbea906090dbedf9159f7c6a49db58ec8b99ed2dfde1cf6eb2')
PI_CONFIG = ('https://huggingface.co/yyfz233/Pi3X/resolve/'+PI3X_REV+'/config.json',
             44,'0e7d23382f8dc98b6eb15c546a5cb6bfe0021e290d43d72adb0842d57b031967')
PI_MODEL = ('https://huggingface.co/yyfz233/Pi3X/resolve/'+PI3X_REV+'/model.safetensors',
            5440325620, '69972d6e1c4492cb4d737a84fe940e357087d81c52f5c9b7c160b49c1f41669a')
EGO = ('https://huggingface.co/MLShih/casual_exo2ego/resolve/9d7559ad2d4602970e6461a432d93b2cce56b49b/weights/ego_adapter.safetensors',
       894737808, 'bab72c9f26c8a3f2b7e10e06b33805283cbfd71716851ce2cddf5fdecb1c410b')
DMD = ('https://huggingface.co/drbaph/MiniMax-H3-Turbo-Lora-ComfyUI/resolve/bb2bc497cbaca89dadd0bcf1856eed4f8275be20/experimental/minimax_h3_dmd_ref2va_8step_turbo_pruned.safetensors',
       2285989092, '693f41129785f31a820d32100b698cdcc42182c27c291f37f47d1ca5f38f5c20')
WHEELS = (
    ('av', 'av-19.0.2-cp312-abi3-win_amd64.whl', 'https://files.pythonhosted.org/packages/32/5a/743a83666ded197df8b9957e2800bef9a39d52b23be2ca211bbd14b5fb22/av-19.0.2-cp312-abi3-win_amd64.whl', 28150949, '3ce5a1d7b916d13c16ac58f1756f0fee4af2d53f02bc1403e18550b50d375a22'),
    ('colorama', 'colorama-0.4.6-py2.py3-none-any.whl', 'https://files.pythonhosted.org/packages/d1/d6/3965ed04c63042e047cb6a3e6ed1a63a35087b6a609aa3a15ed8ac56c221/colorama-0.4.6-py2.py3-none-any.whl', 25335, '4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6'),
    ('diffusers', 'diffusers-0.29.1-py3-none-any.whl', 'https://files.pythonhosted.org/packages/d6/c5/d610361c3fcc51ef093748cc4fa85730d53375a1ac3fd8919810dd443451/diffusers-0.29.1-py3-none-any.whl', 2230815, '3fd5b13a6582bc5118827bf4f3f73beddd2ae071f13200aef0c78d82357c1557'),
    ('huggingface_hub', 'huggingface_hub-0.36.0-py3-none-any.whl', 'https://files.pythonhosted.org/packages/cb/bd/1a875e0d592d447cbc02805fd3fe0f497714d6a2583f59d14fa9ebad96eb/huggingface_hub-0.36.0-py3-none-any.whl', 566094, '7bcc9ad17d5b3f07b57c78e79d527102d08313caa278a641993acddcb894548d'),
    ('loguru', 'loguru-0.7.3-py3-none-any.whl', 'https://files.pythonhosted.org/packages/0c/29/0348de65b8cc732daa3e33e67806420b2ae89bdce2b04af740289c5c6c8c/loguru-0.7.3-py3-none-any.whl', 61595, '31a33c10c8e1e10422bfd431aeb5d351c7cf7fa671e3c4df004162264b28220c'),
    ('transformers', 'transformers-4.57.3-py3-none-any.whl', 'https://files.pythonhosted.org/packages/6a/6b/2f416568b3c4c91c96e5a365d164f8a4a4a88030aa8ab4644181fdadce97/transformers-4.57.3-py3-none-any.whl', 11993463, 'c77d353a4851b1880191603d36acb313411d3577f6e2897814f333841f7003f4'),
    ('voluptuous', 'voluptuous-0.15.2-py3-none-any.whl', 'https://files.pythonhosted.org/packages/db/a8/8f9cc6749331186e6a513bfe3745454f81d25f6e34c6024f88f80c71ed28/voluptuous-0.15.2-py3-none-any.whl', 31349, '016348bc7788a9af9520b1764ebd4de0df41fe2138ebe9e06fa036bf86a65566'),
    ('win32_setctime', 'win32_setctime-1.2.0-py3-none-any.whl', 'https://files.pythonhosted.org/packages/e1/07/c6fe3ad3e685340704d314d765b7912993bcb8dc198f0e7a89382d37974b/win32_setctime-1.2.0-py3-none-any.whl', 4083, '95d644c4e708aba81dc3704a116d8cbc974d70b3bdb8be1d150e36be6e9d1390'),
)
TERMS = (
    ('Casual Exo2Ego', 'https://github.com/ShihMengLi/casual_exo2ego/tree/'+REVISION),
    ('Pi3X · CC BY-NC 4.0','https://huggingface.co/yyfz233/Pi3X'),
    ('MiniMax H3','https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE'),
    ('Ego LoRA','https://huggingface.co/MLShih/casual_exo2ego'),
    ('Ultralytics · AGPL-3.0','https://github.com/ultralytics/ultralytics/blob/main/LICENSE'),
)
