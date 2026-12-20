"""Build a standalone Russian manual. Only the build needs Python-Markdown."""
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


def render(number, anchor, name):
    text = (DOCS / name).read_text()
    html = markdown.markdown(text, extensions=['tables', 'fenced_code'])
    html = html.replace('<table>', '<div class="tab"><table>').replace('</table>', '</table></div>')
    html = html.replace('href="../README.md"', 'href="#start"')
    for key, filename in PAGES:
        html = html.replace(f'href="{filename}"', f'href="#{key}"')
        html = html.replace(f'href="docs/{filename}"', f'href="#{key}"')
    for mode in ('Personal', 'System'):
        html = html.replace(f'<h2>{mode} ·', f'<h2 id="{mode.lower()}">{mode} ·')
    html = re.sub(r'<p><img alt="([^"]*)" src="([\w.-]+\.svg)"\s*/?></p>',
                  lambda m: figure(m[2], m[1]), html)
    return (f'<section id="{anchor}"><div class="eyebrow">{number:02} / 05</div>\n'
            + html + '\n<a class="top" href="#start">К выбору режима ↑</a></section>')


def main():
    template = (ROOT / 'tools/guide.html').read_text()
    sections = '\n'.join(render(i, *row) for i, row in enumerate(PAGES, 1))
    page = template.replace('{{overview}}', figure('overview.svg', 'Два независимых канала и один общий микрофон.')).replace('{{sections}}', sections)
    target = DOCS / 'index.html'
    if '--check' in sys.argv:
        if target.read_text() != page:
            raise SystemExit('Stale docs/index.html: run python3 tools/build_guide.py')
    else:
        target.write_text(page)


if __name__ == '__main__':
    main()
