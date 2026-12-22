#!/usr/bin/env python3
"""미니앱 소스(miniapp/idol-stay/index.html)를 正본으로 삼아 웹 생성물 쪽 입력을 맞춘다.

1) 미니앱 소스 안 <script id="idol-events-data" type="application/json"> 의 52건 수동 일정
   → data/idol_events.json (웹 생성기 scripts/sync_idol_stay.py 의 입력)
2) 미니앱 <style> 의 공용 디자인 블록(:root 팔레트 · OSHISTE_THEME · IDOL_EVENT_INFO · OSHISTE_FILTERS)
   → config/idol_stay_template.html 의 같은 블록을 교체
3) 미니앱의 필터 스트립 HTML(<!-- OSHISTE_FILTERS_HTML --> ~ <!-- /OSHISTE_FILTERS_HTML -->)
   → 템플릿의 같은 마커 블록 교체

--check 를 주면 파일을 쓰지 않고, 어긋난 부분이 있을 때만 종료코드 1을 낸다(CI 검사용).
"""
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MINI = os.path.join(BASE, "miniapp", "idol-stay", "index.html")
EVENTS = os.path.join(BASE, "data", "idol_events.json")
TEMPLATE = os.path.join(BASE, "config", "idol_stay_template.html")

DATA_RE = re.compile(r'<script id="idol-events-data" type="application/json">(.*?)</script>', re.S)


def marked_blocks(html: str):
    out = {}
    for name in ("OSHISTE_THEME", "IDOL_EVENT_INFO", "OSHISTE_FILTERS"):
        m = re.search(r"/\* %s \*/.*?/\* /%s \*/" % (name, name), html, re.S)
        if m:
            out[name] = m.group(0)
    m = re.search(r":root\s*\{.*?\n    \}", html, re.S)
    if m:
        out["ROOT"] = m.group(0)
    m = re.search(r"<!-- OSHISTE_FILTERS_HTML -->.*?<!-- /OSHISTE_FILTERS_HTML -->", html, re.S)
    if m:
        out["FILTERS_HTML"] = m.group(0)
    return out


def extract_events(mini_html: str):
    m = DATA_RE.search(mini_html)
    if not m:
        raise SystemExit("idol-events-data block not found in mini-app source")
    return json.loads(m.group(1))


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    check = "--check" in argv
    mini = open(MINI, encoding="utf-8").read()
    tpl = open(TEMPLATE, encoding="utf-8").read()
    problems = []

    # 1) events JSON
    doc = json.loads(open(EVENTS, encoding="utf-8").read())
    src_events = extract_events(mini)
    if doc.get("events") != src_events:
        problems.append("data/idol_events.json differs from mini-app idol-events-data")
        if not check:
            doc["events"] = src_events
            with open(EVENTS, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, ensure_ascii=False, indent=1)
                fh.write("\n")

    # 2) shared CSS blocks
    mb = marked_blocks(mini)
    tb = marked_blocks(tpl)
    new_tpl = tpl
    for name in ("ROOT", "OSHISTE_THEME", "IDOL_EVENT_INFO", "OSHISTE_FILTERS"):
        if name not in mb:
            continue
        if name not in tb:
            problems.append("template missing block %s" % name)
            if not check:
                # 없으면 </style> 앞에 추가
                new_tpl = new_tpl.replace("  </style>", mb[name] + "\n  </style>", 1)
            continue
        if tb[name] != mb[name]:
            problems.append("template %s differs from mini-app" % name)
            if not check:
                new_tpl = new_tpl.replace(tb[name], mb[name], 1)
    # 3) filter strip HTML
    if "FILTERS_HTML" in mb:
        if tb.get("FILTERS_HTML") != mb["FILTERS_HTML"]:
            problems.append("template filter strips differ from mini-app")
            if not check:
                if "FILTERS_HTML" in tb:
                    new_tpl = new_tpl.replace(tb["FILTERS_HTML"], mb["FILTERS_HTML"], 1)
    if not check and new_tpl != tpl:
        open(TEMPLATE, "w", encoding="utf-8").write(new_tpl)

    if problems:
        print("IDOL_MINiapp_SYNC drift: " + "; ".join(problems))
        return 1 if check else 0
    print("IDOL_MINiapp_SYNC ok (events=%d)" % len(src_events))
    return 0


if __name__ == "__main__":
    sys.exit(main())
