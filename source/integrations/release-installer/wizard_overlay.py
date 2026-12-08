"""Build the small wizard update for the original, immutable Lite 1.164 parts."""
import hashlib
import json
import re
from pathlib import Path
import zipfile

BASE = {
    'BUILD.json': '711760a549f0cd8b572a598cea8dade7ebff0bb94e50cd6b129be822e97b2dd7',
    'bundle-manifest.json': 'a60ae1290d8e6b3e27190497fbd0d03515eb965496904cc6d9346406474ceaa4',
}
FILES = ['studio/' + name + '.py' for name in (
    'engine', 'gguf_catalog', 'settings', 'service', 'progress', 'refmods', 'computer_check', 'cuda_check', 'cuda_recovery', 'cuda_runtime', 'local_writer',
    'download_network', 'download_ranges', 'download_files', 'model_downloads',
    'prism_runtime', 'rtx_download', 'setup_runtime_packages', 'writer_catalog', 'writer_downloads', 'writer_setup',
    'agent_console', 'agent_film', 'agent_wait', 'agent_notifications', 'agent_generation_review', 'project_clone',
    'setup_automatic', 'setup_welcome', 'lora_downloads', 'http', 'discovery', 'patch_installer', 'desktop_shortcut', 'auto_update', 'update_startup', 'update_restart', 'update_apply_helper')] + [
        'MiniMax Studio.exe', 'frontend/theme-init.js', 'frontend/studio-themes.js', 'frontend/theme-unified.css',
        'frontend/flowers-design.js', 'frontend/studio-shell.js', 'frontend/local-writer.js', 'frontend/lora-library.js',
        'engine_bootstrap.py', 'frontend/studio-progress.js', 'frontend/studio-shell.css',
        'frontend/model-sources.js', 'VERSION', 'DISTRIBUTION_VERSION', 'ПЕРВЫЙ ЗАПУСК.txt', 'app.py', 'agent.py', 'frontend/h3-models.js', 'frontend/setup-wizard.js', 'frontend/setup-guided.css', 'frontend/setup-cat.png',
        'integrations/openclaw/minimax-studio/SKILL.md', 'integrations/openclaw/minimax-studio/RUNTIME_GUIDE.md', 'frontend/API_CONTRACT.md', 'frontend/index.html', 'frontend/app.js', 'frontend/workspace-controls.css']


# First-party motion import runtime, including the scoped FBX reader and its licenses.
FILES += [
    'studio/motion_config.py', 'studio/motion_free_workspace.py', 'studio/motion_install.py',
    'studio/motion_workspace.py', 'studio/motion_import.py',
    'studio/motion/README.md', 'studio/motion/generic_pose_worker.py', 'studio/motion/library.py',
    'studio/motion/video_take.py', 'studio/motion/mocap_convert.py',
    'studio/motion/mocap_kimodo_bootstrap.py', 'studio/motion/mocap_retarget.py', 'studio/motion/mocap_timing.py',
    'frontend/motion.html', 'frontend/motion.js', 'frontend/motion-free.js', 'frontend/motion-story.js',
    'frontend/motion-import.js',
    'studio/motion/three_vendor/fbx_extract.mjs', 'studio/motion/three_vendor/NODE-LICENSE',
    'studio/motion/three_vendor/NOTICE.md', 'studio/motion/three_vendor/node.exe',
    'studio/motion/three_vendor/node_modules/three/LICENSE',
    'studio/motion/three_vendor/node_modules/three/package.json',
    'studio/motion/three_vendor/node_modules/three/build/three.core.js',
    'studio/motion/three_vendor/node_modules/three/build/three.module.js',
    'studio/motion/three_vendor/node_modules/three/examples/jsm/curves/NURBSCurve.js',
    'studio/motion/three_vendor/node_modules/three/examples/jsm/curves/NURBSUtils.js',
    'studio/motion/three_vendor/node_modules/three/examples/jsm/libs/fflate.module.js',
    'studio/motion/three_vendor/node_modules/three/examples/jsm/loaders/FBXLoader.js',
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def build(base, output, source_commit=None):
    if source_commit is not None and (not isinstance(source_commit, str) or not re.fullmatch(r'[0-9a-fA-F]{40}', source_commit)):
        raise ValueError('source_commit must be a full 40-character hexadecimal Git commit')
    source = Path(__file__).resolve().parents[2]
    old = {name: (Path(base) / name).read_bytes() for name in BASE}
    if {n: sha(b) for n, b in old.items()} != BASE:
        raise ValueError('Expected original Lite 1.164 metadata')
    manifest = json.loads(old['bundle-manifest.json'])
    info = json.loads(old['BUILD.json'])
    if source_commit is not None:
        info['base_source_commit'] = info.get('source_commit')
        info['source_commit'] = source_commit.lower()
    rows = {r['path']: r for r in manifest['files']}
    original = dict(BASE)
    payload = {}
    for name in FILES:
        data = ((source / 'runtime/build' if name == 'MiniMax Studio.exe' else source) / name).read_bytes()
        original[name] = rows.get(name, {}).get('sha256', '-')
        rows[name] = dict(path=name, bytes=len(data), sha256=sha(data))
        info['local_overlay_sha256'][name] = sha(data)
        payload[name] = data
    manifest['files'] = list(rows.values())
    info['setup_profile'] = 'parallel-standard'
    info['required_runtime_packages'] = info.pop('optional_runtime_packages', [])
    info.update(files_in_manifest=len(rows), files_verified=len(rows),
                bytes=sum(r['bytes'] for r in rows.values()), version='1.175', distribution_version='1.175', wizard_update='1.175.0', guided_setup=True,
                updated=list(dict.fromkeys(info['updated'] + FILES)))
    payload['bundle-manifest.json'] = encode(manifest)
    payload['BUILD.json'] = encode(info)
    for version in ('1.164.3', '1.164.4', '1.164.5', '1.166', '1.167', '1.168', '1.169', '1.170', '1.171', '1.172', '1.173', '1.174'):
        prior = json.loads(Path(__file__).with_name('wizard-' + version + '.json').read_bytes())
        for name, digest in prior.items():
            if name in original:
                original[name] += ',' + digest
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('index', ''.join(f'{n} {original[n]} {sha(b)}\n' for n, b in payload.items()))
        for name, data in payload.items():
            archive.writestr(name, data)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base')
    parser.add_argument('output')
    parser.add_argument('--source-commit', default=None, help='Exact 40-character Git commit of this release')
    args = parser.parse_args()
    build(args.base, args.output, source_commit=args.source_commit)
