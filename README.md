# Стримкат (StreamCuts)

Стримкат превращает русскоязычные записи стримов в вертикальные клипы 1080 × 1920. Обработка идёт на вашем ПК, а из веб-интерфейса можно скачать MP4 и скопировать текст для ручной публикации.

- Импортируйте локальный видеофайл, вставьте ссылку на запись или добавьте канал Twitch, Kick или YouTube.
- Настройте шаблон с отдельным видеофоном, субтитрами и необязательным PNG-баннером. Звук берётся из исходной записи.
- Просмотрите лучший момент и до двух запасных, скачайте клип и скопируйте заголовок, описание и хэштеги.

## Запуск

- [Windows](STREAMCUTS.md#запуск-на-windows) через `start-streamcuts.ps1` из папки проекта.
- [Docker Desktop](STREAMCUTS.md#docker-на-стационарном-пк) через Docker Compose. Готовый образ Linux amd64 доступен в [GitHub Actions](https://github.com/nightshadestar/streamcuts/actions/workflows/streamcuts-docker.yml).

## Авторы и лицензии

Стримкат использует движок [SharkyClips](https://github.com/utkualsir/sharkyclips) и подход к компоновке видео из [FrameForge](https://github.com/tscupit/frameforge). [Лицензия MIT SharkyClips](LICENSE) и [лицензия MIT FrameForge](LICENSE-FrameForge) включены в репозиторий.
