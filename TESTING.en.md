# Troubleshooting

[Русская версия](TESTING.md) · [Home](README.en.md) · [Step-by-step setup](docs/GUIDE.en.md) · [Agent control](docs/AGENTS.en.md)

## The installer asks for a file

Open the [latest release](https://github.com/Dr-Beck/minimax-studio-lite/releases/latest) and expand **Assets**. A fresh installation needs the EXE, the manifest and every numbered part from the same release. Check whether your browser added a suffix such as `(1)` to a filename. If one part is damaged, download that part again.

If a link returns 404, check that you are signed into GitHub with an account that can access the repository. While downloads require sign-in, use the manual patch from Releases.

## I already have the models, but Studio offers to download them

Open the wizard and connect the models folder. Review **«Найденные файлы и источники»** (Found files and sources). Description-based video and first/last-frame video require different H3 weights. Check both modes and the selected text encoder. Keep the connected folder accessible.

The standard accelerators may not appear among additional LoRAs; they are connected separately. If your own effect is missing, check the connected library and gallery filters.

## The writer cannot see the image

For the built-in writer, select a model with image support. If there is a button to download the missing encoder, use it to add the missing components. For an external server, check which model is loaded. For a cloud API, check permission to send images to the selected provider.

The writer's vision encoder lets it analyze images. The H3 video model has its own text encoder. They perform different jobs.

## I see short parts instead of a film

Open **«Фильм»** (Film) in the relevant project. Individual scenes store their own takes. If assembly was interrupted, first check the finished takes and notifications. Under **«Настройки → Восстановление после сбоя»** (Settings → Recovery after failure), you can select a saved run by time and scene. Regeneration takes time.

## How to report a problem

In [Issues](https://github.com/Dr-Beck/minimax-studio-lite/issues/new), include the Studio version, GPU, action, expected result and exact error message. It also helps to say whether the issue occurs with a short example at 0.3 MP. Remove personal paths and data before sending. Do not attach your profile folder, authentication files or keys.

Release 1.164 contains the full Lite installer. Patches for existing installations will be published separately.
