# Проверка перед публикацией

## Исходники

- `remote-mic-receive` — приёмник и управление общим микшером. В Personal устанавливается в домашний каталог, в System запускается мостом как `/usr/local/lib/remotemic/receiver`.
- `system/remotemic.py` — три роли: клиент системного сокета, посредник и пользовательский мост. В System клиент в `/usr/local/bin/remote-mic-receive` — копия транспорта, не самого приёмника.
- `install.sh` запускает системный Python в изолированном режиме. Запускайте как исполняемый файл, не через `sh`. Шаблоны systemd генерируются функцией `configs`.

## Регрессия

Выполните [тесты и диагностику](docs/checks.md) из корня проекта под обычным пользователем. Для полного набора нужен Linux с systemd, sysusers, tmpfiles, Python 3, D-Bus и инструментами PipeWire. Для проверки System без изменения хоста используйте пустой приватный каталог и условный числовой UID:

```sh
stage=$(mktemp -d) || exit 1
./install.sh --mode system --desktop 2201 --destdir "$stage"
./install.sh --mode system --desktop 2201 --destdir "$stage" --uninstall
```

В таком режиме нет настоящих пользователей, смены владельцев файлов и запуска служб. Не копируйте это дерево поверх системы. На отдельной тестовой машине с systemd проверьте полную [установку](docs/system.md), отказ постороннему логину, смешивание двух разрешённых отправителей, обрыв одного потока, отзыв доступа после нового входа, перезапуск моста и удаление. Не меняйте рабочий SSH или основной аудиосеанс для тестов.

## Автономная страница

Отредактируйте `docs/*.md`, `SECURITY.md`, схемы и шаблон `tools/guide.html`. Для пересборки нужен Python-Markdown (проверено с 3.11.2). Для чтения достаточно браузера. Обновлённый HTML включите в тот же коммит.

```sh
python3 tools/build_guide.py
python3 tools/build_guide.py --check
python3 -B -m unittest -q test_guide
```

Откройте `docs/index.html` без сети. Проверьте обе карточки, ссылки, схемы и команды на узком и широком экране. Скрипт сборки не публикует файлы.

## GitHub Pages

Проверьте права на распространение и весь каталог `docs`: даже у закрытого репозитория сайт может быть публичным. В выбранном репозитории откройте **Settings → Pages → Deploy from a branch**, укажите существующую ветку с проверенной версией и папку `/docs`. В корне источника уже есть `index.html` и `.nojekyll`. После успешного развёртывания проверьте адрес через **Visit site**. Добавьте подтверждённую ссылку на руководство в README и поле Website репозитория. Файл `preview.png` можно использовать как иллюстрацию.

[Настройка источника публикации](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [Статические файлы и точка входа](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site)
