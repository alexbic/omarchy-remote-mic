# Проверка перед публикацией

[English](DEVELOPMENT.md) · **Русский**

## Плагин Omarchy

`manifest.json` объявляет одну службу `Service.qml`. `Status.js` получает снимок графа по запросу. Для тестов нужны Omarchy, Qt 6 и Node.js:

```sh
omarchy plugin validate .
/usr/lib/qt6/bin/qmllint -I /usr/share/omarchy/shell Service.qml
node --test test_status.mjs
```

В изолированной сессии установите проверенную копию, проверьте `omarchy-shell alexbic.remote-mic status` при 0, 1 и 2 отправителях, выключите и включите плагин во время передачи. Проверьте удаление после остановки потоков.

## Исходники

- `remote-mic-receive` — приёмник и управление общим микшером. В Personal устанавливается в домашний каталог, в System запускается мостом как `/usr/local/lib/remotemic/receiver`.
- `system/remotemic.py` — три роли: клиент системного сокета, посредник и пользовательский мост. В System клиент в `/usr/local/bin/remote-mic-receive` — копия транспорта, не самого приёмника.
- `install.sh` запускает системный Python в изолированном режиме. Запускайте как исполняемый файл, не через `sh`. Шаблоны systemd генерируются функцией `configs`.

## Регрессия

Выполните [тесты и диагностику](docs/checks.ru.md) из корня проекта под обычным пользователем. Для полного набора нужен Linux с systemd, sysusers, tmpfiles, Python 3, D-Bus и инструментами PipeWire. Для проверки System без изменения хоста используйте пустой приватный каталог и условный числовой UID:

```sh
stage=$(mktemp -d) || exit 1
./install.sh --mode system --desktop 2201 --destdir "$stage"
./install.sh --mode system --desktop 2201 --destdir "$stage" --uninstall
```

В таком режиме нет настоящих пользователей, смены владельцев файлов и запуска служб. Не копируйте это дерево поверх системы. На отдельной тестовой машине с systemd проверьте полную [установку](docs/system.ru.md), отказ постороннему логину, смешивание двух разрешённых отправителей, обрыв одного потока, отзыв доступа после нового входа, перезапуск моста и удаление. Не меняйте рабочий SSH или основной аудиосеанс для тестов.

## Автономные страницы

Сохраняйте пары `*.md` и `*.ru.md` со взаимными ссылками. Отредактируйте `docs/*.md`, `SECURITY.md`, схемы и шаблон `tools/guide.html`. Для пересборки нужен Python-Markdown (проверено с 3.11.2). Для чтения достаточно браузера. Обновлённый HTML включите в тот же коммит.

```sh
python3 tools/build_guide.py
python3 tools/build_guide.py --check
python3 -B -m unittest -q test_guide
```

Откройте `docs/index.html` и `docs/index.ru.html` без сети. Проверьте обе карточки, ссылки, схемы и команды на узком и широком экране. Скрипт сборки не публикует файлы.

## GitHub Pages

Проверьте права на распространение и весь каталог `docs`: даже у закрытого репозитория сайт может быть публичным. В выбранном репозитории откройте **Settings → Pages → Deploy from a branch**, укажите существующую ветку с проверенной версией и папку `/docs`. В корне источника уже есть `index.html` и `.nojekyll`. После успешного развёртывания проверьте адрес через **Visit site**. Добавьте подтверждённую ссылку на руководство в README и поле Website репозитория. Файл `preview.png` можно использовать как иллюстрацию.

[Настройка источника публикации](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [Статические файлы и точка входа](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site)
