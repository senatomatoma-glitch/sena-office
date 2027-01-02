"""TEMPORARY runner network probe (deleted before merge)."""
import json
import ssl
import subprocess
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
        for u in ('https://api.ipify.org', 'https://api64.ipify.org'):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'curl/8'}), timeout=20) as r:
                    say('ip', u, r.read().decode()[:80])
            except Exception as e:
                say('ip_err', u, type(e).__name__, str(e)[:100])
        for u in ('https://r.jina.ai/https://example.com/', 'https://r.jina.ai/https://www.genkaya.net/s/schedule'):
            out = subprocess.run(['curl', '-sSL', '--compressed', '-m', '50', '-A', UA, '-o', '/tmp/b.txt',
                                  '-D', '/tmp/h.txt', '-w', '%{http_code}', u], capture_output=True, text=True)
            body = open('/tmp/b.txt', 'rb').read()[:400].decode('utf-8', 'replace').replace('\n', ' ')
            head = open('/tmp/h.txt', 'r', errors='replace').read()
            rl = [l.strip() for l in head.splitlines() if 'ratelimit' in l.lower()]
            say('jina', u, out.stdout, rl, body)
        for u in ('https://www.genkaya.net/s/schedule', 'https://hihouden.net/schedule',
                  'https://sumeragi-spa.com/schedule', 'https://mikado-spa.com/schedule',
                  'https://sukesukekan.com/schedule', 'https://eslove.jp/shop/32405/schedule',
                  'https://furupper1031.com/schedule/d5/'):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=25) as r:
                    data = r.read()
                say('direct', u, r.status, len(data), data[:120].decode('utf-8', 'replace').replace('\n', ' '))
            except Exception as e:
                say('direct_err', u, type(e).__name__, str(e)[:120])
        for p in ('https://api.allorigins.win/raw?url=https%3A%2F%2Fwww.genkaya.net%2Fs%2Fschedule',
                  'https://api.codetabs.com/v1/proxy?quest=https://www.genkaya.net/s/schedule',
                  'https://corsproxy.io/?url=https%3A%2F%2Fwww.genkaya.net%2Fs%2Fschedule',
                  'https://md.dhr.wtf/?url=https://www.genkaya.net/s/schedule'):
            out = subprocess.run(['curl', '-sSL', '--compressed', '-m', '45', '-A', UA, '-o', '/tmp/p.txt',
                                  '-w', '%{http_code}', p], capture_output=True, text=True)
            body = open('/tmp/p.txt', 'rb').read()[:300].decode('utf-8', 'replace').replace('\n', ' ')
            say('proxy', p, out.stdout, body)
        import sys
        sys.path.insert(0, 'work')
        import secret_fetch as sfc
        r = sfc.fetch_estama_week('30605')
        say('estama_week', r.get('error'), r.get('status'), r.get('bytes'), r.get('method'))


if __name__ == '__main__':
    unittest.main()
