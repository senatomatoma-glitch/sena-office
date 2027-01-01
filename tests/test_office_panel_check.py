"""Exercise isolated DOM matching without a browser or any real sheet data."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import office_panel_check as panels


class PanelChecks(unittest.TestCase):
    def test_only_navigation_controls_clicked_and_no_private_diagnostics(self):
        page = Mock()
        with redirect_stdout(StringIO()) as log:
            panels.verify_panels(page)
            self.assertEqual([call.args[0] for call in page.locator.call_args_list],
                             ["#subtab-o-btn", 'button[data-tab="meeting"]', 'button[data-tab="briefing"]'])
            page.wait_for_function.side_effect = RuntimeError("private row")
            with self.assertRaisesRegex(RuntimeError, "^OFFICE_PANEL_RENDER_UNVERIFIED$"):
                panels.verify_panels(page)
            self.assertNotIn("private row", log.getvalue())

    def test_optional_and_collapsed_fields_local_updates_and_missing_content(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")

        def section(start, end):
            i = html.index(start)
            return html[i:html.index(end, i)]

        script = ("const matches = " + panels.PANEL_MATCH + ";\n"
                  + section("function strHash36(", "function deleteBrief(")
                  + section("function briefWhen(", "const BRIEF_DEFAULT_STYLE")
                  + section("function loungeParseTs(", "function loungeShortTitle(")) + r"""
const assert = require('node:assert/strict');
const DATA = {opinions:[], lounge:[], ceo_briefings:[]};
const hidden = [];
const localStorage = {getItem: () => JSON.stringify(hidden)};
const window = {_liveLounge:[]};
const pending = [];
function loadLoungePending() { return pending; }
const el = (text, children={}) => ({
    innerText:text, textContent:text, checkVisibility:()=>true,
    getBoundingClientRect:()=>({width:100,height:14}),
    querySelector:k=>children[k] || null, querySelectorAll:k=>children[k] || []
});
const opinions={'.empty-card':el('empty')}, lounge={'.empty-card':el('empty')};
const briefing={'.card .t-title':el('waiting')};
const docChildren = {
    '#tab-queue.active #opinions-list':el('',opinions),
    '#tab-meeting.active #lounge-list':el('',lounge),
    '#tab-briefing.active #ceo-briefing-list':el('',briefing),
    '#lounge-chatter-list .lng-row':[]
};
const document = el('', docChildren);
for (const panel of ['opinions','lounge','briefing']) assert.equal(matches(panel),true);
DATA.opinions.push({topic:'Item',date:'',miyu:'a\nb',conclusion:'ok'});
const op={'.op-topic':el('Item'),'.op-who':el('💬 팀'),'.op-done':el('✅ 결론 · ok'),
          '.op-say > span':[el('a b')]};
opinions['.op-card']=[el('',op)];
assert.equal(matches('opinions'),true);
delete op['.op-done'];
assert.equal(matches('opinions'),false);
const post = {time:'2026-12-20 10:00:15',name:'Team',text:'Hi'};
DATA.lounge.push(post, {...post,time:'2026-12-20 10:00:38'});
window._liveLounge.push({time:'2026-12-20 11:00',name:'Team',text:'Now',live:true});
pending.push({time:'2026-12-20 09:00',name:'Team',text:'Earlier'});
const msg=(tag,time,text)=>el('',{'.lng-head b':el('Team'),'.lng-time':el(time),
                                  '.lng-tag':el(tag),'.lng-text':el(text)});
// 자동 잡담(live:true)은 기본 피드가 아니라 접힘 영역에만 있어야 한다
lounge['.lng-row']=[msg('잡담','12-20 10:00','Hi'),msg('잡담','12-20 09:00','Earlier')];
docChildren['#lounge-chatter-list .lng-row']=[msg('☕ 라운지 톡','12-20 11:00','Now')];
assert.equal(matches('lounge'),true);
// 기본 피드에 자동 잡담이 섞이면 실패
lounge['.lng-row']=[msg('☕ 라운지 톡','12-20 11:00','Now'),msg('잡담','12-20 10:00','Hi'),
                    msg('잡담','12-20 09:00','Earlier')];
assert.equal(matches('lounge'),false);
lounge['.lng-row']=[msg('잡담','12-20 10:00','Hi'),msg('잡담','12-20 09:00','Earlier')];
assert.equal(matches('lounge'),true);
lounge['.lng-row'].splice(0,1);
assert.equal(matches('lounge'),false);
DATA.ceo_briefings.push({title:'[CEO 브리핑] 2026-12-20',date:'2026-12-20 12:00',author:'Team'},
                        {title:'Hidden'}, {title:'Other',date:'2026-12-20 09:00'});
hidden.push(briefKey(DATA.ceo_briefings[1]));
briefing[':scope > div > div > strong']=el('☀️ 12/20 12:00 브리핑');
briefing[':scope > div > div > span > .badge.b-run']=el('Team');
const time={...el(''),firstChild:el('12/20 09:00 ▾')};
briefing[':scope > details > summary']=[el('',{':scope > span':[el('☀️ Other'),time]})];
assert.equal(matches('briefing'),true);
time.firstChild.textContent='stale';
assert.equal(matches('briefing'),false);
"""
        subprocess.run(["node", "-"], input=script, text=True, timeout=10, check=True)
