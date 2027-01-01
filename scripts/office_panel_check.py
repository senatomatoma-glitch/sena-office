"""Read-only smoke checks for the other Office panels on an unlocked page."""

# DATA stays in Chromium. Test only cards expected in each tab, including
# the app's local hide choices and message coalescing, not full-sheet counts.
PANEL_MATCH = r"""panel => {
    const compact = s => String(s || '').replace(/\s+/g, ' ').trim();
    const shown = el => !!el && el.checkVisibility({opacityProperty:true, visibilityProperty:true})
        && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
    const matches = (el, value) => compact(value)
        ? shown(el) && compact(el.innerText) === compact(value)
        : !compact(el?.textContent);
    const empty = list => shown(list.querySelector('.empty-card'));
    if (panel === 'opinions') {
        const list = document.querySelector('#tab-queue.active #opinions-list');
        const rows = DATA.opinions;
        if (!shown(list) || !Array.isArray(rows)) return false;
        const cards = list.querySelectorAll('.op-card');
        if (cards.length !== rows.length) return false;
        if (!rows.length) return empty(list);
        return rows.every((o, i) => {
            const card = cards[i];
            const remarks = [o.mihyang, o.miyu, o.aimi].filter(Boolean);
            const spans = card.querySelectorAll('.op-say > span');
            return shown(card) && matches(card.querySelector('.op-topic'), o.topic)
                && matches(card.querySelector('.op-who'), '💬 ' + (o.author || '팀'))
                && matches(card.querySelector('.op-when'), o.date)
                && matches(card.querySelector('.op-done'), o.conclusion ? '✅ 결론 · ' + o.conclusion : '')
                && spans.length === remarks.length && remarks.every((text, j) => matches(spans[j], text));
        });
    }
    if (panel === 'lounge') {
        const list = document.querySelector('#tab-meeting.active #lounge-list');
        if (!shown(list) || !Array.isArray(DATA.lounge)) return false;
        // A later local message may replace an identical sheet message.
        // ☕ 자동 잡담(live:true)은 기본 피드에 섞지 않고 맨 아래 접힘 영역에만 센다.
        const liveAll = window._liveLounge || [];
        const items = DATA.lounge.map((m, i) => ({m, i, ts:loungeParseTs(m.time)}));
        for (const [local, offset] of [[liveAll.filter(m => m && !m.live), 100000], [loadLoungePending(), 200000]]) {
            local.forEach((m, i) => items.push({m, i:i+offset, ts:m.ts ?? loungeParseTs(m.time)}));
        }
        const seen = new Set();
        const rows = items.sort((a,b) => b.ts-a.ts || b.i-a.i).filter(({m}) => {
            const key = [m.name || '', String(m.text || '').trim(), String(m.time || '').slice(0,16)].join('|');
            if (seen.has(key)) return false;
            seen.add(key);
            return true;
        });
        const messages = rows.map(({m}) => m);
        // F열 답글대상으로 묶인 답글 카드는 부모 말풍선 바로 아래에 차례로 그려진다.
        const collapsed = (typeof loadLoungeCollapsed === 'function') ? loadLoungeCollapsed() : {};
        const flat = [];
        (typeof loungeThreads === 'function' ? loungeThreads(messages) : messages.map(m => ({root:m, replies:[]}))).forEach(t => {
            flat.push(t.root);
            const rk = t.root && t.root.row ? 'R' + t.root.row : '';
            if (rk && t.replies.length && !collapsed[rk]) t.replies.forEach(r => flat.push(r));
        });
        const cards = list.querySelectorAll('.lng-row');
        if (cards.length !== flat.length) return false;
        if (list.querySelector('.lng-tag.live')) return false;
        const chatter = liveAll.filter(m => m && m.live);
        const chatterRows = document.querySelectorAll('#lounge-chatter-list .lng-row');
        if (chatter.length ? chatterRows.length !== chatter.length : chatterRows.length) return false;
        if (!flat.length) return empty(list);
        return flat.every((m, i) => {
            const card = cards[i];
            return shown(card) && matches(card.querySelector('.lng-head b'), m.name || '-')
                && matches(card.querySelector('.lng-time'), (m.time || '').slice(5,16))
                && matches(card.querySelector('.lng-tag'), m.live ? '☕ 라운지 톡' : m.tag || '잡담')
                && matches(card.querySelector('.lng-text'), m.text);
        });
    }
    if (panel === 'briefing') {
        const list = document.querySelector('#tab-briefing.active #ceo-briefing-list');
        if (!shown(list) || !Array.isArray(DATA.ceo_briefings)) return false;
        const hidden = briefHiddenSet();
        const rows = DATA.ceo_briefings.filter(c => !hidden.has(briefKey(c)));
        const summaries = list.querySelectorAll(':scope > details > summary');
        if (!rows.length) return !summaries.length && shown(list.querySelector('.card .t-title'));
        if (summaries.length !== rows.length-1) return false;
        // The latest round is open. Only check summaries for collapsed rounds.
        return rows.every((c, i) => {
            const title = briefHeadText(c), when = briefWhen(c);
            if (i === 0) {
                const timed = title === 'CEO 브리핑' && when;
                return matches(list.querySelector(':scope > div > div > strong'),
                               '☀️ ' + (timed ? when + ' 브리핑' : title))
                    && matches(list.querySelector(':scope > div > div > span > .badge.b-run'),
                               (c.author || '아카네') + (!timed && when ? ' · ' + when : ''));
            }
            const spans = summaries[i-1].querySelectorAll(':scope > span');
            return matches(spans[0], '☀️ ' + title) && shown(spans[1])
                && compact(spans[1].firstChild?.textContent) === compact((when || c.date || '') + ' ▾');
        });
    }
    return false;
}"""


def verify_panels(page):
    """Start on the active queue tab. Leave the page on the briefing tab."""
    for panel, button in (("opinions", "#subtab-o-btn"), ("lounge", 'button[data-tab="meeting"]'),
                          ("briefing", 'button[data-tab="briefing"]')):
        try:
            page.locator(button).click(timeout=10000)
            page.wait_for_function(PANEL_MATCH, arg=panel, timeout=5000)
        except Exception:
            # Playwright diagnostics can contain private content.
            print("DEPLOY_PANEL_RENDER failed panel=" + panel)
            raise RuntimeError("OFFICE_PANEL_RENDER_UNVERIFIED") from None
    print("DEPLOY_PANEL_RENDER snapshot=match opinions=cards lounge=messages briefing=headers")
