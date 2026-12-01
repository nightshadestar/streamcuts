# Стримкат

Локальный редактор записей Twitch, Kick и YouTube на базе SharkyClips 1.2.78. Он ищет моменты по речи, звуку и доступному чату, готовит до трёх вариантов и рендерит лучший. Видео 1080×1920, исходный звук и вшитые субтитры идут в MP4. Готовый пост можно скопировать из карточки.

## Запуск на Windows

На стационарном ПК нужен Python 3.12 и полная сборка FFmpeg с libass. Для YouTube нужен Deno или Node.js 22+ в PATH. Если зависимости ещё не установлены, их можно установить через WinGet и открыть новый PowerShell.

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
winget install -e --id DenoLand.Deno
```

Из папки проекта:

```powershell
powershell -ExecutionPolicy Bypass -File .\start-streamcuts.ps1 -SetPin
powershell -ExecutionPolicy Bypass -File .\start-streamcuts.ps1 -Lan
```

На ПК откройте http://127.0.0.1:8766/. С ноутбука откройте тот же порт на IP стационарного ПК и введите пароль. В Windows Firewall разрешите входящий TCP 8766 для частной сети. Для работы только на ПК запустите скрипт без `-Lan`.

Один раз заполните «Шаблон ролика». Укажите абсолютный путь к папке с фонами на ПК, например `D:\Стримкат\Фоны`, и по желанию PNG. Для импорта с ПК укажите локальный путь. Для файла на ноутбуке используйте загрузку через браузер. Список каналов отслеживает готовые публичные записи, появившиеся после добавления. Загрузки, очередь, клипы и настройки сохраняются в `%USERPROFILE%\.streamcuts`. Для другой папки задайте `SHARKYCLIPS_HOME` до запуска.

Whisper использует локальную многоязычную модель. При первом запуске распознавания веса загружаются. Для выбора модели можно перед запуском задать `$env:STREAM_WHISPER_MODEL = 'small'`. Чтобы использовать уже скачанные файлы, задайте `STREAM_WHISPER_MODELS` на родительскую папку, например для `small/model.bin` и `small/tokenizer.json`.

Ollama необязательна. При доступной модели она проверяет самостоятельность фрагментов, уточняет границы и пишет пост на русском. Например, после установки и запуска Ollama выполните:

```powershell
ollama pull qwen3:4b
$env:STREAM_OLLAMA_MODEL = 'qwen3:4b'
powershell -ExecutionPolicy Bypass -File .\start-streamcuts.ps1 -Lan
```

Без Ollama программа использует текст из расшифровки и сигналы SharkyClips. Поиск имеет запасной вариант для слабого материала. В карточке можно посмотреть таймкоды остальных предложений. Twitch и Kick могут ограничивать срок хранения записи. YouTube может запросить авторизацию или проверку; в этом случае доступен импорт локального видео.

## Docker на стационарном ПК

В Docker Desktop выберите режим Linux containers. Создайте `media/backgrounds` в папке проекта и поместите туда фоны. Папка `media` доступна контейнеру по пути `/media`, поэтому укажите в шаблоне `/media/backgrounds`. Локальные видеозаписи из этой папки также доступны как `/media/имя.mp4`.

```powershell
docker compose build
docker compose run --rm streamcuts --set-pin
docker compose up -d
```

Готовый образ из артефакта Actions можно загрузить командой `docker load -i streamcuts-linux-amd64.tar.gz` и запустить через `docker compose up -d --no-build`. Состояние приложения и кэш Whisper хранятся в именованном томе. Контейнер использует CPU для Whisper. Для Ollama из контейнера Compose обращается к Docker Desktop через `host.docker.internal:11434`. Ollama на ПК должна принимать это подключение; адрес и модель задаются через `STREAM_OLLAMA_URL` и `STREAM_OLLAMA_MODEL`.

## Исходники

Очередь, мониторинг каналов, импорт, Whisper, анализ, ASS-субтитры и инструменты FFmpeg переиспользованы из [SharkyClips](https://github.com/utkualsir/sharkyclips) под MIT. Граф FFmpeg для двух независимых панелей адаптирован из подхода [FrameForge](https://github.com/tscupit/frameforge/blob/main/purffle_shorts/render.py) под MIT. См. [лицензию SharkyClips](LICENSE) и [лицензию FrameForge](LICENSE-FrameForge).
