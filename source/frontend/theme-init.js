'use strict';
// Runs in <head> before styles paint; every workspace starts in the saved theme.
(() => {
  globalThis.studioEnglish = document.documentElement.lang === 'en';
  const fallback = 'blossom';
  const key = 'minimax:theme', chosen = 'minimax:theme-chosen';
  window.studioTheme = {
    read() {
      try {
        const saved = localStorage.getItem(key);
        // Older builds wrote Pink on first load, even before a user chose a theme.
        // Keep that stored value intact. A new explicit choice always takes priority.
        if (saved === 'flowers' && localStorage.getItem('minimax:flowers-design') === '1'
            && localStorage.getItem(chosen) !== '1') return fallback;
        if (['dark','light','flowers','ocean','blossom','blossom-dark'].includes(saved)) return saved;
      } catch {}
      return fallback;
    },
    save(value) {
      try {
        localStorage.setItem(key, value);
        localStorage.setItem(chosen, '1');
      } catch {}
    },
    changed(name) { return name === null || name === key || name === chosen; }
  };
  const theme = window.studioTheme.read();
  document.documentElement.dataset.theme=theme;
  if (theme === 'blossom' || theme === 'blossom-dark') {
    for (const file of ['nunito-cyrillic','nunito-latin','comfortaa-cyrillic','comfortaa-latin']) {
      const link = document.createElement('link');
      link.rel = 'preload'; link.as = 'font'; link.type = 'font/woff2';
      link.crossOrigin = 'anonymous'; link.href = '/fonts/' + file + '.woff2';
      document.head.append(link);
    }
  }
  let blossomFonts;
  window.studioPrepareBlossomFonts = () => blossomFonts ||= (async () => {
    let timeout;
    try {
      const fonts = Promise.all([
        document.fonts.load('700 14px Nunito', 'Studio Студия'),
        document.fonts.load('700 20px Comfortaa', 'Studio Студия')
      ]).then(rows => rows.every(row => row.length > 0));
      const loaded = await Promise.race([fonts, new Promise(resolve => { timeout = setTimeout(() => resolve(false), 2500); })]);
      if (!loaded) throw new Error('Blossom fonts unavailable');
    } catch {
      const style = document.createElement('style');
      style.textContent = ':root:is([data-theme=blossom],[data-theme=blossom-dark]) body,:root:is([data-theme=blossom],[data-theme=blossom-dark]) body *{font-family:system-ui,sans-serif!important}';
      document.head.append(style);
    } finally { clearTimeout(timeout); }
  })();

  // Keep the actual page intact while a document navigation is in flight.
  // Mark the requested section immediately; the browser handles history and
  // beforeunload (including Kimodo's unsaved-edit confirmation).
  let pendingLink = null, navigationSequence = 0;
  const sectionPath = path => path === '/index.html' ? '/' : path;
  function clearPending() {
    pendingLink?.removeAttribute('data-nav-pending');
    pendingLink = null;
  }
  document.addEventListener('click', event => {
    const link = event.target.closest?.('nav.studio-nav a, header.studio-header .brand');
    if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target || link.hasAttribute('download')) return;
    const url = new URL(link.href, location.href);
    if (url.origin !== location.origin) return;
    const currentSection = sectionPath(url.pathname) === sectionPath(location.pathname);
    const motionEditor = location.pathname === '/motion.html' && new URLSearchParams(location.search).has('project_id');
    if (currentSection && link.matches('nav.studio-nav a') && !motionEditor && url.search === '' && url.hash === '') {
      event.preventDefault();
      // A click back on the visible section cancels the pending document load.
      if (pendingLink) window.stop();
      clearPending();
      return;
    }
    clearPending();
    navigationSequence++;
    pendingLink = link;
    link.setAttribute('data-nav-pending', '');
  }, true);
  // Abort also fires when the browser cancels navigation, including a rejected
  // beforeunload confirmation. Do not clear feedback for a newer request.
  if (window.navigation) window.navigation.addEventListener('navigate', event => {
    const link = pendingLink, sequence = navigationSequence;
    if (link) event.signal.addEventListener('abort', () => {
      if (pendingLink === link && navigationSequence === sequence) clearPending();
    }, {once:true});
  });
  window.addEventListener('pageshow', clearPending);

})();

// Translate only known Studio status messages at display time. The original
// response remains available for job handling, project history and diagnostics.
(() => {
  const messages = {
    "C-CORRECT · Автоцвет включён": "C-CORRECT · Auto color on",
    "C-CORRECT · Автоцвет выключен": "C-CORRECT · Auto color off",
    "C-CORRECT · Автоцвет пропущен": "C-CORRECT · Auto color skipped",
    "C-CORRECT · Цвет скорректирован": "C-CORRECT · Color corrected",
    "C-CORRECT · Цвет совпадает": "C-CORRECT · Color matches",
    "ComfyUI с поддержкой MiniMax H3": "ComfyUI with MiniMax H3 support",
    "H3-промпт не применён.": "H3 prompt discarded.",
    "H3-промпт сцены готов.": "The scene’s H3 prompt is ready.",
    "MiniMax Studio: движок готов": "MiniMax Studio: engine ready",
    "MiniMax и энкодер найдены": "MiniMax and encoder found",
    "MiniMax не вернул новую звуковую дорожку. Исходник сохранён.": "MiniMax did not return a new audio track. The source is preserved.",
    "PyTorch не видит CUDA. Проверьте NVIDIA-драйвер.": "PyTorch cannot see CUDA. Check the NVIDIA driver.",
    "Python и окружение MiniMax": "Python and MiniMax environment",
    "RIFE: повышается плавность принятой сцены…": "Smoothing the accepted scene with RIFE…",
    "SHA256 не совпал. Модель не подключена. Повторите скачивание для получения частей заново.": "SHA256 did not match. The model was not connected. Retry the download to obtain the parts again.",
    "Studio закрывается": "Studio is closing",
    "Автоматический выбор видеопамяти; включение ускорения пока не подтверждено.": "Automatic VRAM selection; acceleration has not yet been confirmed.",
    "Автоматический режим прерван закрытием Studio. Все дубли сохранены; продолжение возможно только новым явным запуском.": "Closing Studio interrupted automatic mode. All takes are saved. Resume manually.",
    "Автоматический фильм остановлен пользователем. Снятые дубли сохранены.": "Automatic film stopped at your request. Finished takes are safe.",
    "Автоматический фильм остановлен. Все дубли и проверки сохранены.": "Automatic film stopped. All takes and reviews were saved.",
    "Автоматический фильм собран. Сценарист выбрал дубли; финальная оценка остаётся за вами. Все варианты сохранены в проекте.": "Automatic film assembled. The writer selected takes; final assessment is yours. All variants were saved in the project.",
    "Автообновление выключено.": "Auto-update is off.",
    "Автоцвет был включён; результат коррекции не подтверждён.": "Auto color was enabled; the correction result is unconfirmed.",
    "Автоцвет включён и выполняется.": "Auto color is enabled and running.",
    "Автоцвет включён и запланирован при сборке.": "Auto color is enabled and scheduled for assembly.",
    "Автоцвет выключен для этого задания.": "Auto color is off for this job.",
    "Анализ цвета не завершён. Вставка сохранена без автокоррекции.": "Color analysis did not finish. The insert was saved without automatic correction.",
    "Аудио готово к прослушиванию.": "Audio ready to play.",
    "Библиотеки и видеокарта доступны. Можно запустить MiniMax; модели проверяются при генерации.": "Libraries and GPU are available. MiniMax can start; models are checked during generation.",
    "В агентском режиме встроенные LLM не запускаются. Готовый текст передаёт внешний агент.": "Built-in LLMs do not start in agent mode. The external agent supplies the final text.",
    "В комплекте": "Bundled",
    "В комплекте не найден Python. Распакуйте полный комплект целиком или выберите установленный MiniMax.": "Python was not found in the bundle. Extract the full bundle or select an installed MiniMax.",
    "В этой папке нет каталогов моделей. Выберите models с папками diffusion_models (или unet), text_encoders (или clip), vae и loras либо папку ComfyUI.": "No model directories found. Choose models with diffusion_models (or unet), text_encoders (or clip), vae and loras, or choose a ComfyUI folder.",
    "Видео с музыкой готово. Исходник сохранён.": "Video with music is ready. The original is safe.",
    "Видео с экраном готово; исходники сохранены.": "Screen composite ready. Original files are safe.",
    "Видео сохранено в папке проекта.": "Video saved in the project folder.",
    "Видеокарта NVIDIA и драйвер": "NVIDIA GPU and driver",
    "Вне области правки используются исходные пиксели. Общая коррекция яркости к ним не применяется.": "Original pixels are used outside the edit area; overall brightness correction is not applied to them.",
    "Возобновляем проверку обновлений.": "Resuming update check.",
    "Восстанавливаем видео из сохранённого результата без новой генерации.": "Recovering video from the saved output without generating again.",
    "Восстанавливается связь с прогрессом": "Reconnecting to progress updates",
    "Восстановление остановлено до отправки; checkpoint сохранён.": "Recovery stopped before submission. Checkpoint saved.",
    "Восстановление остановлено до отправки; сохранённый результат доступен.": "Recovery stopped before submission. The saved result is available.",
    "Восстановление результата": "Recovering result",
    "Выберите 1, 4, 8 или 16 потоков.": "Choose 1, 4, 8 or 16 threads.",
    "Выберите H3-энкодер в формате safetensors. GGUF требует другого загрузчика.": "Choose a safetensors H3 encoder. GGUF requires a different loader.",
    "Выберите python.exe именно из установленной сборки MiniMax.": "Choose python.exe from the installed MiniMax build.",
    "Выберите папку models, ComfyUI или portable-сборки ComfyUI.": "Select a models, ComfyUI or portable ComfyUI folder.",
    "Выберите участок внутри видео длиной от 2 до 15 секунд.": "Choose a section within the video between 2 and 15 seconds long.",
    "Выбор GPU изменён или не подтверждён движком. Примените выбор видеокарт заново.": "GPU selection changed or remains unconfirmed. Apply the GPU selection again.",
    "Выбрана другая модель": "Another model was selected",
    "Выбрана другая папка моделей. Остановите MiniMax этой Studio и запустите его снова.": "A different models folder is selected. Stop this Studio’s MiniMax and start it again.",
    "Выбранная видеокарта недоступна. Выберите другую.": "The selected GPU is unavailable. Choose another.",
    "Выбранная модель больше не доступна. Обновите список.": "The selected model is no longer available. Refresh the list.",
    "Выбранная модель не поддерживает этот режим.": "The selected model does not support this mode.",
    "Выбранный энкодер больше не найден. Выберите доступный энкодер или подключите его папку.": "The selected encoder was not found. Choose an available encoder or connect its folder.",
    "Выгружено пользователем": "Unloaded by user",
    "Выгрузка по команде пользователя": "Unloading at your request",
    "Выполняется…": "Running…",
    "Выравниваем геометрию вставки": "Aligning the insert geometry",
    "Выравнивание не даёт достаточно надёжного совпадения.": "Alignment does not produce a sufficiently reliable match.",
    "Генерация H3 готова; сборка просмотра была прервана. Повторите только просмотр.": "H3 generation finished. Rebuild only the interrupted preview.",
    "Генерация уже была готова; остановлена только сборка просмотра. Дубль сохранён.": "Generation was complete. Preview assembly stopped and the take is saved.",
    "Готова": "Ready",
    "Готовится выбранный отрезок": "Preparing the selected segment",
    "Готово": "Done",
    "Готово: Сценарист получит последовательность кадров видео, 2 кадра/с.": "Ready: The writer will receive video frames at 2 frames/s.",
    "Готово: Сценарист со зрением готов.": "Ready: The image-capable writer is ready.",
    "Готовый вариант стыка восстановлен без повторного RIFE.": "Recovered the finished transition variant.",
    "Движок Studio не запущен": "Studio engine not running",
    "Движок ещё останавливается. Новый процесс не запущен.": "The engine is still stopping. No new process was started.",
    "Движок завершился. Подробности в runtime/logs/local-writer.log": "Engine exited. Details: runtime/logs/local-writer.log",
    "Движок завершился. Подробности: runtime/logs/engine.log": "The engine exited. See runtime/logs/engine.log.",
    "Движок занят. Дождитесь завершения генерации.": "The engine is busy. Wait for generation to finish.",
    "Движок занят. Дождитесь окончания текущего задания.": "The engine is busy. Wait for the current job to finish.",
    "Движок изменился во время выгрузки; завершение не подтверждено.": "Engine changed during unloading. Shutdown is unconfirmed.",
    "Движок не запущен": "Engine not running",
    "Движок не читает формат весов этой GGUF. Выберите совместимую GGUF или подключите локальный сервер, поддерживающий этот формат.": "The engine cannot read this GGUF weight format. Choose a compatible GGUF or connect a local server that supports it.",
    "Длинное видео готово.": "Long video ready.",
    "Добавлен пользователем": "Added by user",
    "Дождитесь завершения задания перед подключением папок моделей.": "Wait for the job to finish before connecting model folders.",
    "Дождитесь завершения процесса MiniMax.": "Wait for the MiniMax process to finish.",
    "Дождитесь завершения текущего действия.": "Wait for the current action to finish.",
    "Доработка лица остановлена пользователем. Основное видео сохранено без доработки.": "Face enhancement stopped at your request. The original video is safe.",
    "Другой вариант H3": "Other H3 variant",
    "Дубль готов. Единый просмотр стыка нужно повторить перед принятием.": "Take ready. Rebuild the transition preview before accepting.",
    "Дубль готов. Посмотрите видео и выберите подходящий вариант.": "Take ready. Watch the video and choose a suitable version.",
    "Единый просмотр стыка готов. Принятие дубля не выполнялось.": "Transition preview ready. You can now review the take.",
    "Есть проблема с окружением. Ниже указано, что нужно исправить.": "There is an environment problem. Required fixes are listed below.",
    "Завершено": "Completed",
    "Задание выполняется": "Job in progress",
    "Задание остановлено до отправки в движок.": "Job stopped before submission to the engine.",
    "Задание остановлено.": "Job stopped.",
    "Задание отменено.": "Job cancelled.",
    "Задание отменено. Настройки и готовые файлы сохранены.": "Job canceled. Settings and finished files are saved.",
    "Запрошена отмена…": "Cancellation requested…",
    "Запуск движка ещё выполняется.": "Engine startup is still in progress.",
    "Запуск отменён.": "Startup cancelled.",
    "Запускается выбранный GPU.": "Starting the selected GPU.",
    "Запускается выбранный GPU; заявки сохраняются в очереди.": "Starting the selected GPU. Requests remain queued.",
    "Запускается движок Studio. Обычный ComfyUI не затронут.": "Studio engine is starting. Your regular ComfyUI is unaffected.",
    "Запускается отдельный движок MiniMax…": "Starting the dedicated MiniMax engine…",
    "Значимого постоянного геометрического сдвига нет.": "No significant consistent geometry shift was found.",
    "Идёт задание. Подключения не менялись.": "A job is running. Connections were not changed.",
    "Изменение композиции не является небольшим постоянным масштабированием.": "The composition change is not a small, consistent scaling change.",
    "Исполнитель завершился. Задание освобождено.": "Worker finished. Job released.",
    "Используем сохранённое увеличение RTX": "Using cached RTX upscaling",
    "Исправление отменено. Исходный дубль сохранён.": "Edit canceled. Original take saved.",
    "Исправляем выбранный дубль; исходный звук будет сохранён": "Editing the selected take and preserving the original audio",
    "Источник вернул неверный размер файла.": "The source returned an incorrect file size.",
    "Источник вернул файл неожиданного размера.": "The source returned a file of unexpected size.",
    "Источник изменился; сборка остановлена.": "The source changed; assembly was stopped.",
    "Источник не поддерживает корректное скачивание частями. Выберите 1 поток и повторите.": "The source does not support reliable segmented downloads. Choose 1 thread and retry.",
    "Исходные пиксели вне маски сохранены.": "Original pixels outside the mask were preserved.",
    "Исходный файл изменился во время проверки. Повторите операцию.": "The source file changed during verification. Retry the operation.",
    "Исходный файл изменился. Загрузите его заново; правка остановлена.": "The source file changed. Load it again; editing was stopped.",
    "Исходный файл недоступен. Верните файл на прежнее место или подключите его заново.": "The source file is unavailable. Restore it to its previous location or reconnect it.",
    "Кодирование RefMod через H3 VAE": "Encoding RefMod with H3 VAE",
    "Команда отменена до выполнения.": "Command canceled before execution.",
    "Комплект подключён автоматически.": "Bundle connected automatically.",
    "Контекст больше максимума этой модели.": "Context exceeds the model maximum.",
    "Коррекция цвета выключена.": "Color correction is off.",
    "Коррекция цвета пропущена.": "Color correction was skipped.",
    "Лицо не найдено. Видео сохранено без изменений.": "No face found. Video saved unchanged.",
    "Локальный сервер": "Local server",
    "Масштаб вставки выровнен по исходному фрагменту.": "The insert scale was aligned to the original section.",
    "Модели скачаны и проверены.": "Models downloaded and verified.",
    "Модели читаются из исходных папок. Studio не копирует и не изменяет их.": "Models are read from their original folders. Studio does not copy or modify them.",
    "Модель выгружена": "Model unloaded",
    "Модель выгружена после работы для освобождения видеокарты": "Model unloaded after use to free GPU memory",
    "Модель не зависит от выбранной GPU. Экономия памяти использует выгрузку весов в RAM.": "Model selection is independent of the GPU. Memory saving offloads weights to system RAM.",
    "Модель не загрузилась. Подробности в runtime/logs/local-writer.log": "The model did not load. Details: runtime/logs/local-writer.log",
    "Модель не сохранена в памяти": "The model was released after use",
    "Можно подключить до 16 папок моделей.": "Up to 16 model folders can be connected.",
    "Монтаж экрана": "Screen compositing",
    "На этом адресе работает другая Studio. При запуске генерации будет выбран свободный адрес.": "Another Studio uses this address. Generation will use a free address.",
    "Найдено несколько установок ComfyUI. Выберите нужную папку из списка.": "Multiple ComfyUI installations found. Select the appropriate folder.",
    "Наложение музыки": "Adding music",
    "Начинаем скачивание": "Starting download",
    "Не найден модуль анализа цвета MiniMax.": "The MiniMax color analysis module was not found.",
    "Не найден модуль анализа яркости.": "The brightness analysis module was not found.",
    "Не подтверждено сжатие одной оси; возможное движение камеры оставлено без коррекции.": "Single-axis compression was not confirmed; possible camera motion was left unchanged.",
    "Не удалось загрузить модель даже с минимальным контекстом: недостаточно памяти.": "The model could not load even with minimal context: insufficient memory.",
    "Не удалось определить покадровую шкалу вставки.": "Could not determine the insert frame timeline.",
    "Не удалось получить обновление. Повторим позже.": "Could not obtain the update. Will retry later.",
    "Не удалось получить сведения Hugging Face. Проверьте адрес и интернет.": "Could not get Hugging Face details. Check the address and internet connection.",
    "Не удалось проверить обновление. Повторим позже.": "Could not check for updates. Will retry later.",
    "Не удалось прочитать модель H3. Проверьте файл или выберите другую модель.": "Could not read the H3 model. Check the file or choose another model.",
    "Не удалось скачать модель. Проверьте интернет, доступ к Hugging Face и свободное место. Частичный файл сохранён.": "Could not download the model. Check your connection, Hugging Face access and free space. The partial file was saved.",
    "Не удалось сопоставить кадры исходника и вставки.": "Could not match the source and insert frames.",
    "Недостаточно места для выбранного комплекта моделей.": "Not enough disk space for the selected model bundle.",
    "Недостаточно места для скачивания.": "Not enough disk space for the download.",
    "Недостаточно совпадающих участков для независимой проверки цвета.": "Not enough matching areas to independently verify color.",
    "Недостаточно устойчивых общих деталей во всём участке.": "Not enough stable matching details across the section.",
    "Неизвестный вариант движка.": "Unknown engine variant.",
    "Неизвестный комплект моделей.": "Unknown model bundle.",
    "Непрерывное видео собрано.": "Continuous video assembled.",
    "Новый промпт не применён.": "New prompt discarded.",
    "Нужна сборка ComfyUI с MiniMax H3, обычной старой установки недостаточно.": "A ComfyUI build with MiniMax H3 is required; an older standard installation is insufficient.",
    "Нужно исправить: У сценариста нет vision-энкодера. Выберите модель с поддержкой зрения.": "Fix required: The writer has no vision encoder. Choose an image-capable model.",
    "Обновление готово к установке.": "Update ready to install.",
    "Обновлений нет.": "No updates available.",
    "Обновляем программу; дождитесь завершения записи.": "Updating Studio. Wait for writing to finish.",
    "Обработанное видео готово. Откройте или скачайте результат рядом с исходным дублем.": "Processed video ready. Open or download it beside the original take.",
    "Обработка лица в фильме прервана закрытием Studio. Исходник и готовые участки сохранены. Можно явно продолжить обработку.": "Closing Studio interrupted film face enhancement. Original and finished sections are saved.",
    "Ожидает запуска": "Waiting to start",
    "Ожидается безопасный перезапуск.": "Waiting for a safe restart.",
    "Окно Studio было закрыто: задание остановлено. Проект и готовые файлы сохранены; автоматического продолжения нет.": "Closing Studio stopped the job. Project and finished files are saved. Resume manually.",
    "Окружение не запустилось. Распакуйте полный архив заново; при ошибке DLL проверьте драйвер NVIDIA. Подробности: runtime/logs/computer-check.log.": "The environment did not start. Extract the full archive again; for DLL errors, check the NVIDIA driver. Details: runtime/logs/computer-check.log.",
    "Останавливаем скачивание LoRA…": "Stopping LoRA download…",
    "Останавливается": "Stopping",
    "Остановка запрошена. Дождитесь отключения MiniMax.": "Stop requested. Wait for MiniMax to disconnect.",
    "Остановлено командой выгрузки. Готовые файлы сохранены.": "Stopped by the unload command. Finished files are saved.",
    "Остановлено переключением GPU. Готовые файлы сохранены.": "Stopped for a GPU switch. Finished files are saved.",
    "Ответ не завершён: повторяем тот же запрос с восстановлением формата.": "The response was incomplete. Retrying with format recovery.",
    "Ответ остановлен; видео не запускалось.": "Reply stopped before video generation.",
    "Ответ сценариста не применён; HTTP-запрос мог уже быть обработан провайдером.": "The writer response was discarded. The provider may have processed the request.",
    "Ответ сценариста сохранён в журнале задания. Более новые правки пользователя оставлены в проекте.": "Writer response saved in the job log. Your newer edits are unchanged.",
    "Отдельный вариант стыка готов. Сравните с исходным дублем.": "Transition variant ready. Compare it with the original take.",
    "Отменено до отправки в ComfyUI.": "Canceled before submission to ComfyUI.",
    "Отменённый запуск ещё завершается; освобождение памяти пока не подтверждено.": "The canceled launch is still closing. Memory release is unconfirmed.",
    "Отправка в H3": "Sending to H3",
    "Отправлено в MiniMax H3": "Sent to MiniMax H3",
    "Загрузка видеомодели": "Loading the video model",
    "Загрузка текстовой модели": "Loading the text model",
    "Загрузка текстово-визуальной модели на GPU": "Loading the vision-language model on the GPU",
    "Загрузка текстово-визуальной модели на выбранную GPU": "Loading the vision-language model on the selected GPU",
    "Обработка промпта": "Processing the prompt",
    "Загрузка кодировщика": "Loading the VAE",
    "Поиск лица и референса": "Locating the face and reference",
    "Отслеживание лица": "Tracking the face",
    "Возвращаем лицо в кадр": "Blending the face back into the frame",
    "Сохранение лица": "Saving the enhanced face",
    "Подготовка кадров лица": "Preparing face frames",
    "Подготовка движения лица": "Preparing facial motion",
    "Настройка рефайна лица": "Preparing face enhancement",
    "Рефайн лица": "Enhancing the face",
    "Генерация видео": "Generating video",
    "Декодирование видео": "Decoding video",
    "Подготовка продолжения": "Preparing the continuation",
    "Сохранение видео и контекста": "Saving the video and continuation data",
    "Повышение плавности RIFE": "Smoothing motion with RIFE",
    "Чтение исходного дубля": "Reading the original take",
    "Сохранение плавного видео": "Saving the interpolated video",
    "Обработка промпта и референсов": "Processing the prompt and references",
    "Декодирование звука": "Decoding audio",
    "Подключение ускоряющей модели": "Loading the acceleration LoRA",
    "Настройка attention": "Configuring attention",
    "Подготовка генератора": "Preparing the generator",
    "Загрузка RIFE": "Loading RIFE",
    "Проверка модели для восстановления — первое чтение может занять время": "Checking the model for recovery. The first read may take a while.",
    "Ошибка движка": "Engine error",
    "Ошибка загрузки сценариста": "Writer loading error",
    "Переключение GPU": "Switching GPUs",
    "Переключение отменено.": "Switch cancelled.",
    "Персонаж сохранён. Его можно выбрать для сцены или скачать для ComfyUI.": "Character saved. Select it for a scene or download it for ComfyUI.",
    "Пишет сценарий": "Writing script",
    "Подбираем цвет и яркость по исходнику": "Matching color and brightness to the source",
    "Подготавливаем выбранный участок; генерация не запускается.": "Preparing the selected section for review.",
    "Подготавливаем компоненты…": "Preparing components…",
    "Подготовка промпта остановлена; видео не запускалось.": "Prompt preparation stopped before video generation.",
    "Подготовка разрешения остановлена. Исходник и согласованная правка сохранены.": "Resolution setup stopped. The original and agreed edit are saved.",
    "Подготовка участка остановлена. Предыдущее выделение сохранено.": "Preparation stopped. The previous selection is saved.",
    "Подготовка частей движения": "Preparing motion segments",
    "Поддержка картинок не подтверждена сервером": "Image support is not confirmed by the server",
    "Подтверждено: задания больше нет в очереди и среди выполняющихся.": "Confirmed that the job has left the queue and is no longer running.",
    "Подходящие компоненты уже подключены или не определены.": "Compatible components are already connected or were not identified.",
    "Полное перекодирование исходника запрещено.": "Full re-encoding of the source is disabled.",
    "Поправка не подтвердилась на контрольных кадрах.": "The correction was not confirmed on control frames.",
    "Предыдущий процесс MiniMax ещё останавливается.": "The previous MiniMax process is still stopping.",
    "Прерванное задание закрыто. Прежний движок уже недоступен; готовые файлы сохранены.": "Interrupted job closed. The previous engine is unavailable. Finished files are safe.",
    "Приложение было закрыто. Задание не перезапущено автоматически.": "Studio closed. The job was not restarted automatically.",
    "Проверены файлы. Драйвер, GPU и загрузка узлов проверяются при запуске движка.": "Files checked. The driver, GPU and node loading are checked when the engine starts.",
    "Проверка H3-промпта и точечная доработка при необходимости": "Reviewing the H3 prompt and refining it if needed",
    "Проверка конца предыдущей и начала новой сцены": "Checking the end of the previous scene and the start of the next",
    "Проверка моделей и памяти": "Checking models and memory",
    "Проверка не завершилась. Повторите её; если она снова зависнет, распакуйте полный комплект заново.": "The check did not finish. Retry; if it hangs again, extract the full bundle again.",
    "Проверка обновлений пока недоступна для этой установки.": "Update checks are not currently available for this installation.",
    "Проверка остановлена. Скачанные части сохранены.": "Verification stopped. Downloaded parts were saved.",
    "Проверка результата": "Checking result",
    "Проверяем Python, библиотеки и доступность видеокарты. Модели не загружаются.": "Checking Python, libraries and GPU availability. Models are not loaded.",
    "Проверяем обновление.": "Verifying update.",
    "Проверяем обновления.": "Checking for updates.",
    "Проверяем пары весов и сохраняем LoRA.": "Checking weight pairs and saving the LoRA.",
    "Проверяем покадровые скачки яркости": "Checking frame-by-frame brightness changes",
    "Проверяем сохранённый файл видео": "Checking saved video",
    "Проверяется сохранённый prompt_id, новая генерация не отправляется.": "Checking the saved prompt ID without submitting another generation.",
    "Продолжаем сохранённые шаги H3 без повторного выполнения предыдущих.": "Resuming H3 from saved steps.",
    "Продолжение готово. Собираем новую версию фильма.": "Continuation ready. Assembling a new version of the film.",
    "Продолжение добавлено. Проверьте новые сцены и утвердите сценарий; затем создавайте видео по одному.": "Continuation added. Review the new scenes and approve the script before generating video.",
    "Продолжение не добавлено. Готовый фильм сохранён.": "Could not add continuation. The finished film is safe.",
    "Профиль Studio": "Studio profile",
    "Процесс своего движка завершён. Незавершённое задание остановлено; сохранённые файлы и готовые дубли оставлены. Следующая генерация запустит движок заново.": "The Studio engine exited. The unfinished job stopped. Saved files remain available.",
    "Публичных обновлений пока нет.": "No public updates yet.",
    "Размер или SHA256 не совпал. Модель не подключена; уберите частичный файл и повторите скачивание.": "Size or SHA256 did not match. The model was not connected; remove the partial file and retry.",
    "Реалистичные люди и портреты; включается только по вашему выбору.": "Realistic people and portraits. Enable this LoRA when you need it.",
    "Редакторская проверка сценария и доработка при необходимости": "Reviewing the script and revising if needed",
    "Режим памяти изменён. Примените настройки моделей для перезапуска движка.": "Memory mode changed. Apply model settings to restart the engine.",
    "Сборка без моделей готова. Передавайте всю папку.": "The package without large models is ready. Share the whole folder.",
    "Сборка длинного видео": "Assembling long video",
    "Сборка остановлена. Сгенерированный дубль сохранён; «Повторить сборку» продолжит без новой генерации.": "Assembly stopped. Click Retry assembly to use the saved take without generating again.",
    "Сборка остановлена. Сгенерированный дубль сохранён; можно повторить сборку без новой генерации.": "Assembly stopped. Retry assembly using the saved take.",
    "Сборка отменена, исходные дубли сохранены.": "Assembly canceled. Original takes are safe.",
    "Сборка полного ролика": "Assembling full video",
    "Связь с заданием потеряна. Проверьте движок; повтор автоматически не запущен.": "Lost contact with the job. Check the engine. No automatic retry was started.",
    "Сгенерированный H3-дубль недоступен.": "The generated H3 take is unavailable.",
    "Сервер вернул неверную позицию продолжения скачивания.": "The server returned an invalid download resume position.",
    "Сервер заявляет поддержку картинок": "The server reports image support",
    "Сервер найден, но текстовые модели не опубликованы.": "Server found, but no text models were published.",
    "Сервер работает только с текстом": "The server supports text only",
    "Скачаются только отсутствующие файлы. Существующие модели не заменяются.": "Only missing files will be downloaded. Existing models are not replaced.",
    "Скачиваем обновление.": "Downloading update.",
    "Скачивание модели": "Model download",
    "Скачивание не завершено. Можно повторить.": "Download did not finish. You can retry.",
    "Скачивание остановлено.": "Download stopped.",
    "Скачивание остановлено. Готовые части сохранены.": "Download stopped. Completed parts were saved.",
    "Скачивание остановлено. Его можно продолжить.": "Download stopped. It can be resumed.",
    "Скачивание остановлено. Можно продолжить позже.": "Download stopped. You can resume later.",
    "Скачивание остановлено. Частичный файл сохранён для продолжения.": "Download stopped. The partial file was saved for resumption.",
    "Скачивание уже идёт.": "A download is already running.",
    "Скачивание…": "Downloading…",
    "Склейка видео и проверка полного файла": "Joining video and checking the complete file",
    "Склейка остановлена. Повторите сборку без новой генерации.": "Joining stopped. Retry assembly without generating again.",
    "Склейка с исходным видео": "Joining with the original video",
    "Скопируйте программу целиком: папка engine/custom_nodes должна быть рядом.": "Copy the entire application: the engine/custom_nodes folder must be present.",
    "Смысловая сверка не выполнена. Сохранён исходный промпт; проверьте пожелания пользователя.": "The scriptwriter could not check the prompt against your request. Studio kept the original prompt. Review it before generating.",
    "Сначала выберите папку ComfyUI.": "Choose a ComfyUI folder first.",
    "Сначала дождитесь или остановите скачивание моделей.": "Wait for or stop the model download first.",
    "Сначала завершите или отмените задание MiniMax.": "Finish or cancel the MiniMax job first.",
    "Сначала остановите движок MiniMax в настройках. После подключения папки запустите его снова.": "Stop the MiniMax engine in settings first. Restart it after connecting the folder.",
    "Собираем видео целиком; длинный эфир может обрабатываться долго.": "Assembling the complete video. Long recordings can take a while.",
    "Собираем полный ролик с выбранным звуком": "Assembling the full video with the selected audio",
    "Собираем фильм с исходным звуком": "Assembling film with original audio",
    "Собирается единый просмотр стыка": "Building a transition preview",
    "Создана новая ветка без копирования полного ролика; прежние правки сохранены.": "Created a branch using the same source video. Earlier edits are safe.",
    "Создание ветки остановлено.": "Branch creation stopped.",
    "Состояние движка изменилось во время выгрузки; освобождение не подтверждено.": "Engine state changed during unloading. Memory release is unconfirmed.",
    "Сохранение видео": "Saving video",
    "Сохраняем исходное видео и сводим звуковые дорожки.": "Keeping the original video and mixing audio tracks.",
    "Сохраняем лицо и исходный звук": "Saving the enhanced face and original audio",
    "Список моделей доступен. Генерация не запускалась.": "Model list available. Generation has not started.",
    "Список проверяет формат файлов, а не качество генерации. Новые модели требуют пробы.": "Studio checks the file format. Try a short generation to judge a new model’s quality.",
    "Старое задание закрыто; его движок больше не подключён. Файлы сохранены.": "Old job closed because its engine disconnected. Files are safe.",
    "Статус отправки не подтверждён. Проверьте этот prompt ID в очереди и истории; автоматического повтора нет.": "Submission is unconfirmed. Check this prompt ID in the queue and history before retrying.",
    "Строим отдельный вариант перехода": "Creating a separate transition variant",
    "Сценарий готов. Проверьте и утвердите его; H3-промпт первой сцены готовится следующим этапом.": "Script ready. Review and approve it, then prepare the H3 prompt for the first scene.",
    "Сценарий готов. Редакторская проверка внесла правки. Проверьте и утвердите его; H3-промпт первой сцены готовится следующим этапом.": "Script ready. The editor revised it. Review and approve it, then prepare the H3 prompt for the first scene.",
    "Сценарий готов. Редакторская проверка не потребовала правок. Проверьте и утвердите его; H3-промпт первой сцены готовится следующим этапом.": "Script ready. The editor suggested no changes. Review and approve it, then prepare the H3 prompt for the first scene.",
    "Сценарист готовит автоматический фильм": "The writer is preparing the automatic film",
    "Сценарист дописывает новые сцены. Готовые дубли сохранены.": "The scriptwriter is adding scenes. Finished takes are safe.",
    "Сценарист заново ставит текущую сцену": "The writer is restaging the current scene",
    "Сценарист изучает референсы сцены": "The writer is reviewing scene references",
    "Сценарист не завершил ответ вовремя.": "The writer did not finish its response in time.",
    "Сценарист пересматривает постановку сцены": "The writer is revising the scene direction",
    "Сценарист получит последовательность кадров видео, 2 кадра/с.": "The writer will receive a sequence of video frames at 2 frames/s.",
    "Сценарист распределяет требования по сценам": "The writer is distributing requirements across scenes",
    "Сценарист смотрит сцену": "The writer is reviewing the scene",
    "Сценарист со зрением готов.": "The image-capable writer is ready.",
    "Таймаут ответа сценариста": "Writer response timed out",
    "Текстовый энкодер MiniMax H3": "MiniMax H3 text encoder",
    "У старого дубля нет закреплённого видеореференса для выравнивания.": "The older take has no pinned video reference for alignment.",
    "У сценариста нет vision-энкодера. Выберите модель с поддержкой зрения.": "The writer has no vision encoder. Choose an image-capable model.",
    "Увеличиваем вставку RTX до размера исходника": "Upscaling the insert to the source size with RTX",
    "Узлы Studio и H3SLA": "Studio and H3SLA nodes",
    "Ускорение на GPU включено: запас видеопамяти проверен.": "GPU acceleration is enabled; available VRAM was checked.",
    "Участок готов к обсуждению.": "The section is ready to discuss.",
    "Выбранная модель доступна.": "The selected model is available.",
    "Сервер доступен, выбранной модели нет в списке.": "Server available. The selected model is missing from the list.",
    "Сервер доступен.": "Server available.",
    "Не удалось получить список моделей. Проверьте адрес, доступность сервера и ключ.": "Could not read the model list. Check the address, server and key.",
    "Подходящих физических сетей нет. Укажите адрес сервера вручную.": "No suitable physical network found. Enter the server address manually.",
    "Проверка прервана. Можно повторить поиск или указать адрес вручную.": "Search interrupted. Try again or enter an address manually.",
    "Серверы не найдены. Проверьте сервер или укажите его адрес вручную.": "No servers found. Check the server or enter its address manually.",
    "Этот поиск уже сменился. Обновите список серверов.": "A different search is active. Refresh the server list.",
    "Предыдущая проверка завершается. Повторите запуск.": "The previous check is finishing. Try again.",
    "Сначала сохраните адрес локального сервера.": "Save a local server address first.",
    "Не удалось запустить поиск.": "Could not start the search.",
    "Поиск серверов отключён.": "Server discovery is disabled.",
    "Указан адрес самой Studio. Выберите адрес сервера модели.": "This address belongs to Studio. Enter the model server address.",
    "Фильм собран и полностью проверен декодированием.": "Film assembled and verified by decoding the entire file.",
    "Цвет и яркость согласованы с исходником.": "Color and brightness were matched to the source.",
    "Цвет уже близок к исходнику.": "The color is already close to the source.",
    "Цвет уже совпадает: поправка не нужна.": "Color already matches; no correction is needed.",
    "Экономный режим: ускорение не требуется или недостаточно запаса видеопамяти. Генерация продолжается.": "Conservative mode: acceleration is unnecessary or there is not enough free VRAM. Generation continues.",
    "Эта версия не установилась; ожидается исправленный выпуск.": "This version failed to install; waiting for a corrected release.",
    "Эта модель без vision-энкодера. Выберите модель с картинками или скачайте её энкодер.": "This model has no vision encoder. Choose an image-capable model or download its encoder.",
    "Этап движка завершён. Для полной сборки повторите экспорт; принятые сцены сохранены.": "Engine stage complete. Export again to assemble the film. Accepted scenes are safe.",
    "Это обычный ComfyUI без Studio Bridge. Запустите движок студии.": "This ComfyUI lacks Studio Bridge. Start the Studio engine.",
    "Этот репозиторий требует вход или разрешение. Выберите открытый Hugging Face репозиторий либо локальный GGUF.": "This repository requires sign-in or permission. Choose a public Hugging Face repository or a local GGUF."
  };
  globalThis.studioMessage = value => {
    if (!globalThis.studioEnglish || typeof value !== 'string') return value;
    if (Object.hasOwn(messages, value)) return messages[value];
    const servers=/^Найдено серверов: (\d+)\.$/.exec(value);
    if(servers)return 'Servers found · '+servers[1];
    const processing = 'Обработка: ';
    if (value.startsWith(processing)) return 'Processing · ' + value.slice(processing.length);
    const gpu = 'Движок готов. Подтверждённая карта для загрузки основной модели: ';
    if (value.startsWith(gpu)) return 'Engine ready. Confirmed GPU for the main model · ' + value.slice(gpu.length);
    const missing = /^Выбранная модель H3 не найдена: (.+)\. Откройте «Модели H3» и обновите список\.$/.exec(value);
    if (missing) return 'Cannot find the selected H3 model (' + missing[1] + ').';
    return value;
  };
})();
