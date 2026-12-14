# Using MiniMax Studio as an agent

[Русский](AGENTS.md) · **English**

Call **`studio_start {}`** through MCP or run **`runtime\python\python.exe -B agent.py studio_start`** from the installation directory. The guide works with Studio closed. Choose one route.

- **New TypeScript SDK** for a full sequence in one script. `choose_one[0]` includes the installed module path, a JavaScript example and a Node.js 24 command.
- **Classic MCP/CLI** for individual calls without Node.js. `choose_one[1]` includes a ready request and an example for waiting on a job.

To animate an image, replace the example path and settings. After the user agrees to the settings, `prepare_only: false` queues the render directly. The default example uses `true` to create a draft. Submit its `next_action` to run it. After a lost reply repeat the original request unchanged with the same ID.

Get H3 templates with `studio_catalog {"topic":"prompt","name":"i2va"}`. Modes include `t2va`, `ref2va`, `i2va`, `fl2va`, `l2va` and `audio`. After attaching media, use the exact `prompt_template` from `studio_read(kind="inputs")`. Check the draft via `studio_prompt_check` with `project_id` and `scene_index`. Checking never edits the project.

If the installed version lacks `studio_start`, use `studio_catalog {"topic":"quick"}` to discover available calls.

This guide helps an agent operate an installed copy of Studio at the user's request. Obtain the capabilities and exact fields of the installed version from its live catalog, which reflects the models available and the state of the application. For an overview see the [README](../README.en.md); for user instructions see the [user guide](GUIDE.en.md).

Copy the [short agent instructions](AGENT_START.en.txt). They also work with 1.173. Available commands depend on the installed Studio version.

## Motion import in 1.175

Read `motion_config`. If setup is needed and `import_ready` is false, use `motion_install` with `mode="import"` and wait for readiness. In a separate scene call `motion_import` with the revision, scene index and an absolute `local_path` on the Studio host. Preserve existing work before replacing motion.

Read `motion`. For `needs_selection`, choose a take with `motion_import_select`. Use `motion_import_range` to select a different interval from the saved source. Check the preview and character before calling `motion_video`. Use `motion_render` to rebuild the preview. [Interface guide](GUIDE.en.md#kimodo).

## Film shortcuts in 1.175

Start with `studio_catalog {"topic":"quick"}` for the most common calls. If you have several installations, use the command in **Settings → Agents** in the intended copy. Check its path and version with `agent.py --config`. Use `--root "path to Studio"` to select an installation explicitly. Each copy has its own projects and access setting.

### Agree on framing and quality before rendering

Before the first video generation, confirm **aspect ratio, resolution in megapixels and sampling steps**. This also applies to copies, retakes, continuations, edits and automated film runs. Check the current scene profiles in the project summary and use `prepare` when needed. Resolve automatic steps to an actual number. A model preset alone does not establish the user's choice.

Show the current settings, ask one short question covering the missing choices and wait for the reply. Suggest 16:9 for landscape and 9:16 for Shorts. Other ratios are available. For edits, clarify whether to keep the source framing when that is unclear.

- A **0.6 MP, 4-step** render is a draft.
- For higher quality suggest **8 steps**, for example **1 MP at 8 steps**. Start recommendations at **0.6 MP**. Use less when the user specifically chooses it.
- Explain any model-specific requirements. More steps take time and quality also depends on the model.

For example, if a landscape project is being adapted for Shorts, ask the following.

> The project is currently 16:9. Shall I switch to vertical 9:16 for Shorts? Would you like a draft at 0.6 MP and 4 steps, a higher-quality pass at 1 MP and 8 steps, or other settings?

Apply choices already supplied without asking again. Save them via `update` or when cloning and verify the effective settings before launch. One agreement covers the film while those settings stay the same. Group scenes with different profiles in one question. Confirm any unrequested changes before proceeding. A runnable `next_action` does not imply consent.

### Make another version of a film

Open a video project and select **Create copy**, or send the following to `studio_do`. Substitute the source project ID and current revision. The title, aspect ratio and quality settings are optional. Omit any setting to preserve it.

```json
{
  "action": "project_clone",
  "request_id": "new-cut-001",
  "project_id": "SOURCE_ID",
  "payload": {"revision":12,"title":"Second cut","aspect_ratio":"16:9","resolution_mp":1.0,"steps":8}
}
```

The new project has its own ID, plan, scenes, prompts, inputs and RefMod assignments. The source keeps its takes, exports and running jobs. You can leave it running.

If the user explicitly asked the agent to remake the **whole film**, add an `authorize` object to the same payload. Replace this example with the actual total duration and the user's exact instruction.

```json
{"authorize":{"target_seconds":60,"user_instruction":"Remake the entire one-minute film at 1 MP and 8 steps and assemble it."}}
```

Studio approves the copied plan and issues fresh permission for that scope. Cloning starts no render. Continue with the **new** project ID. Check inputs and prompt readiness. When `next_action` contains `action`, pass the object to `studio_do`. When it contains `tool`, invoke that tool with its `arguments`. If a response was lost, repeat the identical request with the original ID.

### Check settings and wait for results

To change an existing project, set the aspect ratio and MP at project level and the steps on each target scene. Here is an example for two scenes. Verify the target project first.

```json
{"action":"update","request_id":"quality-001","project_id":"ID","summary":true,"payload":{"revision":3,"aspect_ratio":"9:16","resolution_mp":1.0,"scenes":[{"index":0,"steps":8},{"index":1,"steps":8}]}}
```

Check dimensions and steps in `generation_review`. A framing change or an earlier take selection can require another prompt check. Inspect `inputs`. To confirm unchanged text after checking it, send `{"index":1,"confirm_prompt":true}` inside `scenes` in the next `update`. You can omit the prompt text.

| Task | Call |
| --- | --- |
| Understand megapixels and steps | `studio_catalog {"topic":"generation"}` |
| Inspect planned scene profiles without full prompts | `studio_read {"kind":"project","project_id":"ID","summary":true}` |
| See eligible takes and the next film action | `studio_read {"kind":"film","project_id":"ID","summary":true}` |
| Wait for a job in one call | `studio_read {"kind":"job","job_id":"ID","wait":true,"timeout":600,"summary":true}` |

For a compact action result in MCP or HTTP, set `summary:true` beside `action`. For a single CLI response use `agent.py studio_do --input run.json --wait --timeout 600 --summary`. To wait for an existing job use `studio_read --input job.json` with the same flags and `{"kind":"job","job_id":"ID"}`. A timeout ends the wait only. If `timed_out=true`, keep following the same job. Use `--watch` for intermediate events.

`resolution_mp` targets a frame area. Aspect ratio and the model grid determine the dimensions. `steps` controls sampling iterations. Base Ref2VA defaults to six and also accepts eight directly. Other profiles vary. Neither setting requires rewriting the prompt. More pixels usually require more memory and additional steps take time. Judge quality from the video. The summary lists scenes and prompt readiness in `plan_scenes` and settings in `generation_review.scenes`. In the full response compare `planned_scene_configs` with the completed take's `render_spec.generation_profile`.

Pass a specific `take_id` from `eligible_takes` to `film_select` or omit it for the current attempt. After the last selection, `next_action` supplies the full `film_export` call. If prompted to inspect `inputs`, check the scene against its current materials, revise it if needed and confirm the prompt via `update`. Wait for assembly and read `result`.

**Stopping.** `film_stop` revokes permission for further work. A running render continues. If the user also asked to interrupt it, verify the owned job ID, execute the suggested `cancel_if_requested` and check the terminal status.

### Fill five matching scenes from files

For an existing film use `project_clone`. For a new five-scene project, put three UTF-8 text files beside `template.json`. Use a complete prompt for the selected mode in `prompt.txt`. Supply the current IDs, revision and scene description.

```json
{
  "request": {"action":"update","request_id":"plan-001","project_id":"ID","payload":{"revision":2}},
  "text_files": {"plan":"plan.txt","story_bible":"story.txt"},
  "repeat_scenes": {"count":5,"scene":{"duration":12,"description":"One continuous shot","confirm_prompt":true},"prompt_file":"prompt.txt"}
}
```

Run `agent.py studio_do --template template.json --summary`. The client resolves files relative to the template and sends one ordinary `update`. For different prompts pass individual `scenes` entries using `--input file.json` or stdin with `--input -`.

## Connecting

1. The user opens Studio and enables **Настройки → Агенты → Разрешить управление агентам** (Settings → Agents → Allow agent control). Access is disabled until the user does this. Do not enable it yourself.
2. In the same section, the user obtains the MCP client configuration or OpenClaw instructions. The configuration points to `runtime/python/python.exe` and `agent.py` in that particular installation. Use it as provided.
3. For a request to create or edit, call `studio_open {}`. It connects to a running Studio or starts a background instance if access was previously enabled. Wait for `ready` or `already_open`. Starting Studio does not resume previous jobs.
4. Start with `studio_catalog {}`, then read the relevant recipe and each action's contract. `studio_read {"kind":"status"}` reports current jobs and Studio's state.

The control interface accepts local connections only. The supplied Studio client handles connection and authorization data. Do not disclose these in reports, prompts, or shared configuration. Do not guess a port or alter network settings to connect.

After finishing, save the result. `studio_close {}` closes only an idle instance started by the agent. It refuses to close an instance with active jobs or a user's desktop window. Read `studio_read(kind=status)` to identify the mode.

## OpenClaw and MCP: what is included

Studio includes a ready-to-use OpenClaw skill at `integrations/openclaw/minimax-studio/SKILL.md`, the adjacent `RUNTIME_GUIDE.md`, and the local control client `agent.py`. OpenClaw itself is installed and configured separately. Installing Studio does not automatically install OpenClaw or connect it to your account. OpenClaw can operate Studio through an MCP client or a local command execution tool, if available in your agent installation.

For the first connection, open Studio → **Настройки → Агенты** (Settings → Agents) and enable **Разрешить управление агентам** (Allow agent control). Under **Подключить OpenClaw или другого агента** (Connect OpenClaw or another agent), there are two actions:

- **Копировать инструкцию** (Copy instructions) provides ready-to-use text for OpenClaw, including the path to the supplied skill and the control command for this specific Studio installation. Give that text to your agent and ask it to read the specified `SKILL.md`. If the skill was copied to a separate OpenClaw skills folder, still obtain the current `agent.py` path from Studio's settings.
- **Копировать MCP** (Copy MCP) provides stdio configuration for an MCP-capable client. Add it using that client's normal configuration procedure, and restart the client or refresh its tool list if needed. The procedure depends on the client. The configuration contains `mcpServers`, `command`, and `args`; Studio provides the actual installation paths.

Connecting does not download models or start video generation. The control client runs on the same computer as Studio. An agent on another device needs access to that local installation and a way to run the client there; a copy of the instructions alone is insufficient. Do not copy `runtime/agent-connection.json`: it contains internal authorization data.

To check the connection, ask the agent to call `studio_open {}`, then `studio_catalog {}` and `studio_read {"kind":"status"}`. If agent control is disabled, the user enables it in Studio. If the catalog is unavailable, check the configuration and the paths to `agent.py` and the Python belonging to that installation. Enabling access does not itself authorize starting jobs. Once explicitly instructed, the agent carries out the agreed scope without requesting confirmation for every scene.

## MCP, command line, and HTTP

MCP uses stdio. In the client configuration use the `command` and `args` provided by Studio. The server starts with `agent.py --mcp`. The available tools are `studio_open`, `studio_catalog`, `studio_read`, `studio_do`, and `studio_close`. MCP returns `structuredContent`. Job notifications arrive as `notifications/message` if the client supports them.

If only command execution is available, use the bundled Python from the installation root:

```powershell
.\runtime\python\python.exe -B .\agent.py --config
.\runtime\python\python.exe -B .\agent.py studio_catalog
```

`--config` prints the paths and MCP configuration for this installation. To pass arguments, save UTF-8 JSON in a file and provide `--input PATH`. `--input -` reads JSON from stdin. Pass user text as JSON. An arguments file for requesting an action description looks like this:

```json
{"topic":"action","name":"render"}
```

Then run `agent.py studio_catalog --input <path-to-json>` with the Python above. `--watch` before the tool name waits for events from the returned `job_id`, for example `agent.py --watch studio_do --input <path-to-json>`. If no `job_id` is returned, waiting does not start.

The local HTTP control contract uses `POST /api/agent/call`, with the tool name and arguments in the body, for example `{"name":"studio_read","arguments":{"kind":"status"}}`. The supplied CLI and MCP client perform local authorization and validate the connection address automatically. Events use `GET /api/agent/events`. The Studio address and ComfyUI engine address are different.

## Catalog and reads

The table gives MCP tool arguments and CLI JSON examples.

| Tool | Arguments | Result |
| --- | --- | --- |
| `studio_catalog` | `{}` | General catalog of recipes and actions. |
| `studio_catalog` | `{"topic":"recipe","name":"reference_video"}` | Reference-based workflow. |
| `studio_catalog` | `{"topic":"action","name":"render"}` | Fields and meaning of a specific action. |
| `studio_catalog` | `{"topic":"hardware"}` | Available hardware and installed models. |
| `studio_catalog` | `{"topic":"program"}` | Installed program reference. |
| `studio_read` | `{"kind":"projects"}` | Projects and their identifiers. |
| `studio_read` | `{"kind":"project","project_id":"PROJECT_ID"}` | Project, scenes, and current `revision`. |
| `studio_read` | `{"kind":"inputs","project_id":"PROJECT_ID","scene_index":0}` | Actual roles, labels, and parameters of scene materials. |
| `studio_read` | `{"kind":"job","job_id":"JOB_ID"}` | State, progress, and result of a specific job. |
| `studio_read` | `{"kind":"request","request_id":"REQUEST_ID"}` | State of a submitted action after a lost response. |
| `studio_read` | `{"kind":"result","project_id":"PROJECT_ID","take_id":"TAKE_ID"}` | Details and location of a completed result. |

`studio_read` reads information; it does not itself watch the video or listen to its audio. Reusable materials are available through `input_library`, `reference_library`, and `audio_library`. Characters and adapters are available through `refmods` and `loras`. Confirm the available `kind` values, recipes, and actions in the current catalog and tool schemas.

## Changes and execution

`studio_do` accepts `{action, request_id, project_id?, payload}`. For each new action create a unique `request_id` of at most 64 letters, digits, and hyphens. Use the latest returned `revision`. On conflict, read the project summary and inspect what changed. The values below are examples. Obtain identifiers and revisions from your installation's responses.

Example: create a project. The Russian sample title and idea mean “Example” and “A woman walks through a garden.”

```json
{"action":"create","request_id":"create-001","payload":{"recipe":"reference_video","title":"Пример","idea":"Девушка идёт по саду","scene_count":1,"scene_duration":8}}
```

Example: assign a local file with a role. Replace `1` with the revision in the creation response; replace the Russian path placeholder with the actual image path. The example description means “The woman's appearance.”

```json
{"action":"import_media","request_id":"media-001","project_id":"PROJECT_ID","payload":{"revision":1,"path":"<путь-к-изображению>","purpose":"reference","description":"Внешность девушки"}}
```

After import, read the project and `inputs` again. The revision and Picture/Video/Audio numbers may have changed. Preserve the user's roles. For a first frame use the corresponding mode and `first_frame` purpose. Check the fields for `update`, `prepare`, `run`, `render`, `reroll`, `export`, and other operations with `studio_catalog(topic=action,name=...)`.

For one reference-based clip:

1. Create the project and assign the image using the calls above. Read `inputs` and verify the image's role and actual label.
2. Write the plan and scene description. Compose the complete H3 prompt using the current `inputs` and `studio_catalog` topic `prompt`, name `ref2va`. Call `studio_do` with action `update`, the latest `revision`, a `plan`, and a `scenes` array. Each changed scene needs `index`, `description`, and `prompt`.
3. Approve the completed script with `approve_plan`, passing `project_id`, a new `request_id`, and a `payload` containing the current `revision`. Approving a plan does not accept a generated take.
4. Call `prepare` with the same `project_id`, a new `request_id`, and a `payload` containing the current `revision` and `scene_index`. Check returned `inputs`, the exact `prompt`, `effective_config`, and `render_started`. Preparation returns `prepared_id` and does not start rendering.
5. If preparation matches the request and the user has authorized generation, call `run` with the same `project_id`, a new `request_id`, and a `payload` containing the returned `prepared_id`. Wait for the result using `job_id`.

Example `prepare` arguments for `studio_do`. Replace `revision` with the current value:

```json
{"action":"prepare","request_id":"prepare-001","project_id":"PROJECT_ID","payload":{"revision":3,"scene_index":0}}
```

Example execution using the `prepared_id` returned by preparation:

```json
{"action":"run","request_id":"run-001","project_id":"PROJECT_ID","payload":{"prepared_id":"PREPARED_ID"}}
```

In ordinary agent work, the agent writes the plan and exact H3 prompt. `render` and `reroll` do not invoke the built-in writer. `prepare` checks parameters without rendering and returns `prepared_id`; `run` queues the prepared request. Alternatively, `render` takes a finished prompt and returns a `job_id`. Starting the engine separately before rendering is not required. Use the standard models, steps, and selected GPU unless the task requires otherwise.

The user can select OpenRouter for Studio's built-in writer features in settings. The model list refreshes when the dialog opens and periodically while it remains open. Provider changes and permission to send images remain under the user's control. For an explicit refresh the local interface uses `POST /api/openrouter/models`. The response includes only models with confirmed text input and output. `vision` indicates confirmed image input. An empty list may reflect the key's settings and restrictions. Fetching the list does not start generation.

`continuous_video` creates a continuous video of a specified total duration. Read its contract before calling it; Studio prepares and assembles its parts. Use `director_start`, the self-directed mode with visual checks and retries, only when the user explicitly requests it and within the requested limits. Its selection is not human acceptance. This mode does not assess audio.

## Example: a continuous one-minute video

Here and below, JSON blocks are **MCP tool arguments**, not PowerShell commands. For CLI use, save the object as UTF-8 JSON and call the same tool with `--input`. Obtain `PROJECT_ID`, `JOB_ID`, `REVISION`, and similar values from Studio's responses. The example revisions are illustrative: read the current revision before each change. Every new action needs a unique `request_id`.

The user has requested a one-minute continuous video from a first frame. First read `studio_catalog` for the `continuous_video` recipe and the `create`, `import_media`, and `continuous_video` actions. Create a project with an idea. The Russian sample describes a ball flying over a meadow, with the action progressing without repeating completed events:

```json
{"action":"create","request_id":"film-create-001","payload":{"recipe":"keyframes","title":"Непрерывный ролик","idea":"Шар летит над лугом; действие развивается без повторения уже завершённых событий","scene_count":1,"scene_duration":10}}
```

Take the `project_id` from the response, then read the project and its `revision`. Import the user's chosen first frame, replacing the Russian placeholder with the **actual** file path on the Studio computer:

```json
{"action":"import_media","request_id":"film-first-001","project_id":"PROJECT_ID","payload":{"revision":1,"scene_index":0,"path":"ПУТЬ_К_ФАЙЛУ","purpose":"first_frame"}}
```

For a final frame, use `purpose: "last_frame"` in scene 0. It applies to the end of the entire video and is optional. Read the project again and call `studio_read {"kind":"inputs","project_id":"PROJECT_ID","scene_index":0}`. Check actual roles and consistency of the materials, then start with the new revision:

```json
{"action":"continuous_video","request_id":"film-start-001","project_id":"PROJECT_ID","payload":{"revision":2,"total_duration":60}}
```

This action uses Studio's built-in writer, splits the video into parts, generates continuations, and assembles the film. In new projects, `guides` is the default method for passing 22 frames; select `pin` explicitly using `context_method` if requested. The continuation model also follows the prompt, so passing frames alone does not guarantee consistent characters or action. Keep the returned `job_id` and follow it. After an interruption, inspect the state; the contract supports `resume:true` with the previous duration and current revision. Do not start a new job while the outcome of the old one is unknown.

This automatic chain selects technically completed parts without artistic review. Open and assess the assembled result if the user requested a quality check. If you have viewing tools, check the beginning and end of each part, transitions, continuity of objects and events, speech, and other important sounds. Do not claim quality is confirmed merely because the job says `completed` or a file exists. If the agent cannot open the video or listen to audio, say so explicitly.

## A complete film with take review and correction

There are two additional workflows. For either, first read the relevant recipes and exact schemas in the live catalog.

**Studio plans and visually checks the film.** If the user explicitly asked the built-in writer to inspect and, where necessary, reshoot parts, use the `director_film` recipe and `director_start` action. For example, after creating the project and assigning materials:

```json
{"action":"director_start","request_id":"director-001","project_id":"PROJECT_ID","payload":{"revision":3,"confirmed":true,"target_seconds":60,"max_attempts":2}}
```

`confirmed:true` represents permission already given by the user. In this example `max_attempts` limits the number of attempts; do not expand it without a reason. Save the returned `job_id`, wait for completion, and read the result and any available reports. The built-in check assesses the image, not audio. Its selection is not user acceptance.

**An external agent writes and checks the scenes.** When asked to make the whole film, create a project with the requested total duration, write a complete plan and a prompt for each scene, save them with `update`, and approve the plan with `approve_plan`. Read the project and `inputs` before each change. After approving the plan, authorize the scope with the user's exact instruction. The Russian example instruction means “Create and assemble the complete one-minute video.”

```json
{"action":"film_authorize","request_id":"film-authorize-001","project_id":"PROJECT_ID","payload":{"revision":4,"target_seconds":60,"user_instruction":"Создай и собери минутный ролик целиком"}}
```

Take `authorization_id` from the response. `studio_read {"kind":"film","project_id":"PROJECT_ID"}` shows the chain's state and next action. For each scene in order, starting at index 0, launch using the current revision:

```json
{"action":"film_run","request_id":"film-run-001","project_id":"PROJECT_ID","payload":{"revision":5,"authorization_id":"AUTHORIZATION_ID","scene_index":0}}
```

Wait for `job_id` and read `studio_read {"kind":"job","job_id":"JOB_ID"}`. Once completed, read the project and finished take with `studio_read {"kind":"result","project_id":"PROJECT_ID","take_id":"TAKE_ID"}`. Inspect the actual file using the tools available to you. After successful completion, select the take for this chain:

```json
{"action":"film_select","request_id":"film-select-001","project_id":"PROJECT_ID","payload":{"revision":6,"authorization_id":"AUTHORIZATION_ID","scene_index":0}}
```

Repeat the `inputs` read, prompt preparation, execution, and selection for the remaining scenes. Then assemble the film without generating again:

```json
{"action":"film_export","request_id":"film-export-001","project_id":"PROJECT_ID","payload":{"revision":7,"authorization_id":"AUTHORIZATION_ID"}}
```

Wait for the export job and obtain the actual final output from `studio_read` and film state. `film_select` records the agent's selection for assembly; it does not mark the take as accepted by the user. For manual acceptance, call `accept` only after explicit user approval.

**If a take fails.** Preserve the previous take and the user's exact feedback. Read `project`, `inputs`, the prompt, and available `user_feedback`; prepare a corrected prompt that incorporates the feedback and save the relevant scene with `update`. Then `render` launches a new take with the specified prompt. `reroll` changes the seed but keeps the same prompt and does not by itself fix a substantive mistake. For an Extender boundary, `review` can prepare a boundary preview without another generation. For quantitative checks on a completed take, `analyze` starts a CPU analysis of `all`, `audio`, `frames`, or `brightness`: wait for the job and read `analysis_path`. It does not replace watching and listening.

When replacing an already selected part of a chain, read the `film_revise` contract: the action preserves old takes and exports, selects a completed replacement, and specifies how far subsequent scenes must be reshot; it does not itself start generation. To correct a specific interval of an existing video, use the editor recipe and `prepare` with `kind:"edit"`, leaving the original video unchanged. If the request concerns only the image, preserve the original audio.

## Events, waiting, and cancellation

After receiving a `job_id`, follow that job through MCP notifications or CLI `--watch`. The local stream `GET /api/agent/events?job_id=JOB_ID` sends a snapshot first, followed by job events. The supplied client handles its authorization. If notifications are unavailable, read `studio_read(kind=job)` approximately every 10–20 seconds. Do not treat the absence of another event as proof that the job is stuck. After a terminal state, read the job and, for the result, `studio_read(kind=result)`.

Cancellation applies to a known job owned by the agent. Example `studio_do` arguments:

```json
{"action":"cancel","request_id":"cancel-001","payload":{"job_id":"JOB_ID"}}
```

Wait until the job's state confirms cancellation. After a transport error, inspect `request`, `job`, and `status`. You may repeat the same call with the same `request_id` and identical arguments. If the outcome is unknown, first determine the existing job's state. A revision conflict means the project changed: read it again before a new action.

## Preservation and quality

- Preserve source files, user projects, settings, completed takes, and accepted takes. A new variant must remain a separate result. Do not delete projects or materials without a direct request.
- For visual edits, preserve the original audio. Speech recognition checks do not authorize removing, muting, or replacing a voice. For an explicitly requested audio edit, limit it to the specified interval and keep the original.
- Before working with materials, verify `inputs`, roles, and format. After completion, check the actual result path. A technical `completed` status does not establish artistic quality, accurate movement, or voice preservation.
- Missing files, disabled access, unsupported models, and busy resources are reported with a specific error. Do not bypass them by changing models, truncating duration, or restarting someone else's job. Use current Studio recipes and guidance for available options.
- For an explicitly requested direct ComfyUI workflow, open `studio_catalog {"topic":"program"}` and the installed nodes' live schemas. A direct graph has its own jobs and does not automatically create a Studio project or finished Studio edit.
