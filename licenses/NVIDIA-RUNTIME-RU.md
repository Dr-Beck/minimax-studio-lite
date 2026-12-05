# NVIDIA и Microsoft в MiniMax Studio Lite 1.164

Ведомость описывает файлы установки и дополнительных загрузок. Три файла RTX Video отмечены полем delivery. CUDA и библиотеки PyTorch остаются в комплекте. Maxine устанавливается отдельно.

## RTX Video

**Улучшение видео.** В обоих вариантах мастер получает прежний модуль RTX Video из [Enhancer v7.0](https://github.com/Merserk/dlss5-visual-enhancer/releases/tag/v7.0). Обычно достаточно около 18 МБ. Если сервер не выдаёт части файла, мастер загружает архив целиком (543 МБ). В Studio устанавливаются только три проверенных файла. При сбое можно продолжать генерацию без RTX и повторить установку отдельно в мастере. Maxine остаётся отдельным компонентом.

Мастер получает rtx-video-worker.exe, nvngx_vsr.dll и nvngx_truehdr.dll непосредственно из выпуска автора Enhancer. В случае частичной загрузки он сверяет размер и SHA-256 каждого извлечённого файла. При полной загрузке дополнительно сверяется весь ZIP. В комплекте остаются [точная лицензия SDK](NVIDIA_RTX_Video_SDK_License.pdf) и [уведомление Enhancer](Enhancer-MIT-LICENSE.txt). Условия SDK применяются при использовании модуля. Упоминание технологии описывает совместимость. Заявления об одобрении продукта со стороны NVIDIA нет.

## Maxine Video Effects и TensorRT

Все 23 файла каталога `MiniMaxRuntime/python_embeded/Lib/site-packages/nvvfx` совпадают по размеру и SHA-256 с `RECORD` официального колеса `nvidia_vfx-0.1.0.1-cp312-abi3-win_amd64.whl`. Среди них DLL Maxine, TensorRT и NPP. NVIDIA указывает внутренний выпуск SDK 1.2.0.0, у конкретной `NVVideoEffects.dll` в PE указана версия 0.9.5.0. К Lite приложены пять оригинальных документов этого колеса, сверенных с тем же `RECORD`. [Реестр пакетов NVIDIA](https://pypi.nvidia.com/nvidia-vfx/) · [Описание выпуска 0.1.0.1](https://pypi.org/project/nvidia-vfx/0.1.0.1/) · [Лицензионные файлы колеса](NVIDIA-VFX-0.1.0.1-NOTICES.zip).

В приложенных условиях для NVIDIA AI Products от 5 мая 2025 года § 1.1.3 предусматривает поставку в составе Customer Product при выполнении условий соглашения. Для приложения применяются § 1.2.1 о Compatible Application, § 1.7 о порядке сопровождения получателей и отчётности по запросу, а также ограничения §§ 8.5 и 8.8. Условия от 5 мая 2025 года предусматривают учёт и сопровождение лицензий пользователей, а также отчёт по запросу NVIDIA не чаще одного раза в месяц. В этой редакции мастер загружает Maxine по явному запросу из источника NVIDIA. Применимые условия остаются в оригинальном колесе и лицензионной ведомости. В поставляемом коде Studio, ComfyUI и отдельно загружаемых узлах H3 не найдено обращений к `nvvfx` или Maxine. [Дополнение к соглашению, 5 мая 2025 года](https://www.nvidia.com/content/dam/en-zz/Solutions/license-agreements/enterprise-software/product-specific-terms-for-nvidia-ai-products-5may2025.pdf). Штатный RTX-апскейл в проверенной установке вызвал отдельный worker из `runtime/bin/rtx-video`. Условия для этого worker приведены выше.

## CUDA, cuDNN и Visual C++

| Группа | Идентификация в комплекте | Применимая ведомость |
| --- | --- | --- |
| CUDA и cuBLAS для сценариста | CUDA 12.4 в `b12177/cuda`, CUDA 13.1 в `cuda-mtp-20261107` по имени оригинальной DLL runtime | [CUDA 12.4 EULA и Attachment A](https://docs.nvidia.com/cuda/archive/12.4.0/eula/index.html#attachment-a) · [CUDA 13.1 EULA и Attachment A](https://docs.nvidia.com/cuda/archive/13.1.1/eula/index.html#attachment-a). |
| CUDA Python-движка | PyTorch 2.13.0+cu130 содержит CUDA runtime, cuBLAS, cuFFT, cuRAND, cuSOLVER, cuSPARSE и компилятор времени исполнения | [CUDA 13.0 EULA и Attachment A](https://docs.nvidia.com/cuda/archive/13.0.2/eula/index.html#attachment-a). В разделе перечислены семейства DLL, также нужно сохранить условия конкретных пакетов и уведомления. |
| cuDNN | Восемь DLL в `torch/lib`. У `cudnn64_9.dll` версия 9.20.0.48 | Сопоставлено с версией 9.20.0.48 в [реестре NVIDIA 9.20.0](https://developer.download.nvidia.com/compute/cudnn/redist/redistrib_9.20.0.json). Для файлов действует [отдельное соглашение cuDNN 9.20.0](https://docs.nvidia.com/deeplearning/cudnn/backend/v9.20.0/reference/eula.html). |
| Visual C++ redistributable | 43 пути с MSVC runtime, включая DLL с переименованием в Python-колёсах и экземпляры в Kimodo и embedded Python. Включены восстановленные DLL из официального колеса scikit-learn 1.9.0. Они идентифицированы по SHA-256 и RECORD колеса | [Microsoft о распространении Visual C++](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files). Документация Microsoft связывает раздачу DLL с условиями лицензии Visual Studio и применимым перечнем REDIST. Сверить основания владельца поставки и точные файлы. |

Условия H3 и Ultralytics рассматриваются отдельно. Этот документ идентифицирует компоненты и условия, которые применяются к выбранной комплектации. Он сохраняется рядом с локальным выпуском.
