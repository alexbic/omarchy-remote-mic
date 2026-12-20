# Omarchy Remote Mic

[English](README.md) · **Русский**

**Используйте микрофон ноутбука для звонков и диктовки на Omarchy.** Звук идёт по существующему SSH-соединению. Нажмите на динамик в панели и в разделе **«Вход»** выберите `RemoteMic`, чтобы слышать все подключённые микрофоны, или одно устройство по имени. Дополнительный виджет и регистрация не нужны.

[Установка](docs/system.ru.md) · [Отправители](docs/clients.ru.md) · [Как это работает](docs/architecture.ru.md) · [Диагностика](docs/checks.ru.md) · [Безопасность](SECURITY.ru.md)

[![В меню Omarchy выбран RemoteMic, ниже виден канал MacBook Air M1](preview.png)](docs/audio-inputs.png)

*Один ноутбук, две строки:* `RemoteMic` — общий микс. `RemoteMic · MacBook Air M1` — отдельный канал ноутбука. [Весь раздел «Вход»](docs/audio-inputs.png).

## Установка

**Зависимости:** Omarchy Quattro с модулями PipeWire и IPC в Quickshell, Git, рабочий сеанс PipeWire и WirePlumber, `libpipewire-module-combine-stream`, Python 3.10+, `pw-cat`, `pw-dump` и настроенный SSH. Для примера на Mac нужны FFmpeg с AVFoundation и доступ терминала к микрофону. [Другие отправители](docs/clients.ru.md).

Перед включением проверьте исходники: плагин работает внутри оболочки рабочего стола. На **принимающем компьютере** выполните:

```sh
omarchy plugin add https://github.com/alexbic/omarchy-remote-mic.git --enable
omarchy-shell alexbic.remote-mic status
```

Плагин типа `service` по запросу проверяет локальный граф PipeWire. До первого подключения ожидается `idle`. Плагин не записывает звук, не выходит в сеть, не меняет вход по умолчанию и не устанавливает системные службы. Входящий вызов по SSH запускает приёмник независимо от службы диагностики.

## Передача с Mac

Для Personal войдите под владельцем рабочего стола Omarchy. Заранее сверьте ключ сервера и настройте вход по SSH-ключу. Замените `linux-box` на свой SSH-алиас. Команда запускает приёмник прямо из папки плагина, повторная установка не нужна.

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive" --name "MacBook Air M1"'
```

В приложении для звонков или диктовки выберите `RemoteMic`. **Для остановки передачи нажмите Ctrl+C на отправителе.** Выключение диктовки не останавливает микрофон. После отключения проверьте, на какой вход перешло приложение.

## Проверка подключения

Выполните `omarchy-shell alexbic.remote-mic status` на Omarchy. Пример для одного отправителя:

```json
{"state":"ready","channels":1,"mixers":1,"selected":"mix"}
```

`ready` подтверждает наличие узлов, но не слышимость речи. `selected` показывает вход рабочего стола, а не выбор конкретного приложения. Подписи устройств в ответ не попадают. [Значения полей и диагностика](docs/checks.ru.md).

## Режимы приёмника

| Режим | Кто передаёт | Путь к приёмнику |
|---|---|---|
| Personal · из плагина | Владелец сеанса без прав администратора | `~/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive` |
| Personal · отдельно | Тот же пользователь после `./install.sh --mode personal` | `~/.local/bin/remote-mic-receive` |
| System | Разрешённые SSH-логины из `remotemic-users` | `/usr/local/bin/remote-mic-receive` |

Оба режима смешивают все подключения одновременно. `--name` — необязательная подпись, **не проверка личности**. Режим выбирается путём к команде. Для [отдельной установки System](docs/system.ru.md) нужны systemd, sysusers, tmpfiles и Polkit. Установщик создаёт служебную учётную запись и сокет. Владелец рабочего стола включает пользовательский мост. Настройки SSH не меняются. Если приёмник уже работает, переустанавливать его ради плагина не нужно.

## Обновление и удаление

Перед `omarchy plugin update alexbic.remote-mic` проверьте изменения. Перед обновлением или удалением файлов остановите отправители. Если нужно убрать отдельно установленный приёмник, [сначала удалите его](docs/system.ru.md) из доверенной копии. Затем удалите плагин:

```sh
omarchy plugin disable alexbic.remote-mic
omarchy plugin remove alexbic.remote-mic
```

Отключение плагина выгружает только диагностику. Оно **не останавливает передачу и не отзывает SSH-доступ**. При удалении исчезает приёмник внутри папки плагина, но не отдельные установки Personal и System.

[Читать на сайте](https://alexbic.github.io/omarchy-remote-mic/index.ru.html) · [Автономное руководство](docs/index.ru.html) · [Разработка и тесты](DEVELOPMENT.ru.md) · [Лицензия MIT](LICENSE)
