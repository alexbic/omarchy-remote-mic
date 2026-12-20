"""Validate the public docs tree and command syntax without opening microphones."""
from pathlib import Path
from html.parser import HTMLParser
import subprocess
import re
import unittest

ROOT = Path(__file__).resolve().parent


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.targets = []
        self.embeds = []

    def handle_starttag(self, tag, attrs):
        row = dict(attrs)
        if 'id' in row:
            self.ids.append(row['id'])
        if row.get('href', '').startswith('#'):
            self.targets.append(row['href'][1:])
        if 'src' in row:
            self.embeds.append(row['src'])


class GuideTests(unittest.TestCase):
    def test_single_page(self):
        for locale, filename, other in [('en', 'index.html', 'index.ru.html'),
                                        ('ru', 'index.ru.html', 'index.html')]:
            with self.subTest(locale=locale):
                self.check_guide(locale, filename, other)

    def check_guide(self, locale, filename, other):
        target = ROOT / 'docs' / filename
        self.assertTrue(target.is_file(), 'Missing offline GitHub Pages guide')
        parser = Links()
        page = target.read_text()
        parser.feed(page)
        self.assertEqual(parser.embeds, [])
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertFalse(set(parser.targets) - set(parser.ids))
        self.assertTrue({'start', 'install', 'clients', 'architecture', 'checks'} <= set(parser.ids))
        self.assertTrue((ROOT / 'docs/.nojekyll').exists())
        self.assertIn('--mode system', page)
        self.assertIn('--mode personal', page)

        self.assertIn(f'<html lang="{locale}">', page)
        self.assertIn(f'href="{other}"', page)
        self.assertNotRegex(page, r'href="(?!https:)[^"]+\.md"')
        self.assertEqual(page.count('<svg '), 4)
        self.assertIn('omarchy-shell alexbic.remote-mic status', page)
        self.assertRegex(page, r'<h2 id="personal">(?:Omarchy plugin|Плагин Omarchy)')
        self.assertIn('personal', parser.ids)
        self.assertIn('system', parser.ids)

    def test_public_commands(self):
        for f in [ROOT / 'README.md', *sorted((ROOT / 'docs').glob('*.md'))]:
            text = f.read_text()
            for link in re.findall(r'\]\(([^)]+)\)', text):
                if not link.startswith(('https:', '#')):
                    self.assertTrue((f.parent / link.split('#')[0]).is_file(), link)
            for block in re.findall(r'```sh\n(.*?)\n```', text, re.S):
                subprocess.run(['/bin/sh', '-n'], input=block, text=True, check=True)


if __name__ == '__main__':
    unittest.main()
