# MiniMax Studio Lite 1.164

Код авторов Studio, включая интерфейс, сервер, пусковую программу и установщик, распространяется по [GNU AGPL версии 3](../LICENSE) без гарантий. [Условия остальных авторов](../licenses/THIRD-PARTY-NOTICES.md) сохраняются. Права на модели, обозначения и отдельный RTX Video SDK определяются их владельцами. Если вы предоставляете сетевой доступ к изменённой AGPL-версии, предложите её пользователям соответствующие исходники согласно § 13.

5 декабря 2026 года для Lite 1.164 оформлены исходники варианта с докачкой. Добавлен просмотр условий в установщике. Базовая ревизия Studio — `ccd922ed09ac0867dbfba45e4a0ed92fa4dc6c35`. Этот архив содержит изменения мастера, авторамки и установки поверх неё. Файлы интерфейса и Python редактируются непосредственно. В `publisher-source` находятся исходные пакеты Ultralytics 8.3.228 и 8.4.156, Platform 0.1.48 и THOP 2.1.6. Для авторамки Studio вызывает отдельный процесс. FaceRefine импортирует пакет внутри ComfyUI.

## Сборка в Windows x64

Скачайте [архив исходников Studio, ComfyUI и исходники FFmpeg](https://github.com/Dr-Beck/minimax-studio-lite/releases/tag/v1.164). Распакуйте архив Studio в отдельную папку. В корне архива находится точный manifest.json для трёх опубликованных частей. При работе с деревом репозитория скачайте этот файл из того же выпуска. Откройте PowerShell в корне. Для сборки EXE нужны компилятор .NET Framework 4.x и Python 3.12.

```powershell
powershell -NoProfile -File .\source\scripts\build_launcher.ps1
New-Item -ItemType Directory -Path .\out
Copy-Item .\manifest.json .\out\manifest.json
python -B -c "from pathlib import Path; import sys; sys.path.insert(0,'source/integrations/release-installer'); import package; package.compile_installer(Path('out').resolve(),'https://github.com/Dr-Beck/minimax-studio-lite/releases/download/v1.164/manifest.json')"
```

Пусковой EXE появится в `source/runtime/build`. Внешний установщик появится в `out`. Он содержит манифест, читает проверенные части рядом с EXE и получает недостающие из выпуска. Для своего выпуска укажите собственный HTTPS-адрес manifest.json при компиляции. При изменении содержимого частей заново соберите манифест и привязанный к нему EXE. Команда `python source/integrations/release-installer/package.py --help` показывает параметры упаковки очищенной папки Lite с актуальными BUILD.json и bundle-manifest.json.

Для разработки установите Lite в пустую папку. Остановите эту копию перед изменениями. В её корне находятся исполняемый Python-код, интерфейс и ресурсы. Перенесите туда изменённые файлы из source по относительным путям и при необходимости новый пусковой EXE. Сохраните собственные настройки. Запустите MiniMax Studio.exe и в мастере подключите модели или скачайте их у издателей. Исходные пакеты сторонних библиотек служат для изучения и пересборки. Версии и адреса загрузок мастера указаны в `integrations/release/lite-runtime-packages.json`.

English. Original Studio code is licensed under GNU AGPL version 3 only, without warranty. The PowerShell commands above build the launcher and the offline installer. Use the matching manifest and three release parts. Install into a separate folder for the runtime and models. Replace edited Python and frontend files there while Studio is closed. The other two source archives cover ComfyUI and FFmpeg. See the third-party notices for separate terms.


## Работа с этой редакцией

В установочных частях отсутствуют модуль RTX Video, веса H3 и личные настройки. В примере сохранены макет Kimodo и видео, созданное в MiniMax H3. Не переносите каталог data/private из рабочей установки.

Перед использованием H3 при запуске из исходников откройте в Studio страницу /h3-terms.html. Для локального клиента GET /api/h3-terms возвращает статус, версию условий и ссылку на текст. Только после явного решения пользователя клиент может передать accept=true и текущую version через POST /api/h3-terms/accept. Не включайте подтверждение в распространяемую копию.

POST /api/setup/automatic принимает JSON с confirmed=true и pack со значением base, full или rtx. Последний вариант устанавливает только модуль улучшения видео. GET по тому же адресу возвращает прогресс. Внешние лицензии относятся к компонентам, которые они сопровождают.
