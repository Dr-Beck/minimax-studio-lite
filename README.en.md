<div align="center">

# MiniMax Studio Lite

**Change footage with words. Create entire films on your own GPU.**

Long-form video with continuation · Description-based editing · Speech and sound · Kimodo · OpenClaw and MCP

Windows x64 · NVIDIA RTX · MiniMax H3 · Version 1.164

[Русская версия](README.md)

**[Download Studio 1.164](https://github.com/Dr-Beck/minimax-studio-lite/releases/tag/v1.164)** · [Getting started](docs/GUIDE.en.md) · [MCP and API control](docs/AGENTS.en.md) · [Help](TESTING.en.md)

<img src="docs/images/kimodo.gif" width="896" alt="A Kimodo motion preview on the left and a hiker by a mountain lake performing that motion in MiniMax H3 on the right.">

*The motion is set up in Kimodo on the left; the MiniMax H3 result is shown on the right. You can open this example in Studio.*

</div>

**Interface language** is selected from Windows. Change it in the setup wizard or under **Settings → Appearance → Language**. Save any edits before reloading. Your prompts, dialogue and projects stay in their original language.

You can enter an idea in English. In 1.164 the writer still drafts the editable screenplay and scene titles in Russian. The generation prompt is in English. Switching the interface language leaves existing projects and dialogue intact.

**MiniMax Studio** turns an idea, a photograph or a short clip into a film with sound. Work by hand, let Studio handle the process from script to assembly, or ask your AI agent to make the film. Video generation runs locally on an NVIDIA RTX GPU.

[AI video editor](#editor) · [Long films](#long-video) · [OpenClaw and MCP](#agents) · [Models](#models) · [Installation](#installation) · [Features](#features) · [Guide](docs/GUIDE.en.md)

<a id="editor"></a>

## AI video editor · change any moment in a finished video

Imagine you have filmed a mountain trip. You like the video, but want to change the person's clothing in one scene. Open the whole video, select the relevant seconds and describe what should happen.

> Replace the yellow jacket with the blue windbreaker in the photo. When the person raises their arms, the sleeves should move with them. Preserve the face, gestures, mountains in the background and camera movement. Keep the original audio.

![Studio AI video editor: the source video and time selection on the left, and the edit description, references and audio settings on the right.](docs/images/editor-en.png)

**The result is the full video with the selected passage changed.** You keep the original. There is no need to cut the video in advance, adjust its resolution by hand, build a ComfyUI workflow or join clips in another editor.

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

<a id="long-video"></a>

## “Infinite video” with continuation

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

<a id="agents"></a>

## OpenClaw and the built-in MCP server

**Studio includes a control interface for an AI agent.** An agent can open a project, supply materials, start work, monitor progress and retrieve the result. You can open the same project in the regular interface at any time.

- **OpenClaw.** Studio includes instructions for the agent. In an already configured OpenClaw installation, send an ordinary message to request work, provided the agent can run commands on the computer hosting Studio.
- **MCP.** The server is included. Enable control under **«Настройки → Агенты»** (Settings → Agents), click **«Копировать MCP»** (Copy MCP) and add the configuration to your client. The tool catalog describes the available operations and parameters.
- **Cloud agent.** Use a cloud model in a client with local access to the control interface. You do not need to expose Studio's port to the internet. Decide in advance which frames and audio may be sent for review.

The writer prepares text for generation. Autonomous review and retakes require a connected agent with suitable capabilities and an explicit assignment. For a fully local workflow, choose local writer and agent models.

[Connecting, commands, reviewing takes and managing jobs](docs/AGENTS.en.md)

<a id="installation"></a>

## Installation

**Lite** includes the application, its own ComfyUI environment, Python, both standard Turbo LoRAs, INT8 video VAE, audio VAE, **RTX ×2** upscaler and **RIFE** motion smoothing. Connect large models from disk or download them in the wizard. You do not need Git or a ComfyUI graph to install it.

A new machine needs around 11 GB for the installer and its parts. The standard download of two H3 INT8 models and the text encoder adds around 58 GB. If you already have these models, point the wizard to their folder.

Before downloading, check the [requirements](docs/GUIDE.en.md#requirements) and the [MiniMax H3 terms](MiniMax-H3-Community-LICENSE.txt), including territorial restrictions.

| If you are… | What to do |
| --- | --- |
| Installing for the first time | In the [release assets](https://github.com/Dr-Beck/minimax-studio-lite/releases/tag/v1.164), download **MiniMax-Studio-Setup.exe**, **manifest.json** and all six **lite.zip.part0001–0006** parts into one folder. Keep the instructions, license and NOTICE as well. Run the installer; it checks and joins the parts. |
| Future updates | Patches will be published separately in [Studio releases](https://github.com/Dr-Beck/minimax-studio-lite/releases). |
| Already using models with ComfyUI | Select your ComfyUI, Portable or models folder in the wizard. Review the files found and connect the folder. Studio shows what is missing. |

After installation, Studio checks for new releases. The header shows download percentage and speed; the patch is installed at the next launch. Disable updates under **«Настройки → Версия и обновление»** (Settings → Version and update). If GitHub requires sign-in, download the patch through your browser.

The **Source code** and **Code → Download ZIP** links contain this repository's contents. The application is under **Releases → Assets**.

<a id="models"></a>

## Which models should I choose?

**For your first launch, select the recommended INT8 set in the wizard.** Studio has been practically tested with this combination for reference-guided and keyframe-guided generation. For long and complex scenes, we recommend **Qwen 27B** with image support as the writer. You do not need to find the files manually using the links.

| Component | What to choose | Source |
| --- | --- | --- |
| Description and reference generation | [H3 Ref2VA Pruned INT8](https://huggingface.co/Comfy-Org/MiniMax-H3) | The wizard connects local weights or downloads them |
| First and last frame, video beginning and end | [H3 FL2VA Pruned INT8](https://huggingface.co/Comfy-Org/MiniMax-H3) | Same |
| Text encoder for both H3 models | **Qwen3-VL 32B NVFP4 AWQ**, 14.61 GiB | Selected by default and downloaded with the basic set if missing |
| Acceleration and video/audio encoding | Two standard Turbo LoRAs, INT8 video VAE and audio VAE | Already included in Lite |
| Local writer for complex scenes | [Unsloth Qwen3.8 27B](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF) with a vision encoder | Installed separately from the writer catalog |
| Lighter writer for simple scenes | [Unsloth Qwen3.5 9B](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF) or [Heretic build](https://huggingface.co/llmfan46/Qwen3.5-9B-Ultra-Uncensored-Heretic-GGUF) | Installed separately from the writer catalog |

The recommended set uses a four-bit **encoder** with eight-bit **video models**. If you select H3 INT4 video models to save memory, start with a short description and one simple action.

[Exact filenames, sizes, vision encoders, Heretic variants and test results](docs/GUIDE.en.md#models)

## Your first video

1. Open **MiniMax Studio.exe**. The wizard offers to connect models. For a first installation, the recommended **INT8** set is a good starting point.
2. Choose a writer. For complex scenes we recommend **Qwen 27B** with image support. For simple descriptions, start with **9B**. If you want to write the H3 prompt yourself, use manual input.
3. On **«Видео»** (Video), create a project and describe one action. For a trial, a few seconds, **0.3 MP**, and the standard accelerated profile are enough.

   > A red paper boat floats in a puddle. The camera slowly lowers toward the water. Soft rain can be heard.

4. Start video creation. You can compare takes within the scene. The complete assembled video opens on **«Фильм»** (Film).

<a id="features"></a>

## Features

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

## Writer and memory

- **Built-in GGUF model.** In **«Авто»** (Auto) mode, Studio first tries CUDA with MTP patches and falls back to official llama.cpp if startup fails. Supported Bonsai weights use PrismML. If a recognized model lacks its vision encoder, Studio offers to download it.
- **Your own server.** Start LM Studio, vLLM or a compatible server with an image-capable model and click **«Поиск серверов»** (Find servers).
- **Cloud API.** For frame analysis, check the recipient and permission to send images. Text requests are available without that permission.
- **Low VRAM.** The built-in writer offers a four-bit KV cache; the default is eight-bit. This is separate from H3 video model quantization.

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

---

Powered by MiniMax H3 · [Model license](MiniMax-H3-Community-LICENSE.txt) · [NOTICE](NOTICE) · [Report an issue](https://github.com/Dr-Beck/minimax-studio-lite/issues/new)
