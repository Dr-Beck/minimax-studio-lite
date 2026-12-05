"""Actionable render failures; keep raw diagnostics separate from the main message."""
def render_failure(entry):
    details = ''
    for item in entry.get('status', {}).get('messages', []):
        if isinstance(item, (list, tuple)) and len(item) == 2 and item[0] == 'execution_error' and isinstance(item[1], dict):
            error = item[1]
            details = (str(error.get('exception_type', '')) + ': ' + str(error.get('exception_message', '')))[:4000]
    low = details.lower()
    if any(x in low for x in ('out of memory', 'outofmemoryerror', 'cudamalloc', 'allocation failed')):
        message = 'Недостаточно памяти (OOM). В «Модели H3» выберите экономный режим памяти для выгрузки весов в RAM. Можно повторить те же параметры; если памяти всё ещё не хватает — уменьшить размер кадра, длительность или число референсов. Сохранённые дубли не изменились.'
    elif any(x in low for x in ('1455', 'paging file', 'pagefile', 'not enough memory resources')):
        message = 'Windows не хватило оперативной памяти или файла подкачки. Освободите RAM и проверьте свободное место и автоматический размер файла подкачки. Это не обязательно нехватка VRAM. Сохранённые дубли не изменились.'
    elif any(x in low for x in ('hostbuf', '1450', 'file_reader')):
        message = 'Windows не удалось прочитать веса модели. В «Подключениях» остановите MiniMax этой Studio и запустите снова, затем повторите этот дубль.'
    elif any(x in low for x in ('no module named', 'modulenotfound', 'dll', 'driver')):
        message = 'Не хватает компонентов MiniMax. Откройте «Подключения → Проверить компьютер» или распакуйте полный комплект заново.'
    elif any(x in low for x in ('filenotfound', 'no such file')) and any(x in low for x in ('.mp4', '.wav', '.png', '.jpg', '/takes/', '\\takes\\')):
        message = 'Не найден исходный медиафайл для обработки. Проверьте файл видео в папке проекта; подробности содержат его путь. Сохранённые дубли не изменены.'
    elif any(x in low for x in ('filenotfound', 'no such file', 'metadata incomplete', 'header too large')):
        message = 'Не найден или повреждён файл модели. Откройте «Подключения», проверьте папку MiniMax и список недостающих моделей.'
    else:
        message = 'MiniMax не смог создать этот дубль. Сохранённые видео доступны. Проверьте компьютер в «Подключениях»; причину можно раскрыть в технических подробностях.'
    return message, details
