# Исходники штатных FFmpeg и FFprobe

Штатная пара `N-125299-gb2b37802a9-20260625` сохранена. Оба EXE в установленной Lite сверены с прежней поставкой. `--enable-gpl` и `--enable-version3` относятся к сборке для Windows x64, поэтому применима GPLv3-or-later.

| Файл | SHA-256 |
| --- | --- |
| `ffmpeg.exe` | `754a10ce2fc4a8c974ff492b351f58c02d35124d1d602fcf30f561fb1bd0f579` |
| `ffprobe.exe` | `1b3aa5d83d945594b8cec869aed4509f7a5c6e91ac49be650a952284a271ac54` |

## Восстановление исходников

- Ядро FFmpeg содержит ревизию `b2b37802a9f448748ebd09d95fe3bfec115431b4`. [Исходники FFmpeg](https://github.com/FFmpeg/FFmpeg/commit/b2b37802a9f448748ebd09d95fe3bfec115431b4).
- Исторический запуск от 25 июня 2026 года использовал рецепт BtbN `bfcf840002eb1cf68ed626657db2d250cf62e8a2`. Генерация `win64 gpl` из этой ревизии восстановила 81 флаг `--enable-*` и `--disable-*` в том же порядке, что у готовой пары. [Запуск сборки](https://github.com/BtbN/FFmpeg-Builds/actions/runs/28171285509). [Рецепт, патчи и скрипты](https://github.com/BtbN/FFmpeg-Builds/tree/bfcf840002eb1cf68ed626657db2d250cf62e8a2).
- Сохранены `historical-input-recipes.tsv`, `recipe-verification.json` и контрольные суммы архивов компонентов. Для AMF выделены заголовки `amf/public/include`, использованные при сборке, с Git-хешами. LAME получен из SVN по ревизии 6531. Все 234 файла Xvid 2202 совпали по размеру и SHA-1 с официальным SVN. В архиве 93 входа исторического рецепта и 16 отдельных архивов вложенных зависимостей.
- Для тегов `v1.4.352` Vulkan Headers и `v4.1.0` Mbed TLS установлены точные коммиты. Официальный исходный архив Mbed TLS сверён по SHA-256 издателя. Он включает TF-PSA-Crypto и Framework из закреплённых Git-подмодулей. Их ревизии указаны в `SOURCE-INDEX.json`. Отдельная ревизия Vulkan Headers для libplacebo сохранена рядом с исходниками Vulkan Headers 1.4.352. [Vulkan Headers](https://github.com/KhronosGroup/Vulkan-Headers/tree/015e25c3c91b70eb1a754d36fb14c4ba6ad9b0b9) · [Выпуск Mbed TLS 4.1.0](https://github.com/Mbed-TLS/mbedtls/releases/tag/mbedtls-4.1.0).
- В `build.sh` издателя ветка FFmpeg подвижная. При воспроизведении следует закрепить указанную ревизию FFmpeg перед `configure`, variant `win64 gpl`, дату `20260625` и параметры из `FFmpeg-buildconf.txt`. Использованы MinGW x64, GCC 15.2.0 и crosstool-NG `1.28.0.23_185f348`. Исходный CI обращался к `base-win64:latest`. Дайджест именно того контейнера, первоначальный ZIP пары EXE и кэш CI не сохранены. Повторная компиляция не проводилась.

До раздачи той же пары требуется доступный получателям комплект соответствующих исходников с этим рецептом, правками и инструкциями. Оригинальные материалы, включая условия статически связанных частей, нужно сохранить вместе с исходниками. Пользовательский релиз должен вести на конкретный подготовленный комплект. [Правила FFmpeg](https://ffmpeg.org/legal.html). [GNU GPLv3, §§ 1 и 6](https://www.gnu.org/licenses/gpl-3.0.html#section1).

## Исходники статически связываемых библиотек GCC

Оба EXE сообщают GCC 15.2.0 и crosstool-NG `1.28.0.23_185f348`. BtbN сохранил конфигурацию MinGW x64 с `-static-libgcc` и `-static-libstdc++`. В параметрах обоих EXE указано `--extra-libs=-lgomp`. В каталоге `toolchain/` внутри ZIP находятся официальный `gcc-15.2.0.tar.xz` и `crosstool-ng-185f3483e0e5028357b131fb97c4331551a70a1e.tar.gz` с патчами. В исходниках GCC сохранены `libgcc`, `libstdc++-v3`, `libgomp`, `COPYING3` и `COPYING.RUNTIME`. Каталоги патчей и исходная конфигурация `images/base-win64/ct-ng-config` позволяют сверить версию компилятора и изменения из рецепта. SHA-512 архива GCC совпадает с опубликованной GNU. Это дополняет исходники библиотек. Точный образ исторической сборки и побайтовая повторная компиляция прежней пары EXE остаются неподтверждёнными. [Исходники GNU](https://gcc.gnu.org/pub/gcc/releases/gcc-15.2.0/) · [Ревизия crosstool-NG](https://github.com/crosstool-ng/crosstool-ng/commit/185f3483e0e5028357b131fb97c4331551a70a1e).

## Как проверить рецепт из ZIP

Сверьте SHA-256 `FFmpeg-N-125299-corresponding-source-candidate.zip` с ведомостью контрольных сумм релиза и распакуйте ZIP в новую папку. Из этой папки в Bash выполните:

```bash
tar -xzf BtbN-build-bfcf840.tar.gz
cd FFmpeg-Builds-bfcf840002eb1cf68ed626657db2d250cf62e8a2
bash generate.sh win64 gpl
diff -u --strip-trailing-cr ../generated-win64-gpl.Dockerfile Dockerfile
```

Эта проверка пересоздаёт Dockerfile и сопоставляет его с сохранённым. Команды `ffmpeg.exe -hide_banner -buildconf` и `ffprobe.exe -hide_banner -buildconf` выводят параметры штатных EXE. В обоих случаях 81 флаг `--enable-*` и `--disable-*` совпадает с `FF_CONFIGURE` в Dockerfile и с `FFmpeg-buildconf.txt`.

Для компиляции рецепт BtbN использует Docker Buildx. `download.sh` готовит входы в `.cache/downloads`, `makeimage.sh win64 gpl` собирает образ зависимостей, `build.sh win64 gpl` компилирует и упаковывает FFmpeg. `SOURCE-INDEX.json` связывает архивы компонентов с исходными ревизиями и этапами. `historical-input-recipes.tsv` фиксирует команды получения и их SHA-256, которые образуют имена файлов кэша. Архивы компонентов хранят сами исходники. Образ `base-win64:latest` и исходные контейнерные кэши исторического запуска в ZIP отсутствуют.

При самостоятельной сборке закрепите `b2b37802a9f448748ebd09d95fe3bfec115431b4` сразу после клонирования FFmpeg в `build.sh` и используйте `--extra-version=20260625` в вызове `configure`. Точный дайджест базового образа от 25 июня неизвестен. Сверка Dockerfile подтверждает рецепт и параметры. Контрольные суммы выше относятся к штатным EXE из Lite. [Инструкция BtbN](https://github.com/BtbN/FFmpeg-Builds/tree/bfcf840002eb1cf68ed626657db2d250cf62e8a2#how-to-make-a-build).

## Состав медиакомпонентов Lite 1.164

Штатная пара лежит в `runtime/bin`. Studio запускает эти EXE как отдельные процессы. Соответствующие исходники, исторический рецепт и условия сборки находятся в [FFmpeg-N-125299-corresponding-source-candidate.zip](https://github.com/Dr-Beck/minimax-studio-lite/releases/download/v1.164/FFmpeg-N-125299-corresponding-source-candidate.zip) рядом с установщиком.

При инвентаризации одной из сборок Lite 1.164 проверены 81 448 файлов. Сверка имён и строк в 1 421 нативном файле выявила FFmpeg только в штатной паре EXE. Проверены также 12 внутренних архивов с содержимым.

Мастер получает ещё 24 пути с FFmpeg в четырёх колёсах напрямую с PyPI. Это EXE из `imageio-ffmpeg` 0.4.9, DLL OpenCV 5.0.0.93, восемь DLL Decord 0.6.0 и две установки семи одних и тех же DLL из PyAV 18.0.0. Точные адреса четырёх колёс, размеры, SHA-256 и список устанавливаемых файлов указаны в `integrations/release/lite-runtime-packages.json`. Условия и уведомления этих колёс доступны вместе с файлами их издателей. [Ведомость сторонних компонентов](THIRD-PARTY-NOTICES.md).
