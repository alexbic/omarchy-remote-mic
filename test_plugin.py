"""Packaging and bilingual navigation checks; does not launch the desktop."""
import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent


class PluginTests(unittest.TestCase):
    def test_service_package(self):
        self.assertTrue((ROOT / 'manifest.json').is_file())
        m = json.loads((ROOT / 'manifest.json').read_text())
        self.assertEqual(m['schemaVersion'], 1)
        self.assertEqual(m['id'], 'alexbic.remote-mic')
        self.assertEqual(m['kinds'], ['service'])
        self.assertEqual(m['entryPoints'], {'service': 'Service.qml'})
        for key in ('name', 'author', 'version', 'description', 'license'):
            self.assertTrue(m[key].strip())
        for name in ('Service.qml', 'Status.js', 'LICENSE', 'preview.png'):
            self.assertTrue((ROOT / name).is_file(), name)
        self.assertEqual(len(list(ROOT.glob('preview.*'))), 1)
        self.assertTrue((ROOT / 'remote-mic-receive').stat().st_mode & 0o100)

    def test_languages(self):
        for en in ['README.md', 'DEVELOPMENT.md', 'SECURITY.md', 'docs/system.md',
                   'docs/checks.md', 'docs/clients.md', 'docs/architecture.md']:
            english = ROOT / en
            russian = english.with_suffix('.ru.md')
            self.assertTrue(russian.is_file(), russian.name)
            for path, other in [(english, russian), (russian, english)]:
                text = path.read_text()
                self.assertIn(f']({other.name})', '\n'.join(text.splitlines()[:5]), path)
                for link in re.findall(r'\]\(([^)]+)\)', text):
                    if not link.startswith(('https:', '#')):
                        self.assertTrue((path.parent / link.split('#')[0]).is_file(), link)
                for code in re.findall(r'```sh\n(.*?)\n```', text, re.S):
                    subprocess.run(['/bin/sh', '-n'], input=code, text=True, check=True)
                if en == 'README.md':
                    for cmd in ['omarchy plugin add', 'omarchy plugin remove alexbic.remote-mic',
                                'omarchy-shell alexbic.remote-mic status', 'preview.png', 'LICENSE']:
                        self.assertIn(cmd, text)
            self.assertEqual(re.findall(r'```sh\n(.*?)\n```', english.read_text(), re.S),
                             re.findall(r'```sh\n(.*?)\n```', russian.read_text(), re.S), en)
