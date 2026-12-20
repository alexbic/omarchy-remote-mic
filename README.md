# Omarchy Remote Mic

**Микрофон ноутбука для звонков и диктовки на Linux.** Передавайте звук по SSH и выберите `RemoteMic` в штатном меню звука. Подключите ещё одно устройство — оба микрофона будут слышны без переключения.

[Установка и права](docs/system.md) · [Отправители](docs/clients.md) · [Схемы](docs/architecture.md) · [Диагностика](docs/checks.md)

![Два отправителя, два канала и один общий вход RemoteMic](docs/overview.svg)

> **Перед установкой:** если в `~/.local/bin` уже есть приёмник, установленный вручную, не удаляйте его. Сначала посмотрите [порядок перехода](docs/system.md).

## Выберите режим

| | Personal | System |
|---|---|---|
| Кто подключается по SSH | Владелец сеанса PipeWire | Разрешённые учётные записи из `remotemic-users` |
| Установка | Без прав администратора | Системный сокет и пользовательский мост |
| Когда использовать | Ваши устройства и одна учётная запись | Разные логины передают звук на один рабочий стол |

В обоих режимах подпись `--name` необязательна. Отдельного виджета нет. Нужны работающие SSH, PipeWire с `combine-stream`, WirePlumber и Python 3 на принимающем Linux. Звук передаётся непрерывно до остановки клиента. Передача не зависит от клавиши диктовки.

## Быстрый старт · Personal

**На принимающем Linux** из корня проверенной копии проекта. Для архива без прав исполнения сначала выполните `chmod +x install.sh remote-mic-receive system/remotemic.py`.

```sh
./install.sh --mode personal
```

**На Mac** разрешите терминалу доступ к микрофону и установите FFmpeg с AVFoundation. Замените `linux-box` на проверенный SSH-алиас. До запуска сверьте ключ сервера и настройте вход по ключу. Для System используйте [другую команду и настройте права](docs/system.md).

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.local/bin/remote-mic-receive" --name "MacBook Air M1"'
```

**На Linux** выберите `RemoteMic` в приложении. Второй пункт `RemoteMic · MacBook Air M1` — отдельный канал. Для остановки нажмите `Ctrl+C` на отправителе. Чтобы удалить Personal после остановки передачи, выполните `./install.sh --mode personal --uninstall`.

## Полное руководство

[Скачать или открыть локально `docs/index.html`](docs/index.html) — вся инструкция со схемами в одном HTML-файле. На GitHub этот файл открывается как исходник: скачайте его и откройте в браузере. Версия для чтения прямо на GitHub доступна в [Markdown](docs/system.md).

[Проверка проекта и настройка GitHub Pages](DEVELOPMENT.md) · [Модель доступа](SECURITY.md)
