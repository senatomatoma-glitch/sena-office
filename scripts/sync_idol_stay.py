#!/usr/bin/env python3
"""아이돌 공연 × 숙소 — Nook 빈방 자동 계산 → data/idol_availability.json + idol-stay.html.

입력
  data/idol_events.json            공연 일정 원장 (손으로 큐레이션한 공개용. 호실 번호·iCal 주소 없음)
  config/nook_listings.json        방 설정 (slug·공개명·공개 Airbnb URL)
  config/idol_stay_template.html   페이지 틀 (<!--IDOL_CARDS--> 자리에 카드 생성)

출력
  data/idol_availability.json      공연별 빈방 상태·예약 링크
  data/idol_events_auto.json       아메무라 라이브하우스(DROP · BEYOND) 공식 스케줄 자동 수집분
  idol-stay.html                   정적 페이지 (수동 일정 + 자동 수집 일정 카드)

빈방 출처 (우선순위)
  1) ics : GOOGLE_SA_JSON 비밀값으로 비공개 시트 'Nook 달력 ics 설정'의 ics 탭을 읽어
           각 리스팅 iCal을 직접 받아 계산한다. 3개월 시트 창 밖의 3~4월 일정까지 정확하다.
           토큰·iCal 읽기는 scripts/sync_blog_calendar.py 의 함수를 그대로 재사용한다.
  2) csv : 공개 시트 'Nook 예약가능일'의 gviz CSV(링크 열람 전용)를 읽어 계산한다.
           시트 창(이번 달 1일~다다음 달 말일) 밖 날짜는 unknown 으로 남긴다.

라이브하우스 자동 수집 (선택, 기본 켜짐 · IDOL_LIVEHOUSE=0 이면 끔)
  미국村 DROP(clubdrop.jp) · BEYOND(beyond-osaka.jp) 공식 월별 달력 페이지를 HTTP GET으로 읽어
  날짜·공연명을 뽑는다. 실패(타임아웃·구조 변경)하면 직전 data/idol_events_auto.json 을 그대로 두고
  수동 일정만으로 계속 진행한다. 수동 일정과 날짜·공연명이 겹치는 항목은 자동 수집에서 뺀다.

공개 안전 규칙
  출력(JSON·HTML)에는 공개명(누쿠하우스 1~5)·slug·공개 Airbnb URL만 쓴다.
  호실 번호(내부 room 값)와 .ics 주소는 절대 넣지 않으며, 쓰기 전에 검사해 위반이면 멈춘다.

환경변수
  IDOL_SOURCE     auto(기본) | ics | csv
  IDOL_LIVEHOUSE  1(기본) | 0 — 라이브하우스 자동 수집 끄기
  IDOL_SRC_<KEY>=0 아이돌 소스별 끄기 (CLUBDROP·BEYOND·VARON·ZEELA·VIJON·BANGBOO)
  IDOL_PORTAL     1(기본) | 0 — 전국 포털(アイドル現場·アイドルライブポータル·IDOL Watch) 수집 끄기
  IDOL_PORTAL_HOURS 캐시 주기(시간, 기본 12 · 하루 1~2회)  IDOL_PORTAL_DAYS 앞으로 며칠(기본 14)
  IDOL_PORTAL_REGIONS 기본 osaka,kobe  IDOL_PORTAL_<NAME>=0 소스별 끄기  IDOL_PORTAL_FORCE=1 캐시 무시
  IDOL_GATE_MINUTES  같은 실행을 건너뛸 최소 간격(분, 기본 25 · 0=게이트 없음)
  IDOL_FORCE=1    게이트 무시
  GOOGLE_SA_JSON  서비스 계정 키 JSON (Secret) — ics 모드에 필요
  DRY_RUN=1       파일을 쓰지 않고 결과만 출력

종료코드: 0 정상 / 2 설정·원본 실패 / 3 파일 쓰기 실패
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import html
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from urllib.parse import quote

from idol_ja_ko import ja_to_ko, has_ja, has_ko

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

JST = datetime.timezone(datetime.timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; idol-stay-sync/1.0)"

EVENTS_PATH = os.path.join(BASE, "data", "idol_events.json")
CONFIG_PATH = os.path.join(BASE, "config", "nook_listings.json")
TEMPLATE_PATH = os.path.join(BASE, "config", "idol_stay_template.html")
OUT_JSON = os.path.join(BASE, "data", "idol_availability.json")
OUT_HTML = os.path.join(BASE, "idol-stay.html")
AUTO_EVENTS_PATH = os.path.join(BASE, "data", "idol_events_auto.json")
# 팬 제보(운영 확인 反映済) 공연 — scripts/apply_submissions.py 가 쓴다.
USER_EVENTS_PATH = os.path.join(BASE, "data", "idol_events_user.json")

CAT_LABEL = {"kpop": "K-POP", "jidol": "일본 아이돌", "chika": "지하아이돌", "oshi": "오시카츠"}
DOW = ["월", "화", "수", "목", "금", "토", "일"]

# 라이브하우스 공식 월별 달력 (같은 CMS 템플릿: <td data-date="YYYYMMDD"> 안에
# <a class="schedule schedule_category_N subject">공연명</a>). night 표시 이벤트는 뺀다.
LIVEHOUSES = (
    {"key": "clubdrop", "name": "アメリカ村 DROP", "venue": "아메리카무라 DROP",
     "calendar_url": "https://www.clubdrop.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "https://www.clubdrop.jp/schedule/detail/"},
    {"key": "beyond", "name": "アメリカ村 BEYOND", "venue": "아메리카무라 BEYOND",
     "calendar_url": "https://www.beyond-osaka.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "https://www.beyond-osaka.jp/schedule/detail/"},
    # 같은 CMS(ベースオントップ) 계열 오사카 라이브하우스. 아이돌 키워드가 있는 공연만 거른다.
    {"key": "varon", "name": "心斎橋VARON", "venue": "신사이바시 VARON", "keyword_filter": True,
     "area_ko": "신사이바시", "region_label": "신사이바시", "search_query": "Shinsaibashi Osaka Japan",
     "calendar_url": "http://osaka-varon.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "http://osaka-varon.jp/schedule/detail/"},
    {"key": "zeela", "name": "梅田Zeela", "venue": "우메다 Zeela", "keyword_filter": True,
     "area_ko": "우메다", "region_label": "우메다", "search_query": "Umeda Osaka Japan",
     "calendar_url": "http://osaka-zeela.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "http://osaka-zeela.jp/schedule/detail/"},
    {"key": "vijon", "name": "北堀江club vijon", "venue": "기타호리에 club vijon", "keyword_filter": True,
     "area_ko": "기타호리에", "region_label": "기타호리에", "search_query": "Kitahorie Osaka Japan",
     "calendar_url": "http://vijon.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "http://vijon.jp/schedule/detail/"},
    {"key": "bangboo", "name": "梅田BANGBOO", "venue": "우메다 BANGBOO", "keyword_filter": True,
     "area_ko": "우메다", "region_label": "우메다", "search_query": "Umeda Osaka Japan",
     "calendar_url": "https://bangboo.jp/schedule/calendar/{year}/{month:02d}/",
     "detail_base": "https://bangboo.jp/schedule/detail/"},
)
LIVEHOUSE_BY_KEY = {v["key"]: v for v in LIVEHOUSES}
LIVEHOUSE_QUERY = "Amerikamura Shinsaibashi Osaka Japan"
LIVEHOUSE_TRANSIT = "🚇 막차·짐: 미도스지선 신사이바시/난바 막차 23:45~23:55 · 심야 특전회 땐 도보권 숙소 필수"

# 공개 출력에 들어가면 안 되는 내부 식별자(호실 번호)와 iCal 흔적.
# 날짜(20270202 등) 안의 숫자열은 잡지 않도록 앞뒤 숫자를 배제한다.
_ROOM_NO = re.compile(r"(?<![0-9])(?:705|802|803|805|702)(?![0-9])")
_ICS_TRACE = re.compile(r"BEGIN:VCALENDAR|\.ics(?![a-z0-9])|/ical/|calendar/ical", re.I)


# --------------------------------------------------------------------------- venue master
# 회장 이름(이벤트 venue 문자열) 기준 고정 표. 주소는 동네·건물 수준, 역·도보는 각 시설 공식
# 안내 기준으로 확인한 값만 넣는다. 확인 못 한 칸은 빈 문자열로 두고 UI에서 그 줄을 숨긴다.
VENUE_MASTER = {
    "아메리카무라 DROP": {
        "name_ja": "アメリカ村 DROP",
        "address": "大阪市中央区西心斎橋2-18-9 リアライズ西心斎橋 B1F",
        "access_ko": "욧츠바시역 5번 출구 도보 3분 · 신사이바시역 7번 출구 도보 6분",
        "access_ja": "四ツ橋駅5番出口から徒歩3分・心斎橋駅7番出口から徒歩6分",
        "nearest_ko": "욧츠바시·신사이바시",
        "nearest_ja": "四ツ橋・心斎橋",
        "note_ko": "BEYOND와 같은 건물의 위층(B1F).",
        "note_ja": "BEYONDと同じビルの上階（B1F）。",
        "url": "https://www.clubdrop.jp/",
    },
    "아메리카무라 BEYOND": {
        "name_ja": "アメリカ村 BEYOND",
        "address": "大阪市中央区西心斎橋2-18-9 リアライズ西心斎橋 B2F",
        "access_ko": "욧츠바시역 5번 출구 도보 3분 · 신사이바시역 7번 출구 도보 6분",
        "access_ja": "四ツ橋駅5番出口から徒歩3分・心斎橋駅7番出口から徒歩6分",
        "nearest_ko": "욧츠바시·신사이바시",
        "nearest_ja": "四ツ橋・心斎橋",
        "note_ko": "DROP과 같은 건물의 아래층(B2F).",
        "note_ja": "DROPと同じビルの下階（B2F）。",
        "url": "https://www.beyond-osaka.jp/",
    },
    "아메리카무라 BEYOND 외": {
        "name_ja": "アメリカ村 BEYOND ほか",
        "address": "大阪市中央区西心斎橋2-18-9 リアライズ西心斎橋 B2F",
        "access_ko": "욧츠바시역 5번 출구 도보 3분 · 신사이바시역 7번 출구 도보 6분",
        "access_ja": "四ツ橋駅5番出口から徒歩3分・心斎橋駅7番出口から徒歩6分",
        "nearest_ko": "욧츠바시·신사이바시",
        "nearest_ja": "四ツ橋・心斎橋",
        "note_ko": "메인 회장은 BEYOND. 상세 일정은 공식 페이지 확인.",
        "note_ja": "メイン会場はBEYOND。詳細は公式ページを確認。",
        "url": "https://www.beyond-osaka.jp/",
    },
    "아메리카무라 FANJ twice": {
        "name_ja": "americamura FANJ twice",
        "address": "大阪市中央区西心斎橋2-18-10 アメ村ガーデンホテル B1F",
        "access_ko": "욧츠바시역 5번 출구 도보 3분 · 신사이바시역 7번 출구 도보 6분(7번 출구는 2026년 9월부터 폐쇄 중 → 욧츠바시역 5번 출구 권장)",
        "access_ja": "四ツ橋駅5番出口から徒歩3分・心斎橋駅7番出口から徒歩6分（7番出口は2026年9月から閉鎖中→四ツ橋駅5番出口推奨）",
        "nearest_ko": "욧츠바시·신사이바시",
        "nearest_ja": "四ツ橋・心斎橋",
        "note_ko": "산카쿠 공원 바로 앞, 타코야키 고가류 옆.",
        "note_ja": "三角公園の斜め前、たこ焼き甲賀流の並び。",
        "url": "http://www.fanj-twice.com/",
    },
    "신사이바시 VARON": {
        "name_ja": "心斎橋 VARON",
        "address": "大阪市中央区南船場4-4-10 辰野心斎橋ビル B1F",
        "access_ko": "신사이바시역 북쪽 11번 출구 에스컬레이터 바로 옆(도보 1분)",
        "access_ja": "心斎橋駅 北11番出口エスカレーターすぐ横（徒歩1分）",
        "nearest_ko": "신사이바시",
        "nearest_ja": "心斎橋",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.osaka-varon.jp/",
    },
    "우메다 Zeela": {
        "name_ja": "梅田 Zeela",
        "address": "大阪市北区堂山町1-5 三共梅田ビル B1F",
        "access_ko": "한큐 오사카우메다역·미도스지선 우메다역 도보권 · 히가시우메다역 인근",
        "access_ja": "阪急大阪梅田駅・御堂筋線梅田駅から徒歩圏内・東梅田駅近く",
        "nearest_ko": "우메다·히가시우메다",
        "nearest_ja": "梅田・東梅田",
        "note_ko": "",
        "note_ja": "",
        "url": "https://osaka-zeela.jp/",
    },
    "기타호리에 club vijon": {
        "name_ja": "北堀江 club vijon",
        "address": "大阪市西区北堀江1-22-3 マインズ北堀江 B1F",
        "access_ko": "나가호리쓰루미료쿠치선 니시오하시역 4번 출구 도보 2분",
        "access_ja": "長堀鶴見緑地線 西大橋駅4番出口から徒歩2分",
        "nearest_ko": "니시오하시",
        "nearest_ja": "西大橋",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.vijon.jp/",
    },
    "우메다 BANGBOO": {
        "name_ja": "梅田 BANGBOO",
        "address": "大阪市北区堂山町6-5 ペンギンスクエアビル B1·B2F",
        "access_ko": "다니마치선 히가시우메다역 도보 4분 · 미도스지선 우메다역 도보 7분 · 한큐 오사카우메다역 도보 8분",
        "access_ja": "谷町線 東梅田駅から徒歩4分・御堂筋線 梅田駅から徒歩7分・阪急大阪梅田駅から徒歩8分",
        "nearest_ko": "히가시우메다·우메다",
        "nearest_ja": "東梅田・梅田",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.bangboo.jp/",
    },
    "OSAKA MUSE": {
        "name_ja": "OSAKA MUSE",
        "address": "大阪市中央区心斎橋筋1-5-6 ミューズ389ビル",
        "access_ko": "신사이바시역 6번 출구 도보 5분 (신사이바시스지 상점가 안쪽)",
        "access_ja": "心斎橋駅6番出口から徒歩5分（心斎橋筋商店街沿い）",
        "nearest_ko": "신사이바시",
        "nearest_ja": "心斎橋",
        "note_ko": "",
        "note_ja": "",
        "url": "http://osaka.muse-live.com/",
    },
    "신사이바시 BIGCAT": {
        "name_ja": "心斎橋 BIGCAT",
        "address": "大阪市中央区西心斎橋1-6-14 BIGSTEP 4F",
        "access_ko": "신사이바시역 7번 출구 도보 3~5분 · 욧츠바시역 5번 출구 도보 3~5분",
        "access_ja": "心斎橋駅7番出口から徒歩3〜5分・四ツ橋駅5番出口から徒歩3〜5分",
        "nearest_ko": "신사이바시·욧츠바시",
        "nearest_ja": "心斎橋・四ツ橋",
        "note_ko": "BIGSTEP 4층. 신사이바시역 7번 출구도 2026년 9월부터 공사로 폐쇄 중이니 욧츠바시역 5번 출구나 신사이바시역 다른 출구를 이용.",
        "note_ja": "BIGSTEP 4F。心斎橋駅7番出口も2026年9月から閉鎖工事中のため、四ツ橋駅5番出口か心斎橋駅の別出口を利用。",
        "url": "https://bigcat-live.com/",
    },
    "Zepp Namba (OSAKA)": {
        "name_ja": "Zepp Namba (OSAKA)",
        "address": "大阪市浪速区敷津東2-1-39",
        "access_ko": "다이코쿠초역 1번 출구 도보 7분 · 에비스초역 1-B 출구 도보 10분 · 난바역 도보 12분",
        "access_ja": "大国町駅1番出口から徒歩7分・恵美須町駅1-B出口から徒歩10分・なんば駅から徒歩12分",
        "nearest_ko": "다이코쿠초·난바",
        "nearest_ja": "大国町・なんば",
        "note_ko": "락커: 건물 밖 500엔 690개(개장 전 이용 가능) · 건물 안 500엔 480개. 드링크비 ¥600 별도(공연별). 짐은 난바 숙소에 두고 오기.",
        "note_ja": "ロッカー：建物外500円690個（開場前利用可）・建物内500円480個。ドリンク代¥600別途（公演による）。スーツケースは難波の宿に預けてから。",
        "url": "https://www.zepp.co.jp/hall/namba/",
    },
    "교세라돔 오사카": {
        "name_ja": "京セラドーム大阪",
        "address": "大阪市西区千代崎3-中2-1",
        "access_ko": "돔마에지요자키역(나가호리쓰루미료쿠치선) 바로 · 돔마에역(한신난바선) 바로 · JR 다이쇼역 도보 7분 · 구조역 도보 9분",
        "access_ja": "ドーム前千代崎駅（長堀鶴見緑地線）すぐ・ドーム前駅（阪神なんば線）すぐ・JR大正駅から徒歩7分・九条駅から徒歩9分",
        "nearest_ko": "돔마에·다이쇼",
        "nearest_ja": "ドーム前・大正",
        "note_ko": "난바역에서 한신난바선으로 2정거장(도보 15~20분). 공연 종료 후 역 혼잡 — 난바 숙소가 편함.",
        "note_ja": "難波駅から阪神なんば線で2駅（徒歩15〜20分）。終演後の駅は混雑するので難波の宿が便利。",
        "url": "https://www.kyoceradome-osaka.jp/",
    },
    "도쿄돔 (Tokyo Dome)": {
        "name_ja": "東京ドーム",
        "address": "東京都文京区後楽1-3-61",
        "access_ko": "JR 스이도바시역 도보 3~5분 · 도쿄메트로 고라쿠엔역 도보 5분 · 도에이 스이도바시역 A2 출구",
        "access_ja": "JR水道橋駅から徒歩3〜5分・東京メトロ後楽園駅から徒歩5分・都営水道橋駅A2出口",
        "nearest_ko": "스이도바시·고라쿠엔",
        "nearest_ja": "水道橋・後楽園",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.tokyo-dome.co.jp/dome/",
    },
    "반테린 돔 나고야": {
        "name_ja": "バンテリンドーム ナゴヤ",
        "address": "名古屋市東区大幸南1-1-1",
        "access_ko": "지하철 메이조선 나고야돔마에야다역 1번 출구 도보 5분 · JR 오조네역 도보 15분",
        "access_ja": "地下鉄名城線 ナゴヤドーム前矢田駅1番出口から徒歩5分・JR大曽根駅から徒歩15分",
        "nearest_ko": "나고야돔마에야다",
        "nearest_ja": "ナゴヤドーム前矢田",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.nagoya-dome.co.jp/",
    },
    "아리아케 아레나": {
        "name_ja": "有明アリーナ",
        "address": "東京都江東区有明1-11-1",
        "access_ko": "유리카모메 신토요스역·아리아케테니스노모리역 도보 8분 · 린카이선 고쿠사이텐지조역 도보 17분",
        "access_ja": "ゆりかもめ 新豊洲駅・有明テニスの森駅から徒歩8分・りんかい線 国際展示場駅から徒歩17分",
        "nearest_ko": "신토요스·아리아케테니스노모리",
        "nearest_ja": "新豊洲・有明テニスの森",
        "note_ko": "",
        "note_ja": "",
        "url": "https://ariake-arena.tokyo/",
    },
    "GLION ARENA KOBE": {
        "name_ja": "GLION ARENA KOBE",
        "address": "神戸市中央区新港町2-1",
        "access_ko": "한큐·한신 고베산노미야역 도보 17~18분 · JR 산노미야역 도보 20분 · 포트라이너 포트터미널역 도보 13분",
        "access_ja": "阪急・阪神 神戸三宮駅から徒歩17〜18分・JR三ノ宮駅から徒歩20分・ポートライナー ポートターミナル駅から徒歩13分",
        "nearest_ko": "산노미야·포트터미널",
        "nearest_ja": "三宮・ポートターミナル",
        "note_ko": "산노미야역 앞 아리나 셔틀(약 5분, 성인 ¥230)과 포트루프가 편함. 주차장 없음.",
        "note_ja": "三宮駅前からアリーナシャトル（約5分・大人¥230）やポートループが便利。駐車場なし。",
        "url": "https://www.totteikobe.jp/",
    },
    "우메다 HEP FIVE B1F FIVELAB": {
        "name_ja": "梅田 HEP FIVE B1F FIVE LAB",
        "address": "大阪市北区角田町5-15 HEP FIVE B1F",
        "access_ko": "한큐 오사카우메다역 도보 3분 · JR 오사카역 도보 4분 · 미도스지선 우메다역 도보 5분",
        "access_ja": "阪急大阪梅田駅から徒歩3分・JR大阪駅から徒歩4分・御堂筋線梅田駅から徒歩5分",
        "nearest_ko": "오사카 우메다",
        "nearest_ja": "大阪梅田",
        "note_ko": "빨간 관람차 HEP FIVE 지하 1층.",
        "note_ja": "赤い観覧車のHEP FIVE 地下1階。",
        "url": "https://www.hepfive.jp/",
    },
    "난바CITY 본관 B1F POP UP NEXT": {
        "name_ja": "なんばCITY 本館B1F POP UP NEXT",
        "address": "大阪市中央区難波5-1-60 なんばCITY 本館B1F",
        "access_ko": "난카이 난바역 직결 · 미도스지선 난바역 도보 3~5분",
        "access_ja": "南海なんば駅直結・御堂筋線なんば駅から徒歩3〜5分",
        "nearest_ko": "난바",
        "nearest_ja": "なんば",
        "note_ko": "",
        "note_ja": "",
        "url": "https://nambacity.com/",
    },
    "우메다 스카이빌딩 공중정원 전망대": {
        "name_ja": "梅田スカイビル 空中庭園展望台",
        "address": "大阪市北区大淀中1-1-88 梅田スカイビル",
        "access_ko": "JR 오사카역 도보 7분 · 한큐 오사카우메다역·미도스지선 우메다역 도보 9분",
        "access_ja": "JR大阪駅から徒歩7分・阪急大阪梅田駅・御堂筋線梅田駅から徒歩9分",
        "nearest_ko": "오사카 우메다",
        "nearest_ja": "大阪梅田",
        "note_ko": "전망대 39F. 영업 9:30~22:30(최종 입장 22:00).",
        "note_ja": "展望台39F。営業9:30〜22:30（最終入場22:00）。",
        "url": "https://www.skybldg.co.jp/",
    },
    "시로구치 빌딩 1–2F (오사카 키타구)": {
        "name_ja": "シログチビル 1–2F",
        "address": "大阪市北区角田町2-15",
        "access_ko": "한큐 오사카우메다역 차야마치 출구 도보 5분 · 미도스지선 우메다역 도보 5분",
        "access_ja": "阪急大阪梅田駅 茶屋町口から徒歩5分・御堂筋線梅田駅から徒歩5分",
        "nearest_ko": "오사카 우메다",
        "nearest_ja": "大阪梅田",
        "note_ko": "입장은 계단 이용(휠체어·유아차는 스태프에게 문의).",
        "note_ja": "入場は階段を利用（車椅子・ベビーカーはスタッフへ相談）。",
        "url": "",
    },
    "시로구치 빌딩 1-2F (오사카 키타구)": {
        "name_ja": "シログチビル 1–2F",
        "address": "大阪市北区角田町2-15",
        "access_ko": "한큐 오사카우메다역 차야마치 출구 도보 5분 · 미도스지선 우메다역 도보 5분",
        "access_ja": "阪急大阪梅田駅 茶屋町口から徒歩5分・御堂筋線梅田駅から徒歩5分",
        "nearest_ko": "오사카 우메다",
        "nearest_ja": "大阪梅田",
        "note_ko": "입장은 계단 이용(휠체어·유아차는 스태프에게 문의).",
        "note_ja": "入場は階段を利用（車椅子・ベビーカーはスタッフへ相談）。",
        "url": "",
    },
    "난바 로프트 5F (난바 파크스)": {
        "name_ja": "なんばロフト（なんばパークス5F）",
        "address": "大阪市浪速区難波中2-10-70 なんばパークス 5F",
        "access_ko": "난카이 난바역 직결 · 미도스지선 난바역 도보 7분",
        "access_ja": "南海なんば駅直結・御堂筋線なんば駅から徒歩7分",
        "nearest_ko": "난바",
        "nearest_ja": "なんば",
        "note_ko": "영업 11:00~21:00.",
        "note_ja": "営業11:00〜21:00。",
        "url": "https://www.loft.co.jp/shop_list/detail.php?shop_id=47",
    },
    "타워레코드 카페 (오사카/이케부쿠로)": {
        "name_ja": "TOWER RECORDS CAFE（大阪・池袋）",
        "address": "",
        "access_ko": "",
        "access_ja": "",
        "nearest_ko": "",
        "nearest_ja": "",
        "note_ko": "지점별 개최 — 방문 전 공식 공지를 확인.",
        "note_ja": "店舗によって開催地が異なる—訪問前に公式告知を確認。",
        "url": "https://tower.jp/store/cafe",
    },
    "신사이바시 PARCO 6F": {
        "name_ja": "心斎橋PARCO 6F（THE GUEST cafe＆diner）",
        "address": "大阪市中央区心斎橋筋1-8-3 心斎橋PARCO 6F",
        "access_ko": "미도스지선 신사이바시역 4번 출구 직결",
        "access_ja": "御堂筋線心斎橋駅4番出口直結",
        "nearest_ko": "신사이바시",
        "nearest_ja": "心斎橋",
        "note_ko": "",
        "note_ja": "",
        "url": "https://shinsaibashi.parco.jp/",
    },
    "스위파라 우메다점 등 전국 10점": {
        "name_ja": "スイーツパラダイス 梅田店 ほか全国10店舗",
        "address": "大阪市北区角田町5-1 梅田楽天地ビル2F（梅田店）",
        "access_ko": "각 노선 우메다역 도보 약 7분 · 한큐 오사카우메다역 228m",
        "access_ja": "各線梅田駅から徒歩約7分・阪急大阪梅田駅228m",
        "nearest_ko": "오사카 우메다",
        "nearest_ja": "大阪梅田",
        "note_ko": "콜라보 예약은 전용 앱에서.",
        "note_ja": "コラボ予約は専用アプリから。",
        "url": "https://www.sweets-paradise.jp/shop/umeda/",
    },
    "DROP · FANJ twice · BEYOND": {
        "name_ja": "アメリカ村 DROP / FANJ twice / BEYOND",
        "address": "大阪市中央区西心斎橋2-18-9〜10（3会場とも徒歩1〜3分）",
        "access_ko": "욧츠바시역 5번 출구 도보 3분 (3개 회장 모두 도보권)",
        "access_ja": "四ツ橋駅5番出口から徒歩3分（3会場とも徒歩圏内）",
        "nearest_ko": "욧츠바시·신사이바시",
        "nearest_ja": "四ツ橋・心斎橋",
        "note_ko": "서킷 이벤트 — 회장 간 이동이 있으니 팔찌 교환 장소를 먼저 확인.",
        "note_ja": "サーキット形式—会場移動があるのでリストバンド交換場所を先に確認。",
        "url": "https://www.clubdrop.jp/",
    },
    "난바 마루이 1F": {
        "name_ja": "なんばマルイ 1F",
        "address": "大阪市中央区難波3-8-9 なんばマルイ 1F",
        "access_ko": "미도스지선 난바역 1번 출구 도보 1분 · 난카이 난바역 도보 2~4분",
        "access_ja": "御堂筋線なんば駅1番出口から徒歩1分・南海なんば駅から徒歩2〜4分",
        "nearest_ko": "난바",
        "nearest_ja": "なんば",
        "note_ko": "",
        "note_ja": "",
        "url": "",
    },
    "일본 무도관": {
        "name_ja": "日本武道館",
        "address": "東京都千代田区北の丸公園2-3",
        "access_ko": "도쿄메트로 도자이선·한조몬선·도에이 신주쿠선 구단시타역 2번 출구 도보 5분",
        "access_ja": "東京メトロ東西線・半蔵門線・都営新宿線 九段下駅2番出口から徒歩5分",
        "nearest_ko": "구단시타",
        "nearest_ja": "九段下",
        "note_ko": "주차장 없음.",
        "note_ja": "駐車場なし。",
        "url": "https://www.nipponbudokan.or.jp/",
    },
    "그랜드 큐브 오사카": {
        "name_ja": "グランキューブ大阪（大阪国際会議場）",
        "address": "大阪市北区中之島5-3-51",
        "access_ko": "게이한 나카노시마선 나카노시마역 2번 출구 바로 · JR 오사카역에서 셔틀버스 약 15분",
        "access_ja": "京阪中之島線 中之島駅2番出口すぐ・JR大阪駅からシャトルバス約15分",
        "nearest_ko": "나카노시마",
        "nearest_ja": "中之島",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.gco.co.jp/",
    },
    "요요기 국립경기장 제1체육관": {
        "name_ja": "国立代々木競技場 第一体育館",
        "address": "東京都渋谷区神南2-1-1",
        "access_ko": "JR 하라주쿠역 도보 5분 · 도쿄메트로 메이지진구마에역 도보 5분 · 시부야역 도보 15분",
        "access_ja": "JR原宿駅から徒歩5分・東京メトロ明治神宮前駅から徒歩5分・渋谷駅から徒歩15分",
        "nearest_ko": "하라주쿠·메이지진구마에",
        "nearest_ja": "原宿・明治神宮前",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.jpnsport.go.jp/yoyogi/",
    },
    "요요기 제1체육관": {
        "name_ja": "国立代々木競技場 第一体育館",
        "address": "東京都渋谷区神南2-1-1",
        "access_ko": "JR 하라주쿠역 도보 5분 · 도쿄메트로 메이지진구마에역 도보 5분 · 시부야역 도보 15분",
        "access_ja": "JR原宿駅から徒歩5分・東京メトロ明治神宮前駅から徒歩5分・渋谷駅から徒歩15分",
        "nearest_ko": "하라주쿠·메이지진구마에",
        "nearest_ja": "原宿・明治神宮前",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.jpnsport.go.jp/yoyogi/",
    },
    "요요기 국립경기장": {
        "name_ja": "国立代々木競技場 第一体育館",
        "address": "東京都渋谷区神南2-1-1",
        "access_ko": "JR 하라주쿠역 도보 5분 · 도쿄메트로 메이지진구마에역 도보 5분 · 시부야역 도보 15분",
        "access_ja": "JR原宿駅から徒歩5分・東京メトロ明治神宮前駅から徒歩5分・渋谷駅から徒歩15分",
        "nearest_ko": "하라주쿠·메이지진구마에",
        "nearest_ja": "原宿・明治神宮前",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.jpnsport.go.jp/yoyogi/",
    },
    "요코하마 아레나": {
        "name_ja": "横浜アリーナ",
        "address": "横浜市港北区新横浜3-10",
        "access_ko": "신요코하마역 7·8번 출구 도보 4분 · JR 신요코하마역 북쪽 출구 도보 5분",
        "access_ja": "新横浜駅7・8番出口から徒歩4分・JR新横浜駅 北口から徒歩5分",
        "nearest_ko": "신요코하마",
        "nearest_ja": "新横浜",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.yokohama-arena.co.jp/",
    },
    "카나데비아 홀": {
        "name_ja": "Kanadevia Hall（東京ドームシティ）",
        "address": "東京都文京区後楽1-3-61 ミーツポート 1F",
        "access_ko": "JR 스이도바시역 동쪽 출구 도보 3~5분 · 도쿄메트로 고라쿠엔역 도보 5분",
        "access_ja": "JR水道橋駅 東口から徒歩3〜5分・東京メトロ後楽園駅から徒歩5分",
        "nearest_ko": "스이도바시·고라쿠엔",
        "nearest_ja": "水道橋・後楽園",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.tokyo-dome.co.jp/tdc-hall/",
    },
    "JANUS · MUSE · SOMA · CLAPPER": {
        "name_ja": "心斎橋JANUS / OSAKA MUSE / THE LIVE HOUSE soma / 心斎橋CLAPPER",
        "address": "大阪市中央区東心斎橋・心斎橋筋（4会場）",
        "access_ko": "나가호리바시역·신사이바시역 도보 3~8분 (4개 회장 모두 도보권)",
        "access_ja": "長堀橋駅・心斎橋駅から徒歩3〜8分（4会場とも徒歩圏内）",
        "nearest_ko": "나가호리바시·신사이바시",
        "nearest_ja": "長堀橋・心斎橋",
        "note_ko": "서킷 이벤트 — 리스트밴드 교환은 OSAKA MUSE가 있는 뮤즈389 빌딩 앞에서.",
        "note_ja": "サーキット形式—リストバンド交換はOSAKA MUSEのミューズ389ビル前で。",
        "url": "https://janusosaka.com/",
    },
    "LUCUA SOUTH 11F SUKI PLACE": {
        "name_ja": "ルクア サウス 11F SUKI PLACE",
        "address": "大阪市北区梅田3-1-1 ルクア サウス 11F",
        "access_ko": "JR 오사카역 직결 도보 1분 · 미도스지선 우메다역 도보 2분",
        "access_ja": "JR大阪駅直結 徒歩1分・御堂筋線梅田駅から徒歩2分",
        "nearest_ko": "오사카 우메다",
        "nearest_ja": "大阪梅田",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.lucua.jp/",
    },
    "미즈호 PayPay 돔 후쿠오카": {
        "name_ja": "みずほPayPayドーム福岡",
        "address": "福岡市中央区地行浜2-2-2",
        "access_ko": "후쿠오카시 지하철 도진마치역 3번 출구 도보 15분",
        "access_ja": "福岡市地下鉄 唐人町駅3番出口から徒歩15分",
        "nearest_ko": "도진마치",
        "nearest_ja": "唐人町",
        "note_ko": "콘서트 당일 텐진·하카타 버스터미널에서 직행 임시버스 운행.",
        "note_ja": "コンサート開催日は天神・博多バスターミナルから直行臨時バスを運行。",
        "url": "https://www.softbankhawks.co.jp/stadium/",
    },
    "마쿠하리 이벤트홀": {
        "name_ja": "幕張メッセ イベントホール",
        "address": "千葉市美浜区中瀬2-1 幕張メッセ",
        "access_ko": "JR 게이요선 가이힌마쿠하리역 도보 약 5분",
        "access_ja": "JR京葉線 海浜幕張駅から徒歩約5分",
        "nearest_ko": "가이힌마쿠하리",
        "nearest_ja": "海浜幕張",
        "note_ko": "",
        "note_ja": "",
        "url": "https://www.m-messe.co.jp/",
    },
    "오사카조 홀": {
        "name_ja": "大阪城ホール",
        "address": "大阪市中央区大阪城3-1",
        "access_ko": "JR 오사카조코엔역 도보 5분 · 나가호리쓰루미료쿠치선 오사카비즈니스파크역 도보 5분",
        "access_ja": "JR大阪城公園駅から徒歩5分・長堀鶴見緑地線 大阪ビジネスパーク駅から徒歩5分",
        "nearest_ko": "오사카조코엔·오사카비즈니스파크",
        "nearest_ja": "大阪城公園・大阪ビジネスパーク",
        "note_ko": "주차장 없음.",
        "note_ja": "駐車場なし。",
        "url": "https://www.osaka-johall.com/",
    },
}


def venue_info(venue: str):
    """회장 이름 → VENUE_MASTER 항목(없으면 None)."""
    if not venue:
        return None
    v = str(venue).strip()
    if v in VENUE_MASTER:
        return VENUE_MASTER[v]
    for key in sorted(VENUE_MASTER, key=len, reverse=True):
        if v.startswith(key) or key in v:
            return VENUE_MASTER[key]
    return None


# --------------------------------------------------------------------------- Google Maps
# 회장(venue) → Google Maps 검색 링크. 마스터에 주소(address)가 있으면 「주소 + 회장명」,
# 없으면 「회장명 + 지역」으로 검색 질의를 만든다. 온라인·미정·복수 회장·비공개 등
# 지도로 열 수 없는 표기는 링크를 만들지 않는다(엉뚱한 지도 링크 금지).
_VENUE_MAP_SKIP = re.compile(
    r"(미확인|미정|추후|발표|온라인|オンライン|配信|某所|付近|참가자|参加者|会場詳細|비공개|非公開"
    r"|ほか| 등 |복수|여러\s*곳| · |\s외$|\s外$)")
_REGION_MAP_HINT = {"osaka": "大阪", "kobe": "兵庫", "tokyo": "東京"}
_VENUE_ADDRESS_LIKE = re.compile(r"(都|道|府|県).*(市|区|町|村)")
# 회장 이름에 이미 지역 단서가 있으면 이벤트 분류(region)보다 그것을 우선한다.
_AREA_HINTS = (
    (re.compile(r"(原宿|秋葉原|渋谷|新宿|池袋|東京|横浜|新横浜|品川|上野|下北沢|有明|水道橋|後楽園|九段下|お台場)"), "東京"),
    (re.compile(r"(神戸|三ノ宮|三宮|尼崎|新長田)"), "兵庫"),
    (re.compile(r"(名古屋|ナゴヤ|今池|大須|金山)"), "名古屋"),
    (re.compile(r"(福岡|博多|天神|唐人町)"), "福岡"),
    (re.compile(r"(大阪|心斎橋|梅田|難波|なんば|堺筋|堺東|阿倍野|十三|江坂|長堀|堀江|日本橋|天王寺|住之江|淡路町)"), "大阪"),
)
MAP_SEARCH_ENDPOINT = "https://www.google.com/maps/search/?api=1&query="


def _venue_area_hint(venue: str, region: str = "") -> str:
    """회장 이름에 보이는 지역명 → 없으면 이벤트 region 기준 지역명."""
    for rx, hint in _AREA_HINTS:
        if rx.search(venue):
            return hint
    reg = str(region or "").strip().lower()
    return _REGION_MAP_HINT.get(reg, "日本")


def venue_map_query(venue: str, region: str = "") -> str:
    """회장 문자열 → Google Maps 검색 질의. 지도로 열 수 없으면 빈 문자열."""
    v = str(venue or "").strip()
    if not v or _VENUE_MAP_SKIP.search(v):
        return ""
    vinfo = venue_info(v)
    if vinfo:
        address = (vinfo.get("address") or "").strip()
        if not address:
            return ""  # 마스터에 있지만 주소 미확인(복수 지점 등) → 생략
        name = (vinfo.get("name_ja") or v).strip()
        return ("%s %s" % (address, name)).strip()
    if _VENUE_ADDRESS_LIKE.search(v):
        return v  # 회장 문자열 자체가 주소
    hint = _venue_area_hint(v, region)
    if hint in v:
        return v
    return ("%s %s" % (v, hint)).strip()


def venue_map_url(venue: str, region: str = "") -> str:
    """회장 → Google Maps 검색 URL(공식 map_url 이 있으면 그것). 없으면 빈 문자열."""
    v = str(venue or "").strip()
    if not v or _VENUE_MAP_SKIP.search(v):
        return ""
    vinfo = venue_info(v)
    if vinfo and str(vinfo.get("map_url") or "").startswith("https://"):
        return vinfo["map_url"]
    q = venue_map_query(v, region)
    if not q:
        return ""
    return MAP_SEARCH_ENDPOINT + quote(q, safe="")


MAP_LABEL_KO = "📍 지도"
MAP_LABEL_JA = "🗺️ Googleマップ"

# 미니앱은 고유 링크 100개 상한이 있어 Google Maps 칩을 핵심 회장 7곳만 싣는다
# (기존 미니앱 카드에 들어 있던 회장과 동일한 목록).
MINI_MAP_VENUE_KEYS = {
    "아메리카무라 BEYOND", "아메리카무라 DROP", "Zepp Namba (OSAKA)",
    "아메리카무라 FANJ twice", "교세라돔 오사카",
}


def _mini_map_allowed(venue) -> bool:
    v = str(venue or "").strip()
    if v in MINI_MAP_VENUE_KEYS:
        return True
    info = venue_info(v)
    if info:
        for k, val in VENUE_MASTER.items():
            if val is info:
                return k in MINI_MAP_VENUE_KEYS
    return False


def venue_map_chip(venue: str, region: str = "", cls: str = "", mini: bool = False) -> str:
    """Google Maps 로 열기 미니 칩. 지도로 열 수 없는 회장이면 빈 문자열."""
    if mini and not _mini_map_allowed(venue):
        return ""
    url = venue_map_url(venue, region)
    if not url:
        return ""
    return ('<a class="venue-map-link%s" href="%s" target="_blank" rel="noopener noreferrer">'
            '<span data-ko="%s" data-ja="%s">%s</span></a>'
            % ((" " + cls) if cls else "", esc(url), MAP_LABEL_KO, MAP_LABEL_JA, MAP_LABEL_KO))



class SourceError(RuntimeError):
    """빈방 원본(시트/iCal)을 믿을 수 없을 때. 시트·파일을 건드리지 않고 멈춘다."""


def scrub(text) -> str:
    """로그에 URL·토큰이 새지 않게 지운다."""
    s = str(text or "")
    s = re.sub(r"https?://\S+", "<url>", s)
    return s[:300]


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# --------------------------------------------------------------------------- 언어 표시 레이어 (KO ↔ JA)
EVENT_I18N_PATH = os.path.join(BASE, "data", "idol_events_i18n.json")
_EVENT_I18N = None

# sync 스크립트가 생성하는 한국어 문구의 일본어 표시(JA 모드). 자동 수집 데이터의 일본어 원문은 그대로 JA.
GEN_JA = {
    "자동 수집 · 최신 정보는 공식 페이지에서 확인": "自動収集・最新情報は公式ページで確認",
    "공식 스케줄 확인": "公式スケジュール確認",
    "전국 아이돌 일정 포털 자동 수집": "全国アイドル日程ポータル自動収集",
    "공식 스케줄 자동 수집": "公式スケジュール自動収集",
    "지하아이돌": "地下アイドル", "일본 아이돌": "日本アイドル", "오시카츠": "推し活", "K-POP": "K-POP",
    "아메무라": "アメ村", "우메다": "梅田", "기타호리에": "北堀江", "신사이바시": "신사이바시",
    "난바": "難波", "오사카": "大阪", "고베": "神戸", "도쿄": "東京", "도쿄권": "東京圏",
    "요코하마": "横浜", "나고야": "名古屋", "후쿠오카": "福岡", "오사카·도쿄": "大阪・東京",
    "우메다·신주쿠": "梅田・新宿", "교토": "京都", "사이타마": "埼玉", "지바": "千葉",
    "회장 미확인": "会場未確認", "공식 페이지": "公式ページ", "티켓": "チケット",
    "공식 일정 확인": "公式スケジュール確認", "시간 미확인": "時間未確認", "팀 정보": "チーム情報",
    "지하": "地下", "메이저": "メジャー", "남성": "男性", "여성": "女性", "혼성": "混成",
    "추천 숙소 · 이동 포인트": "おすすめ宿・アクセス",
}
_GEN_JA_KEYS = sorted(GEN_JA, key=len, reverse=True)


def load_event_i18n() -> dict:
    """data/idol_events_i18n.json — 수동 일정 KO→JA 표시 번역표."""
    global _EVENT_I18N
    if _EVENT_I18N is None:
        try:
            doc = load_json(EVENT_I18N_PATH)
        except Exception:  # noqa: BLE001 - 번역표가 없어도 페이지는 생성
            doc = {}
        _EVENT_I18N = doc if isinstance(doc, dict) else {}
    return _EVENT_I18N


def _gen_ja(text: str) -> str:
    """생성 한국어 문구를 JA 표시로 바꾼다(부분 치환 포함)."""
    s = "" if text is None else str(text)
    if not s:
        return ""
    if s in GEN_JA:
        return GEN_JA[s]
    out = s
    for k in _GEN_JA_KEYS:
        if k in out:
            out = out.replace(k, GEN_JA[k])
    if "자동 수집" in s or "일정 포털" in s:
        out = out.replace("(", "（").replace(")", "）").replace(" （", "（")
    return out


_HG_INIT = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_HG_VOW = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_HG_KANA_INIT = ["カ", "ッカ", "ナ", "タ", "ッタ", "ラ", "マ", "パ", "ッパ", "サ", "ッサ", "", "チャ", "ッチャ", "チャ", "カ", "タ", "パ", "ハ"]
_HG_KANA_VOW = ["ア", "エ", "ヤ", "イェ", "オ", "エ", "ヨ", "イェ", "オ", "ワ", "ウェ", "ウェ", "ヨ", "ウ", "ウォ", "ウェ", "ウィ", "ユ", "ウ", "ウィ", "イ"]
# カ行/タ行/ハ行は母音別に字形を変える
_HG_ROW = {
    "カ": ["カ", "キ", "ク", "ケ", "コ", "キャ", "キュ", "キョ"],
    "タ": ["タ", "チ", "ツ", "テ", "ト", "チャ", "チュ", "チョ"],
    "ハ": ["ハ", "ヒ", "フ", "ヘ", "ホ", "ヒャ", "ヒュ", "ヒョ"],
    "ナ": ["ナ", "ニ", "ヌ", "ネ", "ノ", "ニャ", "ニュ", "ニョ"],
    "マ": ["マ", "ミ", "ム", "メ", "モ", "ミャ", "ミュ", "ミョ"],
    "ラ": ["ラ", "リ", "ル", "レ", "ロ", "リャ", "リュ", "リョ"],
    "サ": ["サ", "シ", "ス", "セ", "ソ", "シャ", "シュ", "ショ"],
    "ア": ["ア", "イ", "ウ", "エ", "オ", "ヤ", "ユ", "ヨ"],
}
_HG_VOW_IDX = {"ㅏ": 0, "ㅓ": 0, "ㅗ": 0, "ㅐ": 1, "ㅔ": 1, "ㅣ": 1, "ㅚ": 1, "ㅟ": 1, "ㅡ": 2,
               "ㅜ": 2, "ㅘ": 3, "ㅝ": 3, "ㅚ2": 3, "ㅙ": 3, "ㅞ": 3, "ㅢ": 1,
               "ㅑ": 5, "ㅕ": 5, "ㅛ": 5, "ㅠ": 6, "ㅒ": 5, "ㅖ": 5}
_HG_VOW_SPECIAL = {"ㅘ": "ワ", "ㅙ": "ウェ", "ㅚ": "ウェ", "ㅝ": "ウォ", "ㅞ": "ウェ", "ㅟ": "ウィ", "ㅢ": "イ", "ㅒ": "イェ", "ㅖ": "イェ"}
_HG_FINAL = {1: "ク", 2: "ク", 3: "ク", 4: "ン", 5: "ン", 6: "ン", 7: "ン", 8: "ル", 9: "ル", 10: "ル", 11: "ル",
             12: "ル", 13: "ル", 14: "ル", 15: "ル", 16: "ム", 17: "プ", 18: "プ", 19: "ツ", 20: "ツ", 21: "ン", 22: "ツ",
             23: "ツ", 24: "ツ", 25: "ツ", 26: "ツ", 27: "ツ"}


def _hangul_syllable_to_kana(ch: str) -> str:
    code = ord(ch) - 0xAC00
    if code < 0 or code >= 11172:
        return ch
    ini = code // 588
    vow = (code % 588) // 28
    fin = code % 28
    ini_ch = _HG_INIT[ini]
    vow_ch = _HG_VOW[vow]
    special = _HG_VOW_SPECIAL.get(vow_ch)
    if special and ini_ch in ("ㅇ", "ㄱ", "ㅋ", "ㄷ", "ㅌ", "ㅂ", "ㅍ", "ㅎ"):
        if ini_ch == "ㅇ":
            base = special
        elif ini_ch in ("ㄱ", "ㅋ"):
            base = {"ワ": "クヮ", "ウェ": "クェ", "ウィ": "クィ", "ウォ": "クォ"}.get(special, special)
        elif ini_ch in ("ㄷ", "ㅌ"):
            base = special
        elif ini_ch in ("ㅂ", "ㅍ"):
            base = {"ワ": "パ", "ウェ": "ペ", "ウィ": "ピ", "ウォ": "ポ"}.get(special, special)
        else:
            base = special
        return base + _HG_FINAL.get(fin, "")
    if ini_ch == "ㅇ":
        base = _HG_KANA_VOW[vow]
        if fin:
            base += _HG_FINAL.get(fin, "")
        return base
    # ㄲ/ㄸ/ㅃ/ㅆ/ㅉ → ッ + 기본
    doubled = ini_ch in ("ㄲ", "ㄸ", "ㅃ", "ㅆ", "ㅉ")
    plain = {"ㄲ": "ㄱ", "ㄸ": "ㄷ", "ㅃ": "ㅂ", "ㅆ": "ㅅ", "ㅉ": "ㅈ"}.get(ini_ch, ini_ch)
    row = {"ㄱ": "カ", "ㅋ": "カ", "ㄴ": "ナ", "ㄷ": "タ", "ㅌ": "タ", "ㄹ": "ラ", "ㅁ": "マ", "ㅂ": "ハ", "ㅍ": "ハ",
           "ㅅ": "サ", "ㅈ": "タ", "ㅊ": "タ", "ㅎ": "ハ"}.get(plain, "ア")
    idx = _HG_VOW_IDX.get(vow_ch, 0)
    if plain in ("ㅈ", "ㅊ"):
        jmap = {"ㅏ": "チャ", "ㅐ": "チェ", "ㅑ": "チャ", "ㅓ": "チョ", "ㅔ": "チェ", "ㅕ": "チョ",
                "ㅗ": "チョ", "ㅛ": "チョ", "ㅜ": "チュ", "ㅠ": "チュ", "ㅡ": "チュ", "ㅣ": "チ", "ㅢ": "チ",
                "ㅘ": "チャ", "ㅝ": "チョ", "ㅟ": "チ", "ㅚ": "チェ", "ㅙ": "チェ", "ㅞ": "チェ", "ㅒ": "チェ", "ㅖ": "チェ"}
        base = jmap.get(vow_ch, "チャ")
        if vow_ch in ("ㅘ", "ㅝ"):
            base = ("チャ" if vow_ch == "ㅘ" else "チョ")
        return ("ッ" if doubled else "") + base + _HG_FINAL.get(fin, "")
    syl = _HG_ROW[row][min(idx, 7)]
    if doubled:
        syl = "ッ" + syl
    # カ行 ㅔ/ㅐ → ケ, ハ行 ㅔ/ㅐ → ヘ
    if vow_ch in ("ㅐ", "ㅔ"):
        syl = {"カ": "ケ", "タ": "テ", "ハ": "ヘ", "ナ": "ネ", "マ": "メ", "ラ": "レ", "サ": "セ", "ア": "エ"}.get(row, syl)
    if fin:
        syl += _HG_FINAL.get(fin, "")
    return syl


_HANGUL_PHRASE = {"진짜": "チンチャ"}


def hangul_to_kana(text: str) -> str:
    """한글 음절(일본어 원문에 섞인 예외 표기)을 가타카나 발음으로 옮긴다."""
    t = str(text or "")
    for ko, ja in _HANGUL_PHRASE.items():
        if ko in t:
            t = t.replace(ko, ja)
    return "".join(_hangul_syllable_to_kana(ch) if 0xAC00 <= ord(ch) <= 0xD7A3 else ch for ch in t)


def _pair(value, field=None, ja=None):
    """표시 문자열 → (KO 표시, JA 표시).

    - 원문이 일본어(자동 수집 데이터)면: KO는 한국어 음역, JA는 원문 그대로.
    - 원문이 한국어(수동 일정)면: JA는 번역표 값, KO는 원문(일본어 토큰만 음역).
    - 자동 수집 원문 제목 자체에 한글이 섞인 예외(예: 'なんキニ！ 진짜開心アジアツアー')는
      원본 데이터를 건드리지 않고 JA 표시 레이어에서만 가나로 옮긴다.
    """
    v = "" if value is None else str(value)
    if not v.strip():
        return "", ""
    j = ("" if ja is None else str(ja)).strip()
    if not j and field:
        j = (load_event_i18n().get(field) or {}).get(v.strip(), "")
    if not j:
        j = _gen_ja(v) if has_ko(v) else v
    if has_ko(j):
        j = hangul_to_kana(j)
    ko = ja_to_ko(v)
    return ko, j


def _search_text(ev: dict) -> str:
    """카드 data-search 값: 원본 검색어 + 일본어 부분의 한국어 음역(둘 다 매칭)."""
    base = str(ev.get("search") or "")
    if not base or not has_ja(base):
        return base
    extra = ja_to_ko(base)
    return base if extra == base else "%s %s" % (base, extra.lower())


def _pair_attrs(ko: str, ja: str) -> str:
    """data-ko/data-ja 속성 문자열 (이미 esc 된 값을 받는다)."""
    return 'data-ko="%s" data-ja="%s"' % (ko, ja)


def _html_attrs(ko_html: str, ja_html: str) -> str:
    return 'data-ko-html="%s" data-ja-html="%s"' % (esc(ko_html), esc(ja_html))


# --------------------------------------------------------------------------- rooms

def load_rooms(cfg: dict) -> list:
    """config/nook_listings.json → 내부 계산용 방 목록.

    공개 config 에는 호실 번호가 없다. 비공개 ics 시트의 calendar 열쇠(호실 번호)는
    ics 시트 URL 안의 공개 리스팅 ID로 load_blocked_ics 에서 찾는다. 출력에는 내보내지 않는다.
    """
    rooms = []
    seen = set()
    for r in cfg.get("rooms") or []:
        slug = r["slug"]
        if slug in seen:
            raise SourceError("duplicate room slug %r" % slug)
        seen.add(slug)
        extras = []
        for extra in r.get("extra_listings") or []:
            url = extra.get("rooms_url")
            if not url:
                raise SourceError("extra listing url missing for room %r" % slug)
            extras.append({
                "calendar": extra.get("calendar"),
                "listing_id": str(extra.get("listing_id") or _listing_id_from_url(url)),
                "url": url,
            })
        label = r["label"]
        rooms.append({
            "slug": slug,
            "label": label,
            "short": label.split(" · ")[0],
            "url": r["rooms_url"],
            "calendar": r.get("room"),
            "listing_id": str(r.get("listing_id") or _listing_id_from_url(r.get("rooms_url"))),
            "extras": extras,
        })
    if not rooms:
        raise SourceError("no rooms in config/nook_listings.json")
    return rooms


def _listing_id_from_url(url: str) -> str:
    m = re.search(r"/rooms/(\d+)", str(url or ""))
    return m.group(1) if m else ""


def public_room(room: dict) -> dict:
    return {"slug": room["slug"], "label": room["label"], "short": room["short"], "url": room["url"]}


# --------------------------------------------------------------------------- stay

def resolve_stay(ev: dict, today: datetime.date):
    """(checkin, checkout, nights, ended) 를 돌려준다.

    stay.mode == 'rolling' (장기 팝업, 1박 연동) 은 당일을 기준으로 체크인을 굴린다.
    일정이 끝난 뒤에는 마지막 날 1박으로 고정한다.
    """
    st = ev.get("stay") or {}
    start = datetime.date.fromisoformat(ev["start"])
    end = datetime.date.fromisoformat(ev["end"])
    if st.get("mode") == "rolling":
        ci = max(today, start)
        if ci > end:
            return end, end + datetime.timedelta(days=1), 1, True
        return ci, ci + datetime.timedelta(days=1), 1, False
    ci = datetime.date.fromisoformat(st["checkin"])
    co = datetime.date.fromisoformat(st["checkout"])
    nights = int(st.get("nights") or (co - ci).days)
    if nights <= 0 or (co - ci).days != nights:
        raise SourceError("stay dates inconsistent for event %r" % ev.get("id"))
    return ci, co, nights, end < today


def nights_of(ci: datetime.date, co: datetime.date):
    return [ci + datetime.timedelta(days=i) for i in range((co - ci).days)]


# --------------------------------------------------------------------------- availability: ics

def _expand_spans(spans, lo: datetime.date, hi: datetime.date) -> set:
    """(start, end_exclusive) 목록을 [lo, hi] 안의 날짜 집합으로 펼친다."""
    out = set()
    last = hi + datetime.timedelta(days=1)
    for s, e in spans:
        a = max(s, lo)
        b = min(e, last)
        d = a
        while d < b:
            out.add(d)
            d += datetime.timedelta(days=1)
    return out


def load_blocked_ics(rooms: list, lo: datetime.date, hi: datetime.date) -> dict:
    """비공개 ics 시트 → 리스팅 iCal → 일자별 '예약 불가' 집합. {calendar_name: set(date)}."""
    sa_raw = (os.environ.get("GOOGLE_SA_JSON") or "").strip()
    if not sa_raw:
        raise SourceError("GOOGLE_SA_JSON is empty")
    try:
        sa_info = json.loads(sa_raw)
    except Exception:
        raise SourceError("GOOGLE_SA_JSON is not valid JSON")

    import sync_blog_calendar as nook  # 같은 scripts/ 폴더. cryptography 는 ics 모드에서만 필요.

    cfg = load_json(CONFIG_PATH)
    ics_sheet_id = (os.environ.get("ICS_SHEET_ID") or cfg.get("ics_sheet_id") or "").strip()
    ics_tab = cfg.get("ics_tab", "ics")
    if not ics_sheet_id:
        raise SourceError("ICS_SHEET_ID is empty")
    try:
        token = nook.get_token(sa_info, nook.SCOPE)
        ics_map = nook.load_ics_map(token, ics_sheet_id, ics_tab)
    except Exception as exc:
        raise SourceError("ics config read: %s" % type(exc).__name__)
    if not ics_map:
        raise SourceError("ics sheet has no rows")

    blocked = {}
    empties = []
    for room in rooms:
        base_cal = nook.resolve_calendar_name(ics_map, room.get("calendar"), room.get("listing_id"))
        if not ics_map.get(base_cal):
            raise SourceError("ics url missing for listing %s" % (room.get("listing_id") or base_cal))
        room["calendar"] = base_cal
        cals = [base_cal]
        for extra in room["extras"]:
            extra_cal = nook.resolve_calendar_name(ics_map, extra.get("calendar"), extra.get("listing_id"))
            if not ics_map.get(extra_cal):
                raise SourceError("ics url missing for listing %s" % (extra.get("listing_id") or extra_cal))
            extra["calendar"] = extra_cal
            cals.append(extra_cal)
        for cal in cals:
            url = ics_map.get(cal)
            if not url:
                raise SourceError("ics url missing for calendar %r" % cal)
            try:
                raw = nook.fetch_ics(url)
                spans = nook.parse_ics(raw)
            except Exception as exc:
                raise SourceError("ics fetch/parse failed %r: %s" % (cal, type(exc).__name__))
            if not spans:
                # 빈 캘린더는 정상일 수 있지만 장애로 비었을 수도 있다. 두 번 확인한 뒤에만 받아들인다.
                try:
                    again = nook.fetch_ics(url)
                    if nook.parse_ics(again):
                        raise SourceError("empty iCal changed between confirmations")
                except SourceError:
                    raise
                except Exception as exc:
                    raise SourceError("empty iCal confirmation failed %r: %s" % (cal, type(exc).__name__))
                empties.append(cal)
            blocked[cal] = _expand_spans(spans, lo, hi)
    return {"blocked": blocked, "empties": empties}


def free_rooms_ics(rooms: list, blocked: dict, ci, co, adults: int):
    """기본 리스팅이 모든 밤 비어 있으면 기본 링크, 아니면 보조 리스팅(예: 같은 방 두 번째 리스팅)으로."""
    nights = nights_of(ci, co)
    out = []
    for room in rooms:
        base = blocked[room["calendar"]]
        if all(n not in base for n in nights):
            out.append(_free_entry(room, room["url"], ci, co, adults))
            continue
        for extra in room["extras"]:
            if all(n not in blocked[extra["calendar"]] for n in nights):
                out.append(_free_entry(room, extra["url"], ci, co, adults))
                break
    return out


# --------------------------------------------------------------------------- availability: sheet csv

SHEET_CSV_URL = "https://docs.google.com/spreadsheets/d/%s/gviz/tq?tqx=out:csv&gid=0"


def load_sheet_codes(cfg: dict) -> dict:
    """공개 시트 'Nook 예약가능일' CSV → {slug: {date_iso: code}} (0 가능 / 1 불가 / 2 보조 리스팅만 가능)."""
    url = SHEET_CSV_URL % cfg["sheet_id"]
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode("utf-8", "replace")
    except Exception as exc:
        raise SourceError("sheet csv fetch failed: %s" % type(exc).__name__)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or [c.strip().lower() for c in rows[0][:3]] != ["room", "date", "blocked"]:
        raise SourceError("unexpected sheet csv header")
    codes = {}
    for row in rows[1:]:
        if len(row) < 3:
            continue
        slug, day, val = row[0].strip(), row[1].strip(), row[2].strip()
        if not slug or not day:
            continue
        try:
            code = int(float(val))
        except ValueError:
            raise SourceError("bad blocked code in sheet csv")
        codes.setdefault(slug, {})[day] = code
    if not codes:
        raise SourceError("sheet csv is empty")
    return codes


def free_rooms_csv(rooms: list, codes: dict, ci, co, adults: int):
    """시트 코드 기준. 창 밖(어느 방이든 값이 없음)이면 None(=unknown).

    코드에는 '기본 리스팅이 막혔는지'만 있고 보조 리스팅의 그날 상태는 없다.
    그래서 한 숙박의 모든 밤이 0(기본 가능)일 때 기본 링크, 모든 밤이 2일 때만 보조 링크로 본다.
    """
    nights = [n.isoformat() for n in nights_of(ci, co)]
    out = []
    for room in rooms:
        table = codes.get(room["slug"]) or {}
        vals = [table.get(n) for n in nights]
        if any(v is None for v in vals):
            return None
        if all(v == 0 for v in vals):
            out.append(_free_entry(room, room["url"], ci, co, adults))
        elif room["extras"] and all(v == 2 for v in vals):
            out.append(_free_entry(room, room["extras"][0]["url"], ci, co, adults))
    return out


# --------------------------------------------------------------------------- urls

def room_booking_url(base_url: str, ci, co, adults: int) -> str:
    return "%s?check_in=%s&check_out=%s&adults=%d" % (base_url, ci.isoformat(), co.isoformat(), adults)


def search_url(query: str, ci, co, adults: int) -> str:
    return "https://www.airbnb.co.kr/s/%s/homes?checkin=%s&checkout=%s&adults=%d" % (
        quote(query), ci.isoformat(), co.isoformat(), adults)


def _free_entry(room: dict, base_url: str, ci, co, adults: int) -> dict:
    return {
        "slug": room["slug"],
        "label": room["label"],
        "short": room["short"],
        "bookingUrl": room_booking_url(base_url, ci, co, adults),
    }


# --------------------------------------------------------------------------- compute

def build_availability(events: list, rooms: list, source: str, avail, today: datetime.date) -> list:
    """공연별 빈방 상태. status: open | full | unknown | ended | na(난바 연계 아님)."""
    out = []
    for ev in events:
        ci, co, nights, ended = resolve_stay(ev, today)
        adults = int((ev.get("stay") or {}).get("adults") or 2)
        rec = {"id": ev["id"], "stay": {"checkin": ci.isoformat(), "checkout": co.isoformat(), "nights": nights}}
        eligible = bool(ev.get("nook")) and ev.get("region") == "osaka"
        if not eligible:
            rec["status"] = "na"
        elif ended:
            rec["status"] = "ended"
        else:
            if source == "ics":
                free = free_rooms_ics(rooms, avail["blocked"], ci, co, adults)
            else:
                free = free_rooms_csv(rooms, avail["codes"], ci, co, adults)
            if free is None:
                rec["status"] = "unknown"
            elif free:
                rec["status"] = "open"
            else:
                rec["status"] = "full"
            if free is not None:
                rec["freeCount"] = len(free)
                rec["freeRooms"] = free
                rec["bookingUrl"] = free[0]["bookingUrl"] if free else None
        rec["nearbySearchUrl"] = search_url(ev.get("searchQuery") or ev["venue"], ci, co, adults)
        out.append(rec)
    return out


def build_availability_preserved(events: list, rooms: list, today: datetime.date, prev_doc: dict) -> list:
    """빈방 재계산 없이 직전 공개 JSON(data/idol_availability.json)의 빈방 상태를 보존한다.

    ics 자격증명(GOOGLE_SA_JSON)이 없는 수동 배포에서 csv 모드로 강등해 라이브
    빈방을 덮어쓰지 않도록 할 때 쓴다. 같은 이벤트 ID·같은 숙박 날짜면 직전
    기록을 그대로 쓰고, 새 이벤트·날짜가 바뀐 이벤트는 unknown(대상 외는 na/ended).
    """
    prev_by_id = {}
    for rec in (prev_doc.get("events") or []):
        if isinstance(rec, dict) and rec.get("id"):
            prev_by_id[rec["id"]] = rec
    out = []
    for ev in events:
        ci, co, nights, ended = resolve_stay(ev, today)
        adults = int((ev.get("stay") or {}).get("adults") or 2)
        eligible = bool(ev.get("nook")) and ev.get("region") == "osaka"
        stay = {"checkin": ci.isoformat(), "checkout": co.isoformat(), "nights": nights}
        old = prev_by_id.get(ev["id"])
        if (old and (old.get("stay") or {}).get("checkin") == stay["checkin"]
                and (old.get("stay") or {}).get("checkout") == stay["checkout"]):
            rec = dict(old)
            rec["id"] = ev["id"]
            rec["stay"] = stay
        else:
            rec = {"id": ev["id"], "stay": stay}
            if not eligible:
                rec["status"] = "na"
            elif ended:
                rec["status"] = "ended"
            else:
                rec["status"] = "unknown"
        rec["nearbySearchUrl"] = search_url(ev.get("searchQuery") or ev["venue"], ci, co, adults)
        out.append(rec)
    return out


def summarize(events: list, availability: list) -> dict:
    counts = {"events": len(events), "open": 0, "full": 0, "unknown": 0, "ended": 0, "na": 0}
    for rec in availability:
        counts[rec["status"]] += 1
    return counts


# --------------------------------------------------------------------------- livehouse auto

_TD_RE = re.compile(r'<td[^>]*\bdata-date="(\d{8})"[^>]*>(.*?)</td>', re.S)
_CAL_LINK_RE = re.compile(
    r'<a\b[^>]*href="([^"]*/schedule/detail/(\d+))"[^>]*class="([^"]*)"[^>]*>(.*?)</a>', re.S)


def _norm_name(text: str) -> str:
    """공연명 비교용: NFKC 소문자로 바꾸고 문자·숫자만 남긴다."""
    s = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"[^0-9a-z\u3041-\u30ff\u4e00-\u9fff\uac00-\ud7a3]+", "", s)


def month_list(today: datetime.date, last: datetime.date):
    y, m = today.year, today.month
    out = []
    while (y, m) <= (last.year, last.month):
        out.append((y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def fetch_livehouse_calendar(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.getcode() != 200:
            raise SourceError("http %s" % resp.getcode())
        raw = resp.read().decode("utf-8", "replace")
    if "data-date" not in raw:
        raise SourceError("unexpected calendar page")
    return raw


def parse_livehouse_calendar(text: str, site: str) -> list:
    """월별 달력 HTML → [{site, date, title, detailUrl, detailId}]. night 이벤트는 뺀다."""
    out = []
    for td in _TD_RE.finditer(text):
        day = td.group(1)
        iso = "%s-%s-%s" % (day[:4], day[4:6], day[6:8])
        try:
            datetime.date.fromisoformat(iso)
        except ValueError:
            continue
        for link in _CAL_LINK_RE.finditer(td.group(2)):
            classes = link.group(3).split()
            if "schedule" not in classes or "night" in classes:
                continue
            title = html.unescape(re.sub(r"<[^>]+>", "", link.group(4)))
            title = re.sub(r"\s+", " ", title).strip()
            if not title:
                continue
            out.append({"site": site, "date": iso, "title": title,
                        "detailUrl": link.group(1), "detailId": link.group(2)})
    return out


# --------------------------------------------------------------------------- livehouse detail

_DET_ACT_RE = re.compile(r'<dl class="act">.*?<dd>(.*?)</dd>\s*</dl>', re.S)
_DET_TIME_RE = re.compile(r'<dl class="openTime">.*?<dd>(.*?)</dd>\s*</dl>', re.S)
_DET_PRICE_RE = re.compile(r'<dl class="price">.*?<dd>(.*?)</dd>\s*</dl>', re.S)
_DET_INFO_RE = re.compile(r'<div class="scheduleInfoArea">(.*?)<div class="scheduleArtistPh"', re.S)
_DET_LINK_RE = re.compile(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_HHMM_RE = re.compile(r"(\d{1,2}):(\d{2})")

_TICKET_HOSTS = (
    ("tiget.net", "TIGET"),
    ("ticketdive.com", "TicketDive"),
    ("t-dv.com", "TicketDive"),
    ("livepocket.jp", "LivePocket"),
    ("eplus.jp", "e+"),
    ("l-tike.com", "ローチケ"),
    ("lawson", "ローチケ"),
)


def _clean_text(fragment: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))
    return re.sub(r"\s+", " ", s).strip()


def _hhmm(text):
    m = _HHMM_RE.search(text or "")
    return "%02d:%s" % (int(m.group(1)), m.group(2)) if m else ""


def _ticket_label(url: str) -> str:
    host = url.split("//", 1)[-1].split("/", 1)[0].lower()
    for key, label in _TICKET_HOSTS:
        if key in host:
            return label
    return "티켓"


def parse_livehouse_detail(text: str) -> dict:
    """라이브하우스 상세 페이지(clubdrop.jp / beyond-osaka.jp 공용 CMS) → 공연 상세 필드.

    [ACT] · [OPEN/START] · [料金] · 예약/티켓 링크만 뽑는다. 항목별로 실패하면 그 항목만
    빈 값으로 두고 예외를 밖으로 내지 않는다.
    """
    out = {"lineup": [], "openTime": "", "startTime": "", "timeText": "",
           "price": "", "ticketLinks": []}
    try:
        m = _DET_ACT_RE.search(text)
        if m:
            acts = [a.strip() for a in _clean_text(m.group(1)).split("/")]
            out["lineup"] = [a for a in acts if a and len(a) <= 60]
    except Exception:  # noqa: BLE001
        pass
    try:
        m = _DET_TIME_RE.search(text)
        if m:
            raw = _clean_text(m.group(1))
            if raw and raw.upper() not in ("TBA", "TBA/TBA") and _HHMM_RE.search(raw):
                pair = re.match(r"^(?:OPEN\s*)?(\d{1,2}:\d{2})\s*[/／]\s*(?:START\s*)?(\d{1,2}:\d{2})\b", raw, re.I)
                if pair:
                    out["openTime"] = _hhmm(pair.group(1))
                    out["startTime"] = _hhmm(pair.group(2))
                    rest = raw[pair.end():].strip(" ・·※")
                    if rest:
                        out["timeText"] = "OPEN %s / START %s %s" % (out["openTime"], out["startTime"], rest)
                else:
                    out["timeText"] = raw[:90]
    except Exception:  # noqa: BLE001
        pass
    try:
        m = _DET_PRICE_RE.search(text)
        if m:
            out["price"] = _clean_text(m.group(1))[:220]
    except Exception:  # noqa: BLE001
        pass
    try:
        m = _DET_INFO_RE.search(text)
        if m:
            seen = set()
            for lm in _DET_LINK_RE.finditer(m.group(1)):
                url = html.unescape(lm.group(1)).strip()
                if not url.startswith("http") or url in seen:
                    continue
                if re.search(r"\.(?:jpe?g|png|gif|webp)$", url, re.I):
                    continue
                low = url.lower()
                if any(d in low for d in ("clubdrop.jp", "beyond-osaka.jp", "bassontop",
                                          "twitter.com/beyond_osaka", "goith.jp", "osaka-varon",
                                          "osaka-zeela", "vijon.jp", "seata.jp", "zirco-tokyo",
                                          "otsukadeepa", "vampkin", "bangboo")):
                    continue
                seen.add(url)
                out["ticketLinks"].append({"label": _ticket_label(url), "url": url})
    except Exception:  # noqa: BLE001
        pass
    return out


def _decorate_from_detail(ev: dict, d: dict):
    """파싱 결과를 자동 수집 이벤트에 붙이고 표시용 time 문자열을 갱신한다."""
    ev["lineup"] = list(d.get("lineup") or [])
    ev["openTime"] = d.get("openTime") or ""
    ev["startTime"] = d.get("startTime") or ""
    ev["timeText"] = d.get("timeText") or ""
    ev["price"] = d.get("price") or ""
    ev["ticketLinks"] = list(d.get("ticketLinks") or [])
    if ev["openTime"] and ev["startTime"]:
        ev["time"] = "OPEN %s / START %s" % (ev["openTime"], ev["startTime"])
    elif ev["timeText"]:
        ev["time"] = ev["timeText"]
    ev["detailParsed"] = True
    if ev["lineup"]:
        ev["search"] = ("%s %s" % (ev.get("search") or "", " ".join(ev["lineup"]))).strip().lower()


_DETAIL_FIELDS = ("lineup", "openTime", "startTime", "timeText", "price", "ticketLinks",
                  "detailParsed", "time", "search")


def fetch_livehouse_detail(url: str, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.getcode() != 200:
            raise SourceError("http %s" % resp.getcode())
        raw = resp.read().decode("utf-8", "replace")
    return parse_livehouse_detail(raw)


def attach_livehouse_details(events: list, prev_events=None, refresh: bool = False):
    """자동 수집 이벤트에 상세 페이지 정보를 붙인다. 실패해도 예외를 밖으로 내지 않는다.

    이전 자동 수집분에 같은 detailUrl의 파싱 결과가 있으면 다시 받지 않는다(부하 절약).
    """
    cache = {}
    for e in prev_events or []:
        if isinstance(e, dict) and e.get("detailUrl") and e.get("detailParsed"):
            cache[e["detailUrl"]] = e
    stats = {"detail_cached": 0, "detail_fetched": 0, "detail_failed": 0}
    todo = []
    for ev in events:
        url = ev.get("detailUrl")
        if not url:
            continue
        prev = cache.get(url)
        if not refresh and prev:
            for k in _DETAIL_FIELDS:
                if k in prev:
                    ev[k] = prev[k]
            stats["detail_cached"] += 1
        else:
            todo.append(ev)

    def _one(ev):
        try:
            return ev, fetch_livehouse_detail(ev["detailUrl"]), None
        except Exception as exc:  # noqa: BLE001 - 개별 페이지 실패는 그 카드만 비워 둔다
            return ev, None, type(exc).__name__

    if todo:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            for ev, d, _err in pool.map(_one, todo):
                if d is None:
                    stats["detail_failed"] += 1
                    continue
                _decorate_from_detail(ev, d)
                stats["detail_fetched"] += 1
    return stats



def date_span(ev: dict):
    start = datetime.date.fromisoformat(ev["start"])
    end = datetime.date.fromisoformat(ev["end"])
    d = start
    while d <= end:
        yield d
        d += datetime.timedelta(days=1)


def _curated_chika_index(curated: list) -> dict:
    idx = {}
    for ev in curated:
        if ev.get("cat") != "chika":
            continue
        for d in date_span(ev):
            idx.setdefault(d.isoformat(), []).append(ev)
    return idx


def curated_match(date_iso: str, title_norm: str, index: dict):
    """수동 일정과 같은 날·같은 이름(대표명 토큰 포함)이면 그 수동 일정 id. 아니면 None.

    숫자만인 토큰(연도·회차)과 2글자 이하는 이름 매칭에서 뺀다(예: '2027', 'in').
    """
    for ev in index.get(date_iso, []):
        artist = ev.get("artist") or ""
        primary = artist.split("(")[0].split("（")[0].strip() or artist
        tokens = [_norm_name(t) for t in re.split(r"[\s·,/]+", primary)]
        tokens.append(_norm_name(primary))
        for token in tokens:
            if len(token) >= 3 and not token.isdigit() and token in title_norm:
                return ev["id"]
    return None


def build_auto_events(entries: list, curated: list, today: datetime.date, now: datetime.datetime):
    """라이브하우스 달력 항목 → 지난 날·수동 일정과 겹치는 것·같은 날 같은 이름을 뺀 자동 일정."""
    index = _curated_chika_index(curated)
    seen = set()
    events = []
    dropped_past = 0
    dropped_curated = 0
    dropped_same = 0
    for ent in entries:
        title_norm = _norm_name(ent["title"])
        if not title_norm:
            continue
        if ent["date"] < today.isoformat():
            dropped_past += 1
            continue
        if curated_match(ent["date"], title_norm, index):
            dropped_curated += 1
            continue
        key = (ent["date"], title_norm)
        if key in seen:
            dropped_same += 1
            continue
        seen.add(key)
        site = LIVEHOUSE_BY_KEY[ent["site"]]
        if _ROOM_NO.search(ent["title"]) or _ICS_TRACE.search(ent["title"]):
            dropped_same += 1
            continue
        day = datetime.date.fromisoformat(ent["date"])
        nxt = day + datetime.timedelta(days=1)
        events.append({
            "id": "auto-%s-%s" % (site["key"], ent["detailId"]),
            "cat": "chika",
            "catLabel": CAT_LABEL["chika"],
            "region": "osaka",
            "regionLabel": site.get("region_label", "아메무라"),
            "nook": True,
            "auto": True,
            "sourceSite": site["key"],
            "detailUrl": ent["detailUrl"],
            "artist": ent["title"],
            "tour": site.get("auto_tour", "%s 공식 스케줄 자동 수집" % site["name"]),
            "venue": site["venue"],
            "start": day.isoformat(),
            "end": day.isoformat(),
            "dateLabel": "%d.%d.%d(%s)" % (day.year, day.month, day.day, DOW[day.weekday()]),
            "time": "공식 스케줄 확인",
            "ticketNote": "자동 수집 · 최신 정보는 공식 페이지에서 확인",
            "overlapNote": None,
            "stay": {"mode": "fixed", "checkin": day.isoformat(), "checkout": nxt.isoformat(),
                     "nights": 1, "adults": 2},
            "searchQuery": site.get("search_query", LIVEHOUSE_QUERY),
            "search": ("%s %s %s osaka %s 지하아이돌 자동수집"
                       % (ent["title"], site["venue"], site.get("area_ko", "아메무라"), day.isoformat())).lower(),
        })
    events.sort(key=lambda e: (e["start"], e["id"]))
    return events, {"dropped_past": dropped_past, "dropped_curated": dropped_curated,
                    "dropped_same": dropped_same, "kept": len(events)}


def collect_livehouse_auto(curated: list, today: datetime.date, now: datetime.datetime, prev_events=None):
    """라이브하우스 공식 달력 2곳 수집 → (auto_events, report). 실패해도 예외를 밖으로 내지 않는다."""
    last = max([datetime.date.fromisoformat(e["end"]) for e in curated] + [today])
    months = month_list(today, last)
    report = {"months": len(months), "pages_ok": 0, "pages_failed": 0, "entries": 0,
              "errors": [], "status": "ok"}
    entries = []
    report["skipped"] = []
    report["keyword_filtered"] = 0
    for site in LIVEHOUSES:
        if os.environ.get("IDOL_SRC_%s" % site["key"].upper(), "1").strip() == "0":
            report["skipped"].append(site["key"])
            continue
        for y, m in months:
            url = site["calendar_url"].format(year=y, month=m)
            try:
                text = fetch_livehouse_calendar(url)
                got = parse_livehouse_calendar(text, site["key"])
                if site.get("keyword_filter"):
                    before = len(got)
                    got = [g for g in got if has_idol_keyword({"artist": g["title"]})]
                    report["keyword_filtered"] += before - len(got)
                report["pages_ok"] += 1
                entries.extend(got)
            except Exception as exc:  # noqa: BLE001 - 사이트 구조 변경·타임아웃은 수집만 건너뛴다
                report["pages_failed"] += 1
                report["errors"].append("%s %04d-%02d %s" % (site["key"], y, m, type(exc).__name__))
    report["entries"] = len(entries)
    if report["pages_ok"] == 0 or not entries:
        report["status"] = "failed"
        return [], report
    events, stats = build_auto_events(entries, curated, today, now)
    report.update(stats)
    dstats = attach_livehouse_details(events, prev_events,
                                      refresh=(os.environ.get("IDOL_DETAIL_REFRESH", "") == "1"))
    report.update(dstats)
    return events, report


def load_auto_events() -> list:
    """직전에 저장된 자동 수집분(실패 시 대체용)."""
    try:
        doc = load_json(AUTO_EVENTS_PATH)
        return [e for e in (doc.get("events") or []) if isinstance(e, dict) and e.get("id")]
    except Exception:
        return []


def merge_events(curated: list, auto_events: list) -> list:
    """수동 일정을 먼저, 같은 날 자동 수집은 그 뒤에. 날짜 순."""
    merged = list(curated) + list(auto_events)
    merged.sort(key=lambda e: (e["start"], 1 if e.get("auto") else 0))
    return merged


# --------------------------------------------------------------------------- national portals

PORTAL_PATH = os.path.join(BASE, "data", "idol_portal_events.json")
PORTAL_SOURCES = {
    "idolgenba": "アイドル現場",
    "idol_live": "アイドルライブポータル",
    "idolwatch": "IDOL Watch",
}
_PORTAL_TICKET_DOMAINS = ("livepocket.jp", "ticketdive.com", "t-dv.com", "l-tike.com",
                          "tiget.net", "eplus.jp", "lawson", "zaiko.io")

_REGION_RULES = (
    ("kobe", re.compile(r"神戸|三宮|元町|灘区|六甲|ポートアイランド|芦屋|西宮|尼崎")),
    ("osaka", re.compile(r"大阪|梅田|心斎橋|難波|なんば|アメ村|アメリカ村|堺|天王寺|本町|中崎|江坂|北堀江|京セラ|枚方|東大阪|阿倍野|西九条|弁天町|福島|十三|淡路|大正|南堀江|日本橋|恵美須|EBISUBASHI|動物園前|天下茶屋|吹田|豊中|谷町|長堀|四ツ橋|淀屋橋|天満|扇町|ドーム前|守口|門真|八尾|高槻|茨木|寝屋川|交野|堺筋|心斎橋筋|OSAKA|FairyTales|ロフトプラスワン|なんば|日本橋|NAP|SUNHALL")),
    ("tokyo", re.compile(r"東京|渋谷|新宿|池袋|下北沢|秋葉原|上野|品川|代官山|中野|高円寺|吉祥寺|横浜|川崎|新横浜|有明|豊洲|恵比寿|目黒|六本木|赤坂|神田|水道橋|後楽園|立川|町田|八王子|関内|桜木町|大宮|柏|幕張|浅草|押上|大塚|五反田|神泉|末広町|日暮里|白金高輪|青山|表参道|四谷|新大久保|高田馬場|錦糸町|両国|北千住|赤羽|巣鴨|王子|目白|飯田橋|市ヶ谷|九段下|初台|幡ヶ谷|笹塚|経堂|豪徳寺|自由が丘|田園調布|蒲田|大森|平和島")),
    ("other", re.compile(r"名古屋|栄|大須|今池|金山|福岡|博多|天神|札幌|仙台|京都|奈良|滋賀|和歌山")),
)
REGION_LABEL = {"osaka": "오사카", "kobe": "고베", "tokyo": "도쿄·요코하마", "other": "전국"}
PORTAL_TRANSIT = {
    "osaka": "🚇 막차·짐: 신사이바시·난바 막차 23:45~23:55 · 심야 특전회 땐 도보권 숙소 필수",
    "kobe": "🚇 막차·짐: 阪神·阪急で梅田·難波에서 약 30분 · 종연 후 三宮駅으로",
    "tokyo": "🚇 막차·짐: 수도권 공연 — 숙소로 돌아가는 마지막 전철 확인",
    "other": "🚇 막차·짐: 지방 공연 — 공연장 공식 교통 안내 확인",
}

_VENUE_CORE_RULES = (
    (re.compile(r"(アメリカ村|アメ村|아메리카무라)\s*drop|drop\s*\(ドロップ\)|clubdrop"), "drop"),
    (re.compile(r"(アメリカ村|アメ村|아메리카무라)\s*beyond|beyond-osaka"), "beyond"),
    (re.compile(r"varon"), "varon"),
    (re.compile(r"zeela"), "zeela"),
    (re.compile(r"vijon"), "vijon"),
    (re.compile(r"bangboo"), "bangboo"),
    (re.compile(r"fanj\s*twice|fanjtwice"), "fanjtwice"),
    (re.compile(r"esaka\s*muse|江坂\s*muse"), "esakamuse"),
    (re.compile(r"osaka\s*muse"), "osakamuse"),
    (re.compile(r"kyocera|京セラドーム|교세라돔"), "kyoceradome"),
)


def classify_region(text: str) -> str:
    t = text or ""
    for region, rx in _REGION_RULES:
        if rx.search(t):
            return region
    return "other"


def _venue_key(venue: str) -> str:
    """날짜+회장+공연명 중복 비교용 회장 정규화 키 (출처마다 표기가 달라도 같은 회장으로 묶는다)."""
    s = unicodedata.normalize("NFKC", venue or "").lower()
    for rx, rep in _VENUE_CORE_RULES:
        if rx.search(s):
            return rep
    s = re.sub(r"（.*?）|\(.*?\)", "", s)
    s = re.sub(r"アメリカ村|アメ村|아메리카무라|心斎橋|신사이바시|梅田|우메다|北堀江|기타호리에|なんば|난바|大阪府|大阪市|大阪|東京都|東京|神奈川県|神奈川|兵庫県|兵庫|京都府|京都", "", s)
    return re.sub(r"[^0-9a-zぁ-んァ-ヶ一-龥가-힣]+", "", s)


def _portal_enabled(name: str) -> bool:
    return os.environ.get("IDOL_PORTAL_%s" % name.upper(), "1").strip() != "0"


def _http_get_text(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.getcode() != 200:
            raise SourceError("http %s" % resp.getcode())
        return resp.read().decode("utf-8", "replace")


def _lines(fragment: str) -> list:
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", fragment or "", flags=re.S)
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"<[^>]+>", "\n", s)
    return [re.sub(r"\s+", " ", html.unescape(x)).strip() for x in s.split("\n") if x.strip()]


def _ticket_links_from(fragment: str) -> list:
    out = []
    seen = set()
    for h in re.findall(r'href="([^"]+)"', fragment or ""):
        h = html.unescape(h).strip()
        if not h.startswith("http") or h in seen:
            continue
        low = h.lower()
        if not any(d in low for d in _PORTAL_TICKET_DOMAINS):
            continue
        seen.add(h)
        out.append({"label": _ticket_label(h), "url": h})
    return out


def parse_idolgenba_page(text: str, date_iso: str, regions=("osaka", "kobe")) -> list:
    """アイドル現場(idolgenba.com) 날짜별 카드(<article>) → 상세 레코드.
    제목·회장·최근접역·출연진은 링크 앵커에서, 시간·D代는 카드 텍스트에서 뽑는다."""
    out = []
    for art in re.findall(r"<article\b.*?</article>", text, re.S):
        try:
            href = re.search(r'href="(/events/[0-9a-f\-]{36})"', art)
            if not href:
                continue
            tm = re.search(r'<h3[^>]*>\s*<a[^>]*href="/events/[^"]+"[^>]*>(.*?)</a>\s*</h3>', art, re.S)
            title = _clean_text(tm.group(1)) if tm else ""
            vm = re.search(r'href="/venues/[^"]+"[^>]*>(.*?)</a>\s*(?:<span[^>]*>(.*?)</span>)?', art, re.S)
            venue = ""
            station = ""
            if vm:
                venue = _clean_text(re.sub(r"<!--.*?-->", "", vm.group(1))).lstrip("＠@ ").strip()
                if "詳しくは" in venue or len(venue) > 40:
                    venue = ""
                if vm.group(2):
                    station = _clean_text(re.sub(r"<!--.*?-->", "", vm.group(2))).strip("（）() ")
            if not title:
                L = _lines(art)
                title = L[0] if L else ""
            if not title:
                continue
            rec = {"source": "idolgenba", "date": date_iso,
                   "detailUrl": "https://idolgenba.com" + href.group(1),
                   "title": title,
                   "venue": venue, "station": station}
            txt = _clean_text(art)
            m = re.search(r"OPEN\s+(\d{1,2}:\d{2})", txt)
            if m:
                rec["openTime"] = _hhmm(m.group(1))
            m = re.search(r"START\s+(\d{1,2}:\d{2})", txt)
            if m:
                rec["startTime"] = _hhmm(m.group(1))
            m = re.search(r'rounded border px-1\.5[^>]*>([^<]{1,14})</span>', art)
            if m:
                rec["type"] = _clean_text(m.group(1))
            m = re.search(r"D代[^\s<]{0,14}|ドリンク[^\s<]{0,14}", txt)
            if m:
                rec["drink"] = m.group(0).strip()
            # 출연진: 그룹 링크 앵커(data-ga-name / /groups/...)만
            lineup = []
            for gm in re.finditer(r'href="/groups/[^"]+"[^>]*>([^<]{1,40})</a>', art):
                name = _clean_text(gm.group(1))
                if name and name not in lineup:
                    lineup.append(name)
            if lineup:
                rec["lineup"] = lineup[:30]
            links = _ticket_links_from(art)
            if links:
                rec["ticketLinks"] = links
            region = classify_region(" ".join([venue, station, title]))
            if regions and region not in regions:
                continue
            rec["region"] = region
            out.append(rec)
        except Exception:  # noqa: BLE001 - 카드 하나 파싱 실패는 건너뛴다
            continue
    return out


_IW_RE = re.compile(
    r'<h3[^>]*class="iw-l-day"[^>]*data-ymd="(\d{8})"[^>]*>|<a[^>]*class="iw-l-ev"[^>]*href="(https://idolwatch\.jp/event/\d+)"[^>]*>(.*?)</a>',
    re.S)


def parse_idolwatch_page(text: str, regions=("osaka", "kobe")) -> list:
    out = []
    cur_date = ""
    for m in _IW_RE.finditer(text):
        if m.group(1):
            d = m.group(1)
            cur_date = "%s-%s-%s" % (d[:4], d[4:6], d[6:8])
            continue
        if not cur_date:
            continue
        url, blk = m.group(2), m.group(3)
        try:
            t_m = re.search(r'class="iw-l-ev__title"[^>]*>(.*?)</span>', blk, re.S)
            if not t_m:
                continue
            rec = {"source": "idolwatch", "date": cur_date, "detailUrl": url,
                   "title": _clean_text(t_m.group(1))}
            meta_m = re.search(r'class="iw-l-ev__meta"[^>]*>(.*?)</span>', blk, re.S)
            if meta_m:
                hm = re.search(r"(\d{1,2}:\d{2})", _clean_text(meta_m.group(1)))
                if hm:
                    rec["startTime"] = _hhmm(hm.group(1))
                    rec["timeText"] = "START %s" % rec["startTime"]
            v_m = re.search(r'class="iw-l-ev__venue"[^>]*>(.*?)</span>', blk, re.S)
            if v_m:
                rec["venue"] = _clean_text(re.sub(r"<svg.*?</svg>", " ", v_m.group(1), flags=re.S))
            rec["lineup"] = [_clean_text(x) for x in re.findall(r'class="iw-l-chip"[^>]*>(.*?)</span>', blk, re.S)][:30]
            region = classify_region(" ".join([rec.get("venue", ""), rec["title"]]))
            if regions and region not in regions:
                continue
            rec["region"] = region
            out.append(rec)
        except Exception:  # noqa: BLE001
            continue
    return out


_IL_RE = re.compile(
    r'<h2[^>]*>\s*(\d{4})/(\d{1,2})/(\d{1,2})\([^)]*\)\s*</h2>|<a class="ev-row" href="/events/(\d+)">(.*?)</a>',
    re.S)


def parse_idol_live_page(text: str, regions=("osaka", "kobe")) -> list:
    out = []
    cur_date = ""
    for m in _IL_RE.finditer(text):
        if m.group(1):
            cur_date = "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
            continue
        if not cur_date:
            continue
        eid, blk = m.group(4), m.group(5)
        try:
            t_m = re.search(r'<span class="ev-title">(.*?)</span>', blk, re.S)
            if not t_m:
                continue
            rec = {"source": "idol_live", "date": cur_date,
                   "detailUrl": "https://idol-live.net/events/%s" % eid,
                   "title": _clean_text(t_m.group(1))}
            tm = re.search(r'class="ev-time">(\d{1,2}:\d{2})<', blk)
            if tm:
                rec["startTime"] = _hhmm(tm.group(1))
                rec["timeText"] = "START %s" % rec["startTime"]
            bm = re.search(r'class="ev-badge">([^<]{1,12})<', blk)
            if bm:
                rec["type"] = _clean_text(bm.group(1))
            vm = re.search(r"</span>([^<]{1,60}?)<!-- -->（", blk)
            if vm:
                rec["venue"] = re.sub(r"[（(][^）)]*(?:府|県|都|道)[）)]\s*$", "", vm.group(1)).strip()
            pm = re.search(r'class="ev-perf">(.*?)</span>', blk, re.S)
            if pm:
                rec["lineup"] = [x.strip() for x in _clean_text(pm.group(1)).split(" / ") if x.strip()][:30]
            region = classify_region(" ".join([rec.get("venue", ""), rec.get("title", "")]))
            if regions and region not in regions:
                continue
            rec["region"] = region
            out.append(rec)
        except Exception:  # noqa: BLE001
            continue
    return out


def collect_portal_sources(today: datetime.date, now: datetime.datetime, regions=("osaka", "kobe")):
    """전국 포털 3곳에서 오사카·간사이 일정을 모은다. 소스 하나 실패해도 나머지로 계속."""
    try:
        days = int(os.environ.get("IDOL_PORTAL_DAYS", "14") or 14)
    except ValueError:
        days = 14
    days = max(1, min(days, 30))
    report = {"regions": list(regions), "sources": {}}
    records = []

    if _portal_enabled("idolgenba"):
        st = {"pages_ok": 0, "pages_failed": 0, "errors": []}
        got = []
        for i in range(days):
            d = (today + datetime.timedelta(days=i)).isoformat()
            try:
                text = _http_get_text("https://idolgenba.com/schedule/%s" % d, 25)
                got.extend(parse_idolgenba_page(text, d, regions))
                st["pages_ok"] += 1
            except Exception as exc:  # noqa: BLE001
                st["pages_failed"] += 1
                st["errors"].append("%s %s" % (d, type(exc).__name__))
            time.sleep(1.2)  # 사이트 부담을 줄이려 요청 사이 간격
        st["records"] = len(got)
        report["sources"]["idolgenba"] = st
        records.extend(got)
    else:
        report["sources"]["idolgenba"] = {"skipped": True, "records": 0}

    if _portal_enabled("idol_live"):
        try:
            text = _http_get_text("https://idol-live.net/events/osaka", 25)
            got = parse_idol_live_page(text, regions)
            report["sources"]["idol_live"] = {"pages_ok": 1, "records": len(got)}
            records.extend(got)
        except Exception as exc:  # noqa: BLE001
            report["sources"]["idol_live"] = {"records": 0, "error": type(exc).__name__}
        time.sleep(1.0)
    else:
        report["sources"]["idol_live"] = {"skipped": True, "records": 0}

    if _portal_enabled("idolwatch"):
        try:
            text = _http_get_text("https://idolwatch.jp/live/osaka?es=all", 25)
            got = parse_idolwatch_page(text, regions)
            report["sources"]["idolwatch"] = {"pages_ok": 1, "records": len(got)}
            records.extend(got)
        except Exception as exc:  # noqa: BLE001
            report["sources"]["idolwatch"] = {"records": 0, "error": type(exc).__name__}
    else:
        report["sources"]["idolwatch"] = {"skipped": True, "records": 0}

    report["records_total"] = len(records)
    return records, report


def _title_similar(a: str, b: str) -> bool:
    na, nb = _norm_name(a or ""), _norm_name(b or "")
    if not na or not nb:
        return False
    if na == nb:
        return True
    if min(len(na), len(nb)) >= 4 and (na in nb or nb in na):
        return True
    return False


def _venue_prefix(v: str) -> str:
    return _venue_key(v)[:6]


def build_portal_events(records: list, today: datetime.date, horizon_days: int = None):
    """포털 레코드 → 이벤트. (날짜+회장+공연명) 기준으로 소스 간 중복을 제거하고,
    정보가 더 많은 소스(idolgenba)를 우선한다."""
    prio = {"idolgenba": 0, "idol_live": 1, "idolwatch": 2}
    best = {}
    order = []
    dropped = 0
    for rec in sorted(records, key=lambda r: (prio.get(r.get("source"), 9), r.get("date", ""))):
        t_norm = _norm_name(rec.get("title") or "")
        if not t_norm:
            continue
        vkey = _venue_key(rec.get("venue") or "")
        k = (rec.get("date", ""), vkey, t_norm)
        if k not in best:
            # 같은 날 · 비슷한 회장(앞 6글자) · 포함 관계의 제목이면 같은 공연으로 본다
            vp = vkey[:6]
            for ok_key in order:
                if ok_key[0] != k[0] or not vp or ok_key[1][:6] != vp:
                    continue
                if _title_similar(ok_key[2], t_norm):
                    k = ok_key
                    break
        if k in best:
            cur = best[k]
            for f in ("venue", "station", "openTime", "startTime", "timeText", "drink",
                      "detailUrl", "lineup", "ticketLinks", "type"):
                if not cur.get(f) and rec.get(f):
                    cur[f] = rec[f]
            cur.setdefault("also_from", [])
            if rec.get("source") not in cur["also_from"]:
                cur["also_from"].append(rec.get("source"))
            dropped += 1
            continue
        r = dict(rec)
        best[k] = r
        order.append(k)
    events = []
    seen_ids = set()
    last_iso = ""
    if horizon_days is not None:
        last_iso = (today + datetime.timedelta(days=horizon_days)).isoformat()
    for k in order:
        rec = best[k]
        if rec.get("date", "") < today.isoformat():
            continue
        if last_iso and rec.get("date", "") > last_iso:
            continue
        ev = _portal_to_event(rec)
        if ev["id"] in seen_ids or public_safety_violations(json.dumps(ev, ensure_ascii=False)):
            dropped += 1
            continue
        seen_ids.add(ev["id"])
        events.append(ev)
    events.sort(key=lambda e: (e["start"], e["id"]))
    return events, dropped


def _portal_to_event(rec: dict) -> dict:
    day = datetime.date.fromisoformat(rec["date"])
    lineup = [str(x).strip() for x in (rec.get("lineup") or []) if str(x).strip()][:30]
    title = (rec.get("title") or (lineup[0] if lineup else "공연")).strip()
    venue = (rec.get("venue") or "회장 미확인").strip()
    digest = hashlib.sha1((rec.get("detailUrl") or (rec["date"] + title)).encode("utf-8")).hexdigest()[:10]
    time_str = ""
    if rec.get("openTime") and rec.get("startTime"):
        time_str = "OPEN %s / START %s" % (rec["openTime"], rec["startTime"])
    elif rec.get("startTime"):
        time_str = "START %s" % rec["startTime"]
    elif rec.get("timeText"):
        time_str = rec["timeText"]
    region = rec.get("region", "osaka")
    ev = {
        "id": "portal-%s-%s" % (str(rec.get("source", "p"))[:4], digest),
        "cat": "chika",
        "catLabel": CAT_LABEL["chika"],
        "region": region,
        "regionLabel": REGION_LABEL.get(region, "전국"),
        "nook": region == "osaka",
        "auto": True,
        "portal": True,
        "sourceSite": rec.get("source", ""),
        "detailUrl": rec.get("detailUrl") or "",
        "artist": title,
        "tour": "전국 아이돌 일정 포털 자동 수집 (%s)" % PORTAL_SOURCES.get(rec.get("source"), rec.get("source", "")),
        "venue": venue,
        "start": rec["date"],
        "end": rec["date"],
        "dateLabel": "%d.%d.%d(%s)" % (day.year, day.month, day.day, DOW[day.weekday()]),
        "time": time_str or "공식 스케줄 확인",
        "openTime": rec.get("openTime", ""),
        "startTime": rec.get("startTime", ""),
        "timeText": rec.get("timeText", ""),
        "lineup": lineup,
        "price": rec.get("price", ""),
        "ticketNote": "자동 수집 · 최신 정보는 공식 페이지에서 확인",
        "overlapNote": None,
        "stay": {"mode": "fixed", "checkin": rec["date"],
                 "checkout": (day + datetime.timedelta(days=1)).isoformat(), "nights": 1, "adults": 2},
        "searchQuery": "Namba Osaka Japan" if region == "osaka" else "Japan",
        "search": " ".join([title, venue] + lineup).lower(),
    }
    if rec.get("ticketLinks"):
        ev["ticketLinks"] = rec["ticketLinks"]
    if rec.get("drink"):
        ev["price"] = (ev.get("price", "") + " / " + rec["drink"]).strip(" /")
    if rec.get("station"):
        ev["station"] = rec["station"]
    if rec.get("type"):
        ev["eventType"] = rec["type"]
    if rec.get("also_from"):
        ev["alsoFrom"] = rec["also_from"]
    return ev


def _portal_age_hours(now: datetime.datetime):
    try:
        doc = load_json(PORTAL_PATH)
        prev = datetime.datetime.fromisoformat(doc.get("generatedAt") or "")
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=JST)
        return (now - prev).total_seconds() / 3600.0, doc
    except Exception:
        return None, None


def load_portal_events(today: datetime.date, now: datetime.datetime, dry: bool = False):
    """전국 포털 캐시(data/idol_portal_events.json)가 신선하면 재사용, 아니면 다시 수집.
    기본 12시간 주기라 25분 게이트마다 포털을 긁지 않는다."""
    try:
        hours = float(os.environ.get("IDOL_PORTAL_HOURS", "12") or 12)
    except ValueError:
        hours = 12.0
    force = os.environ.get("IDOL_PORTAL_FORCE", "") == "1"
    age, doc = _portal_age_hours(now)
    if not force and age is not None and 0 <= age < hours and isinstance(doc.get("events"), list):
        events = [e for e in doc["events"]
                  if isinstance(e, dict) and e.get("id") and (e.get("end") or "") >= today.isoformat()]
        rep = dict(doc.get("report") or {})
        rep.update({"status": "cached", "age_hours": round(age, 1), "events_now": len(events)})
        return events, rep, None
    regions_env = os.environ.get("IDOL_PORTAL_REGIONS", "osaka,kobe")
    regions = tuple(x.strip() for x in regions_env.split(",") if x.strip()) or ("osaka", "kobe")
    try:
        horizon = int(os.environ.get("IDOL_PORTAL_HORIZON_DAYS", "14") or 14)
    except ValueError:
        horizon = 14
    records, report = collect_portal_sources(today, now, regions)
    events, dropped = build_portal_events(records, today, horizon_days=horizon)
    report["status"] = "collected"
    report["unique_events"] = len(events)
    report["duplicates_removed"] = dropped
    doc = {"schema": 1, "generatedAt": now.isoformat(timespec="seconds"), "regions": list(regions),
           "sources": report.get("sources", {}), "report": report, "events": events}
    text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    return events, report, (None if dry else text)


def merge_all_events(curated: list, live_auto: list, portal_events: list):
    """수동 + 라이브하우스 자동 + 포털 자동을 합치고 (날짜+회장+공연명) 기준 중복을 뺀다."""
    index = _curated_chika_index(curated)
    seen = set()
    seen_short = set()
    out = list(curated) + list(live_auto)
    for e in out:
        v = _venue_key(e.get("venue") or "")
        t = _norm_name(e.get("artist") or "")
        seen.add((e["start"], v, t))
        if len(t) >= 8:
            seen_short.add((e["start"], v, t[:12]))
    kept = 0
    dropped = 0
    seen_portal_ids = set()
    for e in portal_events:
        if e.get("id") in seen_portal_ids:
            dropped += 1
            continue
        seen_portal_ids.add(e.get("id"))
        t = _norm_name(e.get("artist") or "")
        v = _venue_key(e.get("venue") or "")
        if not t:
            dropped += 1
            continue
        if (e["start"], v, t) in seen or (len(t) >= 8 and (e["start"], v, t[:12]) in seen_short):
            dropped += 1
            continue
        if curated_match(e["start"], t, index):
            dropped += 1
            continue
        dup = False
        vp = v[:6]
        if vp:
            for oe in out:
                same_v = _venue_prefix(oe.get("venue") or "")[:6] == vp
                if oe["start"] == e["start"] and same_v and _title_similar(oe.get("artist") or "", e.get("artist") or ""):
                    dup = True
                    break
        if dup:
            dropped += 1
            continue
        seen.add((e["start"], v, t))
        if len(t) >= 8:
            seen_short.add((e["start"], v, t[:12]))
        out.append(e)
        kept += 1
    out.sort(key=lambda x: (x["start"], 1 if x.get("auto") else 0))
    return out, {"portal_kept": kept, "portal_dropped": dropped}


# --------------------------------------------------------------------------- 팬 제보 (data/idol_events_user.json)

_FAN_REGION_MAP = {"osaka": "osaka", "kobe": "kobe", "tokyo": "tokyo", "yokohama": "tokyo",
                   "nagoya": "other", "fukuoka": "other", "other": "other"}


def load_user_events(today: datetime.date) -> list:
    """팬 제보(反映済) 공연 data/idol_events_user.json → 카드용 이벤트 dict 목록.

    파일에는 운영자가 확인해 反映済 로 바꾼 제보만 들어 있다(자동 반영 없음).
    오늘 이후 일정만 카드로 쓴다. 출처(공식 링크)는 detailUrl 로 표시된다.
    """
    doc = load_json(USER_EVENTS_PATH)
    out = []
    for e in (doc.get("events") or []):
        if not isinstance(e, dict):
            continue
        d = str(e.get("date") or "")
        if not d or d < today.isoformat():
            continue
        try:
            day = datetime.date.fromisoformat(d)
        except ValueError:
            continue
        region = _FAN_REGION_MAP.get(str(e.get("region") or "other"), "other")
        team = e.get("team") or {}
        name_ja = str(team.get("nameJa") or "").strip()
        name_ko = str(team.get("nameKo") or "").strip()
        artist = name_ja or name_ko or str(e.get("name") or "팬 제보 공연").strip()
        title = str(e.get("name") or artist).strip()
        venue = str(e.get("venue") or "").strip() or "회장 미확인"
        time_val = str(e.get("time") or "").strip()
        if time_val:
            time_val = "OPEN/START %s" % time_val
        ticket_links = []
        if str(e.get("ticketUrl") or "").startswith("http"):
            ticket_links.append({"label": "티켓 페이지", "url": e["ticketUrl"]})
        source = str(e.get("sourceUrl") or "").strip()
        digest = hashlib.sha1(("%s|%s|%s" % (d, artist, title)).encode("utf-8")).hexdigest()[:10]
        ev = {
            "id": "fan-%s" % digest,
            "cat": "fan",
            "catLabel": "팬 제보",
            "region": region,
            "regionLabel": REGION_LABEL.get(region, "전국"),
            "nook": region == "osaka",
            "auto": False,
            "user": True,
            "fanBadge": e.get("badge") or None,
            "sourceSite": "fan",
            "detailUrl": source,
            "artist": artist,
            "tour": "팬이 제보하고 운영이 확인한 공연 · %s" % title,
            "venue": venue,
            "start": d,
            "end": d,
            "dateLabel": "%d.%d.%d(%s)" % (day.year, day.month, day.day, DOW[day.weekday()]),
            "time": time_val or "공식 정보 확인",
            "lineup": [name_ja or name_ko] if (name_ja or name_ko) else [],
            "price": str(e.get("ticketInfo") or "").strip(),
            "ticketNote": "팬 제보 · 운영 확인済 · 출처(공식) 링크에서 확인",
            "overlapNote": None,
            "stay": {"mode": "fixed", "checkin": d,
                     "checkout": (day + datetime.timedelta(days=1)).isoformat(),
                     "nights": 1, "adults": 2},
            "searchQuery": "Namba Osaka Japan" if region == "osaka" else "Japan",
            "search": " ".join([artist, title, venue, "팬제보"]).lower(),
        }
        if ticket_links:
            ev["ticketLinks"] = ticket_links
        out.append(ev)
    out.sort(key=lambda x: (x["start"], 0 if x.get("fanBadge") else 1))
    return out


def merge_user_events(events: list, user_events: list):
    """수동·자동 일정 + 팬 제보를 (날짜+회장+공연명) 기준 중복 제거로 합친다."""
    seen = set()
    for e in events:
        seen.add((e["start"], _venue_key(e.get("venue") or ""), _norm_name(e.get("artist") or "")))
    out = list(events)
    kept = dropped = 0
    for e in user_events:
        key = (e["start"], _venue_key(e.get("venue") or ""), _norm_name(e.get("artist") or ""))
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        out.append(e)
        kept += 1
    out.sort(key=lambda x: (x["start"], 1 if x.get("auto") else 0))
    return out, {"user_kept": kept, "user_dropped": dropped}


# --------------------------------------------------------------------------- teams (성별·구분·장르·target_type)

TEAMS_PATH = os.path.join(BASE, "data", "idol_teams.json")
TEAM_PROFILES_PATH = os.path.join(BASE, "data", "idol_team_profiles.json")

GENRE_TAGS = ("ロック", "ガールズロック", "アイドルロック", "かわいい系", "王道系", "エモ", "ダンス", "ボーカル")
GENRE_LABEL_KO = {"ロック": "록", "ガールズロック": "걸즈록", "アイドルロック": "아이돌록",
                  "かわいい系": "귀여운 계", "王道系": "왕도계", "エモ": "에모", "ダンス": "댄스", "ボーカル": "보컬"}
GENRE_RULES = (
    (re.compile(r"ガールズロック|ガールズバンド"), "ガールズロック"),
    (re.compile(r"アイドルロック"), "アイドルロック"),
    (re.compile(r"ロック(?!ス)|(?<![a-z])rock(?![a-z])", re.I), "ロック"),
    (re.compile(r"かわいい|可愛い|キュート|(?<![a-z])kawaii(?![a-z])", re.I), "かわいい系"),
    (re.compile(r"王道"), "王道系"),
    (re.compile(r"エモ|(?<![a-z])emo(?![a-z])", re.I), "エモ"),
    (re.compile(r"ダンス|(?<![a-z])dance(?![a-z])", re.I), "ダンス"),
    (re.compile(r"ボーカル|(?<![a-z])vocal(?![a-z])", re.I), "ボーカル"),
)
GENDER_NAME_RULES = (
    (re.compile(r"ガールズ|ガール(?![ー])|(?<![a-z])girls?(?![a-z])|少女|女子|女の子", re.I), "female"),
    (re.compile(r"ボーイズ|(?<![a-z])boys?(?![a-z])|boyz|男子|少年", re.I), "male"),
)
TARGET_TYPES = ("idol", "character", "celebrity")
TEAM_OPTIONAL_FIELDS = ("photo", "bio", "bioJa", "base", "baseKo", "members", "links")


def _team_clean(name: str) -> str:
    return re.sub(r"^【[^】]*】[：:]?\s*", "", str(name or "")).strip()


def load_team_profiles() -> dict:
    try:
        doc = load_json(TEAM_PROFILES_PATH)
    except Exception:  # noqa: BLE001 - 프로필 파일이 없으면 자동 규칙만으로 둔다
        doc = {}
    out = {}
    for row in (doc.get("teams") or []):
        if isinstance(row, dict) and row.get("name"):
            out[_norm_name(row["name"])] = row
    return out


def _auto_genres(name: str) -> list:
    tags = []
    for rx, tag in GENRE_RULES:
        if tag not in tags and rx.search(name or ""):
            tags.append(tag)
    return [g for g in GENRE_TAGS if g in tags]


def _auto_gender(name: str):
    for rx, g in GENDER_NAME_RULES:
        if rx.search(name or ""):
            return g
    return None


def build_teams_doc(events: list, profiles: dict, now: datetime.datetime):
    """이벤트 출연진에서 팀 목록을 만들고 성별·구분·장르·target_type을 붙인다.
    규칙: 수동 프로필(profiles) > 출처 기본값(수동 큐레이션 cat, 지하계 포털=underground) >
    이름 키워드(성별·장르) 만 사용한다. 판단 근거가 없으면 null/빈 목록으로 둔다."""
    info = {}
    for ev in events:
        cat = ev.get("cat")
        if cat == "oshi":          # 팝업·오시카츠 카드는 팀 이벤트가 아니다
            continue
        src = "portal" if ev.get("portal") else ("livehouse" if ev.get("auto") else "curated")
        names = []
        if src == "curated" and ev.get("artist"):
            names.append(_team_clean(ev["artist"]))
        for x in (ev.get("lineup") or []):
            names.append(_team_clean(x))
        for nm in names:
            if not nm or len(nm) > 40:
                continue
            key = _norm_name(nm)
            if not key:
                continue
            cur = info.setdefault(key, {"name": nm, "sources": set(), "curated_cats": set(), "events": 0})
            cur["sources"].add(src)
            if src == "curated":
                cur["curated_cats"].add(cat)
            cur["events"] += 1

    teams = []
    index = {}
    for key, cur in info.items():
        name = cur["name"]
        prof = profiles.get(key) or {}
        if "category" in prof:
            category = prof.get("category")
        elif cur["curated_cats"] & {"kpop", "jidol"}:
            category = "major"
        elif "chika" in cur["curated_cats"]:
            category = "underground"
        elif cur["sources"] & {"portal", "livehouse"}:
            category = "underground"     # 지하계 포털·라이브하우스 출처 기본값
        else:
            category = None
        if "gender" in prof:
            gender = prof.get("gender")
        else:
            gender = _auto_gender(name)
        if "genres" in prof:
            genres = [g for g in GENRE_TAGS if g in (prof.get("genres") or [])]
            genres += [g for g in (prof.get("genres") or []) if g not in genres]
        else:
            genres = _auto_genres(name)
        row = {
            "name": name,
            "gender": gender,
            "category": category,
            "genres": genres,
            "target_type": prof.get("target_type") or "idol",
            "sources": sorted(cur["sources"]),
            "eventCount": cur["events"],
            "evidence": prof.get("evidence", ""),
        }
        # 프로필 카드용 선택 필드 — 수동 확인 프로필에 있는 값만 그대로 옮긴다.
        for opt in TEAM_OPTIONAL_FIELDS:
            val = prof.get(opt)
            if opt == "links" and isinstance(val, dict):
                val = {k: v.strip() for k, v in val.items()
                       if isinstance(v, str) and v.strip().startswith(("https://", "http://"))}
            if opt == "photo" and isinstance(val, str):
                val = val.strip()
                if not val.startswith(("assets/", "https://", "http://")):
                    val = ""
            if val not in (None, "", [], {}):
                row[opt] = val
        # KO 표시용 이름 음역(원본 name·members 는 일본어 그대로 두고 표시 레이어만 추가)
        if has_ja(name):
            row["nameKo"] = ja_to_ko(name)
        mem = row.get("members")
        if isinstance(mem, list) and any(has_ja(str(m)) for m in mem):
            row["membersKo"] = [ja_to_ko(str(m)) for m in mem]
        teams.append(row)
        index[key] = row
    teams.sort(key=lambda r: (-r["eventCount"], r["name"]))
    counts = {
        "teams": len(teams),
        "gender": {k: sum(1 for t in teams if t["gender"] == k) for k in ("male", "female", "mixed", None)},
        "category": {k: sum(1 for t in teams if t["category"] == k) for k in ("underground", "major", None)},
        "genres": {g: sum(1 for t in teams if g in t["genres"]) for g in GENRE_TAGS},
        "target_type": {k: sum(1 for t in teams if t["target_type"] == k) for k in TARGET_TYPES},
        "with_genres": sum(1 for t in teams if t["genres"]),
    }
    counts["gender"] = {(k or "null"): v for k, v in counts["gender"].items()}
    counts["category"] = {(k or "null"): v for k, v in counts["category"].items()}
    doc = {"schema": 1, "generatedAt": now.isoformat(timespec="seconds"),
           "note": "팀 단위 속성. gender=male/female/mixed/null · category=underground/major/null · genres=複数タグ · target_type=idol/character/celebrity. 근거 없는 값은 비움(null/[]).",
           "counts": counts, "teams": teams}
    return doc, index


def event_team_attrs(ev: dict, index: dict) -> dict:
    if ev.get("cat") == "oshi":
        return {"genders": [], "categories": [], "genres": [], "targets": ["idol"]}
    names = []
    if ev.get("artist") and not ev.get("auto"):
        names.append(_team_clean(ev["artist"]))
    for x in (ev.get("lineup") or []):
        names.append(_team_clean(x))
    g, c, gn = [], [], []
    for nm in names:
        t = index.get(_norm_name(nm))
        if not t:
            continue
        if t.get("gender") and t["gender"] not in g:
            g.append(t["gender"])
        if t.get("category") and t["category"] not in c:
            c.append(t["category"])
        for x in (t.get("genres") or []):
            if x not in gn:
                gn.append(x)
    gn.sort(key=lambda x: GENRE_TAGS.index(x) if x in GENRE_TAGS else 99)
    targets = ["idol"]
    return {"genders": g, "categories": c, "genres": gn, "targets": targets}


def render_team_row(ev: dict) -> str:
    ta = ev.get("teamAttrs") or {}
    gmap = {"male": ("남성", "男性"), "female": ("여성", "女性"), "mixed": ("혼성", "混成")}
    cmap = {"underground": ("지하", "地下"), "major": ("메이저", "メジャー")}
    bits = ""
    for g in (ta.get("genders") or []):
        if g in gmap:
            bits += '<span class="act-chip team-chip" data-ko="%s" data-ja="%s">%s</span>' % (
                gmap[g][0], gmap[g][1], gmap[g][0])
    for c in (ta.get("categories") or []):
        if c in cmap:
            bits += '<span class="act-chip team-chip" data-ko="%s" data-ja="%s">%s</span>' % (
                cmap[c][0], cmap[c][1], cmap[c][0])
    for gn in (ta.get("genres") or []):
        ko = GENRE_LABEL_KO.get(gn, gn)
        bits += '<span class="act-chip genre-chip" data-ko="%s" data-ja="%s">%s</span>' % (esc(ko), esc(gn), esc(ko))
    if not bits:
        return ""
    return _ei_row("팀 정보", "チーム情報", bits)


# --------------------------------------------------------------------------- render

def dday_of(ev: dict, today: datetime.date):
    start = datetime.date.fromisoformat(ev["start"])
    end = datetime.date.fromisoformat(ev["end"])
    ds = (start - today).days
    de = (end - today).days
    if de < 0:
        return "종료", "past"
    if ds <= 0 <= de:
        return ("D-DAY" if start == end else "진행 중"), "live"
    return "D-%d" % ds, ("soon" if ds <= 14 else "")


def md(day: datetime.date) -> str:
    return "%d/%d" % (day.month, day.day)


# 아이돌 관련 키워드(공연명이 아이돌 무대임을 알려 주는 단서) — 시각적 구분용.
_IDOL_KW = re.compile(
    r"(?<![A-Za-z])(?:idol|live|fes|sp|girls|oneman|one[\s\-]?man)(?![A-Za-z])"
    r"|アイドル|아이돌|生誕|対バン|ワンマン|フェス|ガールズ|ライブ|推し|定期公演|単独公演|単独|단독",
    re.I,
)


def has_idol_keyword(ev: dict) -> bool:
    return bool(_IDOL_KW.search("%s %s" % (ev.get("artist") or "", ev.get("tour") or "")))


def highlight_idol_keyword(text) -> str:
    """공연명 안의 아이돌 키워드만 <mark class="kw-mark"> 로 감싸고 나머지는 HTML escape."""
    s = "" if text is None else str(text)
    out, pos = [], 0
    for m in _IDOL_KW.finditer(s):
        out.append(esc(s[pos:m.start()]))
        out.append('<mark class="kw-mark">%s</mark>' % esc(m.group(0)))
        pos = m.end()
    out.append(esc(s[pos:]))
    return "".join(out)


# --------------------------------------------------------------------------- event info (공연 상세)

_DETAIL_PLACEHOLDER_TIME = ("공식 안내 확인", "공식 일정 확인", "공식 스케줄 확인", "추후 공개",
                            "영업시간 내 상시", "운영시간 내 상시", "기간 한정 운영", "6일간 총 8공연")


def _info_chip(label, url, cls=""):
    lab_ko, lab_ja = _pair(label, "ticketLabel")
    t_ko, t_ja = "%s ↗" % lab_ko, "%s ↗" % lab_ja
    return ('<a class="info-chip%s" href="%s" target="_blank" rel="noopener" %s>%s</a>'
            % ((" " + cls) if cls else "", esc(url), _pair_attrs(esc(t_ko), esc(t_ja)), esc(t_ko)))


def _artist_link_chips(artist_links, mini: bool = False) -> str:
    """출연팀 공식 사이트·X·YouTube 링크 칩. 확인된 URL만 넘어온다.

    미니앱은 고유 링크 100개 상한이 있어 X 링크만 싣는다(기존 미니앱 카드와 동일).
    """
    out = []
    for al in artist_links or []:
        if not isinstance(al, dict):
            continue
        name = str(al.get("name") or "").strip()
        nm_ko, nm_ja = _pair(name, "artist")
        for kind, word_ko, word_ja in (("site", "공식 사이트", "公式サイト"), ("x", "X", "X"),
                                       ("youtube", "YouTube", "YouTube")):
            if mini and kind != "x":
                continue
            url = str(al.get(kind) or "").strip()
            if not url.startswith("http"):
                continue
            prefix = ('<span data-ko="%s" data-ja="%s">%s</span> ' % (esc(nm_ko), esc(nm_ja), esc(nm_ko))) if name else ""
            if word_ko == word_ja:
                inner = prefix + esc(word_ja)
            else:
                inner = prefix + '<span data-ko="%s" data-ja="%s">%s</span>' % (esc(word_ko), esc(word_ja), esc(word_ko))
            out.append('<a class="info-chip artist-chip" href="%s" target="_blank" rel="noopener">%s ↗</a>'
                       % (esc(url), inner))
    return "".join(out)


def _time_display(ev):
    """(표시문, 확인됨 여부)."""
    if ev.get("openTime") and ev.get("startTime"):
        return "OPEN %s / START %s" % (ev["openTime"], ev["startTime"]), True
    if ev.get("timeText"):
        return str(ev["timeText"]), True
    t = (ev.get("time") or "").strip()
    if t and t not in _DETAIL_PLACEHOLDER_TIME and re.search(r"\d{1,2}:\d{2}", t):
        return t, True
    return "", False


def event_has_detail(ev: dict) -> bool:
    return bool(ev.get("lineup") or ev.get("price") or ev.get("ticketLinks") or ev.get("artistLinks")
                or ev.get("openTime") or ev.get("timeText") or ev.get("detailUrl") or ev.get("station")
                or venue_info(ev.get("venue")))


def _ei_row(key_ko, key_ja, val_html, cls=""):
    return ('<div class="ei-row"><span class="ei-key" data-ko="%s" data-ja="%s">%s</span>'
            '<div class="ei-val%s">%s</div></div>'
            % (esc(key_ko), esc(key_ja), esc(key_ko), (" " + cls) if cls else "", val_html))


def render_event_info(ev: dict, mini: bool = False) -> str:
    """티켓 상세 안 「공연 정보」 블록. 값이 없는 줄은 아예 넣지 않는다.

    모든 값은 KO/JA 표시 쌍(data-ko/data-ja)으로 싣는다 — KO에 일본어, JA에 한글이 남지 않게.
    """
    rows = []

    lineup = [str(a).strip() for a in (ev.get("lineup") or []) if str(a).strip()]
    artist_chips = _artist_link_chips(ev.get("artistLinks"), mini=mini)
    if lineup or artist_chips:
        bits = []
        for a in lineup:
            nm_ko, nm_ja = _pair(a)
            if mini:
                bits.append('<span class="act-chip" %s>%s</span>'
                            % (_pair_attrs(esc(nm_ko), esc(nm_ja)), esc(nm_ko)))
            else:
                bits.append('<button type="button" class="act-chip team-link" data-team="%s" aria-haspopup="dialog" title="%s" %s>%s</button>'
                            % (esc(_team_clean(a) or a), esc(a), _pair_attrs(esc(nm_ko), esc(nm_ja)), esc(nm_ko)))
        acts_html = "".join(bits)
        if artist_chips:
            acts_html += '<span class="artist-links">%s</span>' % artist_chips
        rows.append(_ei_row("출연", "出演", acts_html))

    team_row = "" if mini else (render_team_row(ev) if "render_team_row" in globals() else "")
    if team_row:
        rows.append(team_row)

    time_val, time_ok = _time_display(ev)
    if time_ok:
        tv_ko, tv_ja = _pair(time_val, "time")
        rows.append(_ei_row("OPEN/START", "OPEN/START",
                            '<span %s>%s</span>' % (_pair_attrs(esc(tv_ko), esc(tv_ja)), esc(tv_ko)), "mono"))
    elif ev.get("auto"):
        rows.append(_ei_row("OPEN/START", "OPEN/START",
                            '<span data-ko="시간 미확인" data-ja="時間未確認">시간 미확인</span>', "muted"))

    price = (ev.get("price") or "").strip()
    if price:
        price_ja = (ev.get("price_ja") or "").strip()
        p_ko, p_ja = _pair(price, "price", ja=price_ja or None)
        rows.append(_ei_row("요금", "料金",
                            '<span %s>%s</span>' % (_pair_attrs(esc(p_ko), esc(p_ja)), esc(p_ko))))

    v = venue_info(ev.get("venue"))
    if v:
        venue_raw = ev.get("venue") or ""
        venue_ko, venue_ja = _pair(venue_raw, "venue", ja=v.get("name_ja") or venue_raw)
        venue_bits = '<span %s>%s</span>' % (_pair_attrs(esc(venue_ko), esc(venue_ja)), esc(venue_ko))
        venue_bits += venue_map_chip(ev.get("venue"), ev.get("region"), mini=mini)
        if v.get("address"):
            addr_ko = ja_to_ko(v["address"])
            venue_bits += '<span class="ei-sub" %s>%s</span>' % (_pair_attrs(esc(addr_ko), esc(v["address"])), esc(addr_ko))
        note = v.get("note_ko") or v.get("note_ja") or ""
        if note:
            note_ko, note_ja = _pair(note, ja=v.get("note_ja") or note)
            venue_bits += '<span class="ei-sub" %s>%s</span>' % (_pair_attrs(esc(note_ko), esc(note_ja)), esc(note_ko))
        rows.append(_ei_row("회장", "会場", venue_bits))
    elif ev.get("venue"):
        # 마스터에 없는 회장도 Google Maps 검색 링크가 있으면 회장 줄을 보여 준다.
        map_chip = venue_map_chip(ev.get("venue"), ev.get("region"), mini=mini)
        if map_chip:
            v_ko, v_ja = _pair(ev.get("venue"), "venue")
            rows.append(_ei_row("회장", "会場",
                                '<span %s>%s</span>%s' % (_pair_attrs(esc(v_ko), esc(v_ja)), esc(v_ko), map_chip)))

    if v and (v.get("access_ko") or v.get("access_ja")):
        access_ko_raw = "・".join(x for x in ((v.get("nearest_ko") or "").strip(), (v.get("access_ko") or "").strip()) if x)
        access_ja = "・".join(x for x in ((v.get("nearest_ja") or "").strip(), (v.get("access_ja") or "").strip()) if x)
        access_ko = ja_to_ko(access_ko_raw)
        rows.append(_ei_row("최근접역", "最寄駅",
                            '<span %s>%s</span>' % (_pair_attrs(esc(access_ko), esc(access_ja)), esc(access_ko))))
    elif ev.get("station"):
        st_ko, st_ja = _pair(ev["station"])
        rows.append(_ei_row("최근접역", "最寄駅", '<span %s>%s</span>' % (_pair_attrs(esc(st_ko), esc(st_ja)), esc(st_ko))))

    ticket_chips = "".join(_info_chip(l.get("label") or "티켓", l.get("url"), "ticket-chip")
                           for l in (ev.get("ticketLinks") or [])
                           if isinstance(l, dict) and str(l.get("url") or "").startswith("http"))
    if not ticket_chips and ev.get("detailUrl"):
        ticket_chips = _info_chip("공식 페이지", ev.get("detailUrl"), "ticket-chip")
    if ticket_chips:
        rows.append(_ei_row("티켓", "チケット", ticket_chips))

    if not rows:
        return ""
    return '<div class="event-info">%s</div>\n            ' % "".join(rows)


# --------------------------------------------------------------------------- affiliate strips

# 공연 카드 사이에 끼워 넣는 인라인 제휴 스트립 3종. 미니앱(idol-stay)의 검증된
# Travelpayouts 링크 7종을 그대로 쓴다(marker=810526 · sub_id=idol-stay).
AFF_STRIPS = {
    "train": {
        "after": 3,
        "title_ko": "🚄 간사이공항 → 시내 특급열차",
        "title_ja": "🚄 関空 → 市内 空港特急",
        "note_ko": "제휴 링크 예약 시 일정 수수료를 제공받습니다.",
        "note_ja": "提携リンク経由のご予約で報酬を受け取る場合があります。",
        "links": (
            ("rapit", "", "Klook 라피트 (공항→난바)",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Factivity%2F599-kansai-airport-namba-train-ticket-osaka%2F"),
            ("haruka", "", "Klook 하루카 (공항→오사카)",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fjapan-rail%2Fkansai-airport-station%2F29-osaka%2F"),
        ),
    },
    "esim": {
        "after": 9,
        "title_ko": "📶 공연장 데이터 걱정 끝 · 일본 eSIM",
        "title_ja": "📶 会場でも快適 · 日本eSIM",
        "note_ko": "제휴 링크 구매 시 일정 수수료를 제공받습니다.",
        "note_ja": "提携リンク経由のご購入で報酬を受け取る場合があります。",
        "links": (
            ("airalo", "esim", "Airalo 일본 eSIM",
             "https://airalo.tpx.lu/uiZa2jXY?u=https%3A%2F%2Fwww.airalo.com%2Fko%2Fjapan-esim"),
            ("yesim", "yesim", "Yesim 일본 eSIM",
             "https://yesim.tpx.lu/kVoUK8R2?u=https%3A%2F%2Fyesim.tech%2Fko%2Fcountry%2Fjapan%2F"),
        ),
    },
    "hotel": {
        "after": 16,
        "title_ko": "🏨 숙소 마감됐을 때 · 호텔 & 패스",
        "title_ja": "🏨 満室時の予備プラン · ホテル＆パス",
        "note_ko": "제휴 링크 예약 시 일정 수수료를 제공받습니다.",
        "note_ja": "提携リンク経由のご予約で報酬を受け取る場合があります。",
        "links": (
            ("ohotel", "", "Klook 오사카 호텔",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fhotels%2Fcity%2F28-osaka%2F"),
            ("thotel", "", "Klook 도쿄 호텔",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fhotels%2Fcity%2F26-tokyo%2F"),
            ("otrans", "", "Klook 오사카 교통·패스",
             "https://tp.media/r?campaign_id=137&marker=810526&p=4110&sub_id=idol-stay&trs=605563&u=https%3A%2F%2Fwww.klook.com%2Fko%2Fcity%2F28-osaka-things-to-do%2Fcate%2F1-transport%2F"),
        ),
    },
}
AFF_STRIP_AFTER = {spec["after"]: key for key, spec in AFF_STRIPS.items()}


def render_aff_strip(kind: str) -> str:
    """공연 카드 사이에 끼우는 인라인 제휴 스트립. 제목·PR·고지·버튼 모두 KO↔JA 전환 대상."""
    spec = AFF_STRIPS[kind]
    links = "\n".join(
        '          <a class="aff-btn%s" data-aff="%s" href="%s" rel="sponsored nofollow noopener">%s</a>'
        % ((" " + cls) if cls else "", key, href, esc(label))
        for key, cls, label, href in spec["links"]
    )
    return (
        '      <aside class="aff-inline" data-aff-strip="%s" aria-label="%s">\n'
        '        <div class="aff-inline-head">\n'
        '          <p class="aff-inline-title" data-ko="%s" data-ja="%s">%s</p>\n'
        '          <span class="aff-inline-pr" data-ko="제휴 링크" data-ja="PR">제휴 링크</span>\n'
        '        </div>\n'
        '        <div class="aff-grid">\n%s\n        </div>\n'
        '        <p class="aff-inline-note" data-ko="%s" data-ja="%s">%s</p>\n'
        '      </aside>'
    ) % (kind, esc(spec["title_ko"]),
         esc(spec["title_ko"]), esc(spec["title_ja"]), esc(spec["title_ko"]),
         links,
         esc(spec["note_ko"]), esc(spec["note_ja"]), esc(spec["note_ko"]))


def render_nook_status(ev: dict, av: dict, today: datetime.date, mini: bool = False) -> str:
    """카드 안 빈방 안내 블록. 난바 연계(오사카) 일정이 아니면 빈 문자열.

    미니앱(mini=True)은 고유 링크 100개 상한 때문에 방을 링크 대신 칩으로 보여 준다.
    """
    status = av["status"]
    if status not in ("open", "full", "unknown"):
        return ""
    ci = datetime.date.fromisoformat(av["stay"]["checkin"])
    co = datetime.date.fromisoformat(av["stay"]["checkout"])
    span = "%s~%s" % (md(ci), md(co))
    if status == "open":
        if mini:
            chips = " ".join('<span class="mini-room-chip">%s</span>' % esc(r["label"]) for r in av["freeRooms"])
        else:
            chips = " ".join(
                '<a class="mini-room-link" href="%s">%s</a>' % (esc(r["bookingUrl"]), esc(r["label"]))
                for r in av["freeRooms"]
            )
        return ('<div class="nook-status open-room"><strong>난바 추천 숙소 가능 %d실 (%s):</strong>'
                '<div class="mini-room-list">%s</div></div>' % (av["freeCount"], esc(span), chips))
    if status == "full":
        return ('<div class="nook-status full-room">추천 숙소는 해당 날짜(%s)에 예약 마감됐어. '
                '옆 버튼으로 주변 숙소를 볼 수 있어.</div>' % esc(span))
    return ('<div class="nook-status unknown-room">추천 숙소 빈방은 아직 확인 범위 밖이야(%s). '
            '옆 버튼으로 주변 숙소를 볼 수 있어.</div>' % esc(span))


def render_actions(ev: dict, av: dict, today: datetime.date, mini: bool = False) -> str:
    eid = esc(ev["id"])
    nights = av["stay"]["nights"]
    nearby = esc(av["nearbySearchUrl"])
    detail = '<button class="btn-detail" type="button" data-toggle="%s">상세 · 팁</button>' % eid
    status = av["status"]
    if status == "open":
        if mini:
            # 미니앱은 링크 100개 상한 때문에 '주변 검색' 링크를 생략한다.
            return (detail + "\n"
                    '            <a class="btn-airbnb nook-direct" href="%s">★ 추천 숙소 (%d실 가능)</a>'
                    % (esc(av["bookingUrl"]), av["freeCount"]))
        return (detail + "\n"
                '            <a class="btn-airbnb nook-direct" href="%s">★ 추천 숙소 (%d실 가능)</a>\n'
                '            <a class="btn-airbnb sub-search" href="%s">주변 검색</a>'
                % (esc(av["bookingUrl"]), av["freeCount"], nearby))
    if status == "full":
        return (detail + "\n"
                '            <span class="btn-airbnb full-badge">추천 숙소 마감</span>\n'
                '            <a class="btn-airbnb" href="%s">에어비앤비 (%d박)</a>' % (nearby, nights))
    return (detail + "\n"
            '            <a class="btn-airbnb" href="%s">에어비앤비 (%d박)</a>' % (nearby, nights))


def date_label_html(label: str) -> str:
    """날짜 라벨을 구간별 nowrap 스팬으로 감싼다.

    '2026.12.31(목)–1.1(금)' 처럼 범위가 길면 좁은 칸에서 '(금)'만 외롭게
    다음 줄로 떨어지던 문제를 막고, 줄바꿈은 '–' 앞뒤에서만 일어나게 한다.
    """
    s = "" if label is None else str(label)
    parts = s.split("–", 1)
    if len(parts) == 2:
        return ('<span class="nw">%s</span><span class="nw">–%s</span>'
                % (esc(parts[0]), esc(parts[1])))
    return '<span class="nw">%s</span>' % esc(s)


def render_card(ev: dict, av: dict, today: datetime.date, mini: bool = False) -> str:
    eid = esc(ev["id"])
    cat = esc(ev["cat"])
    cat_label = esc(ev.get("catLabel") or CAT_LABEL.get(ev["cat"], ev["cat"]))
    dd_label, dd_class = dday_of(ev, today)
    nook_pill = '\n              <span class="nook-pill">난바 연계</span>' if ev.get("nook") else ""
    overlap_pill = '\n              <span class="overlap-pill">🔥 동시 개최</span>' if ev.get("overlapNote") else ""
    is_auto = bool(ev.get("auto"))
    auto_pill = ('\n              <span class="auto-pill" data-ko="자동 수집" data-ja="自動収集">자동 수집</span>'
                 if is_auto else "")
    is_user = bool(ev.get("user"))
    user_pill = ('\n              <span class="fan-pill" data-ko="팬 제보" data-ja="ファン投稿">팬 제보</span>'
                 if is_user else "")
    fan_badge = ""
    if is_user and ev.get("fanBadge"):
        fan_badge = ('\n              <span class="vbadge %s" title="공식 X 게시물로 확인됨 / 公式Xの投稿で確認済み">%s ✓</span>'
                     % ("honnin" if ev["fanBadge"] == "本人" else "official", esc(str(ev["fanBadge"]))))
    kw_kw = has_idol_keyword(ev)
    kw_pill = ('\n              <span class="kw-pill" data-ko="🎤 아이돌 키워드" data-ja="🎤 アイドル系">🎤 아이돌 키워드</span>'
               if (kw_kw and not mini) else "")
    event_info = render_event_info(ev, mini=mini)
    info_pill = ('\n              <span class="info-pill" data-ko="ℹ️ 상세" data-ja="ℹ️ 詳細">ℹ️ 상세</span>'
                 if event_info else "")
    official_link = ""
    if ev.get("detailUrl") and not mini:
        if is_user:
            official_link = ('<a class="official-link" href="%s" target="_blank" rel="noopener" '
                             'data-ko="🔗 출처(공식) 링크에서 확인" data-ja="🔗 出典（公式）リンクで確認">'
                             '🔗 출처(공식) 링크에서 확인</a>\n            ' % esc(ev["detailUrl"]))
        else:
            official_link = ('<a class="official-link" href="%s" target="_blank" rel="noopener" '
                             'data-ko="🔗 공식 스케줄 페이지에서 확인" data-ja="🔗 公式スケジュールページで確認">'
                             '🔗 공식 스케줄 페이지에서 확인</a>\n            ' % esc(ev["detailUrl"]))

    overlap_box = ""
    if ev.get("overlapNote"):
        on_ko, on_ja = _pair(ev["overlapNote"], "overlapNote")
        ob_ko = '🔥 <strong>같은 날 동시 개최 · 수요 집중:</strong> %s' % esc(on_ko)
        ob_ja = '🔥 <strong>同日開催・需要集中：</strong> %s' % esc(on_ja)
        overlap_box = ('<div class="overlap-box" %s>%s</div>\n            '
                       % (_html_attrs(ob_ko, ob_ja), ob_ko))

    # 자동 수집·팬 제보 카드의 출처 설명·일반론 박스(추천 숙소·이동 포인트)는 싣지 않는다.
    # 손으로 고른 일정의 이동 포인트 팁만 그대로 유지한다.
    tip_title = ev.get("tipTitle")
    tip_text = ev.get("tip")
    if is_auto or is_user:
        tip_box = ""
    elif tip_title:
        tt_ko, tt_ja = _pair(tip_title, "tipTitle")
        if tip_text:
            tp_ko, tp_ja = _pair(tip_text, "tip")
            tip_inner = '<div %s>%s</div>' % (_pair_attrs(esc(tp_ko), esc(tp_ja)), esc(tp_ko))
        else:
            tip_inner = ""
        tip_box = ('<div class="access-box namba">\n'
                   '              <div class="access-title" %s>%s</div>\n'
                   '              %s\n'
                   '            </div>\n            ' % (_pair_attrs(esc(tt_ko), esc(tt_ja)), esc(tt_ko), tip_inner))
    elif tip_text:
        tp_ko, tp_ja = _pair(tip_text, "tip")
        tip_box = ('<div class="access-box">\n'
                   '              <div %s>%s</div>\n'
                   '            </div>\n            ' % (_pair_attrs(esc(tp_ko), esc(tp_ja)), esc(tp_ko)))
    else:
        tip_box = ""

    nook_status = render_nook_status(ev, av, today, mini=mini)
    if nook_status:
        nook_status += "\n            "

    ci = datetime.date.fromisoformat(av["stay"]["checkin"])
    co = datetime.date.fromisoformat(av["stay"]["checkout"])
    nights = av["stay"]["nights"]
    stay_ko = "%s → %s (%d박, 성인 2명 기본)" % (ci.isoformat(), co.isoformat(), nights)
    stay_ja = "%s → %s（%d泊・大人2名基本）" % (ci.isoformat(), co.isoformat(), nights)

    time_ko, time_ja = _pair(ev.get("time") or "", "time")
    note_ko, note_ja = _pair(ev.get("ticketNote") or "", "ticketNote")
    box_ko = ('<strong>시간:</strong> %s · <strong>메모:</strong> %s<br>\n'
              '              <strong>연동 숙박:</strong> %s' % (esc(time_ko), esc(note_ko), esc(stay_ko)))
    box_ja = ('<strong>時間：</strong> %s · <strong>メモ：</strong> %s<br>\n'
              '              <strong>連携宿泊：</strong> %s' % (esc(time_ja), esc(note_ja), esc(stay_ja)))
    detail_box_attrs = _html_attrs(box_ko, box_ja)

    alt_btn = ""
    if nights > 1 and not mini:
        alt_url = search_url(ev.get("searchQuery") or ev["venue"], ci, ci + datetime.timedelta(days=1), 2)
        alt_btn = ('<a class="btn-airbnb alt" href="%s">첫날 1박 (%s)</a>\n            '
                   % (esc(alt_url), md(ci)))

    map_chip = venue_map_chip(ev.get("venue"), ev.get("region"), "meta-map", mini=mini)
    venue_map = ('\n              ' + map_chip) if map_chip else ""
    ta = ev.get("teamAttrs") or {}
    ta_gender = esc("|".join(ta.get("genders") or []))
    ta_category = esc("|".join(ta.get("categories") or []))
    ta_genres = esc("|".join(ta.get("genres") or []))
    ta_target = esc("|".join(ta.get("targets") or ["idol"]))

    # --- 표시 텍스트 KO/JA 쌍 ---
    artist_ko, artist_ja = _pair(ev["artist"], "artist")
    artist_ko_html = esc(artist_ko)
    artist_ja_html = highlight_idol_keyword(artist_ja) if kw_kw else esc(artist_ja)
    artist_attrs = _html_attrs(artist_ko_html, artist_ja_html)

    tour_ko, tour_ja = _pair(ev.get("tour") or "", "tour")
    tour_attrs = _pair_attrs(esc(tour_ko), esc(tour_ja))

    vinfo = venue_info(ev.get("venue"))
    venue_ko, venue_ja = _pair(ev.get("venue") or "", "venue",
                               ja=(vinfo.get("name_ja") if vinfo else None) or None)
    venue_attrs = _pair_attrs(esc(venue_ko), esc(venue_ja))

    return """      <article class="ticket%(auto_cls)s%(user_cls)s" data-id="%(eid)s" data-cat="%(cat)s" data-region="%(region)s" data-nook="%(nook_flag)s" data-auto="%(auto_flag)s" data-user="%(user_flag)s" data-search="%(search)s" data-gender="%(ta_gender)s" data-category="%(ta_category)s" data-genres="%(ta_genres)s" data-target="%(ta_target)s" data-month="%(month)s">
        <div class="ticket-main" data-toggle="%(eid)s">
          <div class="ticket-row-top">
            <div class="tags">
              <span class="dday %(dd_class)s">%(dd_label)s</span>
              <span class="cat-pill %(cat)s">%(cat_label)s</span>
              <span class="region-pill">%(region_label)s</span>%(nook_pill)s%(overlap_pill)s%(auto_pill)s%(user_pill)s%(fan_badge)s%(kw_pill)s%(info_pill)s
            </div>
            <button class="star-btn" type="button" data-fav="%(eid)s" aria-label="관심 일정 찜하기">☆</button>
          </div>
          <h2 class="artist" %(artist_attrs)s>%(artist_html)s</h2>
          <p class="tour" %(tour_attrs)s>%(tour)s</p>
          <div class="meta-grid">
            <div class="meta-item">
              <div class="meta-lbl">날짜 · 기간</div>
              <div class="meta-val mono">%(date_label)s</div>
            </div>
            <div class="meta-item">
              <div class="meta-lbl">장소</div>
              <div class="meta-val" %(venue_attrs)s>%(venue)s</div>%(venue_map)s
            </div>
          </div>
        </div>
        <div class="ticket-stub">
          <div class="ticket-detail">
            %(event_info)s%(overlap_box)s%(tip_box)s%(nook_status)s%(official_link)s<div class="access-box" %(detail_box_attrs)s>
              %(detail_box_ko)s
            </div>
            %(alt_btn)s
          </div>
          <div class="stub-actions">
            %(actions)s
          </div>
        </div>
      </article>""" % {
        "eid": eid,
        "cat": cat,
        "auto_cls": " auto" if is_auto else "",
        "user_cls": " user" if is_user else "",
        "auto_flag": "1" if is_auto else "0",
        "user_flag": "1" if is_user else "0",
        "auto_pill": auto_pill,
        "user_pill": user_pill,
        "fan_badge": fan_badge,
        "kw_pill": kw_pill,
        "info_pill": info_pill,
        "event_info": event_info,
        "official_link": official_link,
        "region": esc(ev["region"]),
        "nook_flag": "1" if ev.get("nook") else "0",
        "search": esc(_search_text(ev)),
        "ta_gender": ta_gender,
        "ta_category": ta_category,
        "ta_genres": ta_genres,
        "ta_target": ta_target,
        "month": esc(str(ev.get("start") or "")[:7]),
        "dd_class": dd_class,
        "dd_label": esc(dd_label),
        "cat_label": cat_label,
        "region_label": esc(ev.get("regionLabel") or ev["region"]),
        "nook_pill": nook_pill,
        "overlap_pill": overlap_pill,
        "artist_attrs": artist_attrs,
        "artist_html": artist_ko_html,
        "tour_attrs": tour_attrs,
        "tour": esc(tour_ko),
        "date_label": date_label_html(ev.get("dateLabel") or ev["start"]),
        "venue_attrs": venue_attrs,
        "venue": esc(venue_ko),
        "venue_map": venue_map,
        "overlap_box": overlap_box,
        "tip_box": tip_box,
        "nook_status": nook_status,
        "detail_box_attrs": detail_box_attrs,
        "detail_box_ko": box_ko,
        "alt_btn": alt_btn,
        "actions": render_actions(ev, av, today, mini=mini),
    }


def render_page(template: str, events: list, availability: list, today: datetime.date, updated: str) -> str:
    av_by_id = {a["id"]: a for a in availability}
    chunks = []
    for idx, ev in enumerate(events, 1):
        chunks.append(render_card(ev, av_by_id[ev["id"]], today))
        strip_kind = AFF_STRIP_AFTER.get(idx)
        if strip_kind and idx < len(events):
            chunks.append(render_aff_strip(strip_kind))
    cards = "\n".join(chunks)

    starts = [datetime.date.fromisoformat(e["start"]) for e in events]
    ends = [datetime.date.fromisoformat(e["end"]) for e in events]
    span = "%s–%s" % (min(starts).strftime("%Y.%m"), max(ends).strftime("%Y.%m"))
    osaka = sum(1 for e in events if e["region"] == "osaka")
    kobe = sum(1 for e in events if e["region"] == "kobe")
    chika = sum(1 for e in events if e["cat"] in ("chika", "oshi"))
    auto_count = sum(1 for e in events if e.get("auto"))
    user_count = sum(1 for e in events if e.get("user"))

    tokens = {
        "<!--IDOL_CARDS-->": cards,
        "__IDOL_SPAN__": span,
        "__IDOL_TOTAL__": str(len(events)),
        "__IDOL_AUTO__": str(auto_count),
        "__IDOL_USER__": str(user_count),
        "__IDOL_OSAKA__": str(osaka),
        "__IDOL_OSAKA_LABEL__": "오사카 (고베 %d)" % kobe,
        "__IDOL_OSAKA_LABEL_JA__": "大阪（神戸 %d）" % kobe,
        "__IDOL_CHIKA__": str(chika),
        "__IDOL_DATE__": today.isoformat(),
        "__IDOL_MONTH__": today.strftime("%Y-%m"),
    }
    out = template
    for token, value in tokens.items():
        if token not in out:
            raise SourceError("template placeholder missing: %s" % token)
        out = out.replace(token, value)
    # 푸터 자동 갱신 문구가 빠지면서 갱신 시각 토큰은 선택값이 됐다(남아 있으면 채워 준다).
    out = out.replace("__IDOL_UPDATED__", updated)
    return out


def public_safety_violations(text: str) -> list:
    hits = []
    for m in _ROOM_NO.finditer(text):
        hits.append("room-number")
        break
    if _ICS_TRACE.search(text):
        hits.append("ical-trace")
    return hits


# --------------------------------------------------------------------------- main

def choose_source(env_value: str) -> str:
    value = (env_value or "auto").strip().lower()
    if value not in ("auto", "ics", "csv"):
        raise SourceError("unknown IDOL_SOURCE %r" % value)
    if value == "auto":
        return "ics" if (os.environ.get("GOOGLE_SA_JSON") or "").strip() else "csv"
    return value


def write_if_changed(path: str, content: str) -> bool:
    try:
        with open(path, encoding="utf-8") as handle:
            if handle.read() == content:
                return False
    except FileNotFoundError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.replace(tmp, path)
    return True


def _gate_age_minutes(now: datetime.datetime):
    """직전 생성 시각(data/idol_availability.json 의 generatedAt) 이후 몇 분인지."""
    try:
        doc = load_json(OUT_JSON)
        prev = datetime.datetime.fromisoformat(doc.get("generatedAt") or "")
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=JST)
        return (now - prev).total_seconds() / 60.0
    except Exception:
        return None


def inputs_hash() -> str:
    """수동 일정·템플릿·방 설정이 바뀌었는지 가르는 짧은 지문(게이트 무시용).

    해시 16진수 문자열이 공개 안전 가드의 호실 번호 패턴(705·802·803·805·702)과
    우연히 겹치면 출력이 가드에 막히므로, 겹치지 않을 때까지 소금을 더해 다시 해시한다.
    """
    digest = hashlib.sha256()
    for path in (EVENTS_PATH, TEMPLATE_PATH, CONFIG_PATH, USER_EVENTS_PATH):
        try:
            with open(path, "rb") as handle:
                digest.update(handle.read())
        except OSError:
            pass
    base = digest.hexdigest()
    h = base[:16]
    salt = 0
    while _ROOM_NO.search(h):
        salt += 1
        h = hashlib.sha256((base + ":salt%d" % salt).encode("ascii")).hexdigest()[:16]
    return h


def _gate_input_hash():
    try:
        return load_json(OUT_JSON).get("inputHash")
    except Exception:
        return None


def main(argv=None) -> int:
    try:
        now = datetime.datetime.now(JST)
        today = now.date()
        updated = now.strftime("%Y-%m-%d %H:%M JST")
        dry = os.environ.get("DRY_RUN", "") == "1"
        cur_hash = inputs_hash()

        try:
            gate = int(os.environ.get("IDOL_GATE_MINUTES", "25"))
        except ValueError:
            gate = 25
        if gate > 0 and not dry and os.environ.get("IDOL_FORCE", "") != "1":
            age = _gate_age_minutes(now)
            if age is not None and 0 <= age < gate:
                if _gate_input_hash() == cur_hash:
                    print("IDOL_STAY deferred gate age=%.1f min (< %d)" % (age, gate))
                    return 0
                print("IDOL_STAY gate bypass: inputs changed")

        cfg = load_json(CONFIG_PATH)
        rooms = load_rooms(cfg)
        events_doc = load_json(EVENTS_PATH)
        curated = events_doc.get("events") or []
        if not curated:
            raise SourceError("data/idol_events.json has no events")
        template = open(TEMPLATE_PATH, encoding="utf-8").read()

        # 라이브하우스 공식 스케줄 자동 수집(기본 켜짐). 실패해도 수동 일정으로 계속 간다.
        auto_events = []
        auto_report = {"status": "off"}
        if os.environ.get("IDOL_LIVEHOUSE", "1").strip() != "0":
            prev_auto = load_auto_events()
            auto_events, auto_report = collect_livehouse_auto(curated, today, now, prev_events=prev_auto)
            print("IDOL_LIVEHOUSE status=%s pages_ok=%d pages_failed=%d entries=%d kept=%d dropped_past=%d dropped_curated=%d dropped_same=%d" % (
                auto_report.get("status"), auto_report.get("pages_ok", 0), auto_report.get("pages_failed", 0),
                auto_report.get("entries", 0), auto_report.get("kept", 0), auto_report.get("dropped_past", 0),
                auto_report.get("dropped_curated", 0), auto_report.get("dropped_same", 0)))
            if auto_report.get("status") == "ok":
                print("IDOL_DETAIL cached=%d fetched=%d failed=%d" % (
                    auto_report.get("detail_cached", 0), auto_report.get("detail_fetched", 0),
                    auto_report.get("detail_failed", 0)))
            if auto_report.get("status") != "ok":
                if auto_report.get("errors"):
                    print("IDOL_LIVEHOUSE errors=" + "; ".join(auto_report["errors"][:4]))
                auto_events = load_auto_events()
                print("IDOL_LIVEHOUSE fallback previous=%d" % len(auto_events))
        # 전국 집계 포털(오사카 우선) — 12시간 캐시. 25분 게이트마다 긁지 않는다.
        portal_events, portal_report, portal_text = ([], {"status": "off"}, None)
        if os.environ.get("IDOL_PORTAL", "1").strip() != "0":
            try:
                portal_events, portal_report, portal_text = load_portal_events(today, now, dry=dry)
                print("IDOL_PORTAL status=%s sources=%s records=%d unique=%d dup=%d events_now=%d" % (
                    portal_report.get("status"),
                    ",".join("%s:%s" % (k, (v or {}).get("records", "?"))
                             for k, v in (portal_report.get("sources") or {}).items()),
                    portal_report.get("records_total", portal_report.get("unique_events", 0)),
                    portal_report.get("unique_events", 0),
                    portal_report.get("duplicates_removed", 0),
                    len(portal_events)))
            except Exception as exc:  # noqa: BLE001 - 포털 실패는 수동·라이브하우스 일정만으로 계속
                print("IDOL_PORTAL error %s" % type(exc).__name__)
                portal_events, portal_report, portal_text = [], {"status": "error"}, None

        events, merge_report = merge_all_events(curated, auto_events, portal_events)
        print("IDOL_MERGE portal_kept=%d portal_dropped=%d total=%d" % (
            merge_report["portal_kept"], merge_report["portal_dropped"], len(events)))
        # 팬 제보(반영済) 공연 — 운영이 확인한 것만. 실패해도 기본 일정은 그대로.
        user_report = {"user_kept": 0, "user_dropped": 0}
        if os.environ.get("IDOL_USER_EVENTS", "1").strip() != "0":
            try:
                user_events = load_user_events(today)
                if user_events:
                    events, user_report = merge_user_events(events, user_events)
            except Exception as exc:  # noqa: BLE001 - 제보 파일 문제로 페이지 전체가 멈추지 않게
                print("IDOL_USER error %s" % type(exc).__name__)
        print("IDOL_USER kept=%d dropped=%d total=%d" % (
            user_report["user_kept"], user_report["user_dropped"], len(events)))

        # 팀 속성(성별·구분·장르·target_type) → data/idol_teams.json + 카드 data-* 속성
        teams_doc, teams_index = build_teams_doc(events, load_team_profiles(), now)
        for ev in events:
            ev["teamAttrs"] = event_team_attrs(ev, teams_index)
        teams_text = json.dumps(teams_doc, ensure_ascii=False, indent=1) + "\n"
        tc = teams_doc["counts"]
        print("IDOL_TEAMS teams=%d gender=%s category=%s genres=%s target=%s" % (
            tc["teams"], tc["gender"], tc["category"], tc["genres"], tc["target_type"]))

        preserve_availability = os.environ.get("IDOL_PRESERVE_AVAILABILITY", "").strip() == "1"
        avail = {}
        if preserve_availability:
            # 라이브 빈방 재계산을 건너뛰고 직전 공개 JSON(예: ics 기반)을 보존한다.
            # GOOGLE_SA_JSON 없는 수동 배포(publish_idol.sh)에서 csv 로 강등되지 않게.
            try:
                prev_doc = load_json(OUT_JSON)
            except Exception:
                prev_doc = {}
            source = prev_doc.get("source") or "ics"
            window = prev_doc.get("sourceWindow") or {"from": None, "to": None}
            availability = build_availability_preserved(events, rooms, today, prev_doc)
            print("IDOL_AVAIL preserve=1 source=%s window=%s~%s" % (
                source, window.get("from"), window.get("to")))
        else:
            source = choose_source(os.environ.get("IDOL_SOURCE", "auto"))

            stays = [resolve_stay(ev, today)[:2] for ev in events]
            lo = min(ci for ci, _ in stays)
            hi = max(co for _, co in stays) - datetime.timedelta(days=1)

            if source == "ics":
                avail = load_blocked_ics(rooms, lo, hi)
                window = {"from": lo.isoformat(), "to": hi.isoformat()}
            else:
                codes = load_sheet_codes(cfg)
                avail = {"codes": codes}
                days = sorted({d for table in codes.values() for d in table})
                window = {"from": days[0] if days else None, "to": days[-1] if days else None}

            availability = build_availability(events, rooms, source, avail, today)
        summary = summarize(events, availability)
        summary["auto"] = sum(1 for e in events if e.get("auto"))
        summary["portal"] = len(portal_events)
        summary["user"] = sum(1 for e in events if e.get("user"))
        doc = {
            "schema": 1,
            "generatedAt": now.isoformat(timespec="seconds"),
            "today": today.isoformat(),
            "inputHash": cur_hash,
            "source": source,
            "sourceWindow": window,
            "summary": summary,
            "rooms": [public_room(r) for r in rooms],
            "events": availability,
        }
        json_text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
        html_text = render_page(template, events, availability, today, updated)

        auto_doc_text = None
        if auto_report.get("status") == "ok":
            last = max([datetime.date.fromisoformat(e["end"]) for e in curated] + [today])
            mm = month_list(today, last)
            auto_doc = {
                "schema": 1,
                "generatedAt": now.isoformat(timespec="seconds"),
                "source": "osaka livehouse official calendars (clubdrop.jp, beyond-osaka.jp, osaka-varon.jp, osaka-zeela.jp, vijon.jp, bangboo.jp)",
                "venues": [{"key": v["key"], "name": v["name"],
                            "calendar": ".../schedule/calendar/{year}/{month:02d}/"} for v in LIVEHOUSES],
                "window": {"from": "%04d-%02d" % mm[0], "to": "%04d-%02d" % mm[-1]},
                "report": {k: auto_report.get(k) for k in ("months", "pages_ok", "pages_failed", "entries",
                                                           "kept", "dropped_past", "dropped_curated",
                                                           "dropped_same", "detail_cached", "detail_fetched",
                                                           "detail_failed", "keyword_filtered", "skipped", "errors")},
                "events": auto_events,
            }
            auto_doc_text = json.dumps(auto_doc, ensure_ascii=False, indent=1) + "\n"

        checks = [("data/idol_availability.json", json_text), ("idol-stay.html", html_text)]
        if auto_doc_text is not None:
            checks.append(("data/idol_events_auto.json", auto_doc_text))
        if portal_text is not None:
            checks.append(("data/idol_portal_events.json", portal_text))
        checks.append(("data/idol_teams.json", teams_text))
        for name, text in checks:
            bad = public_safety_violations(text)
            if bad:
                raise SourceError("public safety guard tripped in %s: %s" % (name, ",".join(bad)))

        print("IDOL_STAY source=%s window=%s~%s events=%d(auto %d) open=%d full=%d unknown=%d ended=%d na=%d" % (
            source, window.get("from"), window.get("to"), summary["events"], summary["auto"], summary["open"],
            summary["full"], summary["unknown"], summary["ended"], summary["na"]))
        for a in availability:
            if a["status"] == "open":
                print("  OPEN %s %s~%s %d실 %s" % (
                    a["id"], a["stay"]["checkin"], a["stay"]["checkout"], a["freeCount"],
                    ", ".join(r["short"] for r in a["freeRooms"])))
        if source == "ics" and avail.get("empties"):
            print("  empty calendars (confirmed twice): %d" % len(avail["empties"]))

        if dry:
            print("DRY_RUN: files not written")
            return 0

        try:
            wrote = []
            if auto_doc_text is not None:
                wrote.append(write_if_changed(AUTO_EVENTS_PATH, auto_doc_text))
            if portal_text is not None:
                wrote.append(write_if_changed(PORTAL_PATH, portal_text))
            wrote.append(write_if_changed(TEAMS_PATH, teams_text))
            wrote.append(write_if_changed(OUT_JSON, json_text))
            wrote.append(write_if_changed(OUT_HTML, html_text))
        except OSError as exc:
            print("FAIL write: %s" % type(exc).__name__)
            return 3
        print("IDOL_STAY_FILES " + " ".join("%s=%s" % (k, "changed" if w else "same") for k, w in zip(("auto", "portal", "teams", "json", "html")[-len(wrote):], wrote)))
        return 0
    except SourceError as exc:
        print("FAIL " + scrub(exc))
        return 2
    except Exception as exc:  # noqa: BLE001 - workflow log must stay one clean line
        print("FAIL unexpected " + scrub("%s: %s" % (type(exc).__name__, exc)))
        return 2


if __name__ == "__main__":
    sys.exit(main())
