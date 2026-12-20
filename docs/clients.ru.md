# Как передать звук с другого устройства

[English](clients.md) · **Русский**

[Установите приёмник](system.ru.md) на компьютере, где нужен звук. Выберите **один** способ отправки для каждого микрофона. Если запустить приложение и команду терминала с одним и тем же микрофоном, в микс могут попасть две копии голоса.

## Personal из папки плагина

Для встроенного приёмника вставьте эту строку в поле удалённой команды:

```sh
exec "$HOME/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive" --name "MacBook Air M1"
```

В примерах Personal ниже используется отдельная установка. Если у вас только плагин, замените `$HOME/.local/bin/remote-mic-receive` на `$HOME/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive`.

## Приложение с полем «Удалённая команда»

Обычного поля SSH недостаточно: клиент должен уметь захватывать звук и передавать его в стандартный ввод удалённой команды. Это параметры совместимого клиента, а не названия кнопок конкретной программы.

| Поле | Что указать |
|---|---|
| Сервер | Компьютер с Omarchy, например SSH-алиас `linux-box`, если программа читает настройки OpenSSH |
| Пользователь | Personal: владелец сеанса. System: разрешённый SSH-логин из `remotemic-users` |
| Доступ | Проверенный ключ сервера и настроенная аутентификация по SSH |
| Устройство записи | Микрофон на отправителе; разрешите приложению доступ к нему |
| Формат | PCM `s16le`, 48 000 Гц, моно, без заголовка и сжатия |
| Канал | SSH exec, PTY выключен; поток звука пишется в `stdin` |

**Personal с подписью** — скопируйте строку целиком в поле удалённой команды:

```sh
exec "$HOME/.local/bin/remote-mic-receive" --name "MacBook Air M1"
```

**Personal без подписи** — вместо предыдущей строки используйте:

```sh
exec "$HOME/.local/bin/remote-mic-receive"
```

**System:** укажите системный путь. Чтобы убрать подпись, опустите параметр и его значение.

```sh
exec /usr/local/bin/remote-mic-receive --name "Laptop"
```

Не добавляйте кавычки вокруг всей строки. Путь заканчивается сразу после `receive`, затем идут пробел, **два** дефиса и `name`. Для имени с пробелами нужна своя пара прямых кавычек. Имя в этом примере фиксированное. Для текста, который вводит пользователь, см. последний раздел.

Начните передачу и проверьте в Linux, что появился `RemoteMic`. Остановите отправку в приложении: канал исчезнет, а общий микрофон останется, если кто-то ещё передаёт звук.

## Терминал macOS · Personal

Выполните проверку `READY` из [инструкции по установке](system.ru.md). Во всех примерах замените `linux-box` до запуска. Эта команда использует стандартный микрофон, без видео:

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.local/bin/remote-mic-receive" --name "MacBook Air M1"'
```

В терминале внешние одинарные кавычки нужны: локальная оболочка передаёт всю удалённую команду в SSH как один аргумент. `$HOME` раскрывается на Linux, а не на Mac. Пример без подписи:

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.local/bin/remote-mic-receive"'
```

Чтобы выбрать другой микрофон, выведите список:

```sh
ffmpeg -hide_banner -f avfoundation -list_devices true -i ""
```

Найдите устройство в разделе аудио. Если его индекс `1`, замените `none:default` на `none:1`. Список устройств может содержать серийные номера: не публикуйте его целиком. Остановить передачу можно сочетанием `Ctrl+C`.

## Терминал macOS · System

Используйте логин из группы `remotemic-users`. Замените `sender@linux-box` на свою пару пользователя и сервера.

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes sender@linux-box \
  'exec /usr/local/bin/remote-mic-receive --name "MacBook Air M1"'
```

## Терминал Linux · Personal

На **другом** компьютере Linux с PipeWire и little-endian используйте `pw-record`. Выберите физический микрофон в настройках звука, проверьте `READY` и запустите:

```sh
pw-record --raw --rate 48000 --channels 1 --format s16 - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.local/bin/remote-mic-receive" --name "Linux Laptop"'
```

## Терминал Linux · System

```sh
pw-record --raw --rate 48000 --channels 1 --format s16 - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes sender@linux-box \
  'exec /usr/local/bin/remote-mic-receive --name "Linux Laptop"'
```

Если выбран не тот вход, посмотрите `wpctl status -n` на отправителе и добавьте после `pw-record` параметр `--target` с точным именем нужного источника. Не подавайте `RemoteMic` обратно на тот же приёмник. Для остановки нажмите `Ctrl+C`.

## Свой клиент, Windows и мобильные устройства

С Mac передачу на Linux проверяли вживую. Для Linux приведён пример команды; физические отправители на Linux, Windows и телефонах не проходили такую же проверку. Для собственного клиента достаточно следующего порядка действий:

1. Получите согласие на запись, откройте микрофон и преобразуйте сигнал в **моно, 48 000 отсчётов/с, знаковый 16-битный little-endian PCM**. Это 96 000 байт/с до накладных расходов SSH. Не передавайте WAV-заголовок, Opus, Base64, JSON или журналы вместе со звуком.
2. Проверьте ключ сервера. Откройте отдельный SSH-канал без псевдотерминала и запустите одну из команд выше. `-T` отключает PTY, а `-n` применять нельзя: он отключает чтение входного потока. `BatchMode=yes` запрещает интерактивные запросы, а `StrictHostKeyChecking=yes` требует заранее известного ключа сервера.
3. Пишите двоичные данные в `stdin` в темпе захвата. Обрабатывайте неполные записи. Читайте диагностический `stderr` отдельно. Не ждите приветствия или номера канала в `stdout`. Клиент не получает список подключений. При обрыве остановите захват и покажите ошибку, а не состояние «Подключено».
4. При выключении остановите захват, закройте `stdin` (EOF) и дождитесь завершения команды. Следующее подключение создаст новый канал. Не обрывайте сеансы других отправителей.

### Имя из формы

`--name "Laptop"` и `--name="Laptop"` равнозначны. Допускается до 64 печатных символов после обрезки обычных пробелов по краям, включая кириллицу. Переносы строк и табуляция недопустимы. Пустая строка, одни пробелы или отсутствие параметра дают номер. Подписи могут совпадать. Не помещайте в них секреты: они видны другим приложениям и могут попасть в список процессов.

OpenSSH передаёт **строку** удалённой оболочке. Проверка имени внутри приёмника происходит позже. Не склеивайте введённый текст с командой без экранирования и не применяйте `eval`. Для POSIX-совместимой удалённой оболочки в Python можно подготовить строку так:

```python
import shlex

def remote_command(label: str = "", *, system: bool = False) -> str:
    if label and not label.isprintable():
        raise ValueError("Недопустимые символы")
    label = label.strip()
    if len(label) > 64:
        raise ValueError("Слишком длинное имя")
    cmd = 'exec "$HOME/.local/bin/remote-mic-receive"'
    if system:
        cmd = 'exec /usr/local/bin/remote-mic-receive'
    return cmd + (" --name " + shlex.quote(label) if label else "")
```

Передавайте возвращённую строку как один аргумент процесса SSH без локальной оболочки. Сервер выбирайте из настроенных доверенных подключений, отдельно от имени. Если оболочка сервера другая, используйте её правила экранирования либо отключите произвольные имена.

[Диагностика](checks.ru.md) · [Как работает приёмник](architecture.ru.md)

Справочники: [FFmpeg / AVFoundation](https://ffmpeg.org/ffmpeg-devices.html) · [pw-record](https://docs.pipewire.org/page_man_pw-cat_1.html) · [OpenSSH](https://man.openbsd.org/ssh.1) · [параметры SSH](https://man.openbsd.org/ssh_config.5).
