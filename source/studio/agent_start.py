"""Read-only, offline entry point. Never starts Studio or executes client code."""
import json
from pathlib import Path
from .storage import uid

WELCOME = ('Start with studio_start({}) even if Studio is closed. Choose NEW TypeScript SDK '
           'for scripts or CLASSIC MCP/CLI for direct calls. Both use the same Studio. '
           'Use the returned examples and contracts without inspecting source files. ')
START_TOOL = {'name': 'studio_start', 'description': WELCOME,
              'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False}}


def start(root):
    root = Path(root).resolve()
    entry = root / 'integrations/studio-sdk/index.mjs'
    version = root / 'VERSION'
    image = {'path': 'C:/Videos/frame.png', 'frame_fit': 'crop', 'seconds': 10, 'aspect_ratio': '16:9',
             'resolution_mp': 0.6, 'steps': 8, 'face_refine': True,
             'prompt': 'The subject waves once. The camera holds still.', 'prepare_only': True}
    rid = uid()
    example = {'action': 'render_from_image', 'request_id': rid, 'payload': image}
    sdk = {'name': 'NEW • TypeScript SDK', 'choose_when': 'Node.js available to the agent. One script can prepare, render, wait and review.',
           'installed': entry.is_file(), 'entry': str(entry), 'guide': str(entry.with_name('README.md')),
           'launch': ['node', str(entry.with_name('image.mts')), 'image.json'],
           'runtime': 'Node.js 24 for image.mts or Node.js 18+ for the .mjs example. Use the classic route if unavailable.',
           'image_json': {'requestId': rid, **image},
           'methods': ['start()', 'open()', 'promptTemplate(mode)', 'promptCheck(input)', 'renderFromImage(input)', 'runPrepared(next_action)',
                       'waitForJob(jobId)', 'film.prepare(options)', 'film.run(options)', 'submit(plan, options)'],
           'example_mjs': ('import {createStudio,createCliTransport} from '+json.dumps(entry.as_uri())+';\n'
                           'const studio = createStudio(createCliTransport());\n'
                           'await studio.open();\n'
                           'const result = await studio.renderFromImage('+json.dumps({'requestId': rid, **image})+');\n'
                           'console.log(result);')}
    classic = {'name': 'CLASSIC • MCP / JSON CLI', 'choose_when': 'Direct tools, no Node.js required.',
               'cli': [str(root/'runtime/python/python.exe'), '-B', str(root/'agent.py')],
               'steps': ['studio_open {}', 'studio_do with the example JSON (CLI: studio_do --input request.json --summary)'],
               'example': {'tool': 'studio_do', 'arguments': example},
               'job': {'tool': 'studio_read', 'arguments': {'kind': 'job', 'job_id': 'JOB_ID', 'wait': True, 'summary': True}}}
    return {'schema': 'studio.start.v1', 'version': version.read_text('utf-8-sig').strip() if version.is_file() else None,
            'choose_one': [sdk, classic],
            'access': 'Read-only guide. For commands the user enables local control in Settings → Agents. Do not edit settings files.',
            'next': 'Choose one route. Open Studio only for an authorized task. Replace the sample path, prompt and settings. '
                    'Show MP, steps and aspect first. Ask only for missing choices. prepare_only creates a draft without rendering. '
                    'Run that draft with studio.runPrepared(result.next_action) or studio_do with next_action. '
                    'For one-call generation use prepare_only:false from the outset.',
            'help': {'sdk': 'Use the entry path for imports, not as an executable. Run the launch command with image_json saved as UTF-8. Never paste a script into MCP.',
                     'check': 'studio_prompt_check({mode:"i2va",seconds:10,prompt:"..."}) or pass project_id and scene_index for exact inputs.',
                     'templates': 'studio_catalog(topic="prompt",name="t2va|i2va|l2va|fl2va|ref2va|audio")',
                     'actions': 'studio_catalog(topic="action",name="render_from_image")',
                     'workflow': 'studio_catalog(topic="workflow")'},
            'retry': 'Keep request_id (SDK requestId) and all arguments after a lost reply. Use a fresh ID for a different request.',
            'language': 'Contracts and diagnostic codes are English. Use code and structured fields for recovery. Studio user errors are Russian.'}
