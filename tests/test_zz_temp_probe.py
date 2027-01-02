"""TEMPORARY runner probe (deleted before merge)."""
import json
import re
import subprocess
import sys
import unittest
import urllib.request

UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 '
      '(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
H = {'User-Agent': UA, 'Accept-Language': 'ja-JP,ja;q=0.9,ko;q=0.8',
     'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'}


def say(*a):
    print('PROBE', *a, flush=True)


class TempProbe(unittest.TestCase):
    def test_probe(self):
        sys.path.insert(0, 'work')
        import secret_fetch as sfc
        for sid in ('51497', '51121'):
            r = sfc.fetch_estama_week(sid)
            say('week', sid, r.get('error'), r.get('status'), r.get('bytes'))
            text = r.get('text') or ''
            if text:
                m = re.search(r'<div[^>]*cast-schedule-row', text)
                say('week_sample', sid, text[m.start():m.start() + 1700] if m else text[:800])
        out = subprocess.run(['curl', '-sSL', '--compressed', '-m', '40', '-A', UA, '-o', '/tmp/tg.txt',
                              '-w', '%{http_code} %{size_download}',
                              'https://www-genkaya-net.translate.goog/s/schedule?_x_tr_sl=ja&_x_tr_tl=en&_x_tr_hl=ja'],
                             capture_output=True, text=True)
        try:
            body = open('/tmp/tg.txt', 'rb').read()[:200].decode('utf-8', 'replace').replace('\n', ' ')
        except Exception as e:
            body = str(e)
        say('translate_goog', out.stdout, body)
