# MiniMax Studio Lite Guide

[Русская версия](GUIDE.md) · [Home](../README.en.md) · [Agent guide](AGENTS.en.md)

MiniMax Studio creates video and sound on your computer with MiniMax H3. You can prepare a script, add references, generate several variants and assemble scenes into a film. This guide covers installation and the main workflows. Studio 1.164 supports English and Russian. Setup follows the Windows display language and defaults to English outside Russian Windows. You can override it in the first-run wizard or under **Settings → Appearance → Language**. Save your edits, then use the switch button to reload. Some technical diagnostics retain their source language. The Russian labels in this guide also help users of older builds.

You can enter an idea in English. The writer still drafts the editable screenplay and scene titles in Russian. The generation prompt is in English. Switching the interface language leaves existing projects and dialogue intact.

<a id="requirements"></a>

**Security notice.** On one test computer Malwarebytes quarantined the `MiniMax Studio.exe` launcher in versions 1.172, 1.173 and 1.174. A separate Microsoft Defender scan of the 1.174 launcher, installer and update package found no threats. The reason for the different results is undetermined. If you receive a security alert, stop, keep protection enabled and leave the file in quarantine.

## Requirements

- Windows x64, a compatible NVIDIA GPU and an installed driver. Available resolutions, models and generation lengths depend on VRAM and system RAM.
**Update 1.177.** If Studio is already installed, close it and start it again with internet access and automatic updates enabled. Your projects and models stay in place. For a new installation, use the existing 1.175 installer. Studio will fetch the signed 1.177 update at launch.

**Kimodo.** Clearing project data now keeps your Kimodo folder and motion import settings. If you lost the connection after clearing data in an earlier version, select your existing Kimodo installation once in the Kimodo tab.

Tabs open while their data loads. During setup, Studio prepares a local Python cache in the background so the engine starts faster. It took about 100 MB on our test system. Studio checks the cache after updates and replaces changed files. If you start the engine immediately, preparation may still be in progress.

- **Installer 1.175.** Setup creates desktop and Start menu shortcuts. Download just the EXE. Setup selects a package for your NVIDIA driver. The standard download is 5.26 GB. For earlier drivers, setup downloads 2.69 GB and Studio adds 2.83 GB of CUDA 12.8 libraries on first launch. Both options need about 1.5 GB of shared components. Studio tests computation on the GPU and leaves the Windows driver unchanged. You can immediately point it to existing models or download FL and REF (up to 63.62 GB). Allow about 110 GB of free space for a fresh install.
- Internet access to download the installer, missing models and additional components. Once all required files are present, local generation can work offline. A cloud writer needs a connection when called.

You do not need to install system Python, Git or ComfyUI nodes manually for the bundled engine. MiniMax H3 terms and component information are on the [home page](../README.en.md) and in the release license materials.

## Installation

Download **[MiniMax-Studio-Setup.exe](https://github.com/Dr-Beck/minimax-studio-lite/releases/download/v1.164/MiniMax-Studio-Setup.exe)** from GitHub Releases. Review the terms and choose a drive or folder in **This PC**. To type a path, close the folder picker. Check where setup will create the `MiniMax Studio` folder and select **Install**. For offline installation, place all parts of the matching package from this release beside the EXE. First launch requires internet access for missing components and models.

Setup shows the transfer rate and amount received. An estimated time appears when the speed settles. You can browse tips, copy example prompts or minimize the window.

**The updated installer downloads up to 16 blocks at once.** To resume, reopen the EXE and press **Enter**. If you started with an earlier installer, close it, download the updated EXE and select your original folder once if prompted.

Setup keeps a local bookmark for this release under `%LOCALAPPDATA%\MiniMaxStudio\Setup`. Leave the `.minimax-download-…` directory in the selected folder until installation finishes. **Resume setup** keeps your progress. You can choose another drive or select **Start over** to discard this installation's cached downloads after confirmation. Select **Launch Studio** after extraction.

If one connection slows down, setup can reconnect that block and keep its received bytes. When network adapters change, setup reopens connections. With Wi-Fi and Ethernet available, it can try the cable and return to Wi-Fi if throughput drops. Windows routing, proxies and VPN rules still apply. Servers without byte ranges use a single connection and may require restarting a part. This applies to the Lite setup files. The model wizard runs separately.

### Windows SmartScreen

The installer is unsigned. Check the file you downloaded. If security software reports a threat or quarantines the file, stop installation and keep protection enabled.

If you see “Windows protected your PC”, select **More info**. Windows may show an unknown publisher because the EXE is currently unsigned.

To check the file, open PowerShell in the download folder and run

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\MiniMax-Studio-Setup.exe | Select-Object -ExpandProperty Hash
```

Compare all 64 characters with the EXE entry in `SHA256SUMS.txt` from the same [official release](https://github.com/Dr-Beck/minimax-studio-lite/releases). Letter case does not matter. A match confirms you have the published file.

If the release is active, you trust it and Windows only reports an unrecognized app, you can choose **Run anyway**. Stop if the checksum differs, a threat is detected or the file is quarantined. If the button is unavailable, keep your security settings in place.

## First launch and video models

1. Select **Launch Studio**. For later launches open **MiniMax Studio.exe**.
2. While the components install, choose where to get the video models. Studio skips this step if it already has all the files.
   - **Choose ComfyUI folder**. Select your ComfyUI or `models` folder. Studio uses matching files in place and downloads only what is missing.
   - **Download FL and REF**. The button shows the download size. The full set totals 63.62 GB and includes FL and REF INT8, a text encoder, video and audio VAEs and two Turbo LoRAs.
3. A green check in setup confirms that Studio found the FL and REF files. “Engine running” appears when the engine responds. Other ComfyUI installations are collapsed in settings. They do not need their own copies of these models. Setup first looks for GGUF models in common folders and checks for available servers. Pick a writer it finds, add your own folder, download Bartowski 9B or Unsloth 27B with MTP, or write your own prompts. **Choose later** brings this step back at the next launch. **Write my own prompts** saves your choice and stops the reminder. You can always add a writer from the header. Bartowski Qwen 3.5 9B with MTP takes 7.1 GB and Qwen 3.8 27B (UD-IQ3_S) takes 13.0 GB, including image support. You can also connect your own model or write prompts yourself.
4. Once the engine and video models are ready, select **Open Studio**.

You can hide the wizard and follow progress in Studio. If you close Studio, setup resumes the next time you open it. If you selected **Pause**, choose **Resume** when ready.

**Already installed Studio?** On eligible systems, Studio can recover from a CUDA 13 startup failure by installing CUDA 12.8. Allow about 12 GB for this step. Existing model files are reused. Starting with 1.167, Studio checks for the latest version on launch. One update includes all missed fixes. Your workspace opens automatically after installation. Projects and models stay in place.

**If an older version stays on “downloaded”**, close Studio and run the latest installer above. Choose **Update Studio** for your existing folder. If needed, select the folder containing MiniMax Studio.exe. This keeps the installed runtime and models.

If setup is unfinished, the wizard opens again next time. Kawaii is the default theme.

If the initial Studio download was interrupted, reopen the installer and select the original destination. For a separate clean installation choose an empty folder. Keep existing projects in place.

<a id="models"></a>

## Tested set and model links

Studio automatically installs the video and writer engines, face enhancement, [RTX Video](https://github.com/Merserk/dlss5-visual-enhancer/releases/tag/v7.0), Maxine and the Realism People LoRA. We recommend **Pruned INT8** for video. The seven files are listed below for reference. The wizard connects or downloads them after you choose a source.

### What was tested

In a clean installation of Lite 1.164, the English wizard connected to an existing ComfyUI model library. A local Qwen 27B wrote the script and prepared the H3 prompt. Ref2VA Pruned INT8 with Turbo and the standard INT8 video VAE produced a three-second clip at 736 × 416 in six steps on an RTX 4090. Playback was verified in Studio.

With recommended Ref2VA and FL2VA Pruned INT8 and the standard accelerators, Studio 1.161 produced two three-second videos on an RTX 4090 at 0.3 MP and eight steps. Representative frames were inspected. RIFE and RTX ×2 were tested separately. For 1.163, the package contents, model paths and interface operation were checked. This validates the basic combination. Long-film quality, speed and memory use depend on the scene and hardware.

### Main video models and text encoder

| Hugging Face file | GiB |
| --- | ---: |
| [minimax_h3_ref2va_pruned_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors) | 19,53 |
| [minimax_h3_fl2va_pruned_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors) | 19,53 |
| [qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors) | 14,61 |

These three files occupy about 53.67 GiB on disk, included in the total download above.

**Why four bits?** Qwen3-VL 32B NVFP4 AWQ encodes the description for H3. It is selected by default and is needed even with a cloud writer. The file itself is not included in the Lite installer. One encoder serves both H3 modes.

### Four additional files in the standard set

| Hugging Face file | GiB |
| --- | ---: |
| [minimax_h3_turbo_v4_step600_pruned_comfyui.safetensors](https://huggingface.co/drbaph/MiniMax-H3-Turbo-Lora-ComfyUI/blob/main/minimax_h3_turbo_v4_step600_pruned_comfyui.safetensors) | 0,58 |
| [minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors) | 1,82 |
| [minimax_h3_video_vae_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/vae/minimax_h3_video_vae_int8_convrot.safetensors) | 2,62 |
| [minimax_h3_audio_vae_fp32.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/vae/minimax_h3_audio_vae_fp32.safetensors) | 0,56 |

The first accelerator is intended for the standard Ref2VA profile, the second for FL2VA. Studio chooses them by mode. The list of additional artistic LoRAs may remain empty. For models with built-in acceleration, such as appropriate DaSiWa variants, choose a separate Turbo only as prescribed by the profile. Do not add a second accelerator on top of one already active without a reason.

### Optional H3 models

Studio downloads alternative INT4 video models, the INT8 encoder and the FP16 video VAE only when you select them in settings and apply the changes.

| Hugging Face file | GiB |
| --- | ---: |
| [minimax_h3_ref2va_pruned_int4_convrot.safetensors](https://huggingface.co/Merserk/MiniMax-H3-INT4-ConvRot/blob/3c167bc916cab6cf3b85b9e3769952757ebb2e5d/minimax_h3_ref2va_pruned_int4_convrot.safetensors) | 10,56 |
| [minimax_h3_fl2va_pruned_int4_convrot.safetensors](https://huggingface.co/Merserk/MiniMax-H3-INT4-ConvRot/blob/3c167bc916cab6cf3b85b9e3769952757ebb2e5d/minimax_h3_fl2va_pruned_int4_convrot.safetensors) | 10,56 |
| [qwen3vl_32b_minimax_h3_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/e5eb578a89295337b8ff433a035929ce0279e0b6/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors) | 25,28 |
| [minimax_h3_video_vae_fp16.safetensors](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/vae/minimax_h3_video_vae_fp16.safetensors) | 4,85 |

INT4 saves disk space and can help when memory is limited. Use very simple prompts with these video models. We recommend INT8 for multiple characters, interaction with objects and complex motion. An additional INT8 text encoder and FP16 video VAE can be connected separately if needed.

### Choosing a local writer

Setup recommends writers with MTP. Try Bartowski 9B for simple scenes or Unsloth 27B for more complex stories. Studio keeps your existing choice. Speed gains depend on the model, text and GPU. The expanded progress panel now takes up less space.

MTP lets the model propose several tokens at once. Studio requests this mode when starting a compatible built-in writer. Both llama.cpp builds can run on NVIDIA via CUDA. Writer settings show the active engine and whether Studio could verify the GPU. You can keep using other models.

| Source | GGUF model | Vision encoder for this build | GiB on disk |
| --- | --- | --- | ---: |
| [unsloth](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF) | [Qwen3.8-27B-UD-IQ3_S.gguf](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/blob/main/Qwen3.8-27B-UD-IQ3_S.gguf) | [mmproj-BF16.gguf](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/blob/main/mmproj-BF16.gguf) | 11,21 + 0,87 |
| [HauhauCS](https://huggingface.co/HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF) | [Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-IQ3_M.gguf](https://huggingface.co/HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF/blob/main/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-IQ3_M.gguf) | [mmproj-Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-BF16.gguf](https://huggingface.co/HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF/blob/main/mmproj-Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-BF16.gguf) | 11,91 + 0,87 |
| [bartowski](https://huggingface.co/bartowski/Qwen_Qwen3.5-9B-GGUF) | [Qwen_Qwen3.5-9B-Q4_K_M.gguf](https://huggingface.co/bartowski/Qwen_Qwen3.5-9B-GGUF/blob/main/Qwen_Qwen3.5-9B-Q4_K_M.gguf) | [mmproj-Qwen_Qwen3.5-9B-bf16.gguf](https://huggingface.co/bartowski/Qwen_Qwen3.5-9B-GGUF/blob/main/mmproj-Qwen_Qwen3.5-9B-bf16.gguf) | 5,75 + 0,86 |

The writer's **vision encoder** is usually called `mmproj`. It lets the model inspect photographs and frames. When you select a ready-made pair from the catalog, Studio downloads both files. If the main GGUF is already found and a matching component is known, click **«Докачать энкодер»** (Download encoder). For some models Studio may also offer a compatible engine. For an unfamiliar build, check the author's instructions and select the intended pair. Two files named `mmproj-BF16.gguf` from different models can differ. When installing manually, keep each pair in its own folder.

A cloud writer does not need local GGUF or mmproj files. To let it see frames, select an image-capable model and allow image transfer. The H3 encoder itself remains local.

Before using or distributing weights, read the terms on the relevant author's page and the [H3 license](../MiniMax-H3-Community-LICENSE.txt).

## Writer

A green check in setup confirms that Studio found the FL and REF files. “Engine running” appears when the engine responds. Other ComfyUI installations are collapsed in settings. They do not need their own copies of these models. Setup first looks for GGUF models in common folders and checks for available servers. Pick a writer it finds, add your own folder, download Bartowski 9B or Unsloth 27B with MTP, or write your own prompts. **Choose later** brings this step back at the next launch. **Write my own prompts** saves your choice and stops the reminder. You can always add a writer from the header. Bartowski Qwen 3.5 9B with MTP takes 7.1 GB and Qwen 3.8 27B (UD-IQ3_S) takes 13.0 GB, including image support. You can also connect your own model or write prompts yourself. Studio keeps your existing writer selection. You can change it in settings.

Studio fits the built-in writer’s context to available GPU memory and retries if memory runs short. Auto mode keeps at least 16,384 tokens. Cards with less than 16 GB of VRAM default to a 4-bit KV cache. Cards with 16 GB or more use 8-bit. You can set the device, context and cache manually in writer settings.

Studio remembers the window size and position. Use the arrow on the task panel to collapse it to one line. Progress and the stop button stay visible.

- **Local servers.** Start LM Studio, vLLM or another compatible server, select an image-capable model and click **«Поиск серверов»** (Find servers). If it is not found, expand manual entry and provide the API address and model name. Enter a key only if your server requires one.
- **Built-in server.** Select a GGUF on your computer or download one of the offered models. A compatible vision encoder is needed for images. For recognized models, Studio can offer to download missing components. Built-in server settings offer a KV-cache choice. The four-bit option saves memory and can affect response quality. Compatibility depends on the engine and model.
- **Cloud services.** Choose a provider and configure sign-in or API access. Permission to send images to an external API is configured separately. If disabled, text requests remain available; image or frame analysis requests show a message suggesting that the setting be changed. Recheck permission when changing recipients. Do not send keys or login details with an error report.

  For ChatGPT / Codex, open that writer's settings. Studio retrieves the model list and also shows it in the header. If the header list is still empty, open **«Сценарист»** (Writer) once.

  For OpenRouter, choose **OpenRouter**, enter an API key, wait for the catalog, find a model by name or developer and save settings. Models with confirmed image support are shown separately. The list refreshes automatically while OpenRouter is selected and open; you can refresh it manually too. Search accepts several words in any order, such as `27b qwen`. OpenRouter determines price and availability. Image transfer permission is enabled separately.

  For OpenRouter and Codex, Studio checks the list when the selected writer is opened, then every 15 minutes while its settings are visible. Closing the window, hiding the tab or selecting a different writer stops these checks. During Codex sign-in, Studio separately checks for confirmation. When the writer runs, Studio contacts the chosen service to execute the task.

ChatGPT mode uses the connected account. Local and cloud writers can differ in quality, speed and image support. You can inspect and edit the finished prompt manually.

## Your first video

1. Open **«Видео»** (Video) and create a project.
2. Describe the character, place and action. For a first attempt, choose one short shot with simple movement.
3. Choose format, duration and resolution. A small resolution helps test the idea faster.
4. If needed, add photos, video or audio and specify what to take from each file.
5. Prepare the scene description and prompt, then start video creation. Progress appears in notifications.
6. Watch the result with sound. If needed, refine the description and create another take. Accepted variants are saved.

Do not move models in use or close the engine during generation. Time depends on the model, resolution, duration and GPU.

## Video modes and references

**Description and references.** Describe the scene in text. You can also assign images, video and sound, explaining the role of each input. For example, a photo may define appearance while a video defines movement. Ref2VA uses assigned references when configured accordingly.

**First and last frame.** Supply the beginning and ending images, or just one. Describe the action between them. The first frame defines the start and the last the intended ending. Review the result: motion and exact matching depend on generation.

**Add beginning or end.** Choose the corresponding mode and source material, and describe what should happen in the added portion. Review the join and audio after generation.

For video and audio references, you can select a range. Assignments and descriptions affect the result. Keep originals separately when appropriate and compare the variants.

<a id="long-video"></a>

## A long film, from idea to viewing

### Start without an agent

1. Open **«Видео»** (Video), create a project and choose a writer. Describe the character, place, sequence of events and ending. Specify what should stay consistent, how the camera may move and what sound is needed.
2. If you have a starting photograph, choose **«Первый и последний кадр»** (First and last frame) and add it to the first field. The second may remain empty. For a specific ending, add an image there for the end of the whole film. For text or general references, choose **«По описанию и референсам»** (Description and references).
3. Under **«Как задать длительность»** (How to set duration), change **«На сцену»** (Per scene) to **«Всего видео»** (Total video). Enter seconds. The 15-second limit applies to one generation.
4. For a first run, try 30 seconds at 0.3 MP. Check the character, motion and sound, then set the full duration. If the trial works as an opening, you can continue it.
5. Click **«Создать видео»** (Create video). Keep the computer on, leave Studio open and do not put the system to sleep. A cloud writer needs internet access. Leave enough disk space for takes, intermediate data and the final video.
6. After assembly, **«Фильм»** (Film) opens. Watch and save the complete result there; its parts are available in the scenes. If you open an old project and see only short takes, switch to **«Фильм»**.

### How many parts?

| Desired duration | Field value | Parts in initial plan |
| --- | ---: | ---: |
| 30 seconds | 30 | 3 |
| 1 minute | 60 | 5 |
| 5 minutes | 300 | 22 |
| 10 minutes | 600 | 43 |
| 14 minutes | 840 | 60 |

A part occupies a position on the timeline; a take is one generated variant of that part. For example, Studio plans 22 parts for five minutes, while the number of takes increases if parts are regenerated. In continuous mode, some generation time carries motion forward, so the calculation is not simply duration divided by 15. To estimate runtime, measure a few parts with your settings and allow for processing and assembly.

**Continuing beyond the initial plan.** One plan holds 60 parts. Open the finished film and use **«Продолжить фильм»** (Continue film) for the next section. Build the story as each part becomes ready. Practical limits depend on time, free disk space and transition quality.

### Keep the action continuous

The writer first prepares the overall story, then describes each part for H3. To prevent characters from restarting the story, specify how the previous episode ended and what has changed by the start of the next.

> The boat has already passed under the bridge and continues downstream. The camera now looks from the bank. The bridge remains behind it and gradually leaves the frame. Keep the red paper hull and sunset light.

By default, **Extender** passes the last 22 frames as a guide. At 24 fps that is just under a second of motion. For experiments, use **«Настройки → Переход между частями фильма»** (Settings → Transition between film parts). A change of viewpoint can be intentional. When reviewing, focus on whether the action continues and the characters, objects and direction of motion remain consistent.

### Make another version

Open a video project and select **Create copy**. Name it and change any settings you want. For example, choose 9:16, 1 MP and 8 steps for a vertical clip. Blank settings keep their original values. Studio opens a separate project with the scenes, prompts, materials and assigned characters. Existing takes and assembled films stay in the first project. Check framing and prompts after changing the aspect ratio.

You can also use the [agent console](AGENTS.en.md). For example, ask the following.

> Make a separate version of the whole film. Keep the characters, script and landscape 16:9 framing. Reshoot at 1 MP and 8 steps and assemble the film. Keep the original intact.

The supplied instructions tell the agent to ask for missing settings before starting. If you previously copied the OpenClaw skill elsewhere, refresh that copy from `integrations/openclaw/minimax-studio` or send the instructions from Settings → Agents again. Reconnect any running MCP client after updating so it picks up the new commands.

### Ask an agent to review

Enable control under **«Настройки → Агенты»** (Settings → Agents) and connect [OpenClaw or an MCP client](AGENTS.en.md). Give the agent access to the results, specify acceptance criteria and the permitted number of retries. For autonomous work the agent client must stay running and be able to wait for the job to finish.

> Make a 600-second film. Follow the overall script. Check the end and beginning of every adjacent pair and the final frame. Regenerate only parts where the character changes or repeats an action already completed. I authorize at most three regenerations in total. Keep the original takes. After edits, check the next join, assemble the result and tell me which parts remain questionable. If you cannot check the sound, say so explicitly.

Without an agent, Studio can generate and assemble the film itself. You can then evaluate quality by watching it. To edit manually, open the problematic part and describe the change for that specific take. Choose a successful variant, check neighboring joins and update the assembly if the film's composition changes.

## LoRA, quality and enhancements

Acceleration LoRAs enable fast generation profiles. Standard accelerators for supported Pruned models are available in the wizard. Connect additional LoRAs through **«LoRA»** and select them in generation settings. Check each LoRA's compatibility with the selected model and mode.

**«Улучшение лица»** (Face enhancement) processes the result after main generation. It can require additional components and a VAE. Availability depends on the mode and source material.

**Setup downloads RTX ×2. Lite includes RIFE.** Enable either or both in the video panel. RTX ×2 doubles frame width and height, for example from 960×540 to 1920×1080. It requires a compatible NVIDIA RTX GPU and driver. RIFE adds intermediate frames for smoother motion; choose the target frame rate in the same panel. Processing takes additional time. Automatic color and lighting correction is enabled where supported and can be turned off in general settings. Watch the final file after processing.

<a id="editor"></a>

## AI video editor

### Example: editing a passage in a long video

Suppose you have a 40-minute recording. From 12:18 to 12:26 the presenter shows a box. You want to replace it with an object from a photograph, keep the speech and receive the complete recording.

1. Open **«АИ-видеоредактор»** (AI video editor). Drag in the source or click **«Открыть видео»** (Open video). Dragging saves a copy in Studio. For a large file, you can specify its path and leave it in place. Keep the source accessible while working on the project.
2. Choose **«Изменить участок»** (Edit a passage). Find the moment in the player. Set the start to **12:18.000** and the end to **12:26.000**. Check the first and last frames. Buttons beside the fields move a boundary by one second or one frame.
3. If needed, mark the **region** containing the box. If the object moves, check its position at different times. Save the region. It helps specify where to edit; omit it when changing the surroundings across the whole frame.
4. Under **«Референсы»** (References), add a photograph of the object. Explain what to take from it. Skip this if words are sufficient.
5. Describe the change, object movement and what must stay the same. For example: “Replace the box with the red case in the photo. The presenter slowly turns it toward the camera. Keep hand positions, face, background and lighting unchanged.” Send the message to the writer, check the proposed edit and clarify as needed.
6. Under **«Звук»** (Sound), keep **«Исходный»** (Original) to preserve the voice. To create new audio with the action, select **«Новый в участке»** (New in the passage) and describe it. Generating new sound can change dialogue inside the selection.
7. Click **«Создать исправленное видео»** (Create corrected video). Studio prepares the selected frames, generates and assembles a new version of the full video. Follow the current stage in the Studio window.
8. Under **«Полный ролик с вашей правкой»** (Full video with your edit), start playback a couple of seconds before the replacement. Check both joins, hand movements, lighting and speech synchronization. **«Проверить звук и яркость»** (Check sound and brightness) helps find differences. Make the final assessment by watching and listening.

### Resolution, duration and further edits

- **Frame size.** Open the source at its native resolution. The megapixel setting determines generation detail. Studio prepares the geometry and aligns it with the source during assembly. Enlarging a finished frame does not guarantee recovery of fine detail. For a trial, 0.3 MP is convenient.
- **Duration.** There is no need to cut the entire file beforehand. One run changes a passage up to 15 seconds long. For a longer episode, split edits at natural motion boundaries. After the first result, choose **«Продолжить с этой версии»** (Continue from this version) and select the next interval.
- **Unsuccessful take.** Clarify one specific change and create another variant. For example: “The case stays in the left hand until the end.” Keep the previous version for comparison.
- **Reassembly.** If a suitable generated passage already exists, **«Пересобрать»** (Reassemble) repeats assembly without generating again. Changing the action itself requires a different take.
- **Beginning and end.** To add an approach to the location or show what happens next, choose to add a beginning or ending. Check how the new material joins the source.
- **Large recordings.** The video stream and timestamps must be supported. There must be enough disk space for intermediate files and the complete new version. If the source cannot be read, save a compatible copy and keep the original.

![The editor and edit boundary selection](images/editor-en.png)

*Example video generated with MiniMax H3.*

### Full HD source example

For 1920×1080 video, the default is 0.6 MP. Keep or change it before generation. The assembled version retains the source frame size.

| Setting | H3 frame | Assembled frame |
| --- | --- | --- |
| 0.3 MP | 736×416 | 1920×1080 |
| 0.6 MP | 1024×576 | 1920×1080 |
| 1 MP | 1344×736 | 1920×1080 |

The H3 size is rounded to the model grid. Studio fits the image while preserving aspect ratio, removes technical padding and matches the insert to the original. If the insert must be enlarged to source size, the editor automatically uses NVIDIA RTX even for a short source. You do not need to enable **«RTX ×2»** separately on **«Видео»** (Video). On reassembly Studio can reuse a suitable RTX insert. If RTX is unavailable, ordinary scaling is used. The processing method appears below the result. RTX requires a compatible GPU and driver.

## Characters and references

On **«Персонажи»** (Characters), prepare and use character materials in supported projects. Describe appearance and the purpose of each reference, and check the result before further use.

## Audio

On **«Аудио»** (Audio), select **«Озвучить текст»** (Voice text) for a phrase or dialogue, or **«Создать звук»** (Create sound) for an effect or ambience such as rain and footsteps. A voice or sound sample is optional. It helps define the sound and can be reused through the library.

Each clip has a duration of 2–15 seconds. Listen to the variants, choose one and download a separate WAV for editing. **«＋ Новая»** (New) offers both types.

## Kimodo

### Film an imported motion

1. Click **Open motion** or drop a motion file onto the Kimodo tab. The first import may need an internet connection to prepare components. Studio then opens the selected file automatically.
2. Preview the mannequin. If the file contains several animations, choose a take. You can select a range, move the camera and edit a pose. Studio keeps a copy of the original in the project.
3. Choose a character in the scene, return to Kimodo and click **Generate video**.

Tested examples include Mixamo FBX, BVH and Kimodo SOMA NPZ with 30 or 77 joints. Third-party rig support is experimental. Select 2 to 60 seconds for filming. MiniMax H3 follows the preview and may vary individual movements.

### Generate motion from text

Kimodo helps define character and camera motion, preview a 3D layout and use it to create video. The tab contains a small example you can view before installing components. **«Попробовать пример»** (Try example) creates a separate draft for your changes.

For your own motion generation, Studio offers to download and install Kimodo and its required components. If it is already installed, specify its folder. After creating the layout, check motion and camera before generating video. The model may reproduce the motion approximately.

## Updates

If the launcher is missing from an older installation, check your security history first. Setup can identify a verified older installation by the folder containing `BUILD.json` and install the new launcher. Stop if your security software flags the new file.

Automatic updates are on by default. Studio checks for the latest version on launch, installs all missed fixes together and opens your workspace. During a session, you can install a prepared update from the header. See **Settings → Version and update**.

**If an older version stays on “downloaded”**, close Studio and run the latest installer above. Choose **Update Studio** for your existing folder. If needed, select the folder containing MiniMax Studio.exe. This keeps the installed runtime and models.

## If something does not work

- **Models not found.** Pause the model download if it is running. Select **Choose ComfyUI folder** in the wizard and point it to your ComfyUI or `models` folder. Studio downloads missing files.
- **Not enough VRAM.** Try a lower resolution, a compact model set or a more economical KV cache for the built-in writer. Save results before closing unneeded tasks. First check that the chosen parameters suit the model.
- **Local writer not found.** Make sure the server is running, the model is loaded and its API address is accessible. Click **«Поиск серверов»** (Find servers) or enter the address and model name manually.
- **Cloud writer cannot see references.** Check image support for the selected model and permission to send images to the intended provider.
- **Job interrupted.** First open the project and check completed takes. Notifications let you inspect the job and try to retrieve the result. **«Восстановление после сбоя»** (Recovery after failure) in settings shows saved runs. Viewing parameters starts nothing. Resubmission occurs only when you choose it and can take time.
- **File or sign-in problem.** Save the exact message and action name. Remove personal data, keys, tokens and authentication details from reports before sending. Do not publish personal projects unnecessarily.
