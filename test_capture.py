import subprocess
import sys
import unittest
from capture_pcm import collect


class CaptureTests(unittest.TestCase):
    def test_sample_window_is_bounded(self):
        producer = 'import os,time;time.sleep(.1);os.write(1,bytes(120000));time.sleep(3)'
        with subprocess.Popen([sys.executable,'-c',producer], stdout=subprocess.PIPE) as p:
            raw, first = collect(p, 'delayed', timeout=2)
            self.assertEqual(len(raw), 96000)
            self.assertGreater(first, .05)
            self.assertIsNotNone(p.poll())

    def test_late_first_byte_still_gets_a_full_window(self):
        producer = ('import os,time;time.sleep(.42);os.write(1,bytes(36000));'
                    'time.sleep(.23);os.write(1,bytes(60000))')
        with subprocess.Popen([sys.executable, '-c', producer], stdout=subprocess.PIPE) as p:
            data, first = collect(p, 'late', timeout=.55)
            self.assertEqual(len(data), 96000)
            self.assertGreaterEqual(first, .4)

    def test_no_audio_reports_timing(self):
        with subprocess.Popen([sys.executable,'-c','import time;time.sleep(2)'], stdout=subprocess.PIPE) as p:
            with self.assertRaisesRegex(AssertionError, 'silent: 0/96000 bytes; first=None'):
                collect(p, 'silent', timeout=.1)
            self.assertIsNotNone(p.poll())
