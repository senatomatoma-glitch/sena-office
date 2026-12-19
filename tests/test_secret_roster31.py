"""Synthetic /list/ and homepage fixtures for the two official roster layouts."""
import test_secret_fetch_efficiency as fx


def member(uid, name, details='', age='30'):
    return (f'<li class="profile"><a href="/list/profile?uid={uid}">'
            f'<h3 class="name"><span>{name}</span><span>（{age}歳）</span></h3>'
            f'<p>T.160</p>{details}</a></li>')


class OfficialRosterTests(fx.NoNetworkTest):
    def test_homepage_room_cards_keep_their_existing_schema(self):
        homepage = '<li class="room1"><h3>Test A (30)</h3><p>T.163</p><h4>11:00～18:00</h4></li>'
        self.assertEqual(fx.fetch.parse_femmefatale(homepage), {
            'TestA': dict(name='Test A', age=30, cup=None, height=163,
                          today=dict(open='11:00', close='18:00'))})

    def test_boundaries_keep_today_and_future_ranges_separate(self):
        body = (member(10, 'Test A') + member(11, 'Test B', '<span>次回 12/18(金) 13:00-19:00</span>')
                + member(12, 'Test C', '<span>本日</span><span>17:00～29:00</span>受付終了')
                + member(13, 'Test D', '本日 12:76-23:00') + member(14, 'Test E', '11:00-19:00'))
        rows = fx.fetch.parse_femmefatale(body)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows['TestC']['pid'], '12')
        self.assertEqual(rows['TestC']['today'], dict(open='17:00', close='29:00', soldout=True))
        for key in ('TestA', 'TestB', 'TestD', 'TestE'):
            self.assertIsNone(rows[key]['today'])

    def test_profile_anchors_and_sibling_headings_stay_within_one_card(self):
        body = ("""<a class='row' href='https://femmefatale-osaka.com/list/profile?uid=21'>
                   <h3>Test A<span>(31)</span></h3><span>本日 09:00〜16:30</span></a>
                   <li><a href="./profile?uid=22"><img></a><h3>Test B(29)</h3></li>""")
        rows = fx.fetch.parse_femmefatale(body)
        self.assertEqual(rows['TestA']['today']['open'], '09:00')
        self.assertEqual(rows['TestB']['pid'], '22')
        self.assertIsNone(rows['TestB']['today'])

    def test_missing_ambiguous_or_foreign_identity_cannot_create_rows(self):
        for source in ('<li><h3>Test A(30)</h3></li>', member('bad', 'Test A'),
                       member(1, 'Test A', age=''), member(2, ''),
                       member(3, 'Test C').replace('/list/', 'https://example.test/list/'),
                       member(4, 'Test D', '<h3>Other(27)</h3>'),
                       member(5, 'Test E', '<a href="/list/profile?uid=6">Other</a>'),
                       '<script>' + member(7, 'Test F') + '</script>'):
            with self.subTest(source=source):
                self.assertEqual(fx.fetch.parse_femmefatale(source), {})

    def test_large_list_keeps_individual_shift_evidence(self):
        body = ''.join(member(i, f'Test{i}', '本日 11:00-18:00' if i < 23 else
                              '次回 12/18(金) 11:00-18:00' if i < 37 else '') for i in range(82))
        rows = fx.fetch.parse_femmefatale(body)
        self.assertEqual(len(rows), 82)
        self.assertEqual(sum(bool(row['today']) for row in rows.values()), 23)
