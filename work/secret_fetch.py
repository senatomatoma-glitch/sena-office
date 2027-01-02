#!/usr/bin/env python3
"""비밀놀이 초고속 병렬 수집기.

- 2026-11-28 월간 기준: 에스타마 월간 TOP5(梅田·日本橋·難波·心斎橋 出張 + 4지역 통합 出張/접객) 가게 31곳
  (가게 목록은 work/secret_cache.json 이 확정 — 랭킹 수집은 폐지, 캐시의 월간 리스트 사용)
- 등록 11개 가게 + 월간 TOP5 신규 가게(10곳)의 공식/포털 재적·출근·요금 페이지
- 인물 이미지가 로컬에 없을 때만 downloads/secret-photos/ 로 다운로드
- work/secret_live.json (수집 결과) + work/secret_fetch_report.json (성공/실패·소요·fallback)

사용: python3 work/secret_fetch.py [--quick] [--max-age MIN] [--no-images] [--workers 18] [--out work/secret_live.json]
"""
import os, re, sys, json, time, ssl, subprocess, datetime, hashlib, threading, tempfile, copy
import urllib.request, urllib.error, urllib.parse
import html
from concurrent.futures import Future, ThreadPoolExecutor, as_completed

_HOST_SEM = {}
_ESTAMA_BLOCK = {'fails': 0}   # 연속 혜잡 페이지 → 이번 실행에서는 에스타마 주간 뷰 중단
_ESTAMA_PAUSE = [0]           # 혜잡으로 쉬었다 재시도한 횟수
# r.jina.ai 익명 한도는 IP당 20회/60초(x-ratelimit-limit: 20, 20;w=60)다.
# 2.2초 간격(≈27회/분)은 스스로 한도를 넘어 429 와 60초 일시정지를 만들었다 — 3.05초로 맞춘다.
# JINA_API_KEY 가 있으면 인증 헤더(500 RPM)로 보내고 간격을 줄인다. 키는 출력·오류에 남기지 않는다.
JINA_KEY = (os.environ.get('JINA_API_KEY') or '').strip()
_JINA_SEM = threading.Semaphore(int(os.environ.get('SECRET_JINA_PAR', '4' if JINA_KEY else '2')))
_JINA_GAP = float(os.environ.get('SECRET_JINA_GAP', '0.3' if JINA_KEY else '3.05'))
_JINA_LOCK = threading.Lock()
_JINA_LAST = [0.0]

_READER_PAUSE_UNTIL = [0.0]
_READER_QUEUE, _READER_PAUSED, _READER_UNAUTHORIZED = -2, -3, 401
# 401 은 대상 페이지가 아니라 리더가 이 러너의 egress IP 를 거부한 것이다
# (AuthenticationRequiredError, IP 평판). 한 번 확인되면 이번 실행의 남은 리더 요청은 보내지 않고
# 같은 실패로 기록한다. 리더 전용 호스트는 대기열(20 RPM)에서 기다릴 시간을 넉넉히 준다.
_READER_AUTH_BLOCKED = [0.0]
READER_AUTH_WINDOW = 300.0
JINA_ONLY_BUDGET_SECONDS = 240
JINA_REQUEST_MAX_SECONDS = 60

# 이번 러너의 공유 경로(리더 IP 거부·레이트리밋·estama WAF 403)에서 오는 실패.
# 대상 가게의 결함이 아니므로 소스별 연속 실패(30분 쿨다운)에 넣지 않는다.
SHARED_TRANSPORT_CAUSES = frozenset({
    'reader_http_401', 'reader_http_403', 'reader_http_429', 'reader_http_451',
    'reader_denied', 'reader_limited', 'reader_queue', 'reader_paused',
    'week_get_http_403', 'week_post_http_403', 'week_page_http_403',
    'week_get_http_429', 'week_post_http_429', 'week_get_http_503', 'week_post_http_503',
    'week_busy'})


def jina_auth_headers():
    return ['Authorization: Bearer ' + JINA_KEY] if JINA_KEY else []


def _reader_auth_blocked():
    return bool(_READER_AUTH_BLOCKED[0]) and time.monotonic() - _READER_AUTH_BLOCKED[0] < READER_AUTH_WINDOW


def _jina_curl(url, timeout=45):
    """Queue time, provider cooldown and the HTTP request share one deadline."""
    started = time.monotonic()
    if _reader_auth_blocked():
        return '', 0.0, _READER_UNAUTHORIZED
    deadline = started + timeout
    if not _JINA_SEM.acquire(timeout=timeout):
        return '', timeout, _READER_QUEUE
    try:
        while True:
            if not _JINA_LOCK.acquire(timeout=max(0, deadline - time.monotonic())):
                return '', timeout, _READER_QUEUE
            try:
                now = time.monotonic()
                if _reader_auth_blocked():
                    return '', now - started, _READER_UNAUTHORIZED
                if _READER_PAUSE_UNTIL[0] > now:
                    return '', now - started, _READER_PAUSED
                wait = _JINA_LAST[0] + _JINA_GAP - now
                if now + max(0, wait) + 1 > deadline:
                    return '', now - started, _READER_QUEUE
                if wait <= 0:
                    _JINA_LAST[0] = now
                    break
            finally:
                _JINA_LOCK.release()
            # Let a concurrent response publish its rate limit during this gap.
            time.sleep(wait)
        remaining = int(deadline - time.monotonic())
        if remaining <= 0:
            return '', timeout, _READER_QUEUE
        result = _curl(JINA + url, max(1, min(remaining, JINA_REQUEST_MAX_SECONDS)),
                       headers=jina_auth_headers())
        text, _, rc = result
        if rc == 401:
            _READER_AUTH_BLOCKED[0] = time.monotonic()
        elif rc == 429 or '429 Too Many Requests' in text[:400] or 'Consecutive error' in text[:400]:
            with _JINA_LOCK:
                _READER_PAUSE_UNTIL[0] = max(_READER_PAUSE_UNTIL[0], time.monotonic() + 60)
        return result
    finally:
        _JINA_SEM.release()


def _reader_error(rc, text):
    if rc == _READER_PAUSED:
        return 'reader_paused'
    if rc == _READER_QUEUE:
        return 'reader_queue'
    if rc == 0:
        return 'short_reader_page' if 'Markdown Content' in text else 'reader_invalid_body'
    if 400 <= rc < 600:
        return 'reader_http_' + str(rc)
    return {6: 'reader_dns', 28: 'reader_timeout', 35: 'reader_tls',
            60: 'reader_tls', -1: 'reader_process'}.get(rc, 'reader_transport')


UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 '
      '(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JINA = 'https://r.jina.ai/'
# 직접 접속이 막히는 호스트 → 리더 프록시 우선
BLOCKED_HOSTS = {'www.genkaya.net', 'genkaya.net', 'hihouden.net', 'sumeragi-spa.com', 'mikado-spa.com',
                 'www.sumeragi-spa.com', 'www.mikado-spa.com', 'sukesukekan.com'}
CACHE_PATH = os.path.join(BASE, 'work/secret_cache.json')
WEEK_CACHE_PATH = os.path.join(BASE, 'work/secret_week_cache.json')
WEEK_DAYS = int(os.environ.get('SECRET_WEEK_DAYS', '7'))   # 오늘 포함 7일(오늘~+6)
# 7일치 날짜별 페이지를 주는 CMS — 기본 베이스 URL(가게 schedule_url 이 있으면 그것을 우선)
WEEK_BASE_URL = {
    'genkaya': 'https://www.genkaya.net/s/schedule',
    'hihouden': 'https://hihouden.net/schedule',
    'kimiiro': 'https://kimiiro-dress-spa.com/schedule',
    'superhappy': 'https://super-happy.net/schedule',
    'aromadoll': 'https://aroma-dole.com/schedule',
}
# 오늘(day 0) 출근표를 다른 경로로 안 받는 가게 — 날짜별 페이지에 day=0 을 포함시킨다
DAY0_ADAPTERS = {'cream'}
WEEK_TTL = int(os.environ.get('SECRET_WEEK_TTL', '1500'))  # 내일 이후 스케줄 캐시(초)
WDAY = ['월', '화', '수', '목', '금', '토', '일']
JST_TZ = datetime.timezone(datetime.timedelta(hours=9))
PHOTO_DIR = os.path.join(BASE, 'downloads/secret-photos')
LOGO_DIR = os.path.join(BASE, 'downloads/secret-logos')
LIVE_CACHE_SCHEMA = 1
FULL_REFRESH_SECONDS = 6 * 60 * 60
DISCOVERY_RECHECK_SECONDS = 15 * 60
GET_BUDGET_SECONDS = 75
FAILURE_THRESHOLD = 3
COOLDOWN_SECONDS = 30 * 60

CUP_ORDER = {'A': 1, 'B': 2, 'C': 3, 'D': 4, 'E': 5, 'F': 6, 'G': 7, 'H': 8, 'I': 9, 'J': 10, 'K': 11}
ESTAMA_AREAS = {'2704': '難波', '2703': '日本橋', '2702': '心斎橋'}
PERIODS = {'daily': '', 'weekly': 'weekly/', 'monthly': 'monthly/'}


# ---------------------------------------------------------------- http
def _request_headers():
    return {'User-Agent': UA, 'Accept-Language': 'ja-JP,ja;q=0.9,ko;q=0.8',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'}


def _failed_response(url, reason, seconds=0):
    return dict(url=url, method=None, status=0, text='', bytes=0, seconds=seconds, error=reason)


def _empty_response(result):
    return not result.get('bytes') or not (result.get('text') or '').strip()


class RunResponseCache:
    """One collection's identical public GETs share one retry/fallback sequence.

    Parser tasks are not deduplicated: each receives its own response dictionary.
    The cookie/CSRF weekly POST collector has different request semantics and is
    deliberately not routed through this cache. Construct a new instance per run.
    """
    def __init__(self, fetcher=None):
        self.fetcher = fetcher or http_get
        self._lock = threading.Lock()
        self._requests = {}
        self.reused = 0

    def __call__(self, url, timeout=20):
        host = re.sub(r'^https?://', '', url).split('/')[0]
        key = ('GET', url, timeout, tuple(sorted(_request_headers().items())),
               host in BLOCKED_HOSTS, JINA)
        with self._lock:
            future = self._requests.get(key)
            owner = future is None
            if owner:
                future = Future()
                self._requests[key] = future
            else:
                self.reused += 1
        if owner:
            try:
                # http_get already retries transport failures. Only retry an
                # escaped I/O exception or an empty *success* once here, shared
                # by every parser for that exact request.
                started = time.monotonic()
                for _ in range(2):
                    try:
                        result = self.fetcher(url, timeout=timeout)
                        if result['status'] != 200 or not _empty_response(result):
                            break
                        reason = 'empty response'
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        reason = type(exc).__name__
                    elapsed = time.monotonic() - started
                    result = _failed_response(url, reason, elapsed)
                    if elapsed >= GET_BUDGET_SECONDS - timeout:
                        break
                future.set_result(result)
            except BaseException as ex:
                future.set_exception(ex)
        return copy.deepcopy(future.result())


def _curl(url, timeout=25, headers=None):
    t0 = time.time()
    try:
        command = ['curl', '-sSL', '--compressed', '-m', str(timeout), '-A', UA, '-w', '%{http_code}']
        for header in headers or []:
            command.extend(['-H', header])
        command.append(url)
        r = subprocess.run(command, capture_output=True, timeout=timeout + 5)
        body, status = r.stdout[:-3], r.stdout[-3:]
        if r.returncode or status != b'200':
            return '', time.time() - t0, r.returncode or int(status)
        return body.decode('utf-8', errors='replace'), time.time() - t0, 0
    except Exception:
        return '', time.time() - t0, -1


def _busy_body(host, txt):
    """에스타마가 트래픽 과다(900) 페이지를 200으로 돌려줄 때가 있다 — 성공으로 치지 않는다."""
    if host != 'estama.jp' or not txt:
        return False
    return ('Server Too Busy' in txt) or ('Error 900' in txt) or ('混み合' in txt)


def _verified_short_schedule(text, url):
    """A compact reader result still needs exact route and schedule evidence."""
    from urllib.parse import urlsplit
    if urlsplit(url).path.rstrip('/') not in ('/schedule', '/s/schedule') or 'Markdown Content:' not in text:
        return False
    source = re.search(r'(?mi)^URL Source:[ \t]*(\S+)', text)
    if not source or source.group(1) != url:
        return False
    visible = text.split('Markdown Content:', 1)[1]
    if ERROR_PAGE.search(text) or not re.search('出勤|スケジュール|SCHEDULE', visible, re.I):
        return False
    compact = re.sub(r'\s+', '', visible)
    return bool(_DATE_CLOSED.search(compact) or _NO_LIST.search(compact)
                or _CALL_ONLY.search(compact)
                or (re.search(r'/profile(?:\?|/)', visible) and _SHIFT_RANGE.search(visible)))


def http_get(url, timeout=20):
    """직접 → curl → r.jina.ai 순 폴백. dict(method, status, text, bytes, seconds, error)"""
    host = re.sub(r'^https?://', '', url).split('/')[0]
    out = dict(url=url, method=None, status=None, text='', bytes=0, seconds=0.0, error=None)
    t0 = time.time()
    if host in BLOCKED_HOSTS:
        order = ['jina']
        # 리더 전용 호스트는 20 RPM 대기열을 기다릴 시간을 넉넉히 준다(대부분의 리더 작업은 여기서 나온다).
        deadline = time.monotonic() + max(GET_BUDGET_SECONDS, JINA_ONLY_BUDGET_SECONDS)
    else:
        order = ['urllib', 'curl', 'jina']
        deadline = time.monotonic() + GET_BUDGET_SECONDS
    # 호스트별 동시 접속 제한 (에스타마는 병렬 과다 시 900 혼잡 페이지)
    _HOST_SEM.setdefault(host, threading.Semaphore(3 if host in ('estama.jp', 'ranking-mensesthe.jp') else 8))
    attempts = 4 if host == 'estama.jp' else 2
    for attempt in range(attempts):
        if time.monotonic() >= deadline:
            break
        if host == 'estama.jp':
            time.sleep(0.3 + (hash(threading.get_ident() + attempt) % 5) * 0.12)
        if not _HOST_SEM[host].acquire(timeout=max(0, deadline - time.monotonic())):
            if attempt == 0:
                out['_skipped'] = 'deferred'
            break
        try:
            for m in order:
                remaining = int(deadline - time.monotonic())
                if remaining <= 0:
                    if attempt == 0 and m == order[0]:
                        out['_skipped'] = 'deferred'
                    break
                if m == 'urllib':
                    try:
                        req = urllib.request.Request(url, headers=_request_headers())
                        with urllib.request.urlopen(req, timeout=min(timeout, remaining)) as r:
                            data = r.read()
                        txt = data.decode('utf-8', errors='replace')
                        if len(txt) > 3000:
                            if _busy_body(host, txt):
                                out['error'] = 'estama busy (900)'
                            else:
                                out.update(method='urllib', status=200, text=txt, bytes=len(data),
                                           seconds=time.time() - t0)
                                return out
                        else:
                            out['error'] = 'short body'
                    except Exception as e:
                        out['error'] = f'{type(e).__name__}: {e}'
                elif m == 'curl':
                    txt, sec, rc = _curl(url, min(timeout, remaining))
                    if rc == 0 and len(txt) > 3000 and not _busy_body(host, txt):
                        out.update(method='curl', status=200, text=txt, bytes=len(txt.encode('utf-8')),
                                   seconds=time.time() - t0)
                        return out
                    if rc == 0 and _busy_body(host, txt):
                        out['error'] = 'estama busy (900)'
                    else:
                        out['error'] = (out.get('error') or '') + f' | curl rc={rc}' + (' Could not resolve' if rc == 6 else '')
                elif m == 'jina':
                    # One attempt per outer pass, at most two per URL. Never
                    # retry denial or a rate limit. Other hosts keep running.
                    if attempt >= 2:
                        continue
                    txt, sec, rc = _jina_curl(url, remaining)
                    head = (txt or '')[:400]
                    if rc == 403 or 'OperationNotAllowed' in head:
                        return _failed_response(url, 'reader_denied', time.time() - t0)
                    if rc == 429 or '429 Too Many Requests' in head or 'Consecutive error' in head:
                        return _failed_response(url, 'reader_limited', time.time() - t0)
                    if (rc == 0 and 'Markdown Content' in txt
                            and (len(txt) > 3000 or _verified_short_schedule(txt, url))):
                        out.update(method='jina', status=200, text=txt, bytes=len(txt.encode('utf-8')),
                                   seconds=time.time() - t0, error=None)
                        return out
                    out['error'] = _reader_error(rc, txt)
                    if rc in (_READER_QUEUE, _READER_PAUSED) or (400 <= rc < 500 and rc != 408):
                        result = _failed_response(url, out['error'], time.time() - t0)
                        if not attempt and order == ['jina'] and rc in (_READER_QUEUE, _READER_PAUSED):
                            result['_skipped'] = 'deferred'
                        return result
                if m != 'jina' and ('name resolution' in (out.get('error') or '') or 'Could not resolve' in (out.get('error') or '')):
                    continue  # DNS가 죽어도 jina 프록시로는 읽히는 호스트가 있으므로 jina는 계속 시도
        finally:
            _HOST_SEM[host].release()
        if (not attempt and host != 'estama.jp' and out.get('error') in
                ('reader_http_500', 'reader_http_502', 'reader_http_503', 'reader_http_504')):
            delay = 3.0 + (hash(url) % 5) * 0.25
            if time.monotonic() + delay + 1 >= deadline:
                break
            time.sleep(delay)
        if host == 'estama.jp' and out.get('error') and attempt + 1 < attempts:
            time.sleep(min(5.0 + attempt * 3.0, max(0, deadline - time.monotonic())))
    out['seconds'] = time.time() - t0
    out['status'] = 0
    return out


# ---------------------------------------------------------------- utils
def jst_now():
    """항상 JST(UTC+9) 기준 현재 시각(naive) — GitHub Actions 러너가 UTC여도 날짜·요일이 하루 밀리지 않게."""
    return datetime.datetime.now(JST_TZ).replace(tzinfo=None)


def norm_name(s):
    if not s:
        return ''
    s = s.replace('\u3000', ' ').strip()
    s = re.sub(r'\s*\d+分\s*\d+円.*$', '', s)
    s = re.sub(r'★\s*\d+', '', s)
    s = re.sub(r'[（(]\s*\d+\s*[)）]', '', s)
    s = re.sub(r'【.*?】', '', s)
    s = re.sub(r'^日本橋\s+|^難波\s+|^梅田\s+|^心斎橋\s+', '', s)
    s = s.replace('♡', '').replace(' ', '').replace('\u3000', '')
    return s.strip()


def people_order_key(person):
    """Retain shop/cup/age precedence, with stable names for otherwise equal rows."""
    return (person['shop'], -(CUP_ORDER.get(person.get('cup') or '', 0)), person.get('age') or 99,
            norm_name(person.get('name') or ''), person.get('name') or '', person.get('url') or '')


def to_min(hhmm):
    m = re.match(r'^(\d{1,2}):(\d{2})$', hhmm or '')
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi


def close_min(open_s, close_s):
    o, c = to_min(open_s), to_min(close_s)
    if o is None or c is None:
        return o, c
    while c <= o:
        c += 1440
    return o, c


# ---------------------------------------------------------------- estama
EXCLUDED_ESTAMA_SHOP_IDS = {'25295', '50297'}  # バンクスパ(남성 제모 살롱), イコールラブ♡(사기 회사, 세나 지시 영구 제외)


def parse_estama_shop_ranking(text):
    i = text.find('main_ranking_list')
    if i < 0:
        return []
    seg = text[i:]
    out = []
    for m in re.finditer(r'ranking_list__badge-(\d+).*?<a href="https://estama\.jp/shop/(\d+)/">\s*(.*?)\s*</a>', seg, re.S):
        rank, sid, name = int(m.group(1)), m.group(2), re.sub(r'<[^>]+>', '', m.group(3)).strip()
        if sid in EXCLUDED_ESTAMA_SHOP_IDS:
            continue
        out.append(dict(rank=rank, shop_id=sid, name=name))
        if len(out) >= 18:
            break
    return out


def parse_estama_therapist_ranking(text, area):
    out = []
    blocks = re.split(r'therapist_rank_no(\d+)', text)
    for i in range(1, len(blocks) - 1, 2):
        rank, b = int(blocks[i]), blocks[i + 1]
        links = re.search(r'<a href="https://estama\.jp/shop/(\d+)/cast/(\d+)/">', b)
        if not links:
            continue
        sid, pid = links.groups()
        nm = re.search(r'<span class="cast_name">\s*<a[^>]*>(.*?)</a>', b, re.S)
        st = re.search(r'right_side_cast_st">(.*?)</div>', b, re.S)
        shopname = re.search(r'<span class="shop_name">\s*(.*?)\s*</span>', b, re.S)
        st = re.sub(r'<[^>]+>', ' ', st.group(1)) if st else ''
        st = re.sub(r'\s+', ' ', st).strip()
        cup = re.search(r'\(([A-K])\)', st)
        ht = re.search(r'T(\d{3})', st)
        age = re.search(r'\((\d{2})\)\s*$', st)
        out.append(dict(rank=rank, shop_id=sid, pid=pid, name=re.sub(r'<[^>]+>', '', nm.group(1)).strip() if nm else '',
                        cup=cup.group(1) if cup else None,
                        height=int(ht.group(1)) if ht else None,
                        age=int(age.group(1)) if age else None,
                        area=area, shop_name=re.sub(r'<[^>]+>', '', shopname.group(1)).strip() if shopname else '',
                        url=f'https://estama.jp/shop/{sid}/cast/{pid}/'))
    return out


def parse_estama_cast(text, shop_key, sid):
    """에스타마 점포 セラピスト一覧 — 재적·나이·컵·키·신인·이미지 URL."""
    out = {}
    _idx = 0
    # 'すべて' 탭(전체 재적)만 사용 — 앞쪽 本日出勤 탭의 순서와 섞지 않는다
    j = text.find('item_therapist_all')
    if j > 0:
        text = text[j:]
    for m in re.finditer(
            r'<a href="https://estama\.jp/shop/%s/cast/(\d+)/#CastProfile"(?: class="([^"]*)")?\s*>.*?'
            r'<img class="therapist__img" src="([^"]+)"[^>]*alt="([^"]*)".*?'
            r'<h4 class="therapist_name tc">\s*(.*?)\s*</h4>.*?'
            r'<p class="details tc">\s*<span>(.*?)</span>' % sid, text, re.S):
        pid, cls, img, alt, h4, det = m.groups()
        cls = cls or ''
        if pid in out:
            continue
        h4 = re.sub(r'<[^>]+>', '', h4)
        nm = re.sub(r'[（(]\s*\d+\s*[)）]', '', h4).strip()
        nm = re.sub(r'[☆★]?\s*体験入店$', '', nm).strip()
        age = re.search(r'[（(](\d+)[)）]', h4)
        cup = re.search(r'B\.\d+\(([A-K])\)', det)
        ht = re.search(r'T\.(\d{2,3})', det)
        rec = dict(pid=pid, order=_idx, name=nm, age=int(age.group(1)) if age else None,
                   cup=cup.group(1) if cup else None,
                   height=int(ht.group(1)) if ht else None,
                   new=('batch_newface' in cls),
                   img=img, url=f'https://estama.jp/shop/{sid}/cast/{pid}/')
        _idx += 1
        out[pid] = rec
    return out


# ---------------------------------------------------------------- estama 월간 TOP5 (주 1회 자동 교체)
# 4지역(梅田 2701·日本橋 2703·難波 2704·心斎橋 2702) 월간 出張 랭킹에서 PR 배너·PR 피드·おすすめ(badge-recommend)를
# 뺀 실제 1~5위만 골라 '월간 슬롯'으로 관리한다. 수동(fixed) 등록 가게는 건드리지 않는다.
MONTHLY_AREAS = (('2701', '梅田'), ('2703', '日本橋'), ('2704', '難波'), ('2702', '心斎橋'))
MONTHLY_RANK_URL = 'https://estama.jp/kansai/ranking/shop/{area}/delivery/monthly/'
MONTHLY_SERVICE_URL = 'https://estama.jp/kansai/ranking/shop/service/{area}/delivery/monthly/'
MONTHLY_TOP_N = 5                # 4지역 出張 人気 월간 TOP5 — 주 1회 갱신 판단은 scripts/run_secret_sync.py 가 한다
MONTHLY_SERVICE_N = 3            # 4지역 出張 おもてなし(접객) 월간 TOP3 — 인기 TOP5와 함께 편입
MONTHLY_STATE_V = 2              # v1: 인기 TOP5만 → v2: 인기 TOP5 + 접객 TOP3 (v1 상태는 다음 실행에서 자동 재갱신)
MONTHLY_BASIS = 'estama 4지역 出張 인기 월간 TOP5 + 出張 おもてなし(접객) 월간 TOP3 — PR(배너·피드·おすすめ)·풋케어 등 비멘즈에스테·영구제외 업체 제외'
# おもてなし 랭킹에 섞여 드는 비멘즈에스테 업소(풋케어·네일 등) — 이름으로 걸러 낸다(세나 지시 2026-11-28)
NON_ESTHE_NAME_RE = re.compile(r'フット|ネイル|脱毛|整体|足つぼ|リフレ')
MONTHLY_STATE_PATH = os.path.join(BASE, 'work/secret_monthly.json')


def _monthly_blocked(name, sid):
    """영구 제외 업체(EXCLUDED_ESTAMA_SHOP_IDS) + 비멘즈에스테(풋케어·네일 등) 업소."""
    return str(sid) in EXCLUDED_ESTAMA_SHOP_IDS or bool(NON_ESTHE_NAME_RE.search(name or ''))


def parse_estama_monthly_top(text, limit=MONTHLY_TOP_N, scan=10):
    """月間 랭킹 — 실제 순위 배지만. PR 배너(li.list_item_A_wrap 배너)·PR 피드(is_pr_icon)·
    おすすめ 배지(badge-recommend)는 제외. 영구 제외·비멘즈에스테 업체를 건너뛴 뒤 상위 limit 곳을 채운다(예: 心斎橋 1·5위 제외 → 6위까지)."""
    i = text.find('<ul class="main_ranking_list">')
    if i < 0:
        return []
    rows = []
    for part in re.split(r'<li(?=[\s>])', text[i:]):
        if not part.strip() or 'is_pr_icon' in part or 'badge-recommend' in part:
            continue
        b = re.search(r'ranking_list__badge[^>]*>\s*<i>(\d+)</i>', part)
        if not b:
            continue
        rank = int(b.group(1))
        if rank > scan:
            continue
        nm = re.search(r'main_details_shop_name">\s*<a href="https://estama\.jp/shop/(\d+)/">\s*(.*?)\s*</a>',
                       part, re.S)
        if not nm:
            continue
        sid = nm.group(1)
        name = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', nm.group(2))).strip()
        if not name or _monthly_blocked(name, sid):
            continue
        rows.append(dict(rank=rank, shop_id=sid, name=name))
    rows.sort(key=lambda r: r['rank'])
    out, seen = [], set()
    for r in rows:
        if r['shop_id'] in seen:
            continue
        seen.add(r['shop_id'])
        out.append(r)
        if len(out) >= limit:
            break
    return out


def parse_estama_shop_brief(text):
    """에스타마 샵 페이지(/shop/{sid}/) — 상호·지역·전화·공식 홈페이지·평균 예산·대표 이미지."""
    out = {}
    h = re.search(r'<div class="shop-head">\s*<h2>\s*(.*?)\s*</h2>', text, re.S) \
        or re.search(r'<h1[^>]*>\s*(.*?)\s*</h1>', text, re.S)
    if h:
        out['name'] = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', h.group(1))).strip()
    am = re.findall(r'https://estama\.jp/kansai/shoplist/(\d+)/', text)
    if am:
        known = [x for x in am if x in dict(MONTHLY_AREAS)]
        out['area_id'] = (known or am)[0]
        out['area'] = dict(MONTHLY_AREAS).get(out['area_id']) or ''
    tel = re.search(r'tel:([0-9\-]{8,})', text)
    if tel:
        out['phone'] = tel.group(1)
    hp = re.search(r'公式ホームページ\s*</dt>\s*<dd>\s*<a[^>]*href="\s*(https?://[^"]+?)\s*"', text, re.S)
    if hp:
        out['official_url'] = hp.group(1)
    bg = re.search(r'_budget">\s*(\d+)\s*分\s*/\s*([\d,]+)\s*円', text)
    if bg:
        out['budget_min'] = int(bg.group(1))
        out['budget_yen'] = int(bg.group(2).replace(',', ''))
    img = re.search(r'<img src="(https://img\.estama\.jp/shop_data/\d+/shop/[^"]+)"', text)
    if img:
        out['logo_url'] = img.group(1)
    return out


def parse_estama_menu_120(text):
    """料金ページ(/menu/)의 120분 코스 금액 — '120 分</dt><dd>¥18,000' 형 우선, 없으면 텍스트 표기."""
    for pat in (r'120\s*分\s*</dt>\s*<dd>\s*&\s*yen;\s*([\d,]+)',
                r'120\s*分[^<]{0,40}?&\s*yen;\s*([\d,]+)',
                r'120\s*分[^<]{0,40}?¥\s*([\d,]+)'):
        m = re.search(pat, text or '')
        if m:
            try:
                return int(m.group(1).replace(',', ''))
            except Exception:
                pass
    return None


def detect_official_adapter(url):
    """공식 사이트 첫 페이지로 우리 공통 CMS 패턴 판별 — gal(/list/profile?uid=)·gcms(/s/profile?lid=)·brand(/therapist/)."""
    if not url:
        return None
    r = http_get(url)
    if r['status'] != 200 or len(r['text']) < 500:
        return None
    t = r['text']
    host = re.sub(r'^https?://', '', url).split('/')[0]
    base = 'https://' + host
    if re.search(r'/list/profile\?uid=\d+', t):
        return dict(adapter='gal', host=base, cast_url=base + '/list/', schedule_url=base + '/schedule/')
    if re.search(r'/s/profile\?lid=\d+', t):
        return dict(adapter='gcms', host=base, cast_url=base + '/s/girl', schedule_url=base + '/s/schedule/')
    if '/therapist/' in t or '__worktime' in t:
        return dict(adapter='brand', host=base, cast_url=base + '/therapist/', schedule_url=base + '/schedule/')
    return None


def _host_of(url):
    return re.sub(r'^https?://', '', (url or '')).split('/')[0].lower()


def _unique_shop_key(name, shops, sid):
    base = re.sub(r'\s+', ' ', name or '').strip() or f'estama {sid}'
    keys = {s.get('key') for s in shops}
    return base if base not in keys else f'{base} ({sid})'


def _match_by_name(shops, name, area):
    """에스타마 id가 없는 가게(예: 공식/포털만 등록된 수동 가게)를 랭킹 상호로 찾는다 — 같은 지역만."""
    n = norm_name(name)
    best, best_len = None, 0
    for s in shops:
        if area and s.get('area') and s.get('area') != area:
            continue
        for cand in (s.get('key') or '', s.get('name') or ''):
            c = norm_name(cand)
            if len(c) < 4 or c not in n:
                continue
            if len(c) > best_len:
                best, best_len = s, len(c)
    return best


def build_new_monthly_entry(sid, ranking_name, area, cache, notes, log=print):
    """TOP5에 새로 들어온 가게 — 에스타마 샵 페이지에서 공식 URL·전화·요금을 뽑고 CMS 패턴이면 공식 어댑터로 연결."""
    r = http_get(f'https://estama.jp/shop/{sid}/', timeout=30)
    brief = parse_estama_shop_brief(r['text']) if r['status'] == 200 else {}
    name = brief.get('name') or ranking_name
    area = brief.get('area') or area
    official = brief.get('official_url') or ''
    price120 = None
    m = http_get(f'https://estama.jp/shop/{sid}/menu/', timeout=30)
    if m['status'] == 200:
        price120 = parse_estama_menu_120(m['text'])
    base_price = price120 or brief.get('budget_yen')
    shops = cache.get('shops') or []
    key = _unique_shop_key(name, shops, sid)
    entry = dict(
        key=key, name=name, area=area, estama=sid,
        official_url=official or f'https://estama.jp/shop/{sid}/',
        phone=brief.get('phone') or '',
        logo_url=brief.get('logo_url') or '',
        price_free=base_price, free_course='120분',
        transport_note='미확인(자동 편입)',
        adapter='estama', fixed=False, monthly=True, active=True,
        auto_enrolled=True,
        enrolled_at=datetime.datetime.now(JST_TZ).strftime('%Y-%m-%dT%H:%M'),
        source='estama monthly TOP5',
        price=dict(base=base_price or 0, minutes=120, nomi=0, transport=0, hotel=0,
                   hotel_included=False,
                   detail=(f"자동 편입: 에스타마 표기 120분 {base_price:,}엔 (지명·교통 미확인)"
                           if base_price else '자동 편입: 요금 미확인')),
    )
    # 공식 사이트가 이미 다른 가게(같은 브랜드 타 지점 등)에 등록돼 있으면 재적 목록이 겹치므로 estama 어댑터 유지
    hosts = {_host_of(s.get('official_url')): s for s in shops
             if _host_of(s.get('official_url')) not in ('', 'estama.jp')}
    cms = None
    if official and _host_of(official) in hosts:
        dup = hosts[_host_of(official)]
        notes.append(f"{name}({sid}): 공식 {_host_of(official)} 는 '{dup.get('key')}'와 같은 사이트 → estama 어댑터로 편입")
    elif official:
        cms = detect_official_adapter(official)
    if cms:
        entry.update(adapter=cms['adapter'], cast_url=cms['cast_url'], schedule_url=cms['schedule_url'],
                     system_url=cms['host'] + '/system/',
                     official_site=dict(kind=cms['adapter'] + '_cards', host=cms['host'],
                                        cast=cms['cast_url'], list=cms['cast_url']))
        notes.append(f"{name}({sid}): 공식 {cms['host']} → {cms['adapter']} 어댑터 자동 연결")
    log(f"[monthly] +신규 {name}({sid}, {area}) adapter={entry['adapter']} 정가={base_price}")
    return entry


def load_monthly_state():
    try:
        with open(MONTHLY_STATE_PATH, encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get('shops'), list):
            return d
    except Exception:
        pass
    return None


def save_monthly_state(state):
    try:
        os.makedirs(os.path.dirname(MONTHLY_STATE_PATH), exist_ok=True)
        with open(MONTHLY_STATE_PATH, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
        return True
    except Exception as e:
        print(f'[monthly] state write failed: {e}')
        return False


def refresh_monthly_top5(prev=None, sleep_s=1.2, log=print):
    """4지역 出張 랭킹을 새로 긁어 상태를 만든다 — 인기 월간 TOP5 + おもてなし(접객) 월간 TOP3.
    일부 지역/랭킹 실패 시 그 지역은 직전 목록 유지, 전부 실패 시 직전 상태를 그대로 돌려준다(가게가 통째로 내려가지 않게)."""
    prev = prev if isinstance(prev, dict) else {}
    prev_areas = prev.get('areas') or {}
    prev_by_sid = {str(x.get('shop_id')): x for x in (prev.get('shops') or [])}
    try:
        cache = load_cache()
    except Exception:
        cache = {'shops': [], 'people': []}
    notes, areas, flat = [], {}, []
    ok = 0
    for area_id, area_name in MONTHLY_AREAS:
        old_area = prev_areas.get(area_id) or {}
        lists = {}
        for src, url_tpl, limit in (('popular', MONTHLY_RANK_URL, MONTHLY_TOP_N),
                                    ('service', MONTHLY_SERVICE_URL, MONTHLY_SERVICE_N)):
            url = url_tpl.format(area=area_id)
            r = http_get(url, timeout=30)
            rows = parse_estama_monthly_top(r['text'], limit=limit, scan=40) if r['status'] == 200 else []
            if rows:
                ok += 1
            else:
                old = (old_area.get('service_shops' if src == 'service' else 'shops') or [])
                old = [x for x in old if (x.get('src') or 'popular') == src]
                rows = [dict(rank=x.get('rank'), shop_id=str(x.get('shop_id')), name=x.get('name')) for x in old]
                notes.append(f"{area_name} {'접객' if src == 'service' else '인기'}: 랭킹 수집 실패({r.get('error') or r['status']}) → "
                             + ('직전 목록 유지' if rows else '직전 목록 없음'))
            for x in rows:
                x['src'] = src
            lists[src] = dict(rows=rows, url=url)
            log(f"[monthly] {area_name}({area_id}) {'접객' if src == 'service' else '인기'} {len(rows)}곳: " +
                ', '.join(f"{x['rank']}.{x['name']}({x['shop_id']})" for x in rows))
            time.sleep(sleep_s)
        # 인기 TOP5 먼저, 접객 TOP3는 인기에 없는 가게만 뒤에 붙인다(같은 가게는 인기 라벨 유지)
        merged, seen = [], set()
        for src in ('popular', 'service'):
            for x in lists[src]['rows']:
                sid = str(x['shop_id'])
                if sid in seen:
                    continue
                seen.add(sid)
                merged.append(dict(x, src=src))
        areas[area_id] = dict(area=area_name, shops=merged,
                              service_shops=[x for x in merged if x.get('src') == 'service'],
                              url=lists['popular']['url'], service_url=lists['service']['url'])
    if ok == 0 and (prev.get('shops')):
        log('[monthly] 4지역 모두 실패 — 직전 상태 유지')
        return prev
    by_sid = {}
    for s in cache.get('shops') or []:
        for f in ('estama', 'week_estama', 'estama_cast'):
            v = str(s.get(f) or '')
            if v:
                by_sid.setdefault(v, s)
    by_key = {s.get('key'): s for s in cache.get('shops') or []}
    for area_id, area_name in MONTHLY_AREAS:
        for row in areas[area_id]['shops']:
            sid = str(row['shop_id'])
            item = dict(shop_id=sid, name=row['name'], area=area_name, rank=row['rank'], area_id=area_id,
                        src=row.get('src') or 'popular')
            shop = by_sid.get(sid) or _match_by_name(cache.get('shops') or [], row['name'], area_name)
            if shop:
                item.update(key=shop['key'], matched='curated')
            else:
                old = prev_by_sid.get(sid) or {}
                entry = old.get('entry')
                if not isinstance(entry, dict) or not entry.get('key'):
                    entry = build_new_monthly_entry(sid, row['name'], area_name, cache, notes, log)
                    if entry:
                        cache.setdefault('shops', []).append(entry)
                        by_key[entry['key']] = entry
                        by_sid[sid] = entry
                if entry:
                    item.update(key=entry['key'], matched='new', entry=entry)
                else:
                    item.update(matched='unresolved')
                    notes.append(f"{area_name} {row['rank']}위 {row['name']}({sid}): 자동 편입 실패 — 이번 주 제외")
            flat.append(item)
    state = dict(
        v=MONTHLY_STATE_V,
        updated_at=datetime.datetime.now(JST_TZ).strftime('%Y-%m-%dT%H:%M:%S+09:00'),
        basis=MONTHLY_BASIS,
        areas=areas, shops=flat, notes=notes,
    )
    save_monthly_state(state)
    log(f"[monthly] updated {state['updated_at']} — {len(flat)}곳 "
        f"(인기 {sum(1 for x in flat if x.get('src') == 'popular')}, "
        f"접객 {sum(1 for x in flat if x.get('src') == 'service')}, "
        f"curated {sum(1 for x in flat if x.get('matched') == 'curated')}, "
        f"new {sum(1 for x in flat if x.get('matched') == 'new')})")
    return state


def merge_monthly_shops(cache, state):
    """캐시의 가게 목록에 월간 슬롯을 적용 — fixed(수동)는 항상 유지, 월간 슬롯만 TOP5로 교체."""
    if not isinstance(state, dict) or not state.get('shops'):
        return cache
    shops = [dict(s) for s in (cache.get('shops') or [])]
    by_key = {s.get('key'): s for s in shops}
    by_sid = {}
    for s in shops:
        for f in ('estama', 'week_estama', 'estama_cast'):
            v = str(s.get(f) or '')
            if v:
                by_sid.setdefault(v, s)
    live_keys, live_sids = set(), set()
    for m in state['shops']:
        sid = str(m.get('shop_id') or '')
        s = by_key.get(m.get('key') or '') or by_sid.get(sid) \
            or _match_by_name(shops, m.get('name') or '', m.get('area') or '')
        if s is None:
            entry = m.get('entry')
            if not isinstance(entry, dict) or not entry.get('key'):
                continue
            s = dict(entry)
            s['key'] = _unique_shop_key(s['key'], shops, sid)
            shops.append(s)
            by_key[s['key']] = s
            by_sid[sid] = s
        if not s.get('estama'):
            s['estama'] = sid
        s['active'] = True
        s['monthly'] = True
        s['monthly_rank'] = m.get('rank')
        if not s.get('fixed'):        # 수동 등록 가게의 상호·지역·랭킹 라벨은 그대로 둔다
            if m.get('area'):
                s['area'] = m['area']
            _src = '접객' if m.get('src') == 'service' else '인기'
            s['rank_label'] = f"에스타마 {m.get('area') or s.get('area')} 출장 {_src} 월간 {m.get('rank')}위"
        live_keys.add(s['key'])
        live_sids.add(str(s.get('estama') or ''))
    for s in shops:
        if s.get('fixed'):
            s['active'] = True
            continue
        if not (s.get('monthly') or s.get('estama')):
            continue
        if s['key'] in live_keys or str(s.get('estama') or '') in live_sids:
            continue
        if s.get('active'):
            s['active'] = False
            s['dropped_at'] = datetime.datetime.now(JST_TZ).strftime('%Y-%m-%d')
            s['drop_reason'] = 'monthly TOP5 이탈'
    out = dict(cache)
    out['shops'] = shops
    return out


def parse_estama_schedule_today(text):
    """Read one name/age/time group. Never pair a name with another row."""
    out = {}
    pieces = [html.unescape(v).strip() for v in re.split(r'<[^>]+>', _INVISIBLE.sub('', text))]
    pieces = [v for v in pieces if v]
    person = re.compile(r'^([^()（）\n]{1,50}?)\s*[(（]\s*\d{1,2}\s*[）)]\s*(.*)$')
    for i, token in enumerate(pieces):
        m = person.match(token)
        used = 1
        if not m and i+1 < len(pieces) and re.fullmatch(r'[(（]\s*\d{1,2}\s*[）)]', pieces[i+1]):
            m = person.match(token+pieces[i+1])
            used = 2
        if not m:
            continue
        tail = ' '.join([m.group(2)] + pieces[i+used:i+used+3]).strip()
        pair = _POSTED_RANGE.match(tail)
        if pair:
            out[norm_name(m.group(1))] = dict(open=pair[1], close=pair[2])
    return out


# ---------------------------------------------------------------- mensesthe
# Reader pages use different layouts for the roster and the numbered ranking.
# Scope them to their own section and to canonical profile links for this shop.
_MS_IMAGE = re.compile(r'!\[[^\]\n]{0,256}\]\((https://[^\s()<>]{1,1024})\)')
_MS_LINK = re.compile(r'(?<!!)\[([^\[\]]{1,1000})\]\(https://ranking-mensesthe\.jp/shop/(\d+)/(\d+)/\)')
_MS_STATS = r'B[:：]\s*(\d{2,3}|-)\s+W[:：]\s*(?:\d{2,3}|-)\s+H[:：]\s*(?:\d{2,3}|-)(?=\s|$)'
_MS_MEMBER = re.compile(
    r'([A-K-])\s+(.{1,60}?)\s*[(（](\d{2}|-)[)）]\s+T[:：]\s*(\d{3}|-)\s+' + _MS_STATS)
_MS_PLACE = re.compile(
    r'([1-9]\d?)位?\s+(.{1,60}?)\s+[A-K-]\s+(?:\d{2}|-)歳\s*/\s*(?:\d{3}|-)cm\s+' + _MS_STATS)
_MS_SHIFT = re.compile(r'(?<!\d)([0-2]?\d|3[0-5]):([0-5]\d)\s*[▶→～〜~-]\ufe0e?\ufe0f?\s*'
                       r'([0-2]?\d|3[0-5]):([0-5]\d)(?!\d)')


def _ms_markdown_cards(text, ms_id, ranking=False):
    from html import unescape
    source = re.search(r'(?mi)^URL Source:\s*(\S+)', text)
    root = f'https://ranking-mensesthe.jp/shop/{ms_id}'
    expected = root if ranking else root + '/cast'
    if source and source.group(1).rstrip('/') != expected:
        return
    # Remove nested image Markdown before matching the enclosing link. Never
    # infer a person from alt text, or a rank from Markdown bullet numbers.
    images = []

    def image_token(match):
        images.append(match.group(1))
        return f'\x00{len(images) - 1}\x00'

    body = _MS_IMAGE.sub(image_token, text.split('Markdown Content:', 1)[-1].replace('\x00', ''))
    marker = (r'(?:本指名|本日オススメ|店長オススメ|人気|セラピスト|店内|指名)?ランキング'
              if ranking else r'(?:女の子一覧\s*(?:GIRLS LIST)?|GIRLS LIST|セラピスト一覧)')
    heading = re.search(r'(?mi)^[#* \t]*(?:\x00\d+\x00[ \t]*)?' + marker + r'[* \t\r]*$', body)
    if not heading:
        return
    section = re.split(r'(?m)^#{1,6}[ \t]+', body[heading.end():], 1)[0]
    for link in _MS_LINK.finditer(section):
        content, shop, pid = link.groups()
        if shop != str(ms_id):
            continue
        image = re.search(r'\x00(\d+)\x00', content)
        content = re.sub(r'\x00\d+\x00', ' ', content)
        label = ' '.join(unescape(content).replace('**', '').split())
        if not label:
            continue
        label = re.sub(r'^(?:(?:本日出勤|出勤中|新人|NEW|完売|受付終了)\s+)+', '', label)
        match = (_MS_PLACE if ranking else _MS_MEMBER).match(label)
        if not match:
            if not re.search(r'[TBWH][:：]|歳\s*/', label):
                continue
            # A malformed linked card could otherwise make a partial roster
            # look complete and drop previously published members.
            yield None
            return
        raw = match.group(2)
        price = re.search(r'\d+分\s*(\d[\d,]*)円', raw)
        name = raw[:price.start()].strip() if price else raw.strip()
        bracket = re.match(r'^【([^【】]{1,16})】', name)
        name = bracket.group(1).strip() if bracket else re.sub('【.*?】', '', name).strip()
        if not norm_name(name):
            yield None
            return
        if ranking:
            yield dict(pid=pid, name=name, rank=int(match.group(1)))
            continue
        cup, _, age, height, bust = match.groups()
        shift = _MS_SHIFT.search(label[match.end():])
        sold = any(tag in content for tag in ('受付終了', '完売', '満枠', '予約満了'))
        today = dict(state='受付終了' if sold else '', soldout=sold, open='', close='')
        if shift and ('本日出勤' in content or '出勤中' in content):
            oh, om, ch, cm = shift.groups()
            today.update(open=f'{oh}:{om}', close=f'{ch}:{cm}')
        yield dict(pid=pid, name=name, cup=cup if cup != '-' else None,
                   age=int(age) if age != '-' else None, height=int(height) if height != '-' else None,
                   bust=int(bust) if bust != '-' else None, new='新人' in content, tags=[],
                   price60=int(price.group(1).replace(',', '')) if price else None,
                   img=images[int(image.group(1))] if image else '', url=f'{root}/{pid}/', today=today)


def parse_ms_cast_markdown(text, ms_id):
    out = {}
    for row in _ms_markdown_cards(text, ms_id):
        if not row or out.setdefault(row['pid'], row) != row:
            return {}
    return out


def parse_ms_ranking_markdown(text, ms_id):
    places = {}
    for row in _ms_markdown_cards(text, ms_id, ranking=True):
        if not row or places.setdefault(row['rank'], row) != row:
            return []
    if len({row['pid'] for row in places.values()}) != len(places) or set(places) != set(range(1, len(places) + 1)):
        return []
    return [places[n] for n in sorted(places)]


def parse_ms_cast(text, ms_id):
    out = {}
    for m in re.finditer(
            r'<a href="https://ranking-mensesthe\.jp/shop/%s/(\d+)/" class="sokuiku">(.*?)</li>' % ms_id,
            text, re.S):
        pid, chunk = m.group(1), m.group(2)
        img = re.search(r'<img src="([^"]+)"', chunk)
        nm = re.search(r'<p class="name ellipsis">(.*?)</p>', chunk)
        cup = re.search(r'<p class="bust-size">\s*([A-K]|-|)\s*</p>', chunk)
        ageht = re.search(r'<p class="age">\s*(\d+)歳\s*/\s*(\d+)cm', chunk)
        bwh = re.search(r'<p class="bwh">B:(\d+) W:(\d+) H:(\d+)', chunk)
        tags = re.findall(r'<li class="girl-tag[^"]*">(.*?)</li>', chunk)
        state = re.search(r'<div class="girlsState\s+([^"]*)">(.*?)</div>', chunk, re.S)
        st = dict(state='', open='', close='', soldout=False)
        if state:
            cls, sc = state.groups()
            sm = re.search(r'<p class="state">(.*?)</p>', sc)
            st['state'] = re.sub(r'\s+', '', re.sub(r'<[^>]+>', '', sm.group(1))) if sm else ''
            om = re.search(r'<span class="open">(.*?)</span>', sc)
            cm = re.search(r'<span class="close">(.*?)</span>', sc)
            st['open'] = om.group(1).strip() if om else ''
            st['close'] = cm.group(1).strip() if cm else ''
            st['soldout'] = ('完売' in st['state']) or ('受付終了' in st['state']) or ('soldout' in cls)
        name = re.sub(r'<[^>]+>', '', nm.group(1)).strip() if nm else ''
        name = re.sub(r'\s*\d+分\s*\d+円.*$', '', name).strip()
        mm = re.match(r'^【([^【】]{1,16})】', name)
        if mm:
            name = mm.group(1).strip()
        else:
            name = re.sub(r'【.*?】', '', name).strip()
        price60 = re.search(r'(\d+)分(\d+)円', re.sub(r'<[^>]+>', '', nm.group(1)) if nm else '')
        out[pid] = dict(pid=pid, name=name, cup=cup.group(1) if cup and cup.group(1) not in ('', '-') else None,
                        age=int(ageht.group(1)) if ageht else None,
                        height=int(ageht.group(2)) if ageht else None,
                        bust=int(bwh.group(1)) if bwh else None,
                        tags=[re.sub(r'<[^>]+>', '', t).strip() for t in tags],
                        new=any('新人' in re.sub(r'<[^>]+>', '', t) for t in tags),
                        price60=int(price60.group(2)) if price60 else None,
                        img=img.group(1) if img else '',
                        url=f'https://ranking-mensesthe.jp/shop/{ms_id}/{pid}/',
                        today=st)
    return out


def parse_ms_ranking(text, ms_id):
    i = text.find('rankingList')
    if i < 0:
        return []
    seg = text[i:text.find('</ol>', i)]
    out = []
    for m in re.finditer(r'<p class="rank[^"]*">\s*(\d+)\s*</p>.*?'
                         r'href="https://ranking-mensesthe\.jp/shop/%s/(\d+)/".*?'
                         r'alt="([^"]*)"' % ms_id, seg, re.S):
        nm = re.sub(r'\s*\d+分\s*\d+円.*$', '', m.group(3)).strip()
        mm = re.match(r'^【([^【】]{1,16})】', nm)
        if mm:
            nm = mm.group(1).strip()
        out.append(dict(rank=int(m.group(1)), pid=m.group(2), name=nm))
    return out


# ---------------------------------------------------------------- official adapters
def parse_genkaya_girl(text):
    people = {}
    pat = re.compile(r'\[([^\[\]]+?)\s(\d+)分\s?(\d+)円\s*\((\d+)\)\s*T\.(\d+)\s*B\.(\d+)\(([A-K])\)\s*/\s*W\.(\d+)\s*/\s*H\.(\d+)\]'
                     r'\((https://www\.genkaya\.net/s/profile\?lid=(\d+))\)')
    for m in pat.finditer(text):
        name, min_, price, age, ht, bust, cup, w, h, url, lid = m.groups()
        pre = text[max(0, m.start() - 260):m.start()]
        people[norm_name(name)] = dict(name=name.strip(), age=int(age), cup=cup, height=int(ht),
                                       bust=int(bust), price60=int(price), new=(']NEW]' in pre or '\nNEW' in pre),
                                       url=url, pid=lid,
                                       img=f'https://www.genkaya.net/photos/{lid}/raw_{lid}.jpg')
    return people


def parse_genkaya_schedule(text):
    out = {}
    pat = re.compile(r'\[(?:日本橋\s+)?([^\[\]]+?)\s(\d+)分\s?(\d+)円\((\d+)\)\s*T\.(\d+)\s*B\.(\d+)\(([A-K])\)\s*/\s*W\.[\d.]+\s*/\s*H\.[\d.]+\s*'
                     r'(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})(?:\s*【(.*?)】)?\]')
    for m in pat.finditer(text):
        name, _, _, age, ht, bust, cup, op, cl, st = m.groups()
        out[norm_name(name)] = dict(open=op, close=cl, state=st or '', cup=cup, height=int(ht), age=int(age))
    return out


def parse_hihouden_girl(text):
    people = {}
    blocks = re.split(r'\n(?=\[!\[Image)', text)
    for b in blocks:
        nm = re.search(r'\n\s*\n([^\n\[\]()]{1,16})\((\d+)\)\s*\n\s*\n身長', b)
        urlm = re.search(r'\((https://hihouden\.net/profile\?lid=(\d+))\)', b)
        if not nm or not urlm:
            continue
        name, age = nm.groups()
        url, lid = urlm.groups()
        ht = re.search(r'身長(\d{2,3})cm', b)
        people[norm_name(name)] = dict(name=name.strip(), age=int(age),
                                       height=int(ht.group(1)) if ht else None,
                                       cup=None, url=url, pid=lid, new=(']NEW]' in b),
                                       img=f'https://hihouden.net/photos/{lid}/raw_{lid}.jpg')
    return people


def parse_hihouden_schedule(text):
    out = {}
    pat = re.compile(r'\[([^\[\]]+?)\((\d+)\)\s*身長(\d{2,3})cm\s*([^\]]*?)(\d{1,2}:\d{2})\s*[-～]\s*(翌?\d{1,2}:\d{2})')
    for m in pat.finditer(text):
        name, age, ht, _mid, op, cl = m.groups()
        out[norm_name(name)] = dict(open=op, close=cl.replace('翌', ''), state='', height=int(ht), age=int(age))
    return out


GENERIC_SITE_PATTERNS = {
    # adapter: (item regex with named groups, url builder)
}


def parse_lirica(text):
    people = {}
    for m in re.finditer(r'<a href="(/profile\?id=(\d+))">(.*?)</article>', text, re.S):
        href, pid, chunk = m.groups()
        nm = re.search(r'<h3>\s*(.*?)\s*(?:<span class="list_star">.*?</span>)?\s*</h3>', chunk, re.S)
        if not nm:
            continue
        raw = re.sub(r'<[^>]+>', '', nm.group(1)).strip()
        mm = re.match(r'^(.*?)\((\d+)\)$', raw)
        if not mm:
            continue
        name = re.sub(r'^[^\w\u3040-\u9fff]+', '', mm.group(1)).replace('\u3000', ' ').strip()
        people[norm_name(name)] = dict(name=name, age=int(mm.group(2)),
                                      cup=None, height=None, pid=pid,
                                      url=f'https://lirica-osaka.com{href}',
                                      img=f'https://lirica-osaka.com/upload/cast/thumb_{pid}.jpg')
    return people


def parse_belle(text):
    people = {}
    for m in re.finditer(r'<a href="(/profile\?id=(\d+))"(.*?)</a>', text, re.S):
        href, pid, chunk = m.groups()
        nm = re.search(r'([^\s<>(){}\[\]]+?)\((\d+)\)', re.sub(r'<[^>]+>', ' ', chunk))
        if not nm:
            continue
        # 공식 재적 사진(<div class="ph"><img ... src="...">) — 포털에 사진이 없는 인원(惺姫らむ 등)도 카드에 사진이 뜨게
        ph = re.search(r'<div class="ph">\s*<img\b([^>]*)>', chunk, re.S)
        img = None
        if ph:
            sm = re.search(r'\bsrc="((?:https?:)?//[^"]+)"', ph.group(1))
            if sm:
                img = sm.group(1)
                if img.startswith('//'):
                    img = 'https:' + img
        people[norm_name(nm.group(1))] = dict(name=nm.group(1), age=int(nm.group(2)), cup=None, height=None,
                                              pid=pid, img=img,
                                              url=f'https://osaka-bellefemme.com{href}')
    return people


def parse_superhappy(text):
    people = {}
    for m in re.finditer(r'<a href="https://super-happy\.net/profile\?lid=(\d+)">(.*?)</figure>', text, re.S):
        lid, b = m.groups()
        nm = re.search(r'<p class="name">\s*(.*?)<span>\((\d+)\)</span>', b, re.S)
        if not nm:
            continue
        name = re.sub(r'<[^>]+>', '', nm.group(1)).strip()
        age = int(nm.group(2))
        sz = re.search(r'<p class="size"><span>(\d{2,3})cm</span>【([A-K])】', b)
        people[norm_name(name)] = dict(name=name, age=age,
                                       cup=sz.group(2) if sz else None,
                                       height=int(sz.group(1)) if sz else None,
                                       new='新人' in b, pid=lid,
                                       url=f'https://super-happy.net/profile?lid={lid}',
                                       img=f'https://super-happy.net/photos/{lid}/main_{lid}.jpg',
                                       today=bool(re.search(r'<span class="todaycat">', b)))
    return people


def parse_superhappy_schedule(text):
    out = {}
    for m in re.finditer(r'<a href="https://super-happy\.net/profile\?lid=(\d+)">(.*?)</figure>', text, re.S):
        lid, b = m.groups()
        nm = re.search(r'<p class="name">\s*(.*?)<span>\((\d+)\)</span>', b, re.S)
        tm = re.search(r'<p class="time">.*?(\d{1,2}:\d{2})\s*[～~]\s*(\d{1,2}:\d{2})', b, re.S)
        if not nm or not tm:
            continue
        out[norm_name(re.sub(r'<[^>]+>', '', nm.group(1)))] = dict(open=tm.group(1), close=tm.group(2), state='', soldout=False)
    return out


def parse_orenoie_schedule(text):
    out = {}
    for m in re.finditer(r'<p class="name">\s*【([^【】]+)】\((\d+)\)</p>(.*?)<span class="time">\s*(\d{1,2}:\d{2})-(\d{1,2}:\d{2})', text, re.S):
        name, age, _b, op, cl = m.groups()
        out[norm_name(name)] = dict(open=op, close=cl, state='', soldout=False)
    return out


def parse_femmefatale(text):
    """Today's room cards and the separate profile-linked /list/ roster."""
    from urllib.parse import parse_qs, urljoin, urlsplit

    def visible(fragment):
        return ' '.join(html.unescape(re.sub(r'<[^>]+>', '', fragment)).split())

    root = 'https://femmefatale-osaka.com/list/'
    # A missing closing tag must never extend a card into a neighbour.
    cards = re.compile(r'<li\b[^>]*>(?:(?!</?li\b).){0,6000}</li\s*>|'
                       r'<a\b[^>]*>(?:(?!</?(?:a|li)\b).){0,6000}</a\s*>', re.I | re.S)
    shift = re.compile(r'([0-2]?\d:[0-5]\d|3[0-5]:[0-5]\d)\s*[-~～〜−–]\s*翌?'
                       r'([0-2]?\d:[0-5]\d|3[0-5]:[0-5]\d)(?!\d)')
    text = re.sub(r'<!--.*?-->|<(script|style|template)\b[^>]*>.*?</\1\s*>', '', text, flags=re.I | re.S)
    people = {}
    for card in cards.finditer(text):
        block = card.group()
        room = re.match(r'<li\b[^>]*\sclass=["\']room', block, re.I)
        pid = None
        if not room:
            links = re.findall(r'<a\b[^>]*?\shref\s*=\s*["\']([^"\']*profile\?[^"\']+)["\']', block, re.I)
            if len(set(links)) != 1:
                continue
            url = urlsplit(urljoin(root, html.unescape(links[0])))
            if url.netloc not in ('femmefatale-osaka.com', 'www.femmefatale-osaka.com') or (
                    url.scheme not in ('http', 'https') or url.path not in ('/list/profile', '/profile')):
                continue
            query = parse_qs(url.query)
            ids = query.get('uid', []) + query.get('id', [])
            if len(ids) != 1 or not re.fullmatch(r'[0-9]+', ids[0]):
                continue
            pid = ids[0]
        headings = re.findall(r'<h3\b[^>]*>(.*?)</h3\s*>', block, re.I | re.S)
        if len(headings) != 1:
            continue
        nm = re.fullmatch(r'([^()（）]{1,40}?)\s*[(（]\s*(\d{2})\s*歳?\s*[)）]', visible(headings[0]))
        if not nm:
            continue
        name, age = nm.group(1).strip(), int(nm.group(2))
        key = norm_name(name)
        if not key or age < 18:
            continue
        body = visible(re.sub(r'<[^>]+>', ' ', block))
        ht = re.search(r'\bT\.?\s*(\d{2,3})(?!\d)', body, re.I)
        if room:
            # Room headers already identify today on the homepage.
            label = re.search(r'<h4\b[^>]*>(.*?)</h4\s*>', block, re.I | re.S)
            tm = shift.match(visible(label.group(1))) if label else None
        else:
            # A bare range, opening hours or a 次回 date is not live evidence.
            marker = re.search(r'本日(?:の)?(?:出勤予定|出勤|予定)?\s*[:：]?\s*'
                               r'(?:(?:受付終了|完売|予約満了)\s*)?', body)
            tm = shift.match(body, marker.end()) if marker else None
        today = None
        if tm and to_min(tm.group(1)) != to_min(tm.group(2)):
            today = dict(open=tm.group(1), close=tm.group(2))
            if re.search('受付終了|完売|予約満了', body):
                today['soldout'] = True
        person = dict(name=name, age=age, cup=None, height=int(ht.group(1)) if ht else None, today=today)
        if pid:
            person.update(pid=pid, url=f'https://{url.netloc}{url.path}?{"uid" if "uid" in query else "id"}={pid}')
        if key not in people or (today and not people[key]['today']):
            people[key] = person
    return people


def parse_sumeragi(text):
    people = {}
    for m in re.finditer(
            r'<a class="c-therapist-cards__link[^"]*" href="(/therapist/(\d+)/)">(.*?)c-therapist-cards__style">T(\d{2,3})',
            text, re.S):
        href, pid, b, ht = m.groups()
        nm = re.search(r'c-therapist-cards__name">\s*([^<>]+?)\s*<span class="c-therapist-cards__age">\((\d+)\)', b, re.S)
        if not nm:
            continue
        name = nm.group(1).replace('\u3000', ' ').strip()
        wt = re.search(r'c-therapist-cards__worktime[^>]*>\s*(?:<i[^>]*></i>)?\s*(\d{1,2}:\d{2})\s*[～~]\s*(\d{1,2}:\d{2})', b)
        people[norm_name(name)] = dict(name=name, age=int(nm.group(2)), cup=None, height=int(ht), pid=pid,
                                       url=f'https://sumeragispa.com{href}',
                                       today=dict(open=wt.group(1), close=wt.group(2)) if wt else None)
    return people


def parse_kimiiro(text):
    people = {}
    for pm in re.finditer(r'<div class="c-panel-inner">(.*?)(?=<div class="\s*c-panel-inner">|\Z)', text, re.S):
        b = pm.group(1)
        nm = re.search(r'c-panel__name[^"]*">\s*([^<>]+?)\s*\((\d+)\)', b)
        if not nm:
            continue
        name = nm.group(1).strip()
        sz = re.search(r'c-panel__size">(.*?)</p>', b, re.S)
        cm = re.search(r'身長(\d{2,3})cm\s*/\s*([A-K])\s*カップ', sz.group(1) if sz else '')
        lid = re.search(r'profile\?lid=(\d+)', b)
        wt = re.search(r'c-panel__time[^>]*>.*?<span>\s*(\d{1,2}:\d{2})\s*[〜～~]\s*(\d{1,2}:\d{2})', b, re.S)
        rec = dict(name=name, age=int(nm.group(2)),
                   cup=cm.group(2) if cm else None,
                   height=int(cm.group(1)) if cm else None,
                   pid=lid.group(1) if lid else None,
                   url=f'https://kimiiro-dress-spa.com/profile?lid={lid.group(1)}' if lid else None,
                   today=dict(open=wt.group(1), close=wt.group(2)) if wt else None)
        prev = people.get(norm_name(name))
        if prev:
            for k2, v2 in prev.items():
                if not rec.get(k2) and v2:
                    rec[k2] = v2
        people[norm_name(name)] = rec
    return people


def parse_zenith(text):
    people = {}
    for m in re.finditer(r'<a href="(/list/profile\?uid=(\d+))">(.*?)</a>', text, re.S):
        href, uid, b = m.groups()
        nm = re.search(r'<h3>\s*([^<>()]+?)\s*\((\d+)\)\s*</h3>', b)
        if not nm:
            continue
        name = nm.group(1).replace('\u3000', ' ').strip()
        ht = re.search(r'<p>T\.?(\d{2,3})\s*</p>', b)
        tt = re.search(r'<span class="iconToday">\s*本日\s*(\d{1,2}:\d{2})-(\d{1,2}:\d{2})', b)
        people[norm_name(name)] = dict(name=name, age=int(nm.group(2)), cup=None,
                                       height=int(ht.group(1)) if ht else None, pid=uid,
                                       url=f'https://zenithosaka.com{href}',
                                       today=dict(open=tt.group(1), close=tt.group(2)) if tt else None)
    return people


def parse_orenoie(text):
    people = {}
    for m in re.finditer(r'【([^【】]{1,16})】\((\d+)\)', text):
        name, age = m.groups()
        people[norm_name(name)] = dict(name=name, age=int(age), cup=None, height=None)
    return people


def parse_cream(text):
    people = {}
    plain = re.sub(r'<script.*?</script>', '', text, flags=re.S)
    lines = [re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', x)).strip() for x in re.split(r'<[^>]+>', plain)]
    lines = [x for x in lines if x]
    for i, l in enumerate(lines):
        m = re.match(r'^([^\s\d]{1,16})さん$', l)
        if not m or i + 2 >= len(lines):
            continue
        am = re.match(r'^(\d+)歳$', lines[i + 1])
        hm = re.match(r'^T(\d{2,3})cm$', lines[i + 2])
        if not (am and hm):
            continue
        people[norm_name(m.group(1))] = dict(name=m.group(1), age=int(am.group(1)), cup=None, height=int(hm.group(1)))
    return people


def _brand_items(text):
    """브랜드 사이트(에스타마 계열 CMS) — /therapist/·/schedule/ 공통 카드 블록 분해."""
    ms = list(re.finditer(r'<a class="[^"]*" href="/therapist/(\d+)/">', text))
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        out.append((m.group(1), text[m.start():min(end, m.start() + 4000)]))
    return out


def _brand_name(chunk):
    nm = re.search(r'(?:<img[^>]*title|<span[^>]*title)="([^"]+)"', chunk)
    if nm:
        return nm.group(1).strip(), None
    m = re.search(r'__name">(.*?)</(?:div|span|p)>', chunk, re.S)
    if not m:
        return None, None
    raw = re.sub(r'<[^>]+>', ' ', m.group(1))
    raw = re.sub(r'\s+', ' ', raw).strip()
    am = re.search(r'\((\d+)\)\s*$', raw)
    age = int(am.group(1)) if am else None
    name = re.sub(r'\(\d+\)\s*$', '', raw).strip()
    return (name or None), age


def parse_brand_therapist(text, host):
    """브랜드 공식 /therapist/ 재적 목록 — 이름·나이·컵·키·신인·이미지·프로필 URL."""
    people = {}
    idx = 0
    for pid, chunk in _brand_items(text):
        name, age_alt = _brand_name(chunk)
        if not name:
            continue
        if age_alt is None:
            am = re.search(r'__age">\s*\((\d+)\)', chunk)
            if am:
                age_alt = int(am.group(1))
            else:
                am2 = re.search(re.escape(name) + r'\s*\((\d+)\)', chunk)
                if am2:
                    age_alt = int(am2.group(1))
        style = re.search(r'class="[^"]*__style">\s*([^<]+)<', chunk)
        st = style.group(1) if style else ''
        cup = re.search(r'[BT]\.?\s?\d{2,3}\s?.*?\(([A-K])\)', st) or re.search(r'\(([A-K])\)', st)
        ht = re.search(r'T\.?\s?(\d{2,3})', st) or re.search(r'T\.?\s?(\d{2,3})', chunk)
        img = re.search(r'<img[^>]*src="(https://img\.estama\.jp[^"]+)"', chunk)
        key = norm_name(name)
        rec = dict(
            name=name, age=age_alt,
            cup=cup.group(1) if cup else None,
            height=int(ht.group(1)) if ht else None,
            new=('新人' in chunk or 'NEW FACE' in chunk or 'new-face-label' in chunk),
            order=idx, img=img.group(1) if img else None,
            url=f'https://{host}/therapist/{pid}/')
        prev = people.get(key)
        if prev:
            for k2, v2 in prev.items():
                if not rec.get(k2) and v2:
                    rec[k2] = v2
        people[key] = rec
        idx += 1
    return people


def parse_brand_schedule(text):
    """브랜드 공식 /schedule/ — 오늘 출근 시간·상태."""
    out = {}
    for _pid, chunk in _brand_items(text):
        name, _ = _brand_name(chunk)
        wt = re.search(r'__worktime[^>]*>\s*(?:<i[^>]*></i>)?\s*(\d{1,2}:\d{2})\s*[～~-]\s*(\d{1,2}:\d{2})',
                       chunk, re.S)
        if not name or not wt:
            continue
        at = re.search(r'__attend[^>]*>(.*?)</span>', chunk, re.S)
        state = re.sub(r'<[^>]+>', '', at.group(1)).strip() if at else ''
        out[norm_name(name)] = dict(open=wt.group(1), close=wt.group(2), state=state,
                                    soldout=('完売' in state or '受付終了' in state))
    return out


def parse_brand_ranking(text):
    """브랜드 공식 /ranking/ — 카드 순서가 곧 순위."""
    out = []
    for pid, chunk in _brand_items(text):
        name, _ = _brand_name(chunk)
        if name:
            out.append(dict(rank=len(out) + 1, pid=pid, name=name))
    return out


def _split_by_anchor(text, pattern, span=6000):
    """앵커(href) 위치마다 잘라 카드 블록들을 돌려준다 — 중첩 <a>(후기 링크) 때문에 정규식 한 번으로는 못 잡는 CMS용."""
    marks = list(re.finditer(pattern, text))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else m.start() + span
        yield m, text[m.start():min(end, m.start() + span)]


def parse_gal(text, host):
    """gal CMS(/list/·/list/profile?uid=N) — 이름(나이)·T./컵·사진·프로필·신인·오늘 출근.
    대상: 恋する放課後ヒロイン(koihiro.com), SUKI♡だらけ(sukidarake.com)."""
    people = {}
    idx = 0
    for _m, chunk in _split_by_anchor(text, r'<a href="/list/profile\?uid=(\d+)"'):
        pid = _m.group(1)
        if 'dataHeightFixed' not in chunk or 'g_name' in chunk:
            continue
        nm = re.search(r'<h3>\s*(.*?)\s*</h3>', chunk, re.S)
        if not nm:
            continue
        raw = re.sub(r'<[^>]+>', '', nm.group(1)).strip()
        am = re.search(r'\((\d{2})\)\s*$', raw)
        age = int(am.group(1)) if am else None
        name = re.sub(r'\(\d{2}\)\s*$', '', raw).replace('\u3000', ' ').strip()
        if not name:
            continue
        sz = re.search(r'dataHeightFixed">(.*?)</p>', chunk, re.S)
        st = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', sz.group(1))).strip() if sz else ''
        ht = re.search(r'T\.?\s?(\d{2,3})', st)
        cup = re.search(r'\(([A-K])\)', st)
        img = re.search(r'<img[^>]*data-original="([^"]+)"', chunk) or re.search(r'<img[^>]*src="(/wcms/[^"]+)"', chunk)
        imgurl = None
        if img:
            u = img.group(1)
            imgurl = u if u.startswith('http') else f'https://{host}{u}'
        tt = re.search(r'iconToday">\s*本日\s*(\d{1,2}:\d{2})\s*[-～]\s*(\d{1,2}:\d{2})', chunk)
        rec = dict(name=name, age=age, cup=cup.group(1) if cup else None,
                   height=int(ht.group(1)) if ht else None,
                   new=bool(re.search(r'iconNew|新入生|新人|NEW FACE', chunk)),
                   img=imgurl, url=f'https://{host}/list/profile?uid={pid}', pid=pid, order=idx)
        if tt:
            rec['today'] = dict(open=tt.group(1), close=tt.group(2))
        key = norm_name(name)
        prev = people.get(key)
        if prev:
            for k2, v2 in prev.items():
                if not rec.get(k2) and v2 is not None:
                    rec[k2] = v2
        people[key] = rec
        idx += 1
    return people


def parse_gal_schedule(text):
    """gal CMS /schedule/ — 카드의 <h4>HH:MM～HH:MM</h4> 가 오늘 출근시간."""
    out = {}
    for _m, chunk in _split_by_anchor(text, r'<a href="/list/profile\?uid=(\d+)"'):
        if 'dataHeightFixed' not in chunk:
            continue
        nm = re.search(r'<h3>\s*(.*?)\s*</h3>', chunk, re.S)
        tm = re.search(r'<h4>\s*(\d{1,2}:\d{2})\s*[～~-]\s*(\d{1,2}:\d{2})\s*</h4>', chunk)
        if not nm or not tm:
            continue
        name = re.sub(r'\(\d{2}\)\s*$', '', re.sub(r'<[^>]+>', '', nm.group(1)).strip()).strip()
        out[norm_name(name)] = dict(open=tm.group(1), close=tm.group(2), state='出勤', soldout=False)
    return out


def parse_gcms(text, host):
    """genkaya 계열 CMS(/s/girl·/s/schedule) — c-panel 카드. 대상: Aroma Love(aroma-love.com)."""
    people = {}
    idx = 0
    for _m, chunk in _split_by_anchor(text, r'href="https://[^"]+/s/profile\?lid=(\d+)"'):
        pid = _m.group(1)
        nm = re.search(r'c-panel__name">\s*(.*?)\s*</p>', chunk, re.S)
        if not nm:
            continue
        raw = re.sub(r'<[^>]+>', '', nm.group(1)).strip()
        am = re.search(r'\((\d{2})\)\s*$', raw)
        age = int(am.group(1)) if am else None
        name = re.sub(r'\(\d{2}\)\s*$', '', raw).replace('\u3000', ' ').strip()
        if not name:
            continue
        sz = re.search(r'c-panel__size">(.*?)</p>', chunk, re.S)
        st = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', sz.group(1))).strip() if sz else ''
        ht = re.search(r'身長\s*(\d{2,3})\s*cm', st) or re.search(r'T\.?\s?(\d{2,3})', st)
        cup = re.search(r'\(([A-K])\)', st)
        bust = re.search(r'B\.?\s?(\d{2,3})', st)
        img = re.search(r'<img[^>]*src="(https://[^"]+/photos/[^"]+)"', chunk)
        tm = re.search(r'c-panel__time"><span>\s*(\d{1,2}:\d{2})\s*[-～]\s*(\d{1,2}:\d{2})', chunk)
        rec = dict(name=name, age=age, cup=cup.group(1) if cup else None,
                   height=int(ht.group(1)) if ht else None,
                   bust=int(bust.group(1)) if bust else None,
                   new=bool(re.search(r'beginner[^>]*>\s*NEW', chunk)),
                   img=img.group(1) if img else None,
                   url=f'https://{host}/s/profile?lid={pid}', pid=pid, order=idx)
        if tm:
            rec['today'] = dict(open=tm.group(1), close=tm.group(2))
        key = norm_name(name)
        prev = people.get(key)
        if prev:
            for k2, v2 in prev.items():
                if not rec.get(k2) and v2 is not None:
                    rec[k2] = v2
        people[key] = rec
        idx += 1
    return people


def parse_gcms_schedule(text, host=None):
    """genkaya 계열 CMS /s/schedule — c-panel__time 이 오늘 출근시간(사진·프로필은 parse_gcms 와 동일)."""
    out = {}
    for nm, p in parse_gcms(text, host or 'aroma-love.com').items():
        t = p.get('today') or {}
        if t.get('open') and t.get('close'):
            out[nm] = dict(open=t['open'], close=t['close'], state='出勤', soldout=False)
    return out


SUKE_NAME_PAT = re.compile(r'(?:^|[\[\n])\s*([^\[\]()\n]{1,16}?)\((\d{2})\)')
SUKE_SIZE_PAT = re.compile(
    r'T\.?\s*(\d{2,3})\s*/\s*B\.?\s*(\d{2,3})\s*\(([A-K])\)\s*/\s*W\.[\d.]+\s*/\s*H\.[\d.]+')


def parse_suke(text, host='sukesukekan.com'):
    """jina 리더 텍스트(sukesukekan.com/girl·/schedule) — 이미지 카드 + 이름(나이) + T./B.(컵)/W./H. (+시간)."""
    people = {}
    idx = 0
    for chunk in re.split(r'(?=\[!\[Image \d+:)', text):
        sz = SUKE_SIZE_PAT.search(chunk)
        nm = SUKE_NAME_PAT.search(chunk)
        if not sz or not nm:
            continue
        name = nm.group(1).replace('\u3000', ' ').strip()
        if not name or name.isdigit():
            continue
        img = re.search(r'\[!\[Image \d+: ([^\]]+)\]\(([^)\s]+)\)', chunk)
        um = re.search(r'profile\?lid=(\d+)', chunk)
        tt = re.search(r'(\d{1,2}:\d{2})\s*[-～]\s*(\d{1,2}:\d{2})', chunk)
        imgname = img.group(1).strip() if img else ''
        rec = dict(name=name, age=int(nm.group(2)), cup=sz.group(3), height=int(sz.group(1)),
                   bust=int(sz.group(2)),
                   new=bool(img and 'NEW' in chunk[:chunk.find('\n', img.start()) if '\n' in chunk[img.start():] else len(chunk)]),
                   img=img.group(2) if img else None,
                   url=f'https://{host}/profile?lid={um.group(1)}' if um else f'https://{host}/girl',
                   pid=um.group(1) if um else None, order=idx)
        if tt:
            rec['today'] = dict(open=tt.group(1), close=tt.group(2))
        prev = people.get(norm_name(name))
        if prev:
            for k2, v2 in prev.items():
                if not rec.get(k2) and v2 is not None:
                    rec[k2] = v2
        people[norm_name(name)] = rec
        idx += 1
    return people


def parse_suke_schedule(text, host=None):
    out = {}
    for nm, p in parse_suke(text, host or 'sukesukekan.com').items():
        t = p.get('today') or {}
        if t.get('open') and t.get('close'):
            out[nm] = dict(open=t['open'], close=t['close'], state='出勤', soldout=False)
    return out


def _section(text, start_kw, end_kws):
    i = text.find(start_kw)
    if i < 0:
        return ''
    ends = [j for j in (text.find(k, i + 1) for k in end_kws) if j >= 0]
    return text[i:min(ends)] if ends else text[i:]


def _today_map(people):
    """parse_* 결과(각 인물의 today) → 출근표 맵 {normname: {open, close, state, soldout}}."""
    out = {}
    for nm, p in people.items():
        t = p.get('today') or {}
        if t.get('open') and t.get('close'):
            out[nm] = dict(open=t['open'], close=t['close'], state='出勤', soldout=False)
    return out


def parse_superhappy_happy_schedule(text):
    """super-happy.net /schedule?day=N — 3개 자매점 중 HAPPY 섹션만."""
    seg = _section(text, 'id="today_happy"', ['id="today_otona"', 'id="today_akuma"'])
    return parse_superhappy_schedule(seg or text)


def parse_belle_schedule(text):
    """osaka-bellefemme.com /schedule?p=N — <li class="list__item"> 카드의 <h3>이름(나이)</h3>·<p class="time">HH:MM-HH:MM</p>."""
    out = {}
    for b in re.split(r'<li class="list__item"', text)[1:]:
        nm = re.search(r'<h3>\s*([^<>()]{1,20}?)\s*\((\d+)\)\s*</h3>', b)
        tm = re.search(r'<p class="time">\s*(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\s*</p>', b)
        if not nm or not tm:
            continue
        name = nm.group(1).replace('\u3000', ' ').strip()
        if not name:
            continue
        out[norm_name(name)] = dict(open=tm.group(1), close=tm.group(2), state='出勤', soldout=False)
    return out


# ------------------------------------------------ 皇SPA / 帝SPA (동일 CMS, jina 경유)
# 두 사이트는 같은 명부를 쓰고 카드마다 소속 라벨(皇SPA / 帝SPA)을 달아 준다.
# 그래서 라벨로 걸러 각 가게 사람만 담는다(출근표 페이지에도 두 가게가 섞여 있다).
SPA2_LABEL = {'sumeragi-spa.com': '皇SPA', 'www.sumeragi-spa.com': '皇SPA',
              'mikado-spa.com': '帝SPA', 'www.mikado-spa.com': '帝SPA'}
SPA2_LABELS = ('皇SPA', '帝SPA')
# 出勤情報: '[皇SPA 瀬戸 れいか(22) 身長160cm (G) 17:00 - 23:00](https://sumeragi-spa.com/profile?lid=363)'
# 帝SPA 쪽은 '(G) / 17:00 - 23:00 【予約受付中】 …' 처럼 슬래시·태그가 더 붙는다.
SPA2_COMPACT = re.compile(
    r'\[\s*(皇SPA|帝SPA)\s+([^\[\]\n()]{1,24}?)\s*\((\d{2})\)\s*身長\s*(\d{2,3})\s*cm\s*\(([A-K])\)\s*(?:/\s*)?'
    r'(\d{1,2}:\d{2})\s*[-～~]\s*(\d{1,2}:\d{2})[^\]]{0,120}\]\((https?://[^)\s]+/profile\?lid=(\d+))\)')
SPA2_LABEL_LINE = re.compile(r'^\s*(皇SPA|帝SPA)\s*$', re.M)
SPA2_PROFILE_LINK = re.compile(
    r'\[!\[Image[^\]]*?:\s*([^\]]*?)\]\(([^)\s]+)\)[^\]]{0,24}\]\((https?://[^)\s]+/profile\?lid=(\d+))\)')


def _spa2_label(host):
    return SPA2_LABEL.get((host or '').lower().strip('/'), '')


def parse_spa2_girl(text, host):
    """皇SPA/帝SPA 公式 /girl — 카드별 소속 라벨(皇SPA/帝SPA)로 걸러 이름·나이·키·컵·사진·프로필 URL.
    카드 구조(jina markdown): [![Image N: 이름](사진)](프로필) → (SNS 아이콘들) → '皇SPA' → '이름(나이)' → '身長160cm (G)'."""
    want = _spa2_label(host)
    text = text or ''
    people = {}
    idx = 0
    for m in SPA2_LABEL_LINE.finditer(text):
        label = m.group(1)
        if want and label != want:
            continue
        after = text[m.end():m.end() + 300]
        nm = re.search(r'^\s*([^\n()]{1,24}?)\s*\((\d{2})\)\s*$', after, re.M)
        sz = re.search(r'身長\s*(\d{2,3})\s*cm\s*\(([A-K])\)', after)
        if not nm or not sz:
            continue
        name = nm.group(1).strip()
        if not name or name.isdigit() or '【' in name:
            continue
        before = text[max(0, m.start() - 2000):m.start()]
        prof = list(SPA2_PROFILE_LINK.finditer(before))
        if not prof:
            continue
        alt, img, url, lid = prof[-1].groups()
        key = norm_name(name)
        rec = dict(name=name, age=int(nm.group(2)), cup=sz.group(2), height=int(sz.group(1)),
                   new=bool(re.search(r'\)NEW\]|NEW\]', before[-120:])),
                   img=img if img.startswith('http') else None,
                   url=url, pid=lid, order=idx)
        prev = people.get(key)
        if prev:
            for k2, v2 in prev.items():
                if not rec.get(k2) and v2 is not None:
                    rec[k2] = v2
        people[key] = rec
        idx += 1
    return people


def parse_spa2_schedule(text, host=None):
    """皇SPA/帝SPA 出勤情報(/schedule?day=N) — 소속 라벨로 걸러 {이름: {open, close}}."""
    want = _spa2_label(host)
    out = {}
    for m in SPA2_COMPACT.finditer(text or ''):
        label, name, _age, _ht, _cup, op, cl, _url = m.groups()[:8]
        if want and label != want:
            continue
        name = name.strip()
        if not name or '【' in name:
            continue
        out[norm_name(name)] = dict(open=op, close=cl, state='出勤', soldout=False)
    return out


def parse_spa2_rank(text):
    """皇SPA/帝SPA /ranking — 'No.N' 다음 줄의 '이름(나이)'. 첫 등장 순위만 쓴다."""
    out, seen = [], set()
    for m in re.finditer(r'No\.(\d+)\s*\n+\s*([^\n()]{1,24}?)\s*\((\d{2})\)', text or ''):
        rank, name = int(m.group(1)), m.group(2).strip()
        if not name or rank in seen:
            continue
        seen.add(rank)
        out.append(dict(rank=rank, name=name))
    return out


def parse_kimiiro_schedule(text):
    return _today_map(parse_kimiiro(text))


def parse_sumeragi_schedule(text):
    return _today_map(parse_sumeragi(text))


def parse_cream_schedule(text):
    """cream-osaka.com/sp/schedule.html?day=N — <li class="scheduleOne"> 카드의 이름·시간."""
    out = {}
    blocks = re.split(r'<li class="scheduleOne"', text)[1:]
    for b in blocks:
        nm = re.search(r'<span class="name">(.*?)</span>', b, re.S)
        tm = re.search(r'(\d{1,2}:\d{2})\s*[~〜]\s*(\d{1,2}:\d{2})', b)
        if not nm or not tm:
            continue
        name = re.sub(r'<[^>]+>', '', nm.group(1)).strip()
        name = re.sub(r'さん$', '', name).strip()
        if not name:
            continue
        out[norm_name(name)] = dict(open=tm.group(1), close=tm.group(2), state='出勤', soldout=False)
    return out


def parse_next_shift(text, now, days=None):
    """gal CMS /list/ 의 '次回 11/30(月) 12:00-18:00' → {normname: (week_index, 'HH:MM~HH:MM')}."""
    days = days or WEEK_DAYS
    out = {}
    pat = re.compile(r'<h3>\s*([^<>]{1,20}?)\s*\(\s*(\d{2})\s*\)\s*</h3>((?:(?!</li\b|</a\b|<h3\b).){0,600}?)'
                     r'次回\s*(\d{1,2})/(\d{1,2})[^)]{0,6}\)\s*'
                     r'(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})', re.S)
    for m in pat.finditer(text):
        name, mm, dd, op, cl = m.group(1), int(m.group(4)), int(m.group(5)), m.group(6), m.group(7)
        try:
            year = now.year if mm >= now.month - 6 else now.year + 1
            idx = (datetime.date(year, mm, dd) - now.date()).days
        except ValueError:
            continue
        if 0 <= idx < days:
            out[norm_name(name)] = (idx, f"{op}~{cl}")
    return out


def parse_estama_cast_md(text):
    """에스타마 점포 セラピスト一覧을 r.jina.ai 마크다운으로 받았을 때의 대체 파서.
    카드 = '![Image N: 이름](사진)' → (오늘 출근 'HH:MM～HH:MM') → '#### 이름(나이)' → 'T.159 B.90(G) W.58 H.88' → '[VIEW DETAIL](.../cast/PID/)'. """
    out = {}
    _idx = 0
    for part in re.split(r'(?=\[?!\[Image \d+:)', text or ''):
        img = re.search(r'\[?!\[Image \d+:\s*([^\]]*?)\]\(([^)\s]+)\)', part)
        nm = re.search(r'#{1,6}\s*([^\n()]{1,24}?)\s*\((\d{2})\)', part)
        sz = re.search(r'T\.?\s*(\d{2,3})\s*/?\s*B\.?\s*(\d{2,3})?\s*\(([A-K])\)', part)
        det = re.search(r'/cast/(\d+)/\)', part)
        if not (img and nm and det):
            continue
        pid, name = det.group(1), nm.group(1).strip()
        if not name or '【' in name:
            continue
        tm = re.search(r'(\d{1,2}:\d{2})\s*[～~]\s*(\d{1,2}:\d{2})', part)
        rec = dict(name=name, age=int(nm.group(2)),
                   cup=sz.group(3) if sz else None,
                   height=int(sz.group(1)) if sz else None,
                   new=('新人' in part or 'NEW' in part[:400]),
                   order=_idx, img=img.group(2) if img.group(2).startswith('http') else None,
                   url=f'https://estama.jp/shop/{pid}/',
                   today=dict(open=tm.group(1), close=tm.group(2)) if tm else None)
        out[pid] = rec
        _idx += 1
    return out


def parse_estama_cast_alias(text):
    """에스타마 점포 セラピスト一覧의 '【이름】캐치프레이즈' 표기 → {정규화 캐치프레이즈: 이름}.
    일부 가게(예: 俺の家)는 주간 출근표에 캐치프레이즈만 쓰고 이름을 안 적어서, 이 대조표로 이름을 살린다.
    HTML(직접) / 마크다운(r.jina.ai) 둘 다에서 뽑는다."""
    out = {}
    raws = [re.sub(r'<[^>]+>', '', m.group(1)).strip()
            for m in re.finditer(r'<h4 class="therapist_name tc">\s*(.*?)\s*</h4>', text or '', re.S)]
    raws += [m.group(1).strip() for m in re.finditer(r'#{2,6}\s*((?:【[^】]{1,16}】[^\n(]{1,24}?))\s*\(\d{2}\)', text or '')]
    for raw in raws:
        mm = re.match(r'^【([^】]{1,16})】\s*(.+)$', raw)
        if not mm:
            continue
        name = re.sub(r'[（(]\s*\d+\s*[)）]', '', mm.group(1)).strip()
        label = re.sub(r'[（(]\s*\d+\s*[)）]', '', mm.group(2)).strip()
        if name and label:
            out[norm_name(label)] = name
            out[norm_name(label).rstrip('◎')] = name
    return out


def _tag_class(tag, cls):
    # Match a class token rather than requiring a particular attribute order.
    return re.compile(r'<' + tag + r'\b[^>]*?\sclass\s*=\s*["\'](?:[^"\']*?\s)?' +
                      re.escape(cls) + r'(?:\s[^"\']*)?["\'][^>]*>', re.I)


_WEEK_MEMBER = _tag_class('div', 'cast-schedule-row')
_WEEK_NAME = _tag_class('span', 'cast-name')
_WEEK_DAY = _tag_class('div', 'daily-row')
_WEEK_LABEL = _tag_class('[a-z]+', 'label-pc')


def _week_column(row, dates):
    label = _WEEK_LABEL.search(row)
    if not label:
        return None
    first = _schedule_body(row[label.end():].split('</', 1)[0])
    m = re.match(r'(?:(\d{1,2})\s*[/月]\s*)?(\d{1,2})(?![\d/月])', first)
    if not m:
        return None
    return next((i for i, d in enumerate(dates) if d.day == int(m[2]) and
                 (not m[1] or d.month == int(m[1]))), None)


def parse_estama_week(text, now):
    """Anchor each published slot to its own day, including month rollover."""
    dates = [now.date() + datetime.timedelta(days=i) for i in range(WEEK_DAYS)]
    out = {}
    for block in _WEEK_MEMBER.split(text)[1:]:
        marker = _WEEK_NAME.search(block)
        if not marker:
            continue
        name = _schedule_body(block[marker.end():].split('</span>', 1)[0])
        name = re.sub(r'[(（]\d+[)）]', '', name).strip()
        if not name:
            continue
        wk = [''] * WEEK_DAYS
        for row in _WEEK_DAY.split(block)[1:]:
            idx = _week_column(row, dates)
            if idx is None:
                continue
            times = _POSTED_RANGE.search(_schedule_body(row))
            if times:
                start, end = times.groups()
            else:
                isolated = re.findall(r'>\s*((?:[0-2]?\d|3[0-5]):[0-5]\d)\s*<', row)
                if len(isolated) != 2:
                    continue
                start, end = isolated
            wk[idx] = f"{start.zfill(5)}~{end}"
        if any(wk):
            out[norm_name(name)] = wk
    return out


def _transport_cause(error):
    """Return only stable categories, never the raw curl output or arguments."""
    value = str(error or '')
    if re.fullmatch(r'week_(?:get|post|page)_(?:http_[1-5]\d\d|http_unknown|timeout|curl|invalid_json|missing_html|empty_body)', value):
        return value
    if re.fullmatch(r'reader_(?:http_[45]\d\d|invalid_body|dns|timeout|tls|process|transport|queue|paused)', value):
        return value
    labels = {'incomplete week page': 'week_page_incomplete', 'week page limit': 'week_page_limit',
              'week_no_token': 'week_no_token', 'week_busy': 'week_busy',
              'week_unverified_short': 'week_unverified_short', 'week_internal': 'week_internal'}
    if value in labels:
        return labels[value]
    for category in ('reader_denied', 'reader_limited', 'short_reader_page',
                     'jina rc=-1', 'jina rc=28', 'jina rc=429', 'short body', 'no ctk'):
        if category in value:
            return category.replace(' ', '_')
    return 'other'


def shared_transport_failure(result):
    """이번 러너의 공유 경로(리더 IP 거부·레이트리밋·estama WAF 403)에서 온 전송 실패인가.
    그런 실패는 대상 가게의 결함이 아니므로 소스별 연속 실패(30분 쿨다운)에 넣지 않는다.
    품질 집계에는 실패로 그대로 남는다(투명)."""
    if result.get('status') == 200:
        return False
    return _transport_cause(result.get('error')) in SHARED_TRANSPORT_CAUSES


def _week_request(stage, args, timeout):
    """Keep the HTTP code separate from the body. Never follow a redirect with session data."""
    try:
        response = subprocess.run(
            ['curl', '-sS', '--fail', '--compressed', '-m', str(timeout), '-A', UA,
             '--write-out', '%{stderr}\\nWEEK_HTTP=%{http_code}\\n', *args],
            capture_output=True, timeout=timeout + 5)
    except subprocess.TimeoutExpired:
        return '', stage + '_timeout'
    except OSError:
        return '', stage + '_curl'
    if response.returncode == 28:
        return '', stage + '_timeout'
    marker = re.search(rb'(?:^|\n)WEEK_HTTP=([1-5]\d\d)\s*\Z', response.stderr or b'')
    if marker and marker[1] != b'200':
        return '', stage + '_http_' + marker[1].decode('ascii')
    if not marker and not response.returncode:
        return '', stage + '_http_unknown'
    if response.returncode:
        return '', stage + '_curl'
    return response.stdout.decode('utf-8', errors='replace'), None


def _week_html(body, stage):
    if not body.strip():
        return '', 'incomplete week page' if stage == 'week_page' else stage + '_empty_body'
    try:
        payload = json.loads(body)
    except ValueError:
        return '', stage + '_invalid_json'
    markup = payload.get('html') if isinstance(payload, dict) else None
    if not isinstance(markup, str) or not markup.strip():
        return '', stage + '_missing_html'
    return markup, None


def _verified_short_week(markup, now):
    """A short response needs positive dated evidence or explicit weekly closure."""
    if ERROR_PAGE.search(markup) or _NOT_READY.search(markup) or _CALL_ONLY.search(_schedule_body(markup)):
        return False
    if not _WEEK_MEMBER.search(markup):
        return _check_empty_schedule(markup, {'kind': 'estama_week'}, now) == 'confirmed_empty'
    if len(re.findall(r'<div\b', markup, re.I)) != len(re.findall(r'</div\s*>', markup, re.I)):
        return False
    if _blank_week_grid(markup, now):
        return True
    rows = parse_estama_week(markup, now)
    return bool(rows) and all(rows) and len(rows) == len(_WEEK_MEMBER.findall(markup))


def fetch_estama_week(sid, timeout=25):
    """Collect a weekly grid in a single session. Never return partial pagination."""
    page = f'https://estama.jp/shop/{sid}/schedule/'
    url = page + ' [week]'
    started = time.monotonic()

    def fail(reason):
        return _failed_response(url, reason, time.monotonic() - started)

    if _ESTAMA_BLOCK['fails'] >= 5:
        return dict(fail('week_busy'), _skipped='deferred')
    jar = None
    try:
        fd, jar = tempfile.mkstemp(prefix='estama_', suffix='.jar')
        os.close(fd)
        sem = _HOST_SEM.setdefault('estama.jp', threading.Semaphore(3))
        time.sleep(0.4 + (hash(sid) % 5) * 0.15)
        with sem:
            landing, error = _week_request('week_get', ['-c', jar, page], timeout)
        if error:
            if error in ('week_get_http_429', 'week_get_http_503'):
                _ESTAMA_BLOCK['fails'] += 1
            return fail(error)
        if _busy_body('estama.jp', landing):
            _ESTAMA_BLOCK['fails'] += 1
            return fail('week_busy')
        token = (re.search(r"""CSRF_TOKEN_VALUE['"]\s*,\s*['"]([^'"]+)['"]""", landing)
                 or re.search(r"""<input\b(?=[^>]*\sname=['"]ctk['"])[^>]*\svalue=['"]([^'"]+)['"]""",
                              landing, re.I))
        if not token:
            if len(landing) < 3000:
                _ESTAMA_BLOCK['fails'] += 1
            return fail('week_no_token' if landing.strip() else 'week_get_empty_body')

        def fetch_page(number):
            stage = 'week_post' if number == 1 else 'week_page'
            extra = '' if number == 1 else f'week=0&page={number}&'
            time.sleep(0.4 if number == 1 else 0.3)
            with sem:
                body, problem = _week_request(stage, [
                    '-b', jar, '-c', jar, '-H', 'X-Requested-With: XMLHttpRequest',
                    '-H', f'Referer: {page}', '-H', 'Origin: https://estama.jp',
                    '--data-urlencode', 'ctk=' + token[1],
                    '--data', f'view=week&{extra}shop_id={sid}',
                    'https://estama.jp/post/shop_schedule_ctrl'], timeout)
            return ('', problem) if problem else _week_html(body, stage)

        chunks, seen, pending = [], set(), {1}
        while pending:
            if len(seen) >= 10:
                return fail('week page limit')
            number = min(pending)
            pending.remove(number)
            seen.add(number)
            markup, error = fetch_page(number)
            if error:
                return fail(error)
            if number == 1:
                if len(markup.strip()) <= 500 and not _verified_short_week(markup, jst_now()):
                    return fail('week_unverified_short')
                chunks.append(markup)
            else:
                first_member = _WEEK_MEMBER.search(markup)
                if (not first_member or ERROR_PAGE.search(markup) or not _WEEK_DAY.search(markup)
                        or not _WEEK_NAME.search(markup)
                        or (len(markup.strip()) <= 500 and not _verified_short_week(markup, jst_now()))):
                    return fail('incomplete week page')
                chunks.append(markup[first_member.start():])
            pending.update(int(p) for p in re.findall(r'"page"\s*:\s*(\d+)', markup)
                           if int(p) > 1 and int(p) not in seen)
        combined = '\n'.join(chunks)
        return dict(url=url, method='curl-post', status=200, text=combined,
                    bytes=len(combined.encode('utf-8')), seconds=time.monotonic() - started, error=None)
    except Exception:
        # In particular TimeoutExpired and process errors can include the POST
        # token, cookie path or arguments. Do not render exception strings.
        return fail('week_internal')
    finally:
        if jar:
            try:
                os.unlink(jar)
            except OSError:
                pass


def parse_rank_rankno(text):
    """girlypink 계열 /ranking/ — 'ランキング 第N位' + <h3><a>이름(나이)</a>."""
    out = []
    for m in re.finditer(r'<p class="rankno">[^<]*?(?:第)?\s*(\d+)\s*位[^<]*</p>\s*<h3>\s*<a[^>]*>\s*([^<(]+?)\s*(?:\((\d+)\))?\s*</a>',
                         text, re.S):
        out.append(dict(rank=int(m.group(1)), name=m.group(2).strip()))
    return out


def parse_rank_pranking(text):
    """에스타마 계열 CMS /ranking/ — <div class="p-ranking-item"> 순서 + p-ranking-item__name."""
    out = []
    for b in re.split(r'<div class="p-ranking-item', text)[1:]:
        nm = re.search(r'p-ranking-item__name">\s*(?:<a[^>]*>)?\s*([^<(]+)', b)
        if nm and nm.group(1).strip():
            out.append(dict(rank=len(out) + 1, name=nm.group(1).strip()))
    return out


def parse_rank_rplace(text):
    """kimiiro /ranking/ — <div class="c-panel" id="r_N"> + c-panel__name."""
    out = []
    for m in re.finditer(r'<div class="c-panel"\s+id="r_(\d+)"(.*?)(?=<div class="c-panel"\s+id="r_|\Z)', text, re.S):
        rk, b = int(m.group(1)), m.group(2)
        nm = re.search(r'c-panel__name[^"]*">\s*([^<(]+)', b)
        if nm:
            out.append(dict(rank=rk, name=nm.group(1).strip()))
    return sorted(out, key=lambda x: x['rank'])


def parse_rank_superhappy(text):
    """super-happy /ranking/ — 본지명 탭 figure.noN + p.name."""
    seg = _section(text, 'id="tab1"', ['id="tab2"', 'id="tab3"']) or text
    out = []
    for m in re.finditer(r'<figure class="no(\d+)".*?<p class="name">\s*([^<]+)', seg, re.S):
        out.append(dict(rank=int(m.group(1)), name=m.group(2).strip()))
    return sorted(out, key=lambda x: x['rank'])


RANK_PARSERS = {
    'brand': parse_brand_ranking,
    'rankno': parse_rank_rankno,
    'pranking': parse_rank_pranking,
    'rplace': parse_rank_rplace,
    'superhappy': parse_rank_superhappy,
    'spa2': parse_spa2_rank,
}


def parse_rank_page(text, kind):
    fn = RANK_PARSERS.get(kind)
    rows = fn(text) if fn else []
    seen, out = set(), []
    for r in rows:
        k = (r.get('rank'), norm_name(r.get('name')))
        if not r.get('name') or k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def parse_brand_day_labels(text):
    """브랜드 공식 /schedule/ 캘린더의 dN 날짜 라벨 — {dN: 'M/D'}."""
    out = {}
    for m in re.finditer(r'href="[^"]*schedule/d(\d)/"[^>]*>\s*(\d{1,2})/(\d{1,2})', text, re.S):
        out[int(m.group(1))] = f"{int(m.group(2))}/{int(m.group(3))}"
    return out


NEW_ADAPTERS = ('gal', 'gcms', 'suke', 'spa2', 'sazae', 'yolu', 'tenohira', 'mufufu', 'phpcms')
# 공식 사이트 1페이지에 오늘~+6일이 모두 들어 있는 어댑터(주간표를 따로 긁지 않는다)
WEEK_ALL_ADAPTERS = ('tenohira', 'mufufu')

def parse_aromadoll(text):
    """girlypink 계열(Aroma Doll) /cast · /schedule 파싱."""
    people = {}
    for m in re.finditer(r'<li class="list__item">(.*?)</li>', text, re.S):
        b = m.group(1)
        pm = re.search(r'href="/profile\?id=(\d+)"', b)
        nm = re.search(r'<h3>\s*([^<(]+?)\s*\((\d+)\)\s*</h3>', b)
        if not nm:
            continue
        name = nm.group(1).replace('\u3000', ' ').strip()
        sz = re.search(r'T(\d{2,3})\s*B\d+\s*\(([A-K])\)', b)
        im = re.search(r'(?:data-p1|src)="(https?://aroma-dole\.com/[^"]+)"', b)
        tm = re.search(r'(\d{1,2}:\d{2})\s*[-~～]\s*(\d{1,2}:\d{2})', b)
        st = '今すぐ案内可' if '今すぐ' in b else ('出勤' if tm else '')
        pid = pm.group(1) if pm else None
        people[norm_name(name)] = dict(
            name=name,
            age=int(nm.group(2)),
            cup=sz.group(2) if sz else None,
            height=int(sz.group(1)) if sz else None,
            pid=pid,
            url=f'https://aroma-dole.com/profile?id={pid}' if pid else 'https://aroma-dole.com/',
            img=im.group(1) if im else '',
            new=('icon_new' in b or '新人' in b or '体入' in b),
            today=dict(open=tm.group(1), close=tm.group(2), state=st,
                       soldout=('完売' in b or '受付終了' in b)) if tm else None,
        )
    return people


# ------------------------------------------------ 2026-11-29 공식 사이트 어댑터
# 에스타마 어댑터로 남아 있던 가게들의 공식 사이트(공식 홈페이지) 파서.
#  - sazae    : 在籍一覧(/cast/)·出勤情報(/schedule?p=N)·랭킹(/ranking/, rankno)
#               Pinkyring 難波/日本橋(pinkyring-osaka.com)·IRIS(iris-spa.jp)·SPA シルビア(spa-silvia.com)
#  - yolu     : WordPress /セラピスト一覧/ · /スケジュール/?date=YYYY-MM-DD
#  - tenohira : 정적 HTML /amemura/therapist.html · /amemura/schedule.html (7일치 한 페이지)
#  - mufufu   : WordPress /staff · /spanist_schedule (7일치 한 페이지)
#  - phpcms   : exa_userdata 계열 /therapist.php · /schedule.php?day=N
#               Un Secret(unsecret-osaka.com)·BUSTY OSAKA(busty-osaka.com)·LUXY(luxy-spa.com)
_RE_SAZAE_ITEM = re.compile(r'<li class="list__item">(.*?)(?=<li class="list__item">|\Z)', re.S)


def _time_range(s):
    m = re.search(r'(\d{1,2}:\d{2})\s*[-~～]\s*(\d{1,2}:\d{2})', s or '')
    return (m.group(1), m.group(2)) if m else (None, None)


def _name_age(raw):
    raw = re.sub(r'<[^>]+>', ' ', raw or '').replace('\u3000', ' ')
    raw = re.sub(r'\s+', ' ', raw).strip()
    am = re.search(r'\((\d{1,2})\)\s*$', raw)
    age = int(am.group(1)) if am else None
    name = re.sub(r'\((\d{1,2})\)\s*$', '', raw).strip()
    return name or None, age


def parse_sazae(text, host):
    """サザエ/マスオ/カツオ 계열 CMS /cast/ — 이름(나이)·컵·키·신인·사진·프로필."""
    people = {}
    idx = 0
    for m in _RE_SAZAE_ITEM.finditer(text):
        b = m.group(1)
        pm = re.search(r'href="/profile\?id=(\d+)"', b)
        if not pm:
            continue
        hm = re.search(r'<h3>\s*(.+?)\s*</h3>', b, re.S)
        if not hm:
            continue
        name, age = _name_age(re.sub(r'<[^>]+>', '', hm.group(1)))
        if not name:
            continue
        tags = ' '.join(re.findall(r'<li>\s*([^<]+?)\s*</li>', b))
        cup = re.search(r'([A-K])\s*カップ', tags)
        sz = re.search(r'身長\s*(\d{2,3})\s*cm', b)
        im = re.search(r'data-p1="([^"]+)"', b) or re.search(r'<div class="ph">\s*<img[^>]*src="([^"]+)"', b)
        pid = pm.group(1)
        rec = dict(name=name, age=age, cup=cup.group(1) if cup else None,
                   height=int(sz.group(1)) if sz else None,
                   new=('icon_new' in b or 'list_new' in b),
                   order=idx, img=im.group(1) if im else None, pid=pid,
                   url=f'https://{host}/profile?id={pid}')
        prev = people.get(norm_name(name))
        if prev:
            rec['order'] = prev.get('order', idx)
        people[norm_name(name)] = rec
        idx += 1
    return people


def _parse_sazae_schedule_map(text):
    """サザエ 계열 /schedule?p=N — '予約受付中' + 'HH:MM-HH:MM'."""
    out = {}
    for m in _RE_SAZAE_ITEM.finditer(text):
        b = m.group(1)
        hm = re.search(r'<h3>\s*(.+?)\s*</h3>', b, re.S)
        td = re.search(r'<div class="timedata">(.*?)</div>', b, re.S)
        if not hm or not td:
            continue
        name, _ = _name_age(re.sub(r'<[^>]+>', '', hm.group(1)))
        if not name:
            continue
        op = cl = None
        state = ''
        for tv in re.findall(r'<p class="time">\s*([^<]*?)\s*</p>', td.group(1)):
            o, c = _time_range(tv)
            if o:
                op, cl = o, c
            elif tv.strip():
                state = tv.strip()
        if not op:
            continue
        out[norm_name(name)] = dict(open=op, close=cl, state=state or '出勤',
                                    soldout=('完売' in b or '受付終了' in b))
    return out


def parse_yolu(text, host):
    """YOLU SPA /セラピスト一覧/ — therapist-item 카드(이름·나이·T/컵·사진·프로필)."""
    people = {}
    idx = 0
    for m in re.finditer(r'<div class="therapist-item">(.*?)(?=<div class="therapist-item">|\Z)', text, re.S):
        b = m.group(1)
        nm = re.search(r'<a[^>]*href="([^"]*)"[^>]*class="name-link"[^>]*>(.*?)</a>', b, re.S) \
            or re.search(r'<a[^>]*class="name-link"[^>]*href="([^"]*)"[^>]*>(.*?)</a>', b, re.S)
        if not nm:
            continue
        url, inner = nm.group(1), re.sub(r'<[^>]+>', '', nm.group(2))
        name, age = _name_age(inner)
        if not name:
            continue
        ag = re.search(r'class="therapist-age">\s*(\d{1,2})\s*歳', b)
        if ag:
            age = int(ag.group(1))
        det = re.search(r'class="therapist-details">([^<]*)<', b)
        det = det.group(1) if det else ''
        ht = re.search(r'T\.?\s?(\d{2,3})', det)
        cup = re.search(r'([A-K])\s*cup', det, re.I)
        im = re.search(r'<img[^>]*src="([^"]+)"[^>]*class="therapist-image"', b) \
            or re.search(r'<img[^>]*class="therapist-image"[^>]*src="([^"]+)"', b)
        pmm = re.search(r'/cast/(\d+)/', url or '')
        pid = pmm.group(1) if pmm else None
        rec = dict(name=name, age=age, cup=cup.group(1).upper() if cup else None,
                   height=int(ht.group(1)) if ht else None, new=('new-badge' in b),
                   order=idx, img=im.group(1) if im else None, pid=pid,
                   url=url if url.startswith('http') else f'https://{host}/{url.lstrip("/")}')
        people.setdefault(norm_name(name), rec)
        idx += 1
    return people


def parse_yolu_schedule(text):
    """YOLU SPA /スケジュール/?date= — 카드의 therapist-details 가 'HH:MM - HH:MM'."""
    out = {}
    for m in re.finditer(r'<div class="therapist-item">(.*?)(?=<div class="therapist-item">|\Z)', text, re.S):
        b = m.group(1)
        nm = re.search(r'<a[^>]*class="name-link"[^>]*>(.*?)</a>', b, re.S)
        det = re.search(r'class="therapist-details">([^<]*)<', b)
        if not nm or not det:
            continue
        name, _ = _name_age(re.sub(r'<[^>]+>', '', nm.group(1)))
        o, c = _time_range(det.group(1))
        if not name or not o:
            continue
        soldout = ('完売' in b or '受付終了' in b)
        out[norm_name(name)] = dict(open=o, close=c, state='完売' if soldout else '出勤', soldout=soldout)
    return out


def parse_tenohira(text, host):
    """天使の手のひら(アメ村店) /therapist.html — ct 카드(이름·나이·T·사진)."""
    people = {}
    idx = 0
    for m in re.finditer(r'<div class="ct">(.*?)(?=<div class="ct">|\Z)', text, re.S):
        b = m.group(1)
        nm = re.search(r'<div class="nm">\s*(.*?)\s*</div>', b, re.S)
        if not nm:
            continue
        raw = re.sub(r'<[^>]+>', '', nm.group(1)).strip()
        name, age = _name_age(raw)
        if not name:
            continue
        raw_name = re.sub(r'\(\d{1,2}\)\s*$', '', raw).strip()
        sz = re.search(r'<div class="sz">\s*T(\d{2,3})', b)
        ph = re.search(r'<div class="ph">\s*<img[^>]*src="([^"]+)"', b)
        img = ph.group(1) if ph else None
        if img and img.startswith('images/'):
            img = f'https://{host}/amemura/' + img
        st = re.search(r'<span class="st">\s*([^<]+?)\s*</span>', b)
        from urllib.parse import quote as _q
        rec = dict(name=name, age=age, cup=None,
                   height=int(sz.group(1)) if sz else None,
                   new=('新人' in b), today_hint=(st.group(1) if st else None),
                   order=idx, img=img, pid=None,
                   url=f'https://{host}/amemura/profile.html?name=' + _q(raw_name))
        people.setdefault(norm_name(name), rec)
        idx += 1
    return people


def parse_tenohira_week(text):
    """天使の手のひら /amemura/schedule.html — data-day=0~6 일곱 덩어리."""
    days = {}
    for m in re.finditer(r'<div class="cms-sched-day[^"]*" data-day="(\d)"[^>]*>(.*?)(?=<div class="cms-sched-day|\Z)', text, re.S):
        di = int(m.group(1))
        out = {}
        for sd in re.finditer(r'<div class="sd">(.*?)(?=<div class="sd">|\Z)', m.group(2), re.S):
            b = sd.group(1)
            nm = re.search(r'<div class="nm">\s*(.*?)\s*</div>', b, re.S)
            tm = re.search(r'<div class="tm">\s*([^<]*?)\s*</div>', b)
            if not nm or not tm:
                continue
            name, _ = _name_age(nm.group(1))
            o, c = _time_range(tm.group(1))
            if not name or not o:
                continue
            stt = re.search(r'<div class="st">\s*([^<]+?)\s*</div>', b)
            out[norm_name(name)] = (o, c, '完売' if (stt and '完売' in stt.group(1)) else '出勤')
        days[di] = out
    return days


def parse_mufufu(text, host):
    """私立ムフフ女学院 /staff — StaffList 카드(이름·사진·스태프 페이지)."""
    people = {}
    idx = 0
    for m in re.finditer(r'<div class="(StaffList__staffWrap[^"]*)">(.*?)(?=<div class="StaffList__staffWrap|\Z)', text, re.S):
        cls, b = m.group(1), m.group(2)
        nm = re.search(r'<h2 class="_textBox"[^>]*>\s*<div[^>]*>\s*(.*?)\s*</div>', b, re.S)
        if not nm:
            continue
        name, age = _name_age(nm.group(1))
        if not name:
            continue
        url = re.search(r'<a class="_imgBox" href="([^"]+)"', b)
        im = re.search(r'<img[^>]*src="([^"]+)"', b)
        people.setdefault(norm_name(name), dict(
            name=name, age=age, cup=None, height=None, new=('new_staff' in cls),
            order=idx, img=im.group(1) if im else None, pid=None,
            url=(url.group(1) if url else f'https://{host}/staff')))
        idx += 1
    # 개인 프로필 페이지에서 身長·컵 보강 (20명 내외, 병렬 1~2초)
    def _fill_mufufu(rec):
        u = rec.get('url') or ''
        if not u or u.endswith('/staff'):
            return
        try:
            hp = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=8).read().decode('utf-8', 'ignore')
            hm = re.search(r'身長[^0-9]{0,12}(\d{2,3})\s*cm(?:\s*\(\s*([A-K])\s*\))?', re.sub(r'<[^>]+>', ' ', hp))
            if hm:
                rec['height'] = int(hm.group(1))
                if hm.group(2):
                    rec['cup'] = hm.group(2)
        except Exception:
            pass
    if people:
        import concurrent.futures as _cf
        with _cf.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_fill_mufufu, people.values()))
    return people


def parse_mufufu_week(text):
    """私立ムフフ女学院 /spanist_schedule — targetDay 순서 = staffWrap 순서(30일)."""
    marks = list(re.finditer(r'<div class="spanistSchedule-Tile__staffWrap ([^"]*)">', text))
    days = {}
    di = -1
    for i, m in enumerate(marks):
        if 'type1' not in m.group(1):
            continue
        di += 1
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        block = text[m.end():end]
        out = {}
        for st in re.finditer(r'<div class="spanistSchedule-Tile__staff[^"]*">(.*?)(?=<div class="spanistSchedule-Tile__staff|\Z)', block, re.S):
            b = st.group(1)
            nm = re.search(r'<div class="_textBox"[^>]*>\s*<div[^>]*>\s*(.*?)\s*</div>', b, re.S)
            tm = re.search(r'<div class="_time">\s*<span>\s*([^<]+?)\s*</span>', b)
            if not nm or not tm:
                continue
            name, _ = _name_age(nm.group(1))
            o, c = _time_range(tm.group(1))
            if not name or not o:
                continue
            out[norm_name(name)] = (o, c, '出勤')
        days[di] = out
    return days


def parse_phpcms(text, host):
    """exa_userdata 계열 /therapist.php — name·data(키/나이)·time·프로필."""
    people = {}
    idx = 0
    for m in re.finditer(r'<li>(.*?)</li>', text, re.S):
        b = m.group(1)
        pm = re.search(r'profile\.php\?id=(\d+)', b)
        nm = re.search(r'<div class="name">\s*([^<]+?)\s*</div>', b)
        if not pm or not nm:
            continue
        name, age = _name_age(nm.group(1))
        if not name:
            continue
        dt = re.search(r'<div class="data">\s*([^<]*?)\s*</div>', b)
        dt = dt.group(1) if dt else ''
        ht = re.search(r'(\d{2,3})\s*cm', dt)
        ag = re.search(r'(\d{1,2})\s*歳', dt)
        if ag:
            age = int(ag.group(1))
        im = re.search(r'<div class="image">.*?<img[^>]*src="([^"]+)"', b, re.S)
        img = im.group(1) if im else None
        if img and img.startswith('./'):
            img = f'https://{host}/' + img[2:]
        elif img and img.startswith('/'):
            img = f'https://{host}' + img
        people.setdefault(norm_name(name), dict(
            name=name, age=age, cup=None, height=int(ht.group(1)) if ht else None,
            new=('newface' in b or 'NewFace' in b), order=idx, img=img, pid=pm.group(1),
            url=f'https://{host}/profile.php?id={pm.group(1)}'))
        idx += 1
    return people


def parse_phpcms_schedule(text):
    """exa_userdata 계열 /schedule.php?day=N — time 'HH:MM～HH:MM'."""
    out = {}
    for m in re.finditer(r'<li>(.*?)</li>', text, re.S):
        b = m.group(1)
        nm = re.search(r'<div class="name">\s*([^<]+?)\s*</div>', b)
        tm = re.search(r'<div class="time">\s*([^<]*?)\s*</div>', b)
        if not nm or not tm:
            continue
        name, _ = _name_age(nm.group(1))
        o, c = _time_range(tm.group(1))
        if not name or not o:
            continue
        soldout = 'ご予約完売' in b
        out[norm_name(name)] = dict(open=o, close=c, state='完売' if soldout else '出勤', soldout=soldout)
    return out


WEEK_ALL_PARSERS = {
    'tenohira': parse_tenohira_week,
    'mufufu': parse_mufufu_week,
}


OFFICIAL_PARSERS = {
    'brand': parse_brand_therapist,
    'genkaya': parse_genkaya_girl,
    'hihouden': parse_hihouden_girl,
    'lirica': parse_lirica,
    'belle': parse_belle,
    'superhappy': parse_superhappy,
    'femmefatale': parse_femmefatale,
    'sumeragi': parse_sumeragi,
    'kimiiro': parse_kimiiro,
    'zenith': parse_zenith,
    'orenoie': parse_orenoie,
    'cream': parse_cream,
    'gal': parse_gal,
    'gcms': parse_gcms,
    'suke': parse_suke,
    'spa2': parse_spa2_girl,
    'aromadoll': parse_aromadoll,
    'sazae': parse_sazae,
    'yolu': parse_yolu,
    'tenohira': parse_tenohira,
    'mufufu': parse_mufufu,
    'phpcms': parse_phpcms,
}


# ---------------------------------------------------------------- images
def download_image(url, dest, report=None):
    if not url or not url.startswith('http'):
        return None
    if os.path.exists(dest) and os.path.getsize(dest) > 2000:
        return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + '.part'
    try:
        r = subprocess.run(['curl', '-sSL', '--compressed', '-m', '30', '-A', UA, '-o', tmp, url],
                           capture_output=True, timeout=40)
        if r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 2000:
            os.replace(tmp, dest)
            return dest
        if os.path.exists(tmp):
            os.remove(tmp)
    except Exception as e:
        if report is not None:
            report.append(dict(url=url, error=str(e)))
    return None


def img_ext(url):
    m = re.search(r'\.(jpe?g|png|webp)(?:\?|$)', url or '')
    return 'jpg' if not m else ('jpg' if m.group(1).startswith('jpe') else m.group(1))


# ---------------------------------------------------------------- collect
def load_cache():
    with open(CACHE_PATH, encoding='utf-8') as f:
        return json.load(f)


def registered_shop_keys(cache):
    """등록 리스트(registered=True) 인원이 속한 가게 키.

    월간 TOP5 에서 빠진 가게라도 등록 인원 본인은 계속 보여야 하므로(2026-12-08 세나님),
    이 가게들은 active 가 아니어도 출근표·공식 재적만 최소 수집한다. 카드 2·9 에는 넣지 않는다.
    """
    return {sp.get('shop') for sp in (cache.get('people') or [])
            if sp.get('registered') and sp.get('shop')}


def _jst_stamp(now):
    return now.replace(tzinfo=JST_TZ).isoformat(timespec='seconds')


def _cached_time(value):
    """Persisted cache timestamps must carry a timezone; file mtime is not data age."""
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if dt.tzinfo is not None:
            return dt.astimezone(JST_TZ).replace(tzinfo=None)
    except ValueError:
        pass
    return None


def live_source_fingerprint(cache):
    source = {'cache': cache, 'week_days': WEEK_DAYS, 'schema': LIVE_CACHE_SCHEMA}
    return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def valid_live_cache(live, fingerprint, now):
    """Only a current-day, attributed raw collection can seed a quick pass."""
    if not isinstance(live, dict):
        return False
    meta = live.get('meta')
    shops, people, statuses = live.get('shops'), live.get('people'), live.get('shop_status')
    if not isinstance(meta, dict) or meta.get('cache_schema') != LIVE_CACHE_SCHEMA:
        return False
    if meta.get('source_fingerprint') != fingerprint or meta.get('date_jst') != now.date().isoformat():
        return False
    collected = _cached_time(meta.get('last_collected_at'))
    if collected is None or collected.date() != now.date() or collected > now:
        return False
    if not isinstance(shops, dict) or not shops or not all(isinstance(s, dict) for s in shops.values()):
        return False
    if not isinstance(people, list) or not people:
        return False
    if not isinstance(statuses, dict) or not all(isinstance(s, dict) for s in statuses.values()):
        return False
    aliases = live.get('alias_map', {})
    if not isinstance(aliases, dict) or not all(isinstance(a, dict) for a in aliases.values()):
        return False
    for p in people:
        if (not isinstance(p, dict) or not isinstance(p.get('shop'), str)
                or p['shop'] not in shops or not isinstance(p.get('name'), str) or not p['name'].strip()
                or not isinstance(p.get('sources', []), list)
                or not isinstance(p.get('official', {}), dict)):
            return False
    if (not isinstance(meta.get('profile_sources'), dict)
            or not all(isinstance(v, dict) for v in meta['profile_sources'].values())):
        return False
    for key in ('last_full_fetch_at', 'last_full_attempt_at'):
        if meta.get(key) is not None:
            stamp = _cached_time(meta[key])
            if stamp is None or stamp > now:
                return False
    return True


def _quick_task(task):
    # These roster pages also carry live shifts/sold-out state; treating their
    # whole response as a static profile cache would suppress today's updates.
    return (task['kind'] in ('ms_cast', 'estama_schedule', 'official_schedule', 'ms_rank', 'brand_schedule',
                             'brand_rank', 'official_rank', 'official_week')
            or (task['kind'] == 'official' and task.get('adapter') in
                ('femmefatale', 'zenith', 'kimiiro', 'sumeragi', 'aromadoll')))


def _profile_task(task):
    return (task['kind'] in ('ms_cast', 'estama_shop', 'official_brand', 'brand_list_json',
                             'estama_alias', 'official') and not _quick_task(task))


def profile_task_key(task):
    return hashlib.sha256(json.dumps(task, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _profile_fresh(entry, now, full_started=None):
    if not isinstance(entry, dict) or entry.get('last_attempt_ok') is not True:
        return False
    stamp = _cached_time(entry.get('last_success_at'))
    if stamp is None or not (0 <= (now - stamp).total_seconds() < FULL_REFRESH_SECONDS):
        return False
    return full_started is None or stamp >= full_started


def profile_base_record(person):
    """Reuse known profile fields without reusing a previous live state."""
    record = copy.deepcopy(person)
    record['today'] = None
    for field in ('week', 'next_shift', 'rank_no', 'rank_src', 'status', 'last_known_note',
                  'ms_rank', 'brand_rank', 'official_rank'):
        record.pop(field, None)
    if isinstance(record.get('official'), dict):
        record['official'].pop('today', None)
    return record


def _profile_response_ok(result, report):
    minimum = 5 if result['kind'] in ('official', 'official_brand') else 1
    return (report['status'] == 200 and not report.get('reason') and report.get('parsed', 0) >= minimum
            and result.get('complete', True))


ROSTER_KINDS = {'official', 'official_brand', 'brand_list_json', 'estama_shop', 'ms_cast', 'estama_alias'}
RANK_KINDS = {'official_rank', 'ms_rank', 'brand_rank'}
SCHEDULE_KINDS = {'official_schedule', 'estama_schedule', 'brand_schedule', 'brand_schedule_day',
                  'week_day', 'official_week', 'estama_week'}
ERROR_PAGE = re.compile(
    r'メンテナンス中|ただいま混み合|サービスを一時停止|(?:scheduled|under) maintenance|'
    r'service (?:temporarily )?unavailable|temporarily unavailable|too many requests|'
    r'access denied|just a moment\.\.\.|verify (?:that )?you are human|'
    r'<title[^>]*>\s*(?:maintenance|403|404|429|50[0234])\b', re.I)
# A positive "no shifts" statement is different from "call for information".
# Never use navigation, footers, hidden placeholders or appointment hours to
# infer whether the requested day has an available roster.
_INVISIBLE = re.compile(
    r'<!--.*?-->|<(script|style|template|noscript|footer|nav|aside)\b[^>]*>.*?</\1\s*>'
    r'|<([a-z][\w:-]*)\b[^>]*?(?:\shidden(?=[\s=>])|aria-hidden\s*=\s*["\']true["\']'
    r'|style\s*=\s*["\'][^"\']*(?:display\s*:\s*none|visibility\s*:\s*hidden))[^>]*>.*?</\2\s*>',
    re.I | re.S)
_DATE_CLOSED = re.compile(
    r'(?:指定(?:した|の)日付|選択(?:した|の)日付|この日|当日|本日|本日分)(?:の|に|には|は)?'
    r'(?:(?:出勤(?:予定|情報)?(?:の|する)?|勤務(?:予定)?(?:の)?)?'
    r'(?:セラピスト|キャスト|スタッフ|女の子|女性)(?:は|が)?(?:出勤して|出勤)?'
    r'(?:いません|おりません|ありません|ございません)|(?:休業日|定休日|お休み))')
_NO_LIST = re.compile(
    r'(?:出勤(?:予定|情報|者|スタッフ|セラピスト|予定のセラピスト|表)?|スケジュール|本日の営業)'
    r'(?:は|が|の)?(?:現在|本日)?(?:ありません|ございません|いません|おりません|なし|無し)'
    r'|(?:本日|当日|この日)(?:は|の)?(?:休業日|定休日|お休み)')
_CALL_ONLY = re.compile(
    r'出勤(?:セラピスト|情報|予定|状況|スタッフ|表|確認)?[^。]{0,24}(?:お電話|お問[い合]|店舗にご確認)'
    r'|出勤(?:情報|予定|表)?(?:は|が)?(?:未定|未公開|準備中|調整中|更新待ち)')
_POSTED_RANGE = re.compile(r'(?<!\d)((?:[0-2]?\d|3[0-5]):[0-5]\d)\s*[~～〜−–—―ー-]\s*翌?((?:[0-2]?\d|3[0-5]):[0-5]\d)(?!\d)')
_SHIFT_RANGE = re.compile(r'\d{1,2}:\d{2}\s*[~～〜−–—―ー-]\s*翌?\d{1,2}:\d{2}')


def _schedule_body(text):
    clean = _INVISIBLE.sub(' ', text)
    # Reader output contains Markdown links, including dates in URL parameters.
    clean = re.sub(r'\]\(https?://[^)\s]*\)', ']', clean)
    clean = html.unescape(re.sub(r'<[^>]+>', ' ', clean))
    return re.sub(r'\s+', ' ', clean).strip()


# Calendars sometimes publish a dated list with zero rows and no prose.
# Require the actual calendar and an intact, known container. A missing
# container, a skeleton or a shop's "call to confirm" cannot prove this.
_LIST_TAG = re.compile(r'<(/?)(ul|ol)\b([^>]*)>', re.I)
_CLASS_ATTR = re.compile(r'''\bclass\s*=\s*["']([^"']+)["']''', re.I)
_NOT_READY = re.compile(r'準備中|調整中|未定|更新中|未公開|読み込み中|後日掲載|未掲載|'
                        r'aria-busy\s*=\s*["\']true|class=["\'][^"\']*(?:loading|skeleton)', re.I)


def _days_match(text, now):
    dates = [(now.date()+datetime.timedelta(days=i)) for i in range(WEEK_DAYS)]
    expected = [(d.month, d.day) for d in dates]
    labels = [(int(m), int(d)) for m,d in re.findall(
        r'(?<!\d)(\d{1,2})\s*[/月]\s*(\d{1,2})(?!\d)', _schedule_body(text))]
    return any(labels[i:i+WEEK_DAYS] == expected for i in range(len(labels)-WEEK_DAYS+1))


def _roster_lists(text):
    """Keep complete list boundaries even when a card has its own nested lists."""
    stack, found = [], []
    for tag in _LIST_TAG.finditer(text):
        kind = tag[2].lower()
        if not tag[1]:
            stack.append((kind, tag))
            continue
        if not stack or stack[-1][0] != kind:
            return
        _, opening = stack.pop()
        cls = _CLASS_ATTR.search(opening[3])
        if cls and re.search(r'list|schedule', cls[1], re.I):
            found.append(((kind, tuple(sorted(cls[1].split()))), text[opening.end():tag.start()]))
    if not stack:
        yield from found


def _sazae_evidence(r, known, now):
    text = r['text']
    root, _, query = r['url'].partition('?')
    if not known:
        return 'no_template'
    if not 0 <= r['day'] < WEEK_DAYS or query != 'p=' + str(r['day']):
        return 'wrong_route'
    if _NOT_READY.search(text) or ERROR_PAGE.search(text) or _CALL_ONLY.search(
            re.sub(r'\s+', '', _schedule_body(text))):
        return 'notice'
    visible = _INVISIBLE.sub('', text)
    if not _days_match(text, now):
        return 'wrong_dates'
    # A script or HTML comment can contain an example card. A real card,
    # including one hidden with CSS, must never become evidence of zero rows.
    markup = re.sub(r'<!--.*?-->|<(script|style|template)\b[^>]*>.*?</\1\s*>', '', text, flags=re.I|re.S)
    if 'timedata' in markup or _tag_class('li', 'list__item').search(markup):
        return 'extra_card'
    links = set()
    for path in re.findall(r'''<a\b[^>]*?\shref\s*=\s*["']([^"']+)["']''', visible, re.I):
        url, _, param = urllib.parse.urljoin(r['url'], html.unescape(path)).partition('?')
        if url.rstrip('/') == root.rstrip('/') and re.fullmatch(r'p=[0-6]', param):
            links.add(int(param[2:]))
    if len(links) < WEEK_DAYS-1:
        return 'partial_tabs'
    # Compare with the original markup too: filtering hidden elements cannot
    # turn an occupied list into an empty one or erase a second copy.
    for source in (visible, re.sub(r'<!--.*?-->', '', text, flags=re.S)):
        matches = [(signature, body) for signature,body in _roster_lists(source) if signature in known]
        if len(matches) != 1 or matches[0][1].strip():
            return 'list_mismatch'
    # Some templates repeat opening hours outside the roster. Only allow
    # ranges also present, in order, outside a populated same-run roster.
    hours = tuple(_SHIFT_RANGE.findall(_schedule_body(text)))
    if hours and hours not in known[matches[0][0]]:
        return 'unmatched_hours'
    return 'dated_list'


def _confirm_sazae_lists(batch, reports, now):
    """Match to a populated sibling in this very batch, not a historical template."""
    templates = {}
    for r, rep in zip(batch, reports, strict=True):
        if (r.get('adapter') == 'sazae' and r['kind'] in ('week_day','official_schedule')
                and _usable_source(r, rep) and rep.get('parsed')):
            visible = _INVISIBLE.sub('', r['text'])
            for signature, body in _roster_lists(visible):
                if 'timedata' in body and _parse_sazae_schedule_map(body):
                    key = (r['shop'], r['url'].split('?')[0].rstrip('/'))
                    surrounding = visible.replace(body, ' ', 1)
                    hours = tuple(_SHIFT_RANGE.findall(_schedule_body(surrounding)))
                    templates.setdefault(key, {}).setdefault(signature, set()).add(hours)
    for r, rep in zip(batch, reports, strict=True):
        if (r.get('adapter') != 'sazae' or r['kind'] != 'week_day' or rep.get('status') != 200
                or rep.get('reason') != 'unconfirmed_empty' or not r.get('complete', True)):
            continue
        key = (r['shop'], r['url'].split('?')[0].rstrip('/'))
        evidence = _sazae_evidence(r, templates.get(key), now)
        if evidence == 'dated_list':
            rep.pop('reason')
            rep.update(confirmed_empty=True, empty_evidence=evidence)
        else:
            r['_list_check'] = evidence


_SAZAE_LIST = re.compile(r'<ul\b[^>]*\bid\s*=\s*["\']list["\'][^>]*>', re.I)


def _sazae_empty_container(text, url, now):
    """Sazae CMS 의 카드 목록 상자(id=list)가 이번 주 7일 내내 통째로 비어 있는 상태.

    출근표를 사이트에 등록하지 않은 가게(외부 미공개)로 분류하는 근거로만 쓴다. 성공(0명)이 아니다.
    같은 템플릿의 채워진 카드가 같은 실행에 있어야만 '확정 빈 일정'을 주장하는 _sazae_evidence 와 달리,
    여기서는 ① 목록 상자가 있고 내용이 완전히 비었으며 ② 카드·시각·안내·오류 문구가 없고
    ③ 날짜 탭이 오늘부터 7일과 맞는 경우에만 참이다. 하나라도 다르면 해당 없음.
    """
    if not isinstance(text, str):
        return False
    root, _, query = url.partition('?')
    if not re.search(r'/schedule/?$', urllib.parse.urlsplit(root).path, re.I):
        return False
    if query and not re.fullmatch(r'p=[0-6]', query):
        return False
    if not _days_match(text, now):
        return False
    compact = re.sub(r'\s+', '', _schedule_body(text))
    if ERROR_PAGE.search(compact) or _NOT_READY.search(compact) or _CALL_ONLY.search(compact):
        return False
    without_hours = re.sub(
        r'(?:OPEN\.?|営業時間|電話受付時間|受付時間|受付)[：:.\s]*' + _SHIFT_RANGE.pattern, '', compact)
    if _SHIFT_RANGE.search(without_hours) or 'list__item' in text or 'timedata' in text:
        return False
    opening = _SAZAE_LIST.search(text)
    if not opening:
        return False
    rest = text[opening.end():]
    if '</ul>' not in rest:
        return False
    inside = rest.split('</ul>', 1)[0]
    if inside.strip() or '<li' in inside.lower():
        return False
    tabs = set()
    for href in re.findall(r'''<a\b[^>]*?\shref\s*=\s*["']([^"']+)["']''', text, re.I):
        target, _, param = urllib.parse.urljoin(url, html.unescape(href)).partition('?')
        if target.rstrip('/') == root.rstrip('/') and (not param or re.fullmatch(r'p=[0-6]', param)):
            tabs.add(param or 'p=0')
    return all(f'p={i}' in tabs for i in range(WEEK_DAYS))


def _label_content(fragment, tag):
    """<label class="label-pc"> 이후 내용을 같은 태그의 중첩(<span class="jp-day">)까지 세어 닫힐 때까지 반환."""
    depth = 1
    pattern = re.compile(r'<(/?)' + re.escape(tag) + r'\b[^>]*>', re.I)
    for match in pattern.finditer(fragment):
        depth += -1 if match.group(1) else 1
        if depth == 0:
            return fragment[:match.start()], fragment[match.end():]
    return None, None


def _week_grid_evidence(text, now):
    """All published members must have a dated cell for every day, without shifts."""
    if _NOT_READY.search(text) or re.search(r'\d{1,2}[:：]\d\d|時間未定|出勤予定|電話確認', text):
        return 'notice_or_clock'
    dates = [now.date()+datetime.timedelta(days=i) for i in range(WEEK_DAYS)]
    members = _WEEK_MEMBER.split(text)[1:]
    for member in members:
        name = _WEEK_NAME.search(member)
        if not name or not norm_name(_schedule_body(member[name.end():].split('</span>', 1)[0])):
            return 'missing_name'
        columns = _WEEK_DAY.split(member)[1:]
        if [_week_column(c, dates) for c in columns] != list(range(WEEK_DAYS)):
            return 'wrong_dates'
        # Reject unmapped content in a slot, even when it has no numeric hours.
        for cell in columns:
            label = _WEEK_LABEL.search(cell)
            if not label:
                return 'label_format'
            # 라벨은 <span class="label-pc">2<span class="jp-day">(土)</span></span> 처럼
            # 요일을 중첩 span 으로 감싸기도 한다.
            tag = re.match(r'<([a-zA-Z]+)', label.group(0))
            head, rest = _label_content(cell[label.end():], tag.group(1)) if tag else (None, None)
            if head is None or not re.fullmatch(
                    r'(?:\d{1,2}\s*[/月]\s*)?\d{1,2}日?\s*(?:[（(]?[月火水木金土日祝](?:曜(?:日)?)?[)）]?)?',
                    _schedule_body(head)):
                return 'label_format'
            rest = rest.lstrip()
            if rest.startswith('</div>'):
                # 날짜 라벨이 자기 div 안에 있고 값은 다음 div(sce-status)에 있다.
                rest = rest[len('</div>'):]
            value, closing, _ = rest.partition('</div>')
            if not closing or not re.fullmatch(r'(?:OFF|公休|休日|お休み|休|[−―—ー–‐─━-]+)?', _schedule_body(value)):
                return 'unknown_cell'
    return 'blank' if members else 'no_rows'


def _blank_week_grid(text, now):
    return _week_grid_evidence(text, now) == 'blank'


def _other_branch_only(text, task, now):
    """A complete shared schedule may list shifts only for the other branch."""
    branch = _spa2_label(_host_of(task.get('url','')))
    if not branch or not _days_match(text, now) or _NOT_READY.search(text):
        return False
    rows = list(SPA2_COMPACT.finditer(text))
    if not rows or any(m[1] == branch for m in rows):
        return False
    # One malformed or missing card prevents a zero count. Ignore generic
    # navigation links but verify every age/height-bearing staff record.
    age_tags = re.findall(r'[(（]\d\d[)）]', text)
    return (len(age_tags) == len(rows) == len(re.findall(r'身長\s*\d{2,3}\s*cm', text))
            and all(_POSTED_RANGE.fullmatch(m[6]+'-'+m[7]) for m in rows))


def _check_empty_schedule(text, task, now):
    """Only accept a statement applying to this source's requested calendar day."""
    visible = _schedule_body(text)
    compact = re.sub(r'\s+', '', visible)
    if _CALL_ONLY.search(compact):
        return 'unpublished'
    if task['kind'] == 'estama_week' and _blank_week_grid(text, now):
        return 'confirmed_empty'
    if task.get('adapter') == 'spa2' and _other_branch_only(text, task, now):
        return 'confirmed_empty'
    # A body with a time range may instead be a row we failed to parse.
    # Business hours are the only labelled range we can discard safely.
    # 'OPEN. 6:00～30:00' 처럼 사이트마다 다른 영업시간 표기도 버린다.
    without_hours = re.sub(
        r'(?:OPEN\.?|営業時間|電話受付時間|受付時間|受付)[：:.\s]*' + _SHIFT_RANGE.pattern, '', compact)
    if _SHIFT_RANGE.search(without_hours) or ERROR_PAGE.search(visible):
        return 'unconfirmed_empty'
    kind = task['kind']
    if kind in ('official_week', 'estama_week'):
        if re.search(r'(?:今週|週間)(?:の)?(?:出勤予定|スケジュール)は(?:ありません|ございません)', compact):
            return 'confirmed_empty'
        return 'unconfirmed_empty'
    offset = task.get('day', 0) - int(kind == 'brand_schedule_day')
    if offset < 0 or offset >= WEEK_DAYS:
        return 'unconfirmed_empty'
    date = now + datetime.timedelta(days=offset)
    # Explicitly selected dates have priority over today's global site banner.
    if task.get('adapter') == 'brand' or kind == 'brand_schedule_day':
        label = parse_brand_day_labels(text).get(offset + 1)
        if label and label != f'{date.month}/{date.day}':
            return 'date_mismatch'
    if offset and re.search(r'(?:本日|今日|本日の営業)(?:の|は|に)?(?:出勤|休業|お休み|定休)', compact):
        return 'unconfirmed_empty'
    if _DATE_CLOSED.search(compact) or _NO_LIST.search(compact) or re.search(
            r'\bno\s+(?:shifts|staff scheduled|scheduled shifts)\b', visible, re.I):
        return 'confirmed_empty'
    return 'unconfirmed_empty'


def _source_shape(result, now=None):
    """Fixed labels/counts only: no raw HTML, URLs, text excerpts or identities."""
    body = result.get('text') or ''
    visible = _schedule_body(body)
    compact = re.sub(r'\s+', '', visible)
    markers = {
        'today': '本日', 'schedule': '出勤', 'shift': 'シフト', 'notice': 'お知らせ',
        'none': 'なし|無し|ありません|ございません|いません|おりません|未登録',
        'wait': 'しばらく|お待ち|準備|未定|調整|更新|未掲載|登録され|随時',
        'call': 'お電話|お問[い合]|要確認', 'closed': '休日|休業|お休み|定休日',
        'date': '日付|指定日|選択日', 'times': _SHIFT_RANGE, 'ages': r'[（(]\d\d[）)]',
        'days': r'\d{1,2}/\d{1,2}', 'none_now': '出勤.{0,12}(?:いません|おりません|ありません|ございません)',
        'empty_set': '該当|見つかりません|データが|存在しません|ありませんでした|見つかりませんでした',
        'no_work': '出勤.{0,8}(?:なし|無し|お休み|いない|未定|予定は|おりません)',
        'inquiry': 'お問合せ|お問い合せ|お問い合わせ|ご確認|おたずね', 'soon': '準備中|調整中|更新中|未定|未掲載',
        'hours': '営業時間|受付時間', 'no_info': '情報が|情報は|予定が|おりません|まだ',
        'md_heading': 'GIRLS LIST|ランキング', 'md_stats': 'B[:：]',
    }
    markup = {
        'md_card': r'\]\(https?://[^)\s]*/profile\?',
        'h3': r'<h3\b', 'list': 'list__item', 'slot': 'timedata|__worktime|__time',
        'room': r'<li[^>]*\broom', 'profiles': 'profile\\?|/therapist/\\d+',
        'casts': 'cast-schedule-row', 'table': 'daily-row', 'blank': 'no[-_]?data|no[-_]?cast|empty',
        'spa1': '皇SPA', 'spa2': '帝SPA',
        'empty_list': r'<(?:ul|ol)[^>]+(?:list|schedule)[^>]*>\s*</(?:ul|ol)>',
        'dated_link': r'(?:[?&](?:p|day)=\d+|/schedule/d\d/)', 'name': r'class="[^"]*name',
        'time_label': r'label-pc', 'dash': r'>\s*[―ー–−-]\s*<', 'cards': 'card__|cards__',
        'roster_row': r'<li\b', 'headings': r'<h[234]\b', 'h4': r'<h4\b',
        'empty_text': r'>\s*(?:該当|現在|本日|この日|指定|選択|申し訳|ご覧|只今|ただいま|出勤)',
        'mslinks': r'\]\(https://ranking-mensesthe\.jp/shop/\d+/\d+/',

    }
    counts = []
    for content, rules in ((compact, markers), (body, markup)):
        for key, pattern in rules.items():
            number = len(re.findall(pattern, content))
            if number:
                counts.append(f'{key}:{number}')
    if now and result['kind'] == 'week_day':
        if result.get('_list_check'):
            counts.append('list_check:' + result['_list_check'])
        if _days_match(body, now):
            counts.append('week_match')
        if _NOT_READY.search(body):
            counts.append('not_ready')
        if result.get('adapter') == 'spa2':
            cards = list(SPA2_COMPACT.finditer(body))
            counts.append('branch_cards:' + str(len(cards)))
            counts.append('target_cards:' + str(sum(m[1] == _spa2_label(_host_of(result['url'])) for m in cards)))
    if now and result['kind'] == 'estama_week':
        dates = [now.date()+datetime.timedelta(days=i) for i in range(WEEK_DAYS)]
        rows = _WEEK_DAY.split(body)[1:]
        counts.append('grid:' + _week_grid_evidence(body, now))
        counts.append('labelled:' + str(sum(_week_column(row, dates) is not None for row in rows)))
        counts.append('clock:' + str(len(re.findall(r'\d{1,2}[:：]\d\d', body))))
    return ','.join(counts) or 'other'


def _source_key(task):
    # Age changes between runs. The date, page, adapter, shop and request
    # semantics must stay in the identity, even when two parsers share one GET.
    return profile_task_key({k: v for k, v in task.items() if k != 'age'})


def _source_history(previous, now, failure_doc=None):
    """Only consume same-day records from the already validated runner cache."""
    saved = ((previous or {}).get('meta') or {}).get('source_history')
    entries = {}
    for key, entry in (saved.items() if isinstance(saved, dict) else ()):
        if not isinstance(entry, dict) or type(entry.get('failures')) is not int:
            continue
        attempted = _cached_time(entry.get('attempted_at'))
        success = _cached_time(entry.get('last_success_at'))
        if (not attempted or attempted.date() != now.date() or attempted > now
                or not 0 <= entry['failures'] <= FAILURE_THRESHOLD):
            continue
        if entry.get('last_success_at') and (
                not success or success.date() != now.date() or success > attempted):
            continue
        entries[key] = entry
    # Failed publications leave the last usable snapshot intact. A newer
    # authenticated checkpoint can change retry state only, never payload data.
    if isinstance(failure_doc, dict):
        stamp = _cached_time(failure_doc.get('collected_at'))
        last = _cached_time(((previous or {}).get('meta') or {}).get('last_collected_at'))
        if stamp and stamp.date() == now.date() and stamp <= now and (not last or stamp >= last):
            failures = failure_doc['entries']
            for key, entry in entries.items():
                if entry['failures'] and key not in failures:
                    entries[key] = dict(entry, failures=0)
            for key, failed in failures.items():
                entry = entries.get(key, {})
                entries[key] = dict(entry, failures=failed['failures'], attempted_at=failed['attempted_at'])
    return entries


def _cooling(entry, now):
    return (entry.get('failures', 0) >= FAILURE_THRESHOLD and
            (now - _cached_time(entry['attempted_at'])).total_seconds() < COOLDOWN_SECONDS)


def _usable_source(result, rep):
    if rep['status'] != 200 or rep.get('reason') or not result.get('complete', True) or 'parsed' not in rep:
        return False
    if result['kind'] in ROSTER_KINDS:
        return _profile_response_ok(result, rep)
    if result['kind'] in SCHEDULE_KINDS:
        return rep['parsed'] > 0 or bool(result.get('_snapshot')) or rep.get('confirmed_empty') is True
    return rep['parsed'] > 0


def coverage_target(confirmed, planned):
    # Compare unrounded results. No credits for cached, paused or unpublished rows.
    return 'met' if planned > 0 and 99 * planned <= 100 * confirmed <= 100 * planned else 'below'


# 가게가 스스로 일정을 공개하지 않은 상태(전화 문의·조정 중 등) — 실패도 성공도 아닌 외부 사유.
EXTERNAL_OUTCOME = {'unpublished': 'unreleased'}


def source_outcome(result, rep):
    """ok / unreleased(외부 미공개) / failed / (cooldown·deferred). 확정 빈 일정은 ok 안에 든다."""
    skipped = result.get('_skipped')
    if skipped:
        return skipped
    if _usable_source(result, rep):
        return 'ok'
    return EXTERNAL_OUTCOME.get(rep.get('reason'), 'failed')


def record_source_outcomes(history, results, report, now):
    """Record each planned task once, after any discovery replay. Never cache HTML.

    counts: planned = ok + failed + unreleased + cooldown + deferred.
    `empty` is a subset of ok (confirmed zero posted shifts).
    """
    counts = dict(planned=len(results), ok=0, failed=0, unreleased=0, cooldown=0, deferred=0,
                  retained=0, empty=0)
    stamp = _jst_stamp(now)
    for result, rep in zip(results, report, strict=True):
        key = result['_source_key']
        previous = history.get(key, {})
        outcome = source_outcome(result, rep)
        rep['outcome'] = outcome
        counts[outcome] += 1
        if outcome == 'ok':
            if rep.get('confirmed_empty') is True:
                counts['empty'] += 1
            entry = dict(attempted_at=stamp, last_success_at=stamp, failures=0)
            if result.get('_snapshot'):
                entry['snapshot'] = result['_snapshot']
            history[key] = entry
        elif outcome == 'unreleased':
            # 외부 미공개는 실패가 아니므로 연속 실패를 끊고 마지막 성공 스냅샷은 그대로 둔다.
            history[key] = dict(previous, attempted_at=stamp, failures=0)
        elif outcome == 'failed':
            if result.get('_shared_transport'):
                # 리더 IP 거부·레이트리밋·estama WAF 403 — 이번 러너의 공유 경로 문제다.
                # 실패로는 집계하지만 소스의 결함으로 몰아 30분 쿨다운에 넣지 않는다.
                # (기존 스냅샷·성공 시각·연속 실패 횟수는 그대로 둔다)
                entry = dict(previous)
                entry.setdefault('failures', 0)
                history[key] = entry
            else:
                history[key] = dict(previous, attempted_at=stamp,
                                    failures=min(FAILURE_THRESHOLD, previous.get('failures', 0) + 1))
        # A skipped check never advances a timestamp or extends its own pause.
        if outcome != 'ok' and previous.get('snapshot') and previous.get('last_success_at'):
            counts['retained'] += 1
            rep['last_success_at'] = previous['last_success_at']
    missing = counts['failed'] + counts['cooldown'] + counts['deferred']
    counts['state'] = ('failed' if not counts['ok'] else 'complete' if not missing else 'partial')
    return counts


def historical_notes(history, results, report, aliases, people, shop_status):
    """Display previous observations only as dated notes, never as live signals."""
    notes = {}
    for result, rep in zip(results, report):
        if not rep.get('last_success_at'):
            continue
        shop, kind = result['shop'], result['kind']
        snapshot = history[result['_source_key']]['snapshot']
        when = _cached_time(rep['last_success_at']).strftime('%m/%d %H:%M')
        if kind in RANK_KINDS:
            if any(shop_status.get(shop, {}).get(k) for k in RANK_KINDS):
                continue
            rows = ((row.get('name'), row.get('rank')) for row in snapshot if isinstance(row, dict))
            field = 'rank'
        elif kind in ('official_schedule', 'estama_schedule', 'brand_schedule', 'week_day', 'brand_schedule_day'):
            if not isinstance(snapshot, dict):
                continue
            rows = snapshot.items()
            field = result.get('day', 0) - int(kind == 'brand_schedule_day')
        else:
            continue
        for name, value in rows:
            if not isinstance(name, str) or not name or not value:
                continue
            name = norm_name(aliases.get(shop, {}).get(name, name))
            key = f"{shop}|{name}"
            if key not in people:
                continue
            if field == 'rank':
                detail = f"순위 {value}위"
            else:
                week = people[key].get('week') or []
                if ((field == 0 and people[key].get('today')) or (field < len(week) and week[field])
                        or not isinstance(value, dict) or not value.get('open') or not value.get('close')):
                    continue
                date = _cached_time(rep['last_success_at']) + datetime.timedelta(days=field)
                detail = f"{date:%m/%d} 일정 {value['open']}~{value['close']}"
            notes.setdefault(key, {})[field] = f"{when} 확인 {detail} (현재 미확인)"
    for key, fields in notes.items():
        people[key]['last_known_note'] = ' · '.join(fields.values())


def incomplete_profile_shops(results, report):
    """Publication coverage marker, independent of the static-profile retry plan.

    Always-live roster pages can also lose people, so they are included even
    without a _profile_key. Alias failures count because missing name mappings
    can hide existing people. The publisher separately checks actual raw people;
    rank/schedule failures or card selection alone are not roster-loss evidence.
    """
    return sorted({result['shop'] for result, parsed in zip(results, report)
                   if result.get('kind') in ROSTER_KINDS and isinstance(result.get('shop'), str)
                   and result['shop'] and not _profile_response_ok(result, parsed)})


def recovery_full_due(previous, failure_doc, now):
    """Permit a single new full plan after a blocked incremental check."""
    if not previous or not failure_doc or failure_doc.get('retry_full') is not True:
        return False
    checkpoint = _cached_time(failure_doc.get('collected_at'))
    last_full = _cached_time(failure_doc.get('last_full_at'))
    published = _cached_time(previous['meta'].get('last_collected_at'))
    if not (published and checkpoint and last_full
            and published <= checkpoint <= now and last_full <= checkpoint
            and last_full.date() == checkpoint.date() == now.date()):
        return False
    return (now - last_full).total_seconds() >= 30 * 60


def plan_collection(tasks, previous, now, want_quick):
    """Refresh all profiles at least every six hours; retry failed shops separately.

    A shop's roster sources are refreshed together so its previous membership can
    be rebuilt instead of retaining departed names. Weekly/monthly caches retain
    their own policies. Persistent schedule/rank failures do not invalidate good
    profile data or force a complete recrawl on every five-minute invocation.
    """
    meta = (previous or {}).get('meta') or {}
    full_started = _cached_time(meta.get('last_full_attempt_at'))
    full = (not want_quick or previous is None or full_started is None
            or not (0 <= (now - full_started).total_seconds() < FULL_REFRESH_SECONDS))
    if full:
        return list(tasks), {t['shop'] for t in tasks if t.get('shop')}, True
    entries = meta.get('profile_sources') or {}
    refresh_shops = {t['shop'] for t in tasks if _profile_task(t)
                     and (not _profile_fresh(entries.get(profile_task_key(t)), now, full_started)
                          or (t['kind'] == 'estama_alias'
                              and not (previous.get('alias_map') or {}).get(t['shop'])))}
    return [t for t in tasks if _quick_task(t) or t.get('shop') in refresh_shops], refresh_shops, False


def profile_collection_meta(tasks, results, report, previous, now, started, full):
    """Keep failed profile sources due without resetting successful full-fetch time."""
    old = (previous or {}).get('meta') or {}
    old_entries = old.get('profile_sources') or {}
    entries = {profile_task_key(t): copy.deepcopy(old_entries.get(profile_task_key(t)) or {})
               for t in tasks if _profile_task(t)}
    stamp = _jst_stamp(now)
    for result, rep in zip(results, report):
        key = result.get('_profile_key')
        if key not in entries or result.get('_skipped'):
            continue
        ok = _profile_response_ok(result, rep)
        entry = entries[key]
        entry['last_attempt_at'] = stamp
        entry['last_attempt_ok'] = bool(ok)
        if ok:
            entry['last_success_at'] = stamp
    attempt = _jst_stamp(started) if full else old.get('last_full_attempt_at')
    full_started = _cached_time(attempt)
    failed = sum(not _profile_fresh(ent, now, full_started) for ent in entries.values())
    due = failed > 0 or now.date() != started.date()
    completed = old.get('last_full_fetch_at')
    # A successful retry can complete a previously partial full cycle. An ordinary
    # quick pass must not make the last successful full refresh look newer.
    if not due and (full or (old.get('full_refresh_due')
                            and any(r.get('_profile_key') in entries for r in results))):
        completed = stamp
    return dict(profile_sources=entries, last_full_fetch_at=completed,
                last_full_attempt_at=attempt, full_refresh_due=due, full_failed_sources=failed)


def unmatched_live_names(people, schedules, day_schedules, week_maps, shop_status, aliases):
    """Names parsed from successful live sources, after the same alias normalization.

    Cached/stale weekly fallback is deliberately not an input: an old schedule
    must not repeatedly force new roster downloads. Schedule-only names never
    become invented profile records; they only request a bounded roster check.
    """
    alias_lookup = {shop: {norm_name(k): norm_name(v) for k, v in mapping.items()
                          if isinstance(k, str) and isinstance(v, str)}
                    for shop, mapping in aliases.items()}

    def normalized(shop, name):
        if not isinstance(name, str):
            return ''
        name = norm_name(name)
        name = alias_lookup.get(shop, {}).get(name, name)
        return '' if name in ('', '-', '--', '未定', '調整中', '確認中', 'お問い合わせ', '미정', 'TBA') else name

    known, observed = {}, {}
    for person in people.values():
        shop = person['shop']
        name = normalized(shop, person.get('name'))
        if name:
            known.setdefault(shop, set()).add(name)

    def add(shop, names):
        slot = observed.setdefault(shop, set())
        slot.update(name for name in (normalized(shop, n) for n in names) if name)

    for shop, rows in schedules.items():
        add(shop, rows)
    for shop, days in day_schedules.items():
        for rows in days.values():
            add(shop, rows)
    for shop, slots in week_maps.items():
        for rows in slots.values():
            if isinstance(rows, dict):
                add(shop, rows)
    for shop, status in shop_status.items():
        for field in ('ms_rank', 'brand_rank', 'official_rank'):
            add(shop, (r.get('name') for r in status.get(field, []) if isinstance(r, dict)))
    return {shop: names - known.get(shop, set()) for shop, names in observed.items()
            if names - known.get(shop, set())}


def _discovery_signature(names):
    return hashlib.sha256(json.dumps(sorted(names), ensure_ascii=False).encode('utf-8')).hexdigest()


def discovery_targets(unmatched, tasks, refreshed_shops, previous, now):
    """At most one extra roster pass per shop, with short repeated-no-match suppression."""
    eligible = {t['shop'] for t in tasks if _profile_task(t)} - set(refreshed_shops)
    saved = ((previous or {}).get('meta') or {}).get('profile_discovery') or {}
    saved = saved if isinstance(saved, dict) else {}
    targets = set()
    for shop in eligible & unmatched.keys():
        entry = saved.get(shop) or {}
        checked = _cached_time(entry.get('checked_at')) if isinstance(entry, dict) else None
        if (checked is not None and checked.date() == now.date()
                and 0 <= (now - checked).total_seconds() < DISCOVERY_RECHECK_SECONDS
                and entry.get('signature') == _discovery_signature(unmatched[shop])):
            continue
        targets.add(shop)
    return targets


def discovery_meta(unmatched, tasks, refreshed_shops, previous, profile_meta, now):
    """Only successful profile checks acknowledge unresolved names; failures keep debt."""
    saved = ((previous or {}).get('meta') or {}).get('profile_discovery') or {}
    saved = saved if isinstance(saved, dict) else {}
    entries, required = {}, {}
    for task in tasks:
        if _profile_task(task):
            required.setdefault(task['shop'], []).append(profile_task_key(task))
    for shop, names in unmatched.items():
        keys = required.get(shop) or []
        if not keys:
            continue
        if shop in refreshed_shops:
            if all(profile_meta['profile_sources'].get(key, {}).get('last_attempt_ok') is True for key in keys):
                entries[shop] = dict(signature=_discovery_signature(names), checked_at=_jst_stamp(now))
        elif isinstance(saved.get(shop), dict):
            entries[shop] = copy.deepcopy(saved[shop])
    return entries


def build_tasks(cache):
    tasks = []
    # 2026-11-28: 에스타마 월간 가게 랭킹·테라피스트 랭킹 수집은 제거 (세나 지시)
    reg_shops = registered_shop_keys(cache)
    for shop in cache['shops']:
        active = bool(shop.get('active'))
        if not (active or shop['key'] in reg_shops):
            continue
        # 공식 랭킹 페이지(검증된 가게만) — card2 '가게 랭킹 1위' 의 1순위 근거
        if active and shop.get('rank_page'):
            tasks.append(dict(kind='official_rank', shop=shop['key'],
                              url=shop['rank_page']['url'], rank_kind=shop['rank_page']['kind']))
        if shop.get('adapter') in ('gal', 'gcms', 'suke'):
            # 월간 신규 가게: 공식 재적/출근 + (있으면) 에스타마 재적·출근표 보강
            if shop.get('cast_url'):
                tasks.append(dict(kind='official', shop=shop['key'], adapter=shop['adapter'], url=shop['cast_url']))
            if shop.get('schedule_url'):
                tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter=shop['adapter'],
                                  url=shop['schedule_url']))
            if shop.get('fetch_estama') and shop.get('estama'):
                _sid = shop.get('estama_cast') or shop.get('estama')
                tasks.append(dict(kind='estama_shop', shop=shop['key'], sid=_sid,
                                  url=f"https://estama.jp/shop/{_sid}/cast/"))
                # 에스타마 '오늘' 출근표(일별 표)는 한 페이지에 5명씩만 주는 페이지네이션(POST)이라
                # 하루 8~29명인 가게의 명단이 잘린다. 같은 가게의 주간표(estama_week, POST 1회)가
                # 오늘 열을 포함해 전원을 주므로 일별 표 수집은 계획하지 않는다.
            continue
        if shop.get('adapter') == 'brand' and shop.get('cast_url'):
            tasks.append(dict(kind='official_brand', shop=shop['key'], adapter='brand', url=shop['cast_url']))
            # 공식 재적 목록이 20명씩 잘려 있을 때: /therapist/list_json/N (N = 2페이지 이후) 를 끝까지 수집
            if shop.get('list_json_url'):
                tasks.append(dict(kind='brand_list_json', shop=shop['key'],
                                  url=shop['list_json_url'], pages_max=int(shop.get('list_json_pages') or 8)))
            if shop.get('schedule_url'):
                tasks.append(dict(kind='brand_schedule', shop=shop['key'], url=shop['schedule_url']))
                for n in (2, 3, 4):
                    tasks.append(dict(kind='brand_schedule_day', shop=shop['key'], day=n,
                                      url=shop['schedule_url'].rstrip('/') + f'/d{n}/'))
            continue
        if shop.get('adapter') == 'estama' and shop.get('estama'):
            tasks.append(dict(kind='estama_shop', shop=shop['key'], sid=shop['estama'],
                              url=f"https://estama.jp/shop/{shop['estama']}/cast/"))
            # 일별 출근표(estama_schedule)는 5명씩 잘리는 페이지네이션 POST 라 계획하지 않는다.
            # 같은 가게의 주간표(estama_week)가 오늘 열까지 전원을 준다.
            continue
        if shop.get('ms'):
            tasks.append(dict(kind='ms_cast', shop=shop['key'], ms=shop['ms'],
                              url=f"https://ranking-mensesthe.jp/shop/{shop['ms']}/cast/"))
            tasks.append(dict(kind='ms_rank', shop=shop['key'], ms=shop['ms'],
                              url=f"https://ranking-mensesthe.jp/shop/{shop['ms']}/"))
        if shop.get('cast_url') and shop.get('adapter') in OFFICIAL_PARSERS:
            tasks.append(dict(kind='official', shop=shop['key'], adapter=shop['adapter'], url=shop['cast_url']))
        if shop.get('adapter') in WEEK_ALL_ADAPTERS and shop.get('schedule_url'):
            # 오늘~+6일이 공식 1페이지에 다 있는 가게 — 이 한 건으로 주간표까지 채운다
            tasks.append(dict(kind='official_week', shop=shop['key'], adapter=shop['adapter'],
                              url=shop['schedule_url']))
        elif shop.get('adapter') in ('sazae', 'phpcms', 'yolu') and shop.get('schedule_url'):
            tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter=shop['adapter'],
                              url=shop['schedule_url']))
        if shop.get('adapter') == 'genkaya':
            tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter='genkaya',
                              url='https://www.genkaya.net/s/schedule'))
        if shop.get('adapter') == 'hihouden':
            tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter='hihouden',
                              url='https://hihouden.net/schedule'))
        if shop.get('adapter') == 'superhappy':
            tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter='superhappy',
                              url='https://super-happy.net/schedule'))
        if shop.get('adapter') == 'belle':
            # 오늘 출근표 = /schedule (p 없음)
            tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter='belle',
                              url=shop.get('schedule_url') or 'https://osaka-bellefemme.com/schedule'))
        if shop.get('adapter') == 'spa2' and shop.get('schedule_url'):
            # 오늘 출근표 = /schedule?day=0 (皇SPA·帝SPA가 섞여 있어 소속 라벨로 걸러 낸다)
            tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter='spa2',
                              url=re.sub(r'[?&]day=\d+', '', shop['schedule_url']).rstrip('/') + '?day=0'))
        if shop.get('adapter') == 'femmefatale':
            tasks.append(dict(kind='official', shop=shop['key'], adapter='femmefatale',
                              url='https://femmefatale-osaka.com/'))
        if shop.get('adapter') == 'orenoie':
            tasks.append(dict(kind='official_schedule', shop=shop['key'], adapter='orenoie',
                              url='https://ore-no-ie.com/schedule.php'))
            # 공식 사이트가 응답하지 않을 때(SSL 타임아웃) 오늘 출근표는 에스타마 주간표가 메운다.
            # (일별 표는 5명씩 잘려 오므로 계획하지 않는다 — 주간표 estama_week 가 오늘 열을 포함한다.)
            if shop.get('estama'):
                tasks.append(dict(kind='estama_alias', shop=shop['key'], sid=shop['estama'],
                                  url=f"https://estama.jp/shop/{shop['estama']}/cast/"))
    return tasks


def fetch_brand_list_json(t, get=None):
    """브랜드 공식 재적 AJAX 목록(list_json)을 마지막 페이지까지 순차 수집.
    응답 규약: /therapist/list_json/{n} 은 n+1번째 페이지(20명)를 점진 반환하고,
    {page: n+1, is_last: 0|1} 을 함께 준다. 페이지별 카드 HTML을 pages 로 돌려준다."""
    pages = []
    t0 = time.time()
    err = None
    complete = False
    get = get or http_get
    for n in range(1, int(t.get('pages_max') or 8) + 1):
        url = t['url'].format(page=n)
        r = get(url)
        if r['status'] != 200:
            err = r.get('error')
            break
        try:
            data = json.loads(r['text'])
        except Exception as e:
            err = f'json {e}'
            break
        if not isinstance(data, dict) or not isinstance(data.get('list'), list):
            err = 'invalid page structure'
            break
        items = data['list']
        if not all(isinstance(item, str) for item in items):
            err = 'invalid page items'
            break
        if items:
            pages.append(''.join(items))
        if str(data.get('is_last')) == '1' or not items:
            complete = True
            break
    txt = json.dumps({'pages': pages}, ensure_ascii=False)
    return dict(url=t['url'], method='json', status=200 if pages else 0, text=txt,
                bytes=len(txt.encode('utf-8')), seconds=time.time() - t0,
                error=None if pages else (err or 'empty'), complete=complete)


def _parse_week_day(text, r):
    """week_day 태스크 1건 → {normname: {open, close, state, soldout}}"""
    ad = r.get('adapter')
    if ad == 'brand':
        return parse_brand_schedule(text)
    if ad == 'sazae':
        return _parse_sazae_schedule_map(text)
    if ad == 'phpcms':
        return parse_phpcms_schedule(text)
    if ad == 'yolu':
        return parse_yolu_schedule(text)
    if ad == 'sumeragi':
        return parse_sumeragi_schedule(text)
    if ad == 'superhappy':
        return parse_superhappy_happy_schedule(text)
    if ad == 'kimiiro':
        return parse_kimiiro_schedule(text)
    if ad == 'cream':
        return parse_cream_schedule(text)
    if ad == 'gal':
        return parse_gal_schedule(text)
    if ad == 'suke':
        return parse_suke_schedule(text, _host_of(r['url']))
    if ad == 'belle':
        return parse_belle_schedule(text)
    if ad == 'spa2':
        return parse_spa2_schedule(text, re.sub(r'^https?://', '', r['url']).split('/')[0])
    if ad == 'gcms':
        return parse_gcms_schedule(text, re.sub(r'^https?://', '', r['url']).split('/')[0])
    if ad == 'genkaya':
        return parse_genkaya_schedule(text)
    if ad == 'hihouden':
        return parse_hihouden_schedule(text)
    raise ValueError('unsupported weekly schedule format')


def week_spec(shop, now=None):
    """가게별 7일치 출근표 소스 설계.
    - {'estama': sid}  : 에스타마 出勤表 'セラピスト別' 주간 뷰 (7일 한 번에)
    - {'days': [(i, url)], 'adapter': ..., 'section': ...} : 공식 날짜별 페이지 (i=0..)
    - {'all': url, 'adapter': ...} : 공식 1페이지에 7일치가 다 있는 사이트
    둘 다 있을 수 있고, 공식 우선 + 에스타마 보충으로 합쳐진다."""
    spec = {}
    adapter = shop.get('adapter')
    wk_sid = shop.get('week_estama')
    if not wk_sid and adapter in ('estama', 'gal', 'suke', 'orenoie'):
        wk_sid = shop.get('estama_cast') or shop.get('estama')
    if wk_sid:
        spec['estama'] = str(wk_sid)
    days = []
    sched = shop.get('schedule_url')
    if adapter == 'brand' and sched:
        base = sched.rstrip('/')
        for i in range(1, WEEK_DAYS):
            days.append((i, f"{base}/d{i + 1}/"))
        spec['adapter'] = 'brand'
    elif adapter == 'sazae' and sched:
        base = re.sub(r'\?.*$', '', sched.rstrip('/'))
        for i in range(0, WEEK_DAYS):
            days.append((i, f"{base}?p={i}"))
        spec['adapter'] = 'sazae'
    elif adapter == 'phpcms' and sched:
        base = re.sub(r'\?.*$', '', sched)
        for i in range(0, WEEK_DAYS):
            days.append((i, f"{base}?day={i}"))
        spec['adapter'] = 'phpcms'
    elif adapter == 'yolu' and sched:
        base = re.sub(r'\?.*$', '', sched)
        _now = now or jst_now()
        for i in range(0, WEEK_DAYS):
            d = (_now + datetime.timedelta(days=i)).strftime('%Y-%m-%d')
            days.append((i, f"{base}?date={d}"))
        spec['adapter'] = 'yolu'
    elif adapter in ('sumeragi', 'spa2') and sched:
        base = re.sub(r'/schedule/?$', '/schedule', sched.rstrip('/'))
        for i in range(1, WEEK_DAYS):
            days.append((i, f"{base}?day={i}"))
        spec['adapter'] = adapter
    elif adapter in ('superhappy', 'kimiiro', 'cream', 'gcms', 'genkaya', 'hihouden', 'gal', 'suke', 'belle'):
        base = WEEK_BASE_URL.get(adapter) or sched or (shop.get('cast_url') or '')
        if adapter in ('kimiiro', 'superhappy'):
            base = re.sub(r'/schedule/?$', '/schedule', base.rstrip('/'))   # /schedule/?day= 는 404 (/schedule?day= 만 유효)
        if adapter == 'belle':
            base = re.sub(r'/schedule/?$', '/schedule', base.rstrip('/'))
        if base:
            if adapter == 'belle':
                for i in range(0, WEEK_DAYS):
                    days.append((i, base if i == 0 else f"{base}?p={i}"))
            else:
                sep = '&' if '?' in base else '?'
                start = 0 if adapter in DAY0_ADAPTERS else 1
                for i in range(start, WEEK_DAYS):
                    days.append((i, f"{base}{sep}day={i}"))
            spec['adapter'] = adapter
            if adapter == 'superhappy':
                spec['section'] = 'happy'
    if days:
        spec['days'] = days
    return spec or None


def load_week_cache():
    try:
        with open(WEEK_CACHE_PATH, encoding='utf-8') as f:
            d = json.load(f)
        if d.get('v') == 2 and isinstance(d.get('items'), dict):
            return d
    except Exception:
        pass
    return {'v': 2, 'items': {}}


def save_week_cache(wc):
    try:
        cutoff = time.time() - 3 * 86400
        items = {k: v for k, v in wc.get('items', {}).items() if (v or {}).get('ts', 0) >= cutoff}
        with open(WEEK_CACHE_PATH, 'w', encoding='utf-8') as f:
            json.dump({'v': 2, 'items': items}, f, ensure_ascii=False)
    except Exception:
        pass


def _future_checks(results, reports, shops, wc, now):
    """Only request a configured secondary calendar for explicitly pending days.

    One existing weekly slot per shop, bounded by the same cap, cooldown and
    TTL as other weekly queries. Never create a task per missing day.
    """
    wanted, cached, todo = {}, {}, []
    for r, rep in zip(results, reports, strict=True):
        if (r.get('adapter') == 'gcms' and r['kind'] == 'week_day' and 0 < r['day'] < WEEK_DAYS
                and rep.get('status') == 200 and rep.get('reason') == 'unpublished' and r.get('complete', True)
                and _days_match(r['text'], now)):
            shop = shops.get(r['shop'], {})
            if (shop.get('adapter') != 'gcms' or shop.get('week_estama') or
                    shop.get('fetch_estama') is False or not shop.get('estama')):
                continue
            if (r['day'], r['url']) in (week_spec(shop, now) or {}).get('days', ()):
                wanted.setdefault(r['shop'], set()).add(r['day'])
    for key in sorted(wanted):
        sid = str(shops[key]['estama'])
        ck = f"estama|{now.date().isoformat()}|{sid}"
        ent = wc['items'].get(ck)
        if (isinstance(ent, dict) and isinstance(ent.get('ts'), (int, float))
                and 0 <= time.time() - ent['ts'] < WEEK_TTL and isinstance(ent.get('w'), dict) and ent['w']):
            cached[key] = ent['w']
            continue
        todo.append(dict(kind='estama_week', shop=key, sid=sid, ck=ck, supplement=True,
                         url=f"https://estama.jp/shop/{sid}/schedule/ [week]"))
    return wanted, cached, todo


def _apply_future_checks(wanted, cached, results, reports, people, week_maps):
    """Only fill positive registered shop/name/day matches. Keep direct failures unchanged."""
    fresh = {r['shop']: r['_snapshot'] for r, rep in zip(results, reports, strict=True)
             if r.get('supplement') and r.get('_snapshot') and _usable_source(r, rep)}
    matches = {'fresh': set(), 'cached': set()}
    for shop, days in wanted.items():
        source = 'fresh' if shop in fresh else 'cached'
        rows = fresh.get(shop, cached.get(shop, {}))
        for name, slots in rows.items():
            if (not name or f'{shop}|{name}' not in people or not isinstance(slots, list)
                    or len(slots) != WEEK_DAYS):
                continue
            for day in days:
                if (not 0 < day < WEEK_DAYS or not isinstance(slots[day], str)
                        or not _POSTED_RANGE.fullmatch(slots[day])):
                    continue
                dest = week_maps.setdefault(shop, {}).setdefault(day, {})
                if name not in dest:
                    dest[name] = slots[day]
                    matches[source].add((shop, day))
    return {k: len(v) for k,v in matches.items()}


def plan_week_tasks(cache, wc, now):
    """7일치 수집 작업 계획 — 내일 이후는 WEEK_TTL 캐시, 오늘/캐시 없음만 실제 fetch.
    반환: (todo, cached, stale) — stale 은 TTL 지난 예전 값(수집 실패 시 보충용)."""
    todo, cached, stale = [], {}, {}
    reg_shops = registered_shop_keys(cache)
    for shop in cache['shops']:
        if not (shop.get('active') or shop['key'] in reg_shops):
            continue
        spec = week_spec(shop, now)
        if not spec:
            continue
        key = shop['key']
        slot = cached.setdefault(key, {})
        st_slot = stale.setdefault(key, {})
        if spec.get('estama'):
            ck = f"estama|{now.date().isoformat()}|{spec['estama']}"
            ent = wc['items'].get(ck)
            if ent and (time.time() - ent.get('ts', 0)) < WEEK_TTL and ent.get('w'):
                slot['estama'] = ent['w']
            else:
                if ent and ent.get('w'):
                    st_slot['estama'] = ent['w']
                todo.append(dict(kind='estama_week', shop=key, sid=spec['estama'],
                                 url=f"https://estama.jp/shop/{spec['estama']}/schedule/ [week]",
                                 ck=ck, age=1e9 if not ent else time.time() - ent.get('ts', 0)))
        for i, url in spec.get('days') or []:
            ck = f"{spec['adapter']}|{now.date().isoformat()}|{url}"
            ent = wc['items'].get(ck)
            if ent and (time.time() - ent.get('ts', 0)) < WEEK_TTL and isinstance(ent.get('d'), dict):
                slot.setdefault('days', {})[i] = ent['d']
            else:
                if ent and isinstance(ent.get('d'), dict):
                    st_slot.setdefault('days', {})[i] = ent['d']
                todo.append(dict(kind='week_day', shop=key, adapter=spec['adapter'], day=i,
                                 url=url, ck=ck, section=spec.get('section')))
    return todo, cached, stale


def main():
    args = sys.argv[1:]
    failure_doc = None
    no_images = '--no-images' in args
    want_quick = '--quick' in args
    workers = 18
    max_age = None
    out_path = 'work/secret_live.json'
    for i, a in enumerate(args):
        if a == '--workers':
            workers = int(args[i + 1])
        if a == '--max-age':
            max_age = float(args[i + 1])
        if a == '--out':
            out_path = args[i + 1]
        if a == '--failure-history':
            failure_doc = json.loads(args[i + 1])
    out_abs = os.path.join(BASE, out_path) if not os.path.isabs(out_path) else out_path
    prev_live = None
    if want_quick and os.path.exists(out_abs):
        try:
            with open(out_abs, encoding='utf-8') as f:
                prev_live = json.load(f)
        except Exception:
            prev_live = None
    cache = load_cache()
    mon = load_monthly_state()
    if mon:
        before = {s['key'] for s in cache['shops'] if s.get('active')}
        cache = merge_monthly_shops(cache, mon)
        after = {s['key'] for s in cache['shops'] if s.get('active')}
        print(f"[monthly] TOP5 {mon.get('updated_at')}: active {len(before)}→{len(after)}")
        if after - before:
            print(f"[monthly] + 편입: {', '.join(sorted(after - before))}")
        if before - after:
            print(f"[monthly] - 제외: {', '.join(sorted(before - after))}")
        for n in mon.get('notes') or []:
            print(f"[monthly] note: {n}")
    now0 = jst_now()
    fingerprint = live_source_fingerprint(cache)
    if not valid_live_cache(prev_live, fingerprint, now0):
        prev_live = None
    history = _source_history(prev_live, now0, failure_doc)
    all_tasks = build_tasks(cache)
    current_day_shops = {t['shop'] for t in all_tasks if _quick_task(t) and t['kind'] not in RANK_KINDS}
    recovery = want_quick and recovery_full_due(prev_live, failure_doc, now0)
    if recovery:
        print('SECRET_RECOVERY full_refresh_after_blocked_incremental')
    tasks, refresh_shops, full = plan_collection(all_tasks, prev_live, now0, want_quick and not recovery)
    if max_age is not None and max_age > 0 and prev_live is not None and not full and not refresh_shops:
        age_min = (now0 - _cached_time(prev_live['meta']['last_collected_at'])).total_seconds() / 60.0
        if 0 <= age_min < max_age:
            print(f'[secret_fetch] fresh ({age_min:.1f}m < {max_age:.1f}m), skipped')
            return
    reuse = prev_live is not None and not full
    wc = load_week_cache()
    week_todo, week_cached, _ = plan_week_tasks(cache, wc, now0)
    current_day_shops.update(t['shop'] for t in week_todo
                             if t['kind'] == 'estama_week' or t.get('day') == 0)
    # Only remove old day-zero values. Newly fetched weekly data is added
    # below, and a shop with no live check still uses its in-TTL weekly source.
    for shop in current_day_shops:
        slot = week_cached.get(shop)
        if not slot:
            continue
        (slot.get('days') or {}).pop(0, None)
        if slot.get('estama'):
            slot['estama'] = {name: [''] + week[1:] for name, week in slot['estama'].items()}
    tasks = tasks + week_todo
    estama_wk = sorted([t for t in tasks if t.get('kind') == 'estama_week'],
                       key=lambda t: -(t.get('age') or 0))
    tasks = [t for t in tasks if t.get('kind') != 'estama_week']
    # Include initially omitted roster tasks in the order map so an adaptive
    # refresh can be replayed in the same precedence as a normal full collection.
    source_order = {id(t): i for i, t in enumerate(
        all_tasks + [t for t in week_todo if t.get('kind') != 'estama_week'] + estama_wk)}
    t_start = time.time()
    report = []
    mode_tag = 'full' if full else ('partial' if refresh_shops else 'quick')
    print(f'[secret_fetch] {len(tasks)} sources ({mode_tag}), week {WEEK_DAYS}d: '
          f'{len(week_todo)} fetch({len(estama_wk)} estama) / '
          f'{sum(1 for v in week_cached.values() if v)} shops cached, workers={workers}')

    get = RunResponseCache()

    def run(t, defer=False):
        key = _source_key(t)
        cooling = _cooling(history.get(key, {}), now0)
        if cooling or defer:
            reason = 'cooldown' if cooling else 'deferred'
            r = _failed_response(t['url'], reason)
            r['_skipped'] = reason
        else:
            try:
                if t.get('kind') == 'brand_list_json':
                    r = fetch_brand_list_json(t, get=get)
                elif t.get('kind') == 'estama_week':
                    r = fetch_estama_week(t['sid'])
                else:
                    r = get(t['url'])
                if r['status'] == 200 and _empty_response(r):
                    r = _failed_response(t['url'], 'empty response', r['seconds'])
            except (OSError, subprocess.TimeoutExpired) as exc:
                r = _failed_response(t['url'], type(exc).__name__)
        r.update({k: v for k, v in t.items() if k != 'url'})
        r['_source_order'] = source_order[id(t)]
        r['_source_key'] = key
        if _profile_task(t):
            r['_profile_key'] = profile_task_key(t)
        return r

    results = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(run, t): i for i, t in enumerate(tasks)}
        for fu in as_completed(futs):
            r = fu.result()
            # Network completion order must not change overlapping-source
            # precedence or create a content-only change on identical input.
            results[futs[fu]] = r
            tag = r.get('shop') or r.get('area')
            method = r.get('_skipped') or r['method'] or 'FAIL'
            print(f"  [{r.get('kind')}] {tag}: {method} {r['seconds']:.1f}s {r['bytes']}b")
    # 에스타마 주간 뷰는 혜잡 페이지가 뜨지 않도록 순차·건수 제한으로
    cap = int(os.environ.get('SECRET_ESTAMA_WEEK_CAP', '30'))
    attempted = 0
    for t in estama_wk:
        if attempted >= cap or _cooling(history.get(_source_key(t), {}), now0):
            results.append(run(t, defer=True))
            continue
        if _ESTAMA_BLOCK['fails'] >= 5 and _ESTAMA_PAUSE[0] < 2:
            print('  [estama_week] congested — 20초 쉬고 재시도')
            time.sleep(20)
            _ESTAMA_BLOCK['fails'] = 0
            _ESTAMA_PAUSE[0] += 1
        elif _ESTAMA_BLOCK['fails'] >= 5:
            print('  [estama_week] congested — remaining requests deferred')
            cap = attempted
            results.append(run(t, defer=True))
            continue
        attempted += 1
        r = run(t)
        results.append(r)
        print(f"  [{r.get('kind')}] {t['shop']}: {r['method'] or 'FAIL'} {r['seconds']:.1f}s {r['bytes']}b")
        time.sleep(0.8)
    elapsed = time.time() - t_start

    # ---- parse
    people = {}       # key -> record
    known_profiles = {}
    known_aliases = (prev_live or {}).get('alias_map') or {}
    if full and prev_live:
        # A six-hour refresh can fail just like a quick retry. Never use a
        # previous date, or copy the previous availability/rank as current.
        known_profiles = {f"{p['shop']}|{norm_name(p['name'])}": profile_base_record(p)
                          for p in prev_live['people']}
    shops = {s['key']: dict(s) for s in cache['shops']}
    if reuse:
        shop_status = {k: copy.deepcopy(v) for k, v in prev_live['shop_status'].items()
                       if k not in refresh_shops}
        for st in shop_status.values():
            for field in ('ms_rank', 'brand_rank', 'official_rank', 'rank_src', 'rank_page'):
                st.pop(field, None)
        for p in (prev_live.get('people') or []):
            if p['shop'] in refresh_shops:
                known_profiles[f"{p['shop']}|{norm_name(p['name'])}"] = profile_base_record(p)
                continue
            # All date-sensitive values are rebuilt from this run's schedule
            # sources (or their existing weekly cache), never from raw profiles.
            rec = profile_base_record(p)
            people[f"{rec['shop']}|{norm_name(rec['name'])}"] = rec
    else:
        estama_shops = {} # area -> ranked list
        estama_th = []    # therapist ranking rows
        shop_status = {}  # shop_key -> dict(ms_ok, official_ok, note)
    schedules = {}    # shop -> {normname: {open, close, state, soldout}}
    day_schedules = {}  # shop -> {day_no: {normname: {...}}}
    alias_map = ({k: copy.deepcopy(v) for k, v in (prev_live.get('alias_map') or {}).items()
                  if k not in refresh_shops} if reuse else {})
    week_maps = {}    # shop -> {day_no: {normname: 'HH:MM~HH:MM'}} / {'estama': {normname: [7]}} / {'next': {...}}
    img_downloads = []

    def week_slot(shop):
        return week_maps.setdefault(shop, {})

    def parse_one(r, rep):
        if r['status'] == 200:
            txt = r['text']
            k = r.get('kind')
            if k == 'estama_shop':
                ps = parse_estama_cast(txt, r['shop'], r['sid'])
                if not ps and 'VIEW DETAIL' in txt:
                    ps = parse_estama_cast_md(txt)      # r.jina.ai 마크다운 대체 경로(에스타마 900 혼잡 시)
                st = shop_status.setdefault(r['shop'], {})
                st['estama_cast'] = len(ps)
                st['has_review'] = ('shop-nav-box__review' in txt) or bool(re.search(r'口コミ[^<]{0,20}\d+\s*件', txt))
                for pid, p in ps.items():
                    key = f"{r['shop']}|{norm_name(p['name'])}"
                    rec = people.setdefault(key, dict(shop=r['shop'], name=p['name'], sources=[], today=None))
                    rec.update({kk: vv for kk, vv in p.items() if vv is not None})
                    rec['sources'].append('estama')
                    rec['pid'] = pid
                    rec['img_url'] = p.get('img')
                rep['parsed'] = len(ps)
            elif k == 'estama_schedule':
                sched = parse_estama_schedule_today(txt)
                r['_snapshot'] = sched
                schedules.setdefault(r['shop'], {}).update(
                    {nm: dict(open=s['open'], close=s['close'], state='出勤', soldout=False) for nm, s in sched.items()})
                rep['parsed'] = len(sched)
            elif k == 'ms_cast':
                ps = (parse_ms_cast_markdown(txt, r['ms']) if r.get('method') == 'jina'
                      else parse_ms_cast(txt, r['ms']))
                st = shop_status.setdefault(r['shop'], {})
                st['ms_cast'] = len(ps)
                for pid, p in ps.items():
                    key = f"{r['shop']}|{norm_name(p['name'])}"
                    rec = people.setdefault(key, dict(shop=r['shop'], name=p['name'], sources=[], today=None))
                    rec.update({kk: vv for kk, vv in p.items() if vv is not None})
                    rec['sources'].append('mensesthe')
                    rec['pid'] = pid
                    rec['img_url'] = p.get('img')
                rep['parsed'] = len(ps)
            elif k == 'ms_rank':
                rk = (parse_ms_ranking_markdown(txt, r['ms']) if r.get('method') == 'jina'
                      else parse_ms_ranking(txt, r['ms']))
                r['_snapshot'] = rk[:10]
                st = shop_status.setdefault(r['shop'], {})
                st['ms_rank'] = rk[:10]
                rep['parsed'] = len(rk)
            elif k == 'brand_rank':
                rk = parse_brand_ranking(txt)
                r['_snapshot'] = rk[:10]
                st = shop_status.setdefault(r['shop'], {})
                st['brand_rank'] = rk[:10]
                rep['parsed'] = len(rk)
            elif k == 'official_rank':
                rk = parse_rank_page(txt, r.get('rank_kind'))
                r['_snapshot'] = rk[:10]
                st = shop_status.setdefault(r['shop'], {})
                if len(rk) >= 1:
                    st['official_rank'] = rk[:10]
                    st['rank_src'] = 'official'
                    st['rank_page'] = r['url']
                rep['parsed'] = len(rk)
            elif k == 'brand_schedule':
                sched = parse_brand_schedule(txt)
                r['_snapshot'] = sched
                schedules.setdefault(r['shop'], {}).update(sched)
                rep['parsed'] = len(sched)
            elif k == 'brand_schedule_day':
                sched = parse_brand_schedule(txt)
                r['_snapshot'] = sched
                day_schedules.setdefault(r['shop'], {})[r['day']] = sched
                rep['parsed'] = len(sched)
            elif k == 'official_brand':
                host = re.sub(r'^https?://', '', r['url']).split('/')[0]
                ops = parse_brand_therapist(txt, host)
                st = shop_status.setdefault(r['shop'], {})
                st['official'] = len(ops)
                st['official_adapter'] = 'brand'
                st['official_authoritative'] = True
                if len(ops) < 5:
                    st['official_note'] = 'too few names (kept portal)'
                    rep['parsed'] = len(ops)
                    return
                for nm, p in ops.items():
                    key = f"{r['shop']}|{nm}"
                    rec = people.setdefault(key, dict(shop=r['shop'], name=p['name'], sources=[], today=None))
                    rec.setdefault('official', {})
                    rec['official'].update({kk: vv for kk, vv in p.items() if vv is not None})
                    rec['sources'].append('brand')
                    rec['official_authoritative'] = True
                    if rec.get('order') is None and p.get('order') is not None:
                        rec['order'] = p['order']
                    if not rec.get('name'):
                        rec['name'] = p['name']
                rep['parsed'] = len(ops)
            elif k == 'brand_list_json':
                host = re.sub(r'^https?://', '', r['url']).split('/')[0]
                try:
                    pages = (json.loads(txt) or {}).get('pages') or []
                except Exception:
                    pages = []
                st = shop_status.setdefault(r['shop'], {})
                total = 0
                for pi, page_html in enumerate(pages):
                    ops = parse_brand_therapist(page_html, host)
                    for nm, p in ops.items():
                        key = f"{r['shop']}|{nm}"
                        rec = people.setdefault(key, dict(shop=r['shop'], name=p['name'], sources=[], today=None))
                        rec.setdefault('official', {})
                        rec['official'].update({kk: vv for kk, vv in p.items() if vv is not None})
                        rec['sources'].append('brand')
                        rec['official_authoritative'] = True
                        if rec.get('order') is None and p.get('order') is not None:
                            rec['order'] = 1000 * (pi + 1) + p['order']
                        if not rec.get('name'):
                            rec['name'] = p['name']
                    total += len(ops)
                st['official'] = (st.get('official') or 0) + total
                st['official_list_json'] = total
                rep['parsed'] = total
            elif k == 'official':
                fn = OFFICIAL_PARSERS[r['adapter']]
                if r['adapter'] in NEW_ADAPTERS:
                    host = re.sub(r'^https?://', '', r['url']).split('/')[0]
                    ops = fn(txt, host)
                else:
                    ops = fn(txt)
                st = shop_status.setdefault(r['shop'], {})
                st['official'] = max(st.get('official', 0), len(ops))
                st['official_adapter'] = r['adapter']
                if len(ops) < 5:
                    st['official_note'] = 'too few names (kept portal)'
                    rep['parsed'] = len(ops)
                    return
                for nm, p in ops.items():
                    key = f"{r['shop']}|{nm}"
                    rec = people.setdefault(key, dict(shop=r['shop'], name=p['name'], sources=[], today=None))
                    rec.setdefault('official', {})
                    rec['official'].update({kk: vv for kk, vv in p.items() if vv is not None})
                    rec['sources'].append(r['adapter'])
                    if not rec.get('name'):
                        rec['name'] = p['name']
                rep['parsed'] = len(ops)
                if r['adapter'] in ('femmefatale', 'zenith'):
                    nx = parse_next_shift(txt, now0)
                    if nx:
                        week_slot(r['shop'])['next'] = nx
                        rep['week_next'] = len(nx)
            elif k == 'official_schedule':
                fn = {'genkaya': parse_genkaya_schedule, 'hihouden': parse_hihouden_schedule,
                      'superhappy': parse_superhappy_schedule, 'orenoie': parse_orenoie_schedule,
                      'gal': parse_gal_schedule, 'gcms': parse_gcms_schedule, 'suke': parse_suke_schedule,
                      'belle': parse_belle_schedule, 'sazae': _parse_sazae_schedule_map,
                      'phpcms': parse_phpcms_schedule, 'yolu': parse_yolu_schedule,
                      }.get(r['adapter'])
                if r['adapter'] == 'spa2':
                    host = re.sub(r'^https?://', '', r['url']).split('/')[0]
                    sched = parse_spa2_schedule(txt, host)
                elif fn is None:
                    return
                else:
                    sched = fn(txt)
                r['_snapshot'] = sched
                schedules.setdefault(r['shop'], {}).update(
                    {nm: dict(open=s['open'], close=s['close'], state=s.get('state', '出勤'),
                              soldout=bool(s.get('soldout') or '完売' in (s.get('state') or '')
                                           or '受付終了' in (s.get('state') or ''))) for nm, s in sched.items()})
                rep['parsed'] = len(sched)
            elif k == 'official_week':
                # 공식 1페이지에 오늘~+6일이 다 있는 가게(천사의 손바닥·무후후) — 오늘 출근표 + 주간표를 함께 채운다
                days_map = WEEK_ALL_PARSERS[r['adapter']](txt)
                pm_days = {}
                for di, dm in (days_map or {}).items():
                    pm = {nm: f"{o}~{c}" for nm, (o, c, _st) in dm.items() if o and c}
                    if pm:
                        pm_days[str(di)] = pm
                    if di == 0 and dm:
                        schedules.setdefault(r['shop'], {}).update(
                            {nm: dict(open=o, close=c, state=st, soldout=('完売' in (st or '')))
                             for nm, (o, c, st) in dm.items()})
                for di2, pm2 in pm_days.items():
                    if int(di2) < WEEK_DAYS:
                        week_slot(r['shop']).setdefault(int(di2), {}).update(pm2)
                r['_snapshot'] = pm_days
                if r.get('ck') and pm_days:
                    wc['items'][r['ck']] = dict(ts=time.time(), d=pm_days)
                    _cache_days = week_cached.setdefault(r['shop'], {}).setdefault('days', {})
                    for di2, pm2 in pm_days.items():
                        _cache_days[int(di2)] = pm2
                rep['parsed'] = len(days_map.get(0) or {}) if days_map else 0
            elif k == 'estama_alias':
                am = parse_estama_cast_alias(txt)
                alias_map.setdefault(r['shop'], {}).update(am)
                rep['parsed'] = len(am)
            elif k == 'estama_week':
                wk = parse_estama_week(txt, now0)
                r['_snapshot'] = wk
                if not r.get('supplement'):
                    week_slot(r['shop'])['estama'] = wk
                if r.get('ck') and wk:
                    wc['items'][r['ck']] = dict(ts=time.time(), w=wk)
                    if not r.get('supplement'):
                        week_cached.setdefault(r['shop'], {})['estama'] = wk
                rep['parsed'] = len(wk)
            elif k == 'week_day':
                sched = _parse_week_day(txt, r)
                r['_snapshot'] = sched
                if sched:
                    pm = {nm: f"{s['open']}~{s['close']}" for nm, s in sched.items() if s.get('open') and s.get('close')}
                    week_slot(r['shop']).setdefault(r['day'], {}).update(pm)
                    if r.get('ck') and pm:
                        wc['items'][r['ck']] = dict(ts=time.time(), d=pm)
                        week_cached.setdefault(r['shop'], {}).setdefault('days', {})[r['day']] = pm
                rep['parsed'] = len(sched or {})

    def parse_results(batch):
        """Isolate malformed source data without committing half a shop on error."""
        parsed_report = []
        for r in batch:
            shop, kind = r['shop'], r['kind']
            rep = dict(url=r['url'], kind=kind, shop=shop, area=r.get('area'),
                       period=r.get('period'), method=r['method'], status=r['status'],
                       bytes=r['bytes'], seconds=round(r['seconds'], 2))
            parsed_report.append(rep)
            r.pop('_snapshot', None)
            if r['status'] != 200:
                rep['reason'] = r.get('_skipped') or 'transport'
                # 리더 IP 거부(401)·레이트리밋·estama WAF 403 은 소스 결함이 아닌 공유 경로 실패.
                if not r.get('_skipped'):
                    r['_shared_transport'] = shared_transport_failure(r)
                continue
            if ERROR_PAGE.search(r['text'][:8192]):
                rep['reason'] = 'error_page'
                continue
            # Only copy entries this single parser can write. Never take a
            # full copy of all rosters or the seven-day cache per request.
            targets = [(mapping, shop) for mapping in (shop_status, schedules, day_schedules,
                                                       week_maps, alias_map, week_cached)]
            if r.get('ck'):
                targets.append((wc['items'], r['ck']))
            saved = [(mapping, key, copy.deepcopy(mapping.get(key))) for mapping, key in targets]
            roster = None
            if kind in ROSTER_KINDS:
                roster = {key: copy.deepcopy(p) for key, p in people.items() if p['shop'] == shop}
            try:
                parse_one(r, rep)
                if kind in SCHEDULE_KINDS and rep.get('parsed') == 0 and not r.get('_snapshot'):
                    empty_status = _check_empty_schedule(r['text'], r, now0)
                    if (empty_status == 'unconfirmed_empty' and r.get('adapter') == 'sazae'
                            and _sazae_empty_container(r['text'], r['url'], now0)):
                        # 목록 상자가 이번 주 내내 통째로 빈 sazae 페이지 — 출근표 미등록(외부 미공개)이다.
                        empty_status = 'unpublished'
                    rep['confirmed_empty'] = empty_status == 'confirmed_empty'
                    if not rep['confirmed_empty']:
                        rep['reason'] = empty_status
                if not _usable_source(r, rep):
                    reason = ('incomplete_page' if not r.get('complete', True) else
                              'incomplete_roster' if kind in ROSTER_KINDS else 'unrecognized')
                    rep.setdefault('reason', reason)
            except (ValueError, TypeError, LookupError, AttributeError, OverflowError, re.error):
                # Malformed rows may contain private fields. Report the
                # category only, never the exception, body, or URL in CI.
                rep['reason'] = 'parse_error'
                rep.pop('parsed', None)
            if rep.get('reason'):
                for mapping, key, value in saved:
                    if value is None:
                        mapping.pop(key, None)
                    else:
                        mapping[key] = value
                if roster is not None:
                    for key in [k for k, p in people.items() if p['shop'] == shop]:
                        del people[key]
                    people.update(roster)
                r.pop('_snapshot', None)
        _confirm_sazae_lists(batch, parsed_report, now0)
        return parsed_report

    report = parse_results(results)
    wanted, cached_secondary, supplemental = _future_checks(results, report, shops, wc, now0)
    for t in supplemental:
        source_order[id(t)] = len(source_order)
        deferred = attempted >= cap or _ESTAMA_BLOCK['fails'] >= 5
        r = run(t, defer=deferred)
        if not r.get('_skipped'):
            attempted += 1
            time.sleep(0.8)
        results.append(r)
        report.extend(parse_results([r]))
        tasks.append(t)
    if supplemental:
        elapsed = time.time() - t_start

    live_unmatched = unmatched_live_names(people, schedules, day_schedules, week_maps, shop_status, alias_map)
    discovered_shops = discovery_targets(live_unmatched, all_tasks, refresh_shops, prev_live, now0)
    profile_fallback_people = 0
    if discovered_shops:
        known_profiles.update({key: profile_base_record(person) for key, person in people.items()
                               if person['shop'] in discovered_shops})
        # Only one bounded extra pass. All original live responses remain in
        # memory; only the omitted static tasks are fetched for these shops.
        extra_tasks = [t for t in all_tasks if t.get('shop') in discovered_shops and not _quick_task(t)]
        extra_results = [None] * len(extra_tasks)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(run, t): i for i, t in enumerate(extra_tasks)}
            for fu in as_completed(futs):
                extra_results[futs[fu]] = fu.result()
        reports_by_order = {r['_source_order']: rep for r, rep in zip(results, report)}
        results.extend(extra_results)
        results.sort(key=lambda r: r['_source_order'])
        tasks.extend(extra_tasks)
        refresh_shops.update(discovered_shops)
        mode_tag = 'partial'
        # Rebuild just the affected shops, including the already-fetched live
        # schedule/rank evidence. New profiles then receive today's shifts below.
        for key in [k for k, p in people.items() if p['shop'] in discovered_shops]:
            people.pop(key)
        for mapping in (shop_status, schedules, day_schedules, week_maps, alias_map):
            for shop in discovered_shops:
                mapping.pop(shop, None)
        replay = [r for r in results if r.get('shop') in discovered_shops]
        reports_by_order.update({r['_source_order']: rep for r, rep in zip(replay, parse_results(replay))})
        report = [reports_by_order[r['_source_order']] for r in results]
    incomplete_shops = set(incomplete_profile_shops(results, report))
    # A speculative refresh, including subsequent debt retries, must not erase
    # otherwise usable cached profiles when a roster source fails/is partial.
    # Restore missing basic records only; today's live schedule is applied below
    # and the failed source remains due in profile_collection_meta. A successful
    # roster refresh deliberately leaves departed members out.
    for key, person in known_profiles.items():
        if person['shop'] in incomplete_shops and key not in people:
            people[key] = person
            profile_fallback_people += 1
    # Aliases are static profile information too. A failed alias refresh must
    # not disconnect a fresh catchphrase schedule from a known person. Current
    # successful mappings override cached keys; complete refreshes retain no old
    # aliases, and the source outcome remains failed until it actually succeeds.
    for shop in incomplete_shops:
        if shop in known_aliases:
            alias_map[shop] = {**known_aliases[shop], **alias_map.get(shop, {})}
    live_unmatched = unmatched_live_names(people, schedules, day_schedules, week_maps, shop_status, alias_map)
    elapsed = time.time() - t_start

    # ---- apply schedules (all parsed, race-free)
    # 에스타마 출근표가 캐치프레이즈만 쓰는 가게(俺の家 등) → '【이름】캐치프레이즈' 대조표로 이름을 되살린다
    for _shk, _am in alias_map.items():
        if not _am:
            continue
        _sch = schedules.get(_shk)
        if _sch:
            schedules[_shk] = {_am.get(_nm, _nm): _v for _nm, _v in _sch.items()}
    for shop, sched in schedules.items():
        for rec in people.values():
            if rec['shop'] != shop:
                continue
            nm = norm_name(rec['name'])
            if nm in sched:
                rec['today'] = dict(sched[nm])

    # ---- 다음 출근일 (브랜드 공식 /schedule/d2~d4/)
    WDAY = ['월', '화', '수', '목', '금', '토', '일']
    now = jst_now()
    for shop, days in day_schedules.items():
        for rec in people.values():
            if rec['shop'] != shop:
                continue
            nm = norm_name(rec['name'])
            rows = []
            for n in sorted(days):
                s = days[n].get(nm)
                if not s or not s.get('open'):
                    continue
                d = now + datetime.timedelta(days=n - 1)
                rows.append(f"{d.month}/{d.day:02d}({WDAY[d.weekday()]}) {s['open']}~{s['close']}")
            if rows:
                rec['next_shift'] = ' · '.join(rows[:3])

    # ---- official membership + ratio + overrides
    for shop_key, st in shop_status.items():
        if not reuse or shop_key in refresh_shops:
            portal = st.get('ms_cast') or st.get('estama_cast') or 0
            st['official_ratio'] = round(st.get('official', 0) / portal, 2) if portal else None
            names = {norm_name(p['name']) for p in people.values() if p['shop'] == shop_key and p.get('official')}
            st['official_names'] = len(names)
            for rec in people.values():
                if rec['shop'] != shop_key:
                    continue
                rec['in_official'] = (norm_name(rec['name']) in names) if st.get('official', 0) >= 5 else None
                rec['official_ratio'] = st['official_ratio']
                rec['official_authoritative'] = bool(st.get('official_authoritative'))
    # merge official values over portal
    for rec in people.values():
        off = rec.get('official') or {}
        for f in ('age', 'cup', 'height', 'url', 'img', 'new'):
            if off.get(f):
                rec[f] = off[f]
        ot = off.get('today')
        if isinstance(ot, dict) and ot.get('open') and not (rec.get('today') or {}).get('open'):
            rec['today'] = dict(ot)
        if not rec.get('name'):
            rec['name'] = off.get('name', '')

    # ---- enrich with seed (정적 캐시) & registered list
    seed_by = {(p['shop'], norm_name(p['name'])): p for p in cache['people']}
    now = jst_now()
    for key, rec in list(people.items()):
        sp = seed_by.get((rec['shop'], norm_name(rec['name'])))
        if sp:
            rec['seed'] = sp
            rec['registered'] = sp.get('registered', False)
            seed_img = sp.get('image') or ''
            if seed_img and os.path.exists(os.path.join(BASE, seed_img)):
                rec['image'] = seed_img
            rec['img_url'] = (rec.get('img_url') or sp.get('img_url')
                              or (sp.get('image') if seed_img.startswith('http') else None))
            for f in ('age', 'cup', 'height'):
                if not rec.get(f) and sp.get(f):
                    rec[f] = sp[f]
            rec['price_detail'] = sp.get('price_detail')
            if sp.get('kakin') is not None:
                rec['kakin'] = sp['kakin']
                if sp.get('kakin_note'):
                    rec['kakin_note'] = sp['kakin_note']
            rec['features'] = sp.get('features')
            rec['next_shift'] = sp.get('next_shift')
            rec['roles'] = sp.get('roles', [])
        else:
            rec['registered'] = False
    # registered people missing from live lists -> keep if shop official list is partial or contains the name
    existing_keys = {(r['shop'], norm_name(r['name'])) for r in people.values()}
    for sp in cache['people']:
        if not sp.get('registered'):
            continue
        if sp.get('shop') not in shops:
            continue   # 가게 자체가 캐시에서 사라진 경우만 제외 (등록 인원은 월간 TOP5 이탈과 무관하게 유지)
        key = (sp['shop'], norm_name(sp['name']))
        if key in existing_keys:
            continue
        st = shop_status.get(sp['shop'], {})
        ratio = st.get('official_ratio')
        if st.get('official', 0) >= 5 and (ratio or 0) >= 0.6:
            names = {norm_name(r['name']) for r in people.values() if r['shop'] == sp['shop'] and r.get('official')}
            if norm_name(sp['name']) not in names:
                continue
        rec = dict(shop=sp['shop'], name=sp['name'], age=sp['age'], cup=sp['cup'], height=sp['height'],
                   registered=True, seed=sp, image=sp.get('image'), img=sp.get('image'),
                   img_url=sp.get('img_url'), url=sp.get('profile_url'),
                   price_detail=sp.get('price_detail'), features=sp.get('features'),
                   next_shift=sp.get('next_shift'), roles=sp.get('roles', []),
                   kakin=sp.get('kakin'), kakin_note=sp.get('kakin_note'),
                   today=None, sources=['seed'])
        sub = sp.get('sub_status') or ''
        if sp['shop'] not in current_day_shops and sub.startswith('오늘') and '~' in sub:
            tm = re.search(r'(\d{1,2}:\d{2})\s*[~～-]\s*(\d{1,2}:\d{2})', sub)
            if tm:
                rec['today'] = dict(open=tm.group(1), close=tm.group(2), state='', soldout=False)
        people[f"{sp['shop']}|{norm_name(sp['name'])}"] = rec
        existing_keys.add(key)

    # ---- 월간 슬롯에서 내려간 가게의 사람은 싣지 않는다(빠른 모드가 직전 live 를 재사용할 때 대비).
    #      단 등록 리스트 인원은 어느 가게에 있든 남긴다.
    for _k in [k for k, r in people.items()
               if not (shops.get(r.get('shop')) or {}).get('active') and not r.get('registered')]:
        people.pop(_k, None)

    # ---- 오늘~+6일 출근표 (공식 날짜별 페이지 + 에스타마 주간 뷰 보충)
    week_labels = []
    for i in range(WEEK_DAYS):
        d = now + datetime.timedelta(days=i)
        week_labels.append(f"{d.month}/{d.day}({WDAY[d.weekday()]})")
    # 캐시로 대체된 가게의 7일치도 합친다
    for shk, slot in week_cached.items():
        ws = week_slot(shk)
        if slot.get('estama'):
            ws.setdefault('estama', slot['estama'])
        for i, pm in (slot.get('days') or {}).items():
            ws.setdefault(int(i), {}).update(pm)
    # Expired week entries stay in protected history on failure. Do not mix
    # them into current availability or resurrect a confirmed removal.
    for result, rep in zip(results, report):
        if result.get('ck') and _usable_source(result, rep) and not result.get('_snapshot'):
            wc['items'].pop(result['ck'], None)
    if wanted:
        alternate = _apply_future_checks(wanted, cached_secondary, results, report, people, week_maps)
        print(f"SECRET_ALTERNATE pending_days={sum(map(len, wanted.values()))} "
              f"fresh_matches={alternate['fresh']} cache_matches={alternate['cached']}")
    week_stats = {}
    # 에스타마 주간표가 캐치프레이즈만 쓰는 가게는 '【이름】캐치프레이즈' 대조표로 이름을 되살린다
    for _shk, _slot in week_maps.items():
        _am = alias_map.get(_shk)
        if _am and isinstance(_slot.get('estama'), dict):
            _slot['estama'] = {_am.get(_nm, _nm): _wk for _nm, _wk in _slot['estama'].items()}
    for rec in people.values():
        nm = norm_name(rec['name'])
        slot = week_maps.get(rec['shop']) or {}
        wk = [''] * WEEK_DAYS
        t = rec.get('today') or {}
        # 오늘 출근표를 다른 소스로 못 받은 가게(cream·belle 등)는 날짜별 day=0 페이지로 메운다
        if not (t.get('open') and t.get('close')):
            s0 = (slot.get(0) or {}).get(nm)
            if s0 and '~' in s0:
                op, cl = s0.split('~')[:2]
                rec['today'] = dict(open=op, close=cl, state='出勤', soldout=False)
                t = rec['today']
        if t.get('open') and t.get('close'):
            wk[0] = f"{t['open']}~{t['close']}"
        for i in range(1, WEEK_DAYS):
            s = (slot.get(i) or {}).get(nm)
            if s:
                wk[i] = s
        for i, s in enumerate((slot.get('estama') or {}).get(nm, [])[:WEEK_DAYS]):
            if s and not wk[i]:
                wk[i] = s
        if wk[0] and not (rec.get('today') or {}).get('open'):
            # 오늘 출근표를 따로 안 주는 가게(에스타마 주간표만 있는 lirica 등) → 주간표 0열로 오늘을 메운다
            _op, _cl = wk[0].split('~')[:2]
            rec['today'] = dict(open=_op, close=_cl, state='出勤', soldout=False)
        nx = (slot.get('next') or {}).get(nm)
        if nx and not wk[nx[0]]:
            wk[nx[0]] = nx[1]
        if any(wk):
            rec['week'] = wk
            rows = [f"{week_labels[i]} {wk[i]}" for i in range(1, WEEK_DAYS) if wk[i]]
            if rows:
                rec['next_shift'] = ' · '.join(rows[:3])
            week_stats[rec['shop']] = week_stats.get(rec['shop'], 0) + 1

    # ---- today status / price / image
    for rec in people.values():
        rec['sources'] = list(dict.fromkeys(rec.get('sources') or []))
        rec['status'] = status_of(rec, now)
        shop = shops.get(rec['shop']) or {}
        rec['price_total'], rec['price_note'] = calc_price(rec, shop)

    # ---- images (--images 지정 시에만: 새 인물만, 병렬)
    if '--images' in args and not no_images:
        os.makedirs(PHOTO_DIR, exist_ok=True)
        todo = []
        for rec in people.values():
            if rec.get('image') and os.path.exists(os.path.join(BASE, rec['image'])):
                continue
            src = rec.get('img_url') or rec.get('img')
            if not src:
                continue
            prefix = 'est' if shops.get(rec['shop'], {}).get('estama') else 'ms'
            sid = shops.get(rec['shop'], {}).get('estama') if prefix == 'est' else shops.get(rec['shop'], {}).get('ms')
            fn = f"{prefix}-{sid}-{rec.get('pid') or hashlib.md5(rec['name'].encode()).hexdigest()[:6]}.{img_ext(src)}"
            todo.append((rec, os.path.join(PHOTO_DIR, fn), src))

        def _dl(item):
            rec, dest, src = item
            got = download_image(src, dest, img_downloads)
            if got:
                rec['image'] = os.path.relpath(got, BASE)
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(_dl, todo))
    # ---- output
    collected = jst_now()
    if collected.date() != now0.date():
        print("SECRET_COLLECTION state=failed reason=jst_day_changed")
        raise SystemExit(1)
    profile_meta = profile_collection_meta(all_tasks, results, report, prev_live,
                                           collected, now0, full)
    profile_meta['profile_discovery'] = discovery_meta(live_unmatched, all_tasks, refresh_shops,
                                                      prev_live, profile_meta, collected)
    profile_incomplete = sorted(incomplete_shops)
    quality = record_source_outcomes(history, results, report, collected)
    if _READER_AUTH_BLOCKED[0]:
        # 이 러너의 egress IP 로 리더가 401(anonymous 거부)을 준 실행 — 결과를 게시하지 않고
        # 이전 데이터를 지키게 래퍼가 보류한다.
        quality['reader_auth_blocked'] = True
    historical_notes(history, results, report, alias_map, people, shop_status)
    live = dict(
        meta=dict(fetched_at=now.isoformat(timespec='seconds'), elapsed_sec=round(elapsed, 2),
                  cache_schema=LIVE_CACHE_SCHEMA, source_fingerprint=fingerprint,
                  date_jst=now0.date().isoformat(), last_collected_at=_jst_stamp(collected),
                  collection_mode=mode_tag, full_refresh_hours=FULL_REFRESH_SECONDS / 3600,
                  collection_quality=quality, source_history=history,
                  discovery_refreshed_shops=len(discovered_shops),
                  profile_fallback_people=profile_fallback_people,
                  incomplete_profile_shops=profile_incomplete,
                  get_requests=len(get._requests), get_reused=get.reused, **profile_meta,
                  sources=len(results), workers=workers,
                  week_days=week_labels, week_fetched=sum(
                      t.get('ck') is not None and not t.get('_skipped') for t in results),
                  week_cached_shops=len(week_cached)),
        shops=shops,
        shop_status=shop_status,
        alias_map=alias_map,
        estama_shop_rank={},
        estama_therapist_rank=[],
        people=sorted(people.values(), key=people_order_key),
        images=dict(downloaded=len([1 for x in img_downloads if x.get('url')]), errors=img_downloads[:20]),
    )
    out_abs = os.path.join(BASE, out_path) if not os.path.isabs(out_path) else out_path
    with open(out_abs, 'w', encoding='utf-8') as f:
        json.dump(live, f, ensure_ascii=False, indent=1)
    rep_out = dict(meta=live['meta'], sources=report,
                   ok=quality['ok'],
                   failed=[x for x in report if x['outcome'] == 'failed'],
                   browser_fallback=[x['shop'] or x.get('area') for x in report if x['outcome'] == 'failed'])
    with open(os.path.join(BASE, 'work/secret_fetch_report.json'), 'w', encoding='utf-8') as f:
        json.dump(rep_out, f, ensure_ascii=False, indent=1)
    ok = rep_out['ok']
    save_week_cache(wc)
    print("SECRET_COLLECTION " + ' '.join(f"{k}={v}" for k, v in quality.items()))
    live_checks = [rep['outcome'] for task, rep in zip(results, report, strict=True)
                   if _quick_task(task) or task['kind'] in SCHEDULE_KINDS | RANK_KINDS]
    live_ok = live_checks.count('ok')
    live_collectible = sum(1 for value in live_checks if value != 'unreleased')
    print(f"SECRET_LIVE_CHECKS planned={len(live_checks)} ok={live_ok} collectible={live_collectible}")
    collectible = quality['planned'] - quality['unreleased']
    strict = coverage_target(quality['ok'], collectible)
    current = coverage_target(live_ok, live_collectible)
    overall_rate = (100.0 * quality['ok'] / quality['planned']) if quality['planned'] else 0.0
    collectible_rate = (100.0 * quality['ok'] / collectible) if collectible else 100.0
    print(f"SECRET_TARGET threshold=99% overall={strict} live={current} "
          f"overall_rate={overall_rate:.1f}% collectible_rate={collectible_rate:.1f}% "
          f"unreleased={quality['unreleased']} empty={quality['empty']}")
    print(f"SECRET_REQUESTS unique_gets={len(get._requests)} reused_gets={get.reused} "
          f"profile_retry_sources={sum(1 for t in tasks if not full and _profile_task(t))} "
          f"discovery_refreshed_shops={len(discovered_shops)} "
          f"profile_fallback_people={profile_fallback_people} "
          f"incomplete_profile_shops={len(profile_incomplete)} "
          f"collection={mode_tag} full_refresh_due={str(profile_meta['full_refresh_due']).lower()}")
    print(f"\n[secret_fetch] done in {elapsed:.1f}s — {ok}/{len(report)} sources OK, "
          f"{len(people)} people, browser fallback: {len(rep_out['browser_fallback'])}")
    print(f"[secret_fetch] week {WEEK_DAYS}d: {len(week_stats)}/{len(cache['shops'])} shops, "
          f"people with week data {sum(1 for p in people.values() if p.get('week'))}/{len(people)}")
    dated = [row for row in report if row['kind'] in SCHEDULE_KINDS]
    empty = sum(row.get('confirmed_empty') is True and row['outcome'] == 'ok' for row in dated)
    shifts = sum(row['outcome'] == 'ok' for row in dated) - empty
    hidden = sum(row.get('reason') == 'unpublished' for row in dated)
    print(f"SECRET_SCHEDULE planned={len(dated)} with_rows={shifts} confirmed_empty={empty} "
          f"unpublished={hidden} unresolved={len(dated)-shifts-empty-hidden}")
    for result, t in zip(results, report, strict=True):
        if t['outcome'] == 'failed':
            if t['status'] != 200:
                cause = _transport_cause(result.get('error'))
                print(f"SECRET_TRANSPORT kind={t['kind']} cause={cause} "
                      f"elapsed={int(result.get('seconds') or 0)}")
            if t['status'] == 200:
                adapter = result.get('adapter')
                fmt = adapter if adapter in OFFICIAL_PARSERS or adapter == 'brand' else 'generic'
                print(f"SECRET_FORMAT kind={t['kind']} format={fmt} day={result.get('day', 0)} "
                      f"reason={t.get('reason','unknown')} markers={_source_shape(result, now0)}")
            print(f"  FAIL {t['kind']} reason={t.get('reason', 'unknown')} "
                  f"status={t['status']} bytes={t['bytes']} parsed={t.get('parsed', 0)}")
    for sh, st in shop_status.items():
        print(f"  {sh}: ms={st.get('ms_cast')} rank={len(st.get('ms_rank') or [])} "
              f"official={st.get('official')} estama={st.get('estama_cast')} {st.get('official_note','')}")


def status_of(rec, now):
    today = rec.get('today') or {}
    op, cl = today.get('open'), today.get('close')
    if today.get('soldout'):
        return '⚪'
    if op and cl:
        o, c = close_min(op, cl)
        if o is not None:
            cur = now.hour * 60 + now.minute
            if cur < o:
                return '🟡'
            if cur < (c or 0):
                return '🟢'
            return '⚪'
    nxt = rec.get('next_shift') or ''
    if nxt and '미정' not in nxt and '없음' not in nxt:
        return '📅'
    return '❔'


def calc_price(rec, shop):
    pr = shop.get('price') or {}
    base = pr.get('base')
    if not base:
        return None, ''
    nomi = pr.get('nomi', 0) or 0
    tr = pr.get('transport', 0) or 0
    hotel = pr.get('hotel', 0) or 0
    total = base + nomi + tr + (hotel if pr.get('hotel_included') else 0)
    if pr.get('hotel_included') and hotel:
        note = f"호텔 {hotel:,} 포함"
    elif tr:
        note = f"교통비 {tr:,}엔 포함"
    else:
        note = ''
    return total, note


if __name__ == '__main__':
    main()
