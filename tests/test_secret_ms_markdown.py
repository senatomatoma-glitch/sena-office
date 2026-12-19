"""Offline reader fixtures. No real people, source responses or network calls."""
import unittest

import test_secret_fetch_efficiency as fx


SHOP = 'https://ranking-mensesthe.jp/shop/42/'
CAST = ('URL Source: ' + SHOP + 'cast/\nMarkdown Content:\n'
        '## ![Image 1](https://example.test/icon)女の子一覧 GIRLS LIST\n')
RANK = 'URL Source: ' + SHOP + '\nMarkdown Content:\n### 本指名ランキング\n'
MEMBER = '本日出勤 新人 C 【Synthetic A】 60分12,000円(30) T:160 B:80 W:60 H:90 受付終了 12:00 ▶︎ 25:00'
TOP = '出勤中 1 Synthetic A　60分12000円 C 30歳/160cm B:80 W:60 H:90'
SECOND = '2 Synthetic B - 31歳/-cm B:- W:- H:-'


def card(pid, label, shop=SHOP):
    return f'[![Image 9: ignored](https://example.test/photo.jpg) {label}]({shop}{pid}/)\n'


class ReaderParsingTests(fx.NoNetworkTest):
    def test_cast_reads_only_canonical_shop_cards_and_preserves_sold_out(self):
        text = (CAST + card(10, MEMBER.replace(' T:', '\n\nT:'))
                + card(11, '- Synthetic B(-) T:- B:- W:- H:-')
                + card(12, MEMBER, 'https://ranking-mensesthe.jp/shop/43/')
                + '### 出勤予定\n' + card(13, MEMBER))
        rows = fx.fetch.parse_ms_cast_markdown(text, 42)
        self.assertEqual(set(rows), {'10', '11'})
        row = rows['10']
        self.assertEqual((row['name'], row['price60'], row['new']), ('Synthetic A', 12000, True))
        self.assertEqual((row['age'], row['height'], row['bust']), (30, 160, 80))
        self.assertEqual(row['img'], 'https://example.test/photo.jpg')
        self.assertEqual((row['today']['open'], row['today']['close']), ('12:00', '25:00'))
        self.assertTrue(row['today']['soldout'])
        self.assertIsNone(rows['11']['age'])
        self.assertFalse(rows['11']['today']['open'])

    def test_cast_requires_today_evidence_and_valid_hours_to_show_availability(self):
        for member in (MEMBER.replace('本日出勤', ''), MEMBER.replace('12:00', '11:72')):
            row = fx.fetch.parse_ms_cast_markdown(CAST + card(10, member.replace('受付終了', '')), 42)['10']
            self.assertFalse(row['today']['open'])

    def test_rank_is_explicit_deduplicated_and_sorted(self):
        for title in ('本指名', '本日オススメ', '店長オススメ'):
            text = (RANK.replace('本指名', title) + '1. ' + card(11, SECOND) + '2. ' + card(10, TOP)
                    + card(10, TOP) + '### 出勤予定\n' + card(99, TOP))
            self.assertEqual(fx.fetch.parse_ms_ranking_markdown(text, '42'), [
                dict(pid='10', rank=1, name='Synthetic A'),
                dict(pid='11', rank=2, name='Synthetic B')])

    def test_unrelated_or_malformed_sections_never_report_success(self):
        for body in ('', 'Markdown Content:\n', CAST, RANK, '### 説明\n' + card(10, MEMBER),
                     CAST.replace('/42/', '/99/') + card(10, MEMBER),
                     CAST + card(10, MEMBER) + card(11, 'Unknown(30) T:160 B:80')):
            self.assertEqual(fx.fetch.parse_ms_cast_markdown(body, 42), {})
        for body in ('', RANK, RANK + card(11, SECOND), RANK + card(10, TOP) + card(11, TOP),
                     RANK + card(10, TOP) + card(10, SECOND), RANK + '1. ' + card(10, TOP.split('1 ')[1])):
            self.assertEqual(fx.fetch.parse_ms_ranking_markdown(body, 42), [])

    def test_collector_selects_reader_for_jina_and_rejects_an_empty_rank(self):
        runner = fx.MainCollectionTests()
        self.addCleanup(runner.doCleanups)
        runner.setUp()
        runner.tasks = [dict(kind='ms_cast', shop='a', ms='42', url=SHOP + 'cast/'),
                        dict(kind='ms_rank', shop='a', ms='42', url=SHOP)]
        pages = {SHOP + 'cast/': CAST + card(10, MEMBER), SHOP: RANK + card(10, TOP)}
        runner.get.side_effect = lambda url, timeout=20: dict(
            fx.response(url, text=pages.get(url, 'synthetic week')), method='jina')
        live = runner.collect()
        self.assertEqual(live['meta']['collection_quality']['state'], 'complete')
        self.assertEqual(live['shop_status']['a']['ms_cast'], 1)
        self.assertEqual(live['shop_status']['a']['ms_rank'][0]['rank'], 1)
        pages[SHOP] = RANK
        live = runner.collect()
        self.assertEqual(live['meta']['collection_quality']['failed'], 1)
        self.assertFalse(live['shop_status']['a'].get('ms_rank'))
