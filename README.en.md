<div align="center">

<a name="start"></a>

<img src="docs/images/studio-cover-en.jpg" width="100%" alt="MiniMax Studio Lite. Make films on your GPU without graphs, subgraphs, nodes or complex workflows.">

Turn a photo into a film on your own NVIDIA GPU. Describe the story, plan scenes with the built-in writer and generate video with sound. Keep the same character across shots or change just a few seconds of existing footage.

[![Download for Windows](https://img.shields.io/badge/Download%20for%20Windows-146b55?style=for-the-badge&logo=github&logoColor=white)](https://github.com/Dr-Beck/minimax-studio-lite/releases/latest/download/MiniMax-Studio-Setup.exe)

[Examples](#examples) · [POV](#pov) · [Video editor](#editor) · [Features](#features) · [Installation](#installation) · [Русский](README.md)

[![Release](https://img.shields.io/github/v/release/Dr-Beck/minimax-studio-lite?display_name=release)](https://github.com/Dr-Beck/minimax-studio-lite/releases/latest) [![AGPL-3.0](https://img.shields.io/github/license/Dr-Beck/minimax-studio-lite)](LICENSE) [![Stars](https://img.shields.io/github/stars/Dr-Beck/minimax-studio-lite?style=flat)](https://github.com/Dr-Beck/minimax-studio-lite/stargazers) [![EXE downloads](https://img.shields.io/github/downloads/Dr-Beck/minimax-studio-lite/v1.164/MiniMax-Studio-Setup.exe?label=Setup&style=flat)](https://github.com/Dr-Beck/minimax-studio-lite/releases/latest)

<a name="examples"></a>

## Keep your character recognisable in wide shots

In the opening frames, her face is just 29 pixels tall. Watch her eyes and smile as she runs closer. The built-in Face Refiner uses your reference photo to refine the face in an existing take.

<img src="docs/images/face-refiner-en.gif" width="912" alt="Full frame, original face and refined face at the same magnification">

*One MiniMax H3 take. Original frame on the left, original face in the middle, Face Refiner on the right.*

<a name="pov"></a>

## Parkour through the athlete’s eyes

Watch the athlete’s hands as he vaults over the red block. The left panel shows the original side view. Studio generated the first-person view on the right from that same clip.

<img src="docs/images/pov-en.gif" width="800" alt="Left, an athlete runs up to a red block and vaults over it. Right, his hands reach out and the block passes beneath him.">

In the **AI video editor**, click **POV mode — through their eyes** next to **Add ending**. Pick a section and a person. Studio saves the new angle as a separate video with the original sound. Use the side-by-side view to compare both shots.

*MiniMax H3 and [Casual Exo2Ego](https://github.com/ShihMengLi/casual_exo2ego) estimate the viewpoint from the athlete’s movement. Details outside the original frame are generated and may differ from the actual scene.*

## Give your character your own choreography

Drop a motion file into Kimodo, choose your character and camera angle, and let MiniMax H3 film the scene. You can direct a whole dance without describing every step in a prompt.

<img src="docs/images/motion-import-en.gif" width="768" alt="The Kimodo mannequin on the left performs an imported FBX dance. The woman in the MiniMax H3 video on the right follows the turn and arm movements.">

*Left — [the imported samba](https://github.com/mrdoob/three.js/blob/dev/examples/models/fbx/Samba%20Dancing.fbx) in Kimodo. Right — video generated with MiniMax H3. Individual steps and turns can vary between takes.*

[How to import a motion file](docs/GUIDE.en.md#kimodo)

Import FBX, BVH or Kimodo NPZ motion, pick a section, and adjust the pose before filming. Support for third-party rigs is experimental.

## Direct movement with Kimodo

<img src="docs/images/kimodo.gif" width="896" alt="A Kimodo motion preview on the left and a hiker by a mountain lake performing that motion in MiniMax H3 on the right.">

*Left — motion in Kimodo. The video on the right was generated with MiniMax H3. Open this example in Studio.*

Independent project · Powered by [MiniMax H3](MiniMax-H3-Community-LICENSE.txt)

</div>

<a name="editor"></a>

## Love the whole video except for three seconds? Reshoot those three seconds.

Select the moment, describe the change, and compare takes. Studio puts your chosen take back into the full video. You can keep the original dialogue and sound.

<img src="docs/images/coat-en.gif" width="736" alt="Change the runner’s coat from teal to red in MiniMax Studio">

*We asked the editor to turn the runner’s coat red. The original is on the left and the MiniMax H3 edit is on the right. We kept the original audio.*

Suppose you want to change what the hiker is wearing. Attach a photo of the jacket and describe the change.

> Replace the yellow jacket with the blue windbreaker in the photo. When the person raises their arms, the sleeves should move with them. Preserve the face, gestures, mountains in the background and camera movement. Keep the original audio.

![Studio AI video editor: the source video and time selection on the left, and the edit description, references and audio settings on the right.](docs/images/editor-en.png)

*Example video generated with MiniMax H3.*

You keep the original. Studio matches the frame size and assembles the full edit.

1. **Drop in the source.** Use a short vertical clip or a long horizontal recording in a supported format. You can also start with a finished film.
2. **Show where the edit belongs.** Set the start and end on the timeline. Move boundaries one frame at a time if needed. For a local edit, also mark the region in the frame.
3. **Describe the result in your own words.** A photograph is optional; add one when a particular object, appearance or material matters. The writer can help prepare an H3 description.
4. **Choose the sound.** Keep the original speech and ambience or generate new audio for the selected passage.
5. **Create and compare versions.** Studio prepares frames for the model, automatically upscales the insert with RTX when needed, and puts it back into the video. If you like the result, continue editing from that version.

### Things to try

| Task | Example request |
| --- | --- |
| Replace an object using a photograph | “Replace the mug in the person's hand with the glass in the reference. Preserve the grip and finger movements.” |
| Change the surroundings | “Evening snow falls outside the window instead of the daytime city. Keep the interior and the person's reflection in the glass.” |
| Fix an imperfect generation | “As the person turns, keep the face the same as at the beginning. Preserve the camera movement.” |
| Add an action | “When the actor opens the box, a single blue butterfly flies out.” |
| Extend a scene | Select **«Добавить начало»** (Add beginning) or **«Добавить конец»** (Add ending) and describe what happens before or after the recording. |

**15 seconds is the length of one edit.** The source itself can be an hour long. For example, change eight seconds in the middle of a presentation and receive the complete recording with that replacement. For several changes, use **«Продолжить с этой версии»** (Continue from this version). Processing depends on the file format, computer resources and available disk space. If RTX is unavailable, Studio uses ordinary scaling and reports this below the result. Watch the result to check the accuracy of the generated replacement.

[Step-by-step editor guide: regions, audio and versions](docs/GUIDE.en.md#editor)

[↑ Back to top](#start)

<a name="long-video"></a>

## Make longer films one scene at a time

**Ask an agent to make a 5–10 minute film while you get on with other things.** Here is an example request for a local or cloud agent with access to Studio.

> Make a five-minute story about a paper boat's journey. Start with my photo. The boat travels from a courtyard, through a park and on to a river. At sunset it passes under a bridge. Change the camera angle, preserve the direction of travel and do not repeat events that have already happened. Keep the sounds of water and the city, with no music. Check the joins and the ending. If necessary, regenerate up to two unsuccessful parts once each. Assemble the film and tell me where to watch it.

| Stage | What happens |
| --- | --- |
| Concept | The writer creates an overall story for the requested duration. Supply a first frame, specify a desired ending or start with text. |
| Duration planning | Studio calculates the number and duration of the parts. The writer prepares an individual H3 prompt for each part, taking the overall script into account. |
| Generation | Studio generates the parts in sequence. By default Extender passes the last 22 frames of the previous part to continue the motion. Repeated frames do not make the film longer. |
| Review when requested | An agent with access to frames can check joins, spot a changed character or repeated action, refine a prompt and request another take. The agent needs audio access to review sound. |
| Finished film | Studio assembles the parts. The full video is available on the **«Фильм»** (Film) tab; individual takes remain in the project. |

You can also work with Studio alone. In **«Видео»** (Video), choose **«Всего видео»** (Total video), set **300** or **600** seconds and start creation. If you only have a first frame, leave the last frame empty. If both are provided, they apply to the beginning and end of the entire film.

You can plan up to **14 minutes** in one run. After that, use **«Продолжить фильм»** (Continue film). Checking joins is especially useful for long stories. The model can change details even when previous frames are passed along. Generation time depends on the GPU, resolution, step count and repeat takes.

[How to make a long film, review it and fix an individual take](docs/GUIDE.en.md#long-video)

[↑ Back to top](#start)

<a name="features"></a>

## What else can you make in Studio?

[Longer films](#long-video) · [First video](#first-video) · [Models](#models) · [Writer](#writer) · [Agent control](#agents)

| Task | How it works |
| --- | --- |
| Create a scene from a description | Specify the action, camera movement, dialogue and sound. Add images, audio and video as references if desired. |
| Bring a photo to life | Provide a first frame. Add a last frame if the ending matters. Extend the beginning or end of source video to continue it. |
| Assemble a long video | Set the total duration. Studio prepares parts, passes the last 22 frames for continuation and assembles the film. A final guide applies to the end of the entire video. Check joins, especially when the description changes location. |
| Keep a character consistent | Create a character card with reference materials and use it in different scenes. |
| Compare LoRAs | Choose models, a shared seed and test descriptions. Ten LoRAs in one test produce ten videos. Choose the result visually. |
| Set motion | Open the **Kimodo** example, compare the preview with the video, and install the components if you want to create your own motion. |
| Improve a result | Face enhancement, automatic color correction, **RTX ×2** upscaling and **RIFE** motion smoothing are available. Availability depends on the selected mode and hardware. |

### Record a line or create sound

On **«Аудио»** (Audio), enter a phrase or describe an effect, such as footsteps in snow. You can provide a sound sample. The finished result is saved as a separate WAV for editing.

![Creating speech and sound effects in Studio's light theme](docs/images/audio-en.png)

[↑ Back to top](#start)

⭐ If Studio helped you make a video, give the project a star on GitHub so more creators can find it.

<a name="first-video"></a>

## Your first video

1. Open **MiniMax Studio.exe**. On first launch, connect or download the video models.
2. Write your own prompt or connect a writer. Try Qwen 9B for a simple scene or Qwen 27B with vision for more complex scenes.
3. On **«Видео»** (Video), create a project and describe one action. For a trial, a few seconds, **0.3 MP**, and the standard accelerated profile are enough.

   > A red paper boat floats in a puddle. The camera slowly lowers toward the water. Soft rain can be heard.

4. Start video creation. You can compare takes within the scene. The complete assembled video opens on **«Фильм»** (Film).

[↑ Back to top](#start)

<a name="models"></a>

## Which models should I choose?

New installations use INT8 by default. You can change the model before generating.

| Component | What to choose | Source |
| --- | --- | --- |
| Description and reference generation | [H3 Ref2VA Pruned INT8](https://huggingface.co/Comfy-Org/MiniMax-H3) | The wizard connects local weights or downloads them |
| First and last frame, video beginning and end | [H3 FL2VA Pruned INT8](https://huggingface.co/Comfy-Org/MiniMax-H3) | Same |
| Text encoder for both H3 models | **Qwen3-VL 32B NVFP4 AWQ**, 14.61 GiB | Selected by default and downloaded with FL and REF if missing |
| Acceleration and video/audio encoding | Two standard Turbo LoRAs, INT8 video VAE and audio VAE | Setup wizard |
| Local writer for complex scenes | [Unsloth Qwen3.8 27B · MTP](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF) with a vision encoder | Available in setup and the writer catalog |
| Lighter writer for simple scenes | [Bartowski Qwen3.5 9B · Q4_K_M · MTP](https://huggingface.co/bartowski/Qwen_Qwen3.5-9B-GGUF) | Available in setup, 7.1 GB including the vision encoder |

The recommended set uses a four-bit **encoder** with eight-bit **video models**. If you select H3 INT4 video models to save memory, start with a short description and one simple action.

[Exact filenames, sizes, vision encoders, and test results](docs/GUIDE.en.md#models)

[↑ Back to top](#start)

<a name="writer"></a>

## Writer and memory

Setup first looks for GGUF models in common folders and checks for available servers. Pick a writer it finds, add your own folder, download Bartowski 9B or Unsloth 27B with MTP, or write your own prompts.

- **Built-in GGUF model.** In **«Авто»** (Auto) mode, Studio first tries CUDA with MTP patches and falls back to official llama.cpp if startup fails. Supported Bonsai weights use PrismML. If a recognized model lacks its vision encoder, Studio offers to download it.
- **Your own server.** Start LM Studio, vLLM or a compatible server with an image-capable model and click **«Поиск серверов»** (Find servers).
- **Cloud API.** For frame analysis, check the recipient and permission to send images. Text requests are available without that permission.
- Studio fits the built-in writer’s context to available GPU memory and retries if memory runs short. Auto mode keeps at least 16,384 tokens. Cards with less than 16 GB of VRAM default to a 4-bit KV cache. Cards with 16 GB or more use 8-bit. You can set the device, context and cache manually in writer settings.

[↑ Back to top](#start)

<a name="agents"></a>

## OpenClaw and the built-in MCP server

Call `studio_start {}` through MCP or run `agent.py studio_start` with Studio’s Python. Choose the [new TypeScript SDK](source/integrations/studio-sdk/README.md) for a script or [classic MCP/CLI](docs/AGENTS.en.md) for direct actions. The offline guide includes both examples.

Copy the [short agent instructions](docs/AGENT_START.en.txt). They also work with 1.173. Available commands depend on the installed Studio version.

**Prepare another cut with one command.** Ask your agent for a separate project with the same scenes, prompts and characters. The supplied instructions tell the agent to agree on framing, resolution and steps before rendering. The console shows scene settings, waits for a job and suggests the next command through final assembly. [OpenClaw, MCP and command-line examples](docs/AGENTS.en.md).

**Studio includes a control interface for an AI agent.** An agent can open a project, supply materials, start work, monitor progress and retrieve the result. You can open the same project in the regular interface at any time.

- **OpenClaw.** Studio includes instructions for the agent. In an already configured OpenClaw installation, send an ordinary message to request work, provided the agent can run commands on the computer hosting Studio.
- **MCP.** The server is included. Enable control under **«Настройки → Агенты»** (Settings → Agents), click **«Копировать MCP»** (Copy MCP) and add the configuration to your client. The tool catalog describes the available operations and parameters.
- **Cloud agent.** Use a cloud model in a client with local access to the control interface. You do not need to expose Studio's port to the internet. Decide in advance which frames and audio may be sent for review.

The writer prepares text for generation. Autonomous review and retakes require a connected agent with suitable capabilities and an explicit assignment. For a fully local workflow, choose local writer and agent models.

[Connecting, commands, reviewing takes and managing jobs](docs/AGENTS.en.md)

[↑ Back to top](#start)

<a name="connect"></a>

## Connect an agent

Under **«Настройки → Агенты»** (Settings → Agents), allow local control and copy the configuration for your client. An agent can open Studio, inspect available modes, create a project, assign references, start generation and wait for the file.

| Tool | Purpose |
| --- | --- |
| `studio_open` | Connect to Studio or open it |
| `studio_catalog` | Get available actions, recipes and parameters |
| `studio_read` | Check a project, inputs, progress and results |
| `studio_do` | Perform the selected action |
| `studio_close` | End work with the Studio instance |

The [agent guide](docs/AGENTS.en.md) has examples of requests, event monitoring and cancellation. The [user guide](docs/GUIDE.en.md) explains modes and settings. If you encounter an error, start with [troubleshooting](TESTING.en.md).

<a name="installation"></a>

## Download and install MiniMax Studio for Windows

Windows x64 · NVIDIA RTX · Allow about 110 GB of free space including models · [Studio 1.177](https://github.com/Dr-Beck/minimax-studio-lite/releases/tag/v1.164)

**Update 1.177.** If Studio is already installed, close it and start it again with internet access and automatic updates enabled. Your projects and models stay in place. For a new installation, use the existing 1.175 installer. Studio will fetch the signed 1.177 update at launch.

**Kimodo.** Clearing project data now keeps your Kimodo folder and motion import settings. If you lost the connection after clearing data in an earlier version, select your existing Kimodo installation once in the Kimodo tab.

First setup requires internet access. Before installing, check the [requirements](docs/GUIDE.en.md#requirements) and the [MiniMax H3 terms](MiniMax-H3-Community-LICENSE.txt). The H3 license has regional restrictions.

<details><summary>MiniMax H3 terms and regional restrictions</summary>

**Before using H3.** This is an independent application supporting MiniMax H3. MiniMax does not publish this build. The demo video was generated with MiniMax H3. Model weights download separately. The H3 community license excludes the EU, UK, Republic of Korea and US. Check your authorization to use the model and share outputs wherever they will be accessible. The restrictions also cover previously installed models. [Full terms and acceptable use policy](MiniMax-H3-Community-LICENSE.txt) · [Report misuse](https://github.com/Dr-Beck/minimax-studio-lite/issues/new).

Setup asks you to read and accept the terms. If running from source or without the installer, open H3 terms in Studio. Acceptance stays local. Share the clean installer so each recipient can review the terms independently.

</details>

1. Download **[MiniMax-Studio-Setup.exe](https://github.com/Dr-Beck/minimax-studio-lite/releases/latest/download/MiniMax-Studio-Setup.exe)** from the official release and run it.

   **Seeing “Windows protected your PC”?** The installer is currently unsigned. If SmartScreen only reports an unrecognized app, select **More info**. Check the filename and [verify the checksum](docs/GUIDE.en.md#windows-smartscreen). If you trust this release, choose **Run anyway**. Stop if the checksum differs, security software detects a threat, or the file is quarantined. Keep Windows protection enabled.

2. Review the terms and select **Choose drive**. In **This PC**, choose a drive or folder. Confirm the destination and select **Install**. Setup downloads and verifies the selected package. You can minimize the window.
3. Select **Launch Studio**. Next time, use the desktop or Start menu shortcut.
4. While the components install, choose where to get the video models. Studio skips this step if it already has all the files.
   - **Choose ComfyUI folder**. Select your ComfyUI or `models` folder. Studio uses matching files in place and downloads only what is missing.
   - **Download FL and REF**. The button shows the download size. The full set totals 63.62 GB and includes FL and REF INT8, a text encoder, video and audio VAEs and two Turbo LoRAs.
5. Setup first looks for GGUF models in common folders and checks for available servers. Pick a writer it finds, add your own folder, download Bartowski 9B or Unsloth 27B with MTP, or write your own prompts. A green check by the engine means Studio found the FL and REF files.
6. Once the engine and video models are ready, select **Open Studio**.

**[Make your first video](#first-video)** · [Choose models](#models) · [Full guide](docs/GUIDE.en.md)

**Already using Studio?** From 1.167 onward, Studio checks for updates on launch and installs missed fixes in one go. Your projects and models stay in place.

**If an older version stays on “downloaded”**, close Studio and run the latest installer above. Choose **Update Studio** for your existing folder. If needed, select the folder containing MiniMax Studio.exe. This keeps the installed runtime and models.

<details><summary>Setup details, updates and troubleshooting</summary>

If setup is unfinished, the wizard opens again next time. Kawaii is the default theme.

**Interface language** is selected from Windows. Change it in the setup wizard or under **Settings → Appearance → Language**. Save any edits before reloading. Your prompts, dialogue and projects stay in their original language.

You can enter an idea in English. The writer still drafts the editable screenplay and scene titles in Russian. The generation prompt is in English. Switching the interface language leaves existing projects and dialogue intact.

If you already have all parts of the selected package, place them beside the installer. Setup extracts them automatically.

**The updated installer downloads up to 16 blocks at once.** To resume, reopen the EXE and press **Enter**. If you started with an earlier installer, close it, download the updated EXE and select your original folder once if prompted.

You can hide the wizard and follow progress in Studio. If you close Studio, setup resumes the next time you open it. If you selected **Pause**, choose **Resume** when ready.

Studio automatically installs the video and writer engines, face enhancement, [RTX Video](https://github.com/Merserk/dlss5-visual-enhancer/releases/tag/v7.0), Maxine and the Realism People LoRA. Studio downloads alternative INT4 video models, the INT8 encoder and the FP16 video VAE only when you select them in settings and apply the changes.

Use INT8 for everyday work. INT4 suits only very simple clips. You can enable Realism People for individual scenes.

| If you are… | What to do |
| --- | --- |
| First installation | [Download the installer](https://github.com/Dr-Beck/minimax-studio-lite/releases/latest/download/MiniMax-Studio-Setup.exe) |
| Future updates | Patches will be published separately in [Studio releases](https://github.com/Dr-Beck/minimax-studio-lite/releases). |
| Already using models with ComfyUI | **Choose ComfyUI folder**. Select your ComfyUI or `models` folder. Studio uses matching files in place and downloads only what is missing. |

Studio checks for updates on launch. If an update arrives while you work, Studio prepares it in the background. Finish your work or select Install in the header. See **Settings → Version and update**.

The **Source code** and **Code → Download ZIP** links contain this repository's contents. The application is under **Releases → Assets**.

</details>

[Guide](docs/GUIDE.en.md) · [Help](TESTING.md) · [Make your first video](#first-video)

Independent project · [Studio source](source/README-RU.md) · [AGPL-3.0](LICENSE) · [Third-party notices](licenses/THIRD-PARTY-NOTICES.md)

Powered by MiniMax H3 · [H3](MiniMax-H3-Community-LICENSE.txt) · [NVIDIA RTX Video SDK](licenses/NVIDIA_RTX_Video_SDK_License.pdf) · [Issues](https://github.com/Dr-Beck/minimax-studio-lite/issues/new)

[↑ Back to top](#start)
