"""Build two self-contained manuals. Only the build needs Python-Markdown."""
from pathlib import Path
import re
import sys
import markdown

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs'
PAGES = [('install', 'system.md'), ('clients', 'clients.md'),
         ('architecture', 'architecture.md'), ('checks', 'checks.md'),
         ('security', '../SECURITY.md')]


def figure(name, label):
    svg = (DOCS / name).read_text().strip()
    prefix = Path(name).stem + '-'
    for key in re.findall(r'\bid="([^"]+)"', svg):
        svg = svg.replace(f'id="{key}"', f'id="{prefix}{key}"')
        svg = svg.replace(f'url(#{key})', f'url(#{prefix}{key})')
    svg = re.sub(r'aria-labelledby="([^"]+)"', lambda m: 'aria-labelledby="' +
                 ' '.join(prefix + key for key in m[1].split()) + '"', svg)
    return (f'<figure tabindex="0" aria-label="{label}">{svg}'
            f'<figcaption>{label}</figcaption></figure>')


COPY = {
    'en': dict(guide='User guide', menu='Sections', language='Русский',
               intro='Send microphone audio from a laptop over SSH. Choose <strong>RemoteMic</strong> in a call or dictation app to hear all senders.',
               owner='Sign in as the desktop owner. Use the bundled receiver without administrator access.',
               multi='Different SSH accounts send to one desktop. An administrator grants access.',
               caption='Two independent channels feed one shared microphone.',
               how='Choose the shared mix or an individual named or numbered channel in the sound menu. To stop streaming, stop the sender, not just dictation.',
               top='Back to top', nav=['Overview', 'Setup', 'Senders', 'Diagrams', 'Checks', 'Security']),
    'ru': dict(guide='Руководство', menu='Разделы', language='English',
               intro='Передайте звук с ноутбука на Linux по SSH. В звонке или диктовке выберите <strong>RemoteMic</strong> — общий вход, в котором слышны все подключённые микрофоны.',
               owner='Вы входите по SSH под владельцем рабочего стола. Встроенный приёмник работает без прав администратора.',
               multi='Разные учётные записи передают звук на один рабочий стол. Доступ выдаёт администратор.',
               caption='Два независимых канала и один общий микрофон.',
               how='Выберите в меню звука общий вход или отдельный канал по имени или номеру. Чтобы отключить передачу, остановите отправителя, а не только диктовку.',
               top='Наверх', nav=['Обзор', 'Установка', 'Отправители', 'Схемы', 'Диагностика', 'Доступ']),
}


def localized(name, lang):
    path = Path(name)
    return str(path.with_suffix('.ru' + path.suffix)) if lang == 'ru' else name


def render(number, anchor, name, lang):
    text = (DOCS / localized(name, lang)).read_text()
    other = 'ru' if lang == 'en' else 'en'
    # Retain the Markdown language switch and jump to the matching section.
    switch = localized(Path(name).name, other)
    text = text.replace(f']({switch})', f']({localized("index.html", other)}#{anchor})')
    html = markdown.markdown(text, extensions=['tables', 'fenced_code'])
    html = html.replace('<table>', '<div class="tab"><table>').replace('</table>', '</table></div>')
    for key, filename in [('start', '../README.md'), *PAGES]:
        filename = localized(filename, lang)
        for prefix in ('', 'docs/'):
            html = html.replace(f'href="{prefix}{filename}"', f'href="#{key}"')
    if anchor == 'install':
        html = html.replace('<h2>', '<h2 id="personal">', 1)
    html = html.replace('<h2>System ·', '<h2 id="system">System ·', 1)
    html = re.sub(r'<p><img alt="([^"]*)" src="([\w.-]+\.svg)"\s*/?></p>',
                  lambda m: figure(m[2], m[1]), html)
    top = COPY[lang]['top']
    return (f'<section id="{anchor}"><div class="eyebrow">{number:02} / {len(PAGES):02}</div>\n'
            + html + f'\n<a class="top" href="#start">{top} ↑</a></section>')


def main():
    template = (ROOT / 'tools/guide.html').read_text()
    anchors = ['start', *(key for key, _ in PAGES)]
    for lang, labels in COPY.items():
        other = 'ru' if lang == 'en' else 'en'
        links = ''.join(f'<a href="#{key}">{label}</a>'
                        for key, label in zip(anchors, labels['nav'], strict=True))
        sections = '\n'.join(render(i, *row, lang) for i, row in enumerate(PAGES, 1))
        data = dict(labels, lang=lang, other=other, url=localized('index.html', other),
                    links=links, sections=sections,
                    overview=figure(localized('overview.svg', lang), labels['caption']))
        page = re.sub(r'{{(\w+)}}', lambda m: data[m[1]], template)
        target = DOCS / localized('index.html', lang)
        if '--check' in sys.argv:
            if not target.exists() or target.read_text() != page:
                raise SystemExit(f'Stale docs/{target.name}: run python3 tools/build_guide.py')
        else:
            target.write_text(page)


if __name__ == '__main__':
    main()
