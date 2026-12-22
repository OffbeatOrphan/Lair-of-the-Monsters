"""The status board's main quest drawing (#501, #507; #512 ports the prototype the owner chose, branch
`prototype/board-redesign`, its page.html and page.js's `quest`, `trackHtml`, `icon` and `tipHtml`): one framed card
with the "Main quest" ribbon, the milestone's name, its Done list (#652), one row of the current objective, Also going on (board_now) and Waits
on you (board_asks; #649), and the paths as framed columns
side by side, up to four a row, their lines flowing into one gold line that ends at the framed treasure chest.

Each path is one trail, top to bottom: each step's icon sits on a round seat, the line running icon centre to icon
centre, gold where done. A step shows its number and title, and, when not done, one short line: what to do ("Then: …"
for a held step), or a piece's one line. A barrier is a slim band across the column (#512, item 10): a post at each
edge, a chain strung between them, the padlock on the path's line where the path stops, its words beside the lock;
lifted, the same band turned gold, its chain whole and its gold lock open, hanging crooked off it (owner-1); it
stays above what it held (the owner, grill round 11: "I still want it to stay there"). Nothing moves (#512, item 12). Hovering or focusing a
step shows its tooltip by the pointer (the page's script, statusboard.TIP_SCRIPT). Everything is drawn inline.

Draws the snapshot's `quest` (board_snapshot.py; samples board_samples.QUEST and FOUR_PATHS).
"""
import board_now
import board_quest
import board_snapshot as bs
from board_words import day_clock, e, say


def _svg(body, cls='ic'):
    return f'<svg class="{cls}" viewBox="0 0 24 24" aria-hidden="true">{body}</svg>'


_W = 'stroke="#ffffff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" fill="none"'

# the prototype's icons (page.js `icon`, free = the treasure map, not a ticket yet = the question mark: the owner's
# picks, grill round 13); held back is a skull and crossbones, a boss (#512, item 11); the gradients are the page's
# (statusboard.DEFS)
ICON = {
    bs.DONE: _svg('<circle cx="12" cy="12" r="11" fill="url(#coin)" stroke="#7a5200" stroke-width="1.2"/>'
                  '<circle cx="12" cy="12" r="9.6" fill="none" stroke="#9c6b00" stroke-width="1.1" stroke-dasharray="1.2 1.4"/>'
                  '<circle cx="12" cy="12" r="7.6" fill="none" stroke="#fff6c8" stroke-opacity=".8" stroke-width="1"/>'
                  '<path d="M12 6.6l1.6 3.4 3.7.4-2.8 2.5.8 3.7L12 14.7l-3.3 1.9.8-3.7-2.8-2.5 3.7-.4z" fill="#fff3b0" '
                  'stroke="#9c6b00" stroke-width=".8"/>'),
    bs.WORKING: _svg('<path d="M19.5 2.5l-1 4.2L9.3 15.9l-3.2-3.2L15.3 3.5z" fill="#cfd8ea" stroke="var(--blue)" stroke-width="1.3"/>'
                     '<path d="M5 11.6l7.4 7.4M4.2 19.8l3.4-3.4" stroke="var(--blue)" stroke-width="2.6" stroke-linecap="round"/>'
                     '<circle cx="3.8" cy="20.2" r="1.6" fill="var(--blue)"/>'),
    # claimed, waiting: an hourglass in the worked-on blue, its sand run down (#620)
    bs.CLAIMED: _svg('<path d="M6.5 3.5c0 5 4 6 4 8.5s-4 3.5-4 8.5h11c0-5-4-6-4-8.5s4-3.5 4-8.5z" fill="var(--blue-bg)" '
                     'stroke="var(--blue)" stroke-width="1.5" stroke-linejoin="round"/>'
                     '<path d="M8.2 19.6c.6-2.2 2.2-3.2 3.8-3.2s3.2 1 3.8 3.2z" fill="var(--blue)"/>'
                     '<path d="M5 3h14M5 21h14" stroke="var(--blue)" stroke-width="2.4" stroke-linecap="round"/>'),
    bs.FREE: _svg('<path d="M3 5.5l5.5-2 7 2 5.5-2v15l-5.5 2-7-2-5.5 2z" fill="#f6ecd2" stroke="#8a6a3a" stroke-width="1.2" '
                  'stroke-linejoin="round"/><path d="M8.5 3.5v15M15.5 5.5v15" stroke="#d9c49a" stroke-width="1"/>'
                  '<path d="M5.5 15.5c2-1 3-4 5.5-4s3 2 5 0" stroke="var(--green)" stroke-width="1.6" stroke-dasharray="1.8 1.6" '
                  'fill="none"/><path d="M16 6.5l3 3M19 6.5l-3 3" stroke="var(--green)" stroke-width="2.2" stroke-linecap="round"/>'),
    bs.NEEDS_YOU: _svg(f'<circle cx="12" cy="12" r="11" fill="var(--you)"/><path d="M12 6.5v7" {_W}/>'
                       '<circle cx="12" cy="17.3" r="1.7" fill="#ffffff"/>'),
    # a skull and crossbones in slate: the bones behind, the skull with its eyes, nose and teeth cut out
    bs.HELD: _svg('<g class="bones" stroke="var(--slate)" stroke-width="2.6" stroke-linecap="round">'
                  '<path d="M4.6 14.2 19.4 21.4M19.4 14.2 4.6 21.4"/></g>'
                  '<g class="bones" fill="var(--slate)"><circle cx="3.6" cy="13" r="1.7"/><circle cx="20.4" cy="13" r="1.7"/>'
                  '<circle cx="3.6" cy="22.4" r="1.7"/><circle cx="20.4" cy="22.4" r="1.7"/></g>'
                  '<g class="skull"><path d="M12 1.6c-4.6 0-7.8 3.1-7.8 7.4 0 2.4 1 4.2 2.7 5.2v2.9h10.2v-2.9c1.7-1 '
                  '2.7-2.8 2.7-5.2 0-4.3-3.2-7.4-7.8-7.4z" fill="var(--slate)" stroke="var(--bg)" stroke-width=".9"/>'
                  '<circle cx="8.9" cy="9.3" r="2.1" fill="var(--bg)"/><circle cx="15.1" cy="9.3" r="2.1" fill="var(--bg)"/>'
                  '<path d="M12 11.6l-1.2 2h2.4z" fill="var(--bg)"/>'
                  '<path d="M10.1 15v2.1M12 15v2.1M13.9 15v2.1" stroke="var(--bg)" stroke-width="1"/></g>'),
    bs.STUCK: _svg(f'<circle cx="12" cy="12" r="11" fill="var(--red)"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7" {_W}/>'),
    bs.NOT_A_TICKET: _svg('<circle cx="12" cy="12" r="10.5" fill="var(--bg)" stroke="var(--held)" stroke-width="1.8" '
                          'stroke-dasharray="2.6 2.2"/><path d="M9.3 9.4a2.8 2.8 0 1 1 3.8 2.6c-.8.3-1.1.9-1.1 1.7v.6" '
                          'stroke="var(--held)" stroke-width="2" fill="none" stroke-linecap="round"/>'
                          '<circle cx="12" cy="17.2" r="1.2" fill="var(--held)"/>'),
}
# the prototype's class for each state (page.html's .tpath .done, .held, .pending ...)
CLS = {bs.DONE: 'done', bs.WORKING: 'working', bs.CLAIMED: 'claimed', bs.FREE: 'free', bs.NEEDS_YOU: 'you', bs.HELD: 'held', bs.STUCK: 'stuck',
       bs.NOT_A_TICKET: 'pending'}

# the milestone: the prototype's treasure chest
CHEST = _svg('<path d="M3 11h18v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 20.5z" fill="#8b5a2b" stroke="#4a2c0f" '
             'stroke-width="1.1"/><path d="M3 11V9a6 6 0 0 1 6-6h6a6 6 0 0 1 6 6v2z" fill="#a0692f" stroke="#4a2c0f" '
             'stroke-width="1.1"/><path d="M3 11h18M8 3.4V22M16 3.4V22" stroke="#e8b923" stroke-width="1.6"/>'
             '<rect x="10" y="9.5" width="4" height="4.5" rx="1" fill="#e8b923" stroke="#7a5200" stroke-width=".8"/>'
             '<path d="M5 2.5l1 1.5M19 2.5l-1 1.5M12 .8v1.6" stroke="#e8b923" stroke-width="1.2" stroke-linecap="round"/>',
             cls='ic xl')


def icon(state, size=''):
    """A state's icon, at the trail's size or `sm` (Agent activity's); next in line has the claimed one's hourglass (#656)."""
    svg = ICON.get(bs.CLAIMED if state == bs.NEXT else state, '')
    return svg.replace('class="ic"', f'class="ic {size}"', 1) if size else svg


def _then(st):
    """A step's "What to do" and whether it waits first (held, or a piece waiting on a step not done): then the page
    says "Then: …" ("Once it opens" in its tooltip), its words starting small."""
    words = st['what_to_do'] or ''
    held = st['state'] == bs.HELD or (st['state'] == bs.NOT_A_TICKET and bool(st['waits_on']))
    return held, (words[:1].lower() + words[1:] if held and words[:1].isupper() else words)


def _names(refs):
    return '; '.join(f'#{w["number"]} {w["title"]}' if w['number'] else w['title'] for w in refs)  # titles hold commas


def _tip(st, waiters):
    """The tooltip (page.js `tipHtml`): what it is, what it waits on (or what waits on it), how it got here, what to
    do; nothing more. Hidden in the step; the page's script shows it by the pointer."""
    lines = [f'<b>{e(st["purpose"] or st["title"])}</b>']
    if st['waits_on'] and st['state'] in (bs.HELD, bs.NOT_A_TICKET):
        lines.append(f'Waits on: {e(_names(st["waits_on"]))}.')
    elif waiters.get(st['number']) and st['state'] != bs.DONE:
        lines.append(f'Waiting on it: {e(_names(waiters[st["number"]]))}.')
    if st['story']:
        lines.append(f'How it got here: {e(st["story"])}')
    if st['what_to_do'] and st['state'] != bs.DONE:
        held, words = _then(st)
        lines.append(f'<b>{"Once it opens" if held else "What to do"}:</b> {say(words)}')
    return '<div class="tip" role="tooltip">' + ''.join(f'<div>{x}</div>' for x in lines) + '</div>'


def _also(st, path_of, here):
    """"Also waits on #n (Path k)." for what a step waits on that sits on another path (#512, item 1), or,
    for a spec's ticket, outside the spec."""
    other = [w for w in st['waits_on'] if (w['number'] not in st['after'] if 'after' in st else path_of.get(w['number'], here) != here)]
    if not other or st['state'] not in (bs.HELD, bs.NOT_A_TICKET):
        return ''
    said = ', '.join(f'#{w["number"]}' + (f' (Path {path_of[w["number"]]})' if w['number'] in path_of else '') for w in other)
    return f'<div class="sub">Also waits on {e(said)}.</div>'


def _after(st):
    """In a spec's steps, "After #n." for the spec's tickets that one not done waits on (#656, #767)."""
    said = ', '.join(f'#{n}' for n in st.get('after', ()))
    return f'<div class="sub">After {said}.</div>' if said and st['state'] != bs.DONE else ''


def _step(st, waiters, path_of, here):
    """A step (page.js `trackHtml` and `subHtml`): done, its title alone; held, its title and "Then: …"; a piece, its
    name and one short line; being worked on, what it is and what to do (owner-1); any other, its state and what to do
    (#512, item 4)."""
    num = f'#{st["number"]} ' if st['number'] else ''
    title = f'<a href="{e(st["url"])}" target="_blank" rel="noopener">{e(st["title"])}</a>' if st['url'] else e(st['title'])
    sub = ''
    if st.get('left_over'):
        sub = '<div class="sub">Left over: for a side quest or a later Milestone.</div>'
    elif st.get('turn'):  # a ticket the session building its spec has not started (#767)
        sub = f'<div class="sub">{e(st["turn"])}</div>'
    elif st['state'] == bs.NOT_A_TICKET:
        sub = f'<div class="sub">{e(st["purpose"] or bs.STATES[bs.NOT_A_TICKET])}</div>'
    elif st['state'] != bs.DONE:
        held, words = _then(st)
        if st['state'] == bs.WORKING:  # the sword says it is worked on: its line says what it is (owner-1, 3A)
            sub = f'<div class="sub">{e(st["purpose"])}</div>' if st['purpose'] else ''
        elif st['state'] != bs.HELD:
            since = f' since {day_clock(st["since"])}' if st.get('since') else ''  # a claimed step's
            sub = f'<div class="sub">{e(bs.STATES.get(st["state"], st["state"]) + since)}</div>'
        if words:
            sub += f'<div class="how">{"<b>Then:</b>" if held else "▸"} {say(words)}</div>'
    return (f'<li class="step {CLS.get(st["state"], "")}" data-state="{e(st["state"])}" data-number="{st["number"] or "none"}" '
            f'tabindex="0"><span class="seat">{ICON.get(st["state"], "")}</span><div class="ttl">{e(num)}{title}</div>'
            + sub + _after(st) + _also(st, path_of, here) + _tickets_html(st, path_of) + _tip(st, waiters) + '</li>')


def _links_of(paths):
    """The steps that wait on each step, by its number, and the path each step is on."""
    waiters, path_of = {}, {}
    for p in paths:
        for st in bs.steps(p['items']):
            path_of[st['number']] = str(p['n'])
            for w in st['waits_on'] if st['state'] != bs.DONE else ():  # a done step waits on nothing (owner-2)
                waiters.setdefault(w['number'], []).append(st)
    path_of.pop(None, None)
    return waiters, path_of


def _tickets_html(st, path_of):
    """A spec's tickets under its step, one list in steps (#656, #767): open while someone is on the spec or one of its
    tickets, else folded; a click changes it (statusboard.SCRIPT keeps it). No line joins two tickets: those of one step go
    side by side."""
    t = st.get('tickets')
    if not t:
        return ''
    waiters, _ = _links_of(t['steps'])
    steps = ''.join(f'<div class="mp"><div class="tn">Step {g["n"]}{" <span>at the same time</span>" if len(g["items"]) > 1 else ""}</div>'
                    f'<ul class="tpath">{_items(g["items"], waiters, path_of, "")}</ul></div>' for g in t['steps'])
    return (f'<details class="mini" data-fold="{st["number"]}"{" open" if st["state"] == bs.WORKING else ""}><summary><b>{t["built"]} of {t["of"]} '
            f'built</b> <span class="o">Hide the tickets</span><span class="c">Show the tickets</span></summary>{steps}</details>')


# ------------------------------------------------------------------------------------------------ the barrier

_STEEL, _IRON = ('url(#steel)', '#3d434b'), ('url(#iron)', '#22272e')
_GOLD = ('url(#goldm)', '#7a5200')
LINE_X = 16  # the path's line: the seats' centre (CSS .seat, .tpath>li::before)
PAD = 14  # the column's side padding (CSS .path), which the band spans too


def _links(x0, y, n, fill, edge, angle=0):
    """`n` chain links from (x0, y), turned `angle` degrees (0: rightwards, 90: straight down): thick rings seen flat,
    each joined to the next by a link seen side on that passes through both, so they read as one interlocking chain."""
    out = []
    for i in range(n):
        x = x0 + 20 * i
        ring = (f'<rect x="{x}" y="{y - 6.5}" width="17" height="13" rx="6.5" fill="none" stroke="{fill}" stroke-width="3.8"/>'
                f'<rect x="{x}" y="{y - 6.5}" width="17" height="13" rx="6.5" fill="none" stroke="{edge}" stroke-width=".7"/>')
        side = (f'<rect x="{x + 11}" y="{y - 2.6}" width="15" height="5.2" rx="2.6" fill="{fill}" stroke="{edge}" stroke-width=".8"/>'
                if i < n - 1 else '')
        out.append(ring + side)
    g = ''.join(out)
    return f'<g transform="rotate({angle} {x0} {y})">{g}</g>' if angle else g


def _lock(fill, edge, open_):
    """The padlock, centred on 0: its shackle round the chain, its body below; open: the shackle swung up and out."""
    if open_:  # outlined as the links are, solid gold, the short leg swung out clear of the body (owner-2)
        d, turn = 'M-6 18V9a6 6 0 0 1 12 0', ' transform="rotate(-30 -6 16)"'
        shackle = (f'<g class="shackle"{turn}><path d="{d}" fill="none" stroke="#7a5200" stroke-width="5.6" '
                   f'stroke-linecap="round"/><path d="{d}" fill="none" stroke="#e8b923" stroke-width="3.6" '
                   'stroke-linecap="round"/></g>')
    else:
        shackle = (f'<path class="shackle" d="M-6 18V9a6 6 0 0 1 12 0v9" fill="none" stroke="{fill}" stroke-width="3.6" '
                   'stroke-linecap="round"/>')
    return (shackle +
            f'<rect x="-10.5" y="16" width="21" height="18" rx="4" fill="{fill}" stroke="{edge}" stroke-width="1.3"/>'
            f'<rect x="-8" y="18.4" width="16" height="2.6" rx="1.3" fill="#ffffff" opacity=".35"/>'
            f'<circle cx="0" cy="24.4" r="2.6" fill="{edge}"/><path d="M0 25.2l-1.6 5h3.2z" fill="{edge}"/>')


def barrier_art(lifted):
    """The barrier's band (#512, item 10), drawn across the column's whole width (its padding too): a post at each
    edge, the chain strung between them, the lock hung on it where it crosses the path's line. Lifted (owner-1): the
    same band turned gold, the chain whole, the lock gold and open, hanging crooked off the chain."""
    line = LINE_X + PAD  # the path's line in the band, which starts at the column's border
    # lifted, it is the same chain turned gold, whole, its lock gold and open, hanging crooked off the chain (owner-1)
    fill, edge = _GOLD if lifted else _STEEL
    chain = _links(4, 12, 64, fill, edge)  # past the widest column; the band cuts it at the right post
    lock = (f'<g class="lock" transform="translate({line} 10) rotate(16 -6 13)">{_lock(fill, edge, True)}</g>' if lifted
            else f'<g class="lock" transform="translate({line} 0)">{_lock(_IRON[0], _IRON[1], False)}</g>')
    posts = (f'<rect class="post" x="1" y="0" width="7" height="26" rx="2.5" fill="{fill}" stroke="{edge}" stroke-width="1"/>'
             f'<svg x="100%" overflow="visible"><rect class="post" x="-8" y="0" width="7" height="26" rx="2.5" fill="{fill}" '
             f'stroke="{edge}" stroke-width="1"/></svg>')
    band = chain + posts + lock
    # its chain sits mid-way down the row's box, as the prototype's barrier row (owner-1, owner-2: closed or lifted)
    return f'<svg class="chain" aria-hidden="true"><g transform="translate(0 14)">{band}</g></svg>'


def _barrier(it):
    h, lifted = it['holder'], it['lifted']
    words = (f'<b>Barrier lifted</b> · #{h["number"]} {e(h["title"])} is done' if lifted
             else f'<b>Barrier</b> · lifts when #{h["number"]} {e(h["title"])} is done')
    return (f'<li class="barrier{" open" if lifted else ""}" data-holder="{h["number"]}">{barrier_art(lifted)}'
            f'<div class="gl">{words}</div></li>')


def _items(items, waiters, path_of, here):
    """A path's items as one trail, top to bottom: a barrier comes just before the steps behind it."""
    out = []
    for it in items:
        if it['kind'] == 'barrier':
            out.append(_barrier(it) + _items(it['items'], waiters, path_of, here))
        else:
            out.append(_step(it, waiters, path_of, here))
    return ''.join(out)


def _reward_tip(m):
    """The chest's tooltip (the prototype's reward, page.js `quest`)."""
    return ('<div class="tip" role="tooltip">'
            f'<div><b>The reward at the end of every path: {e(m["title"])}.</b></div>'
            '<div>How it got here: When every path is done. New paths can appear on the way: once the decisions are '
            'made, their building steps are added as paths of their own.</div></div>')


def _done_html(m):
    """The Done list under the Milestone's name (the prototype's `.dl`, #652): a gold coin for a met line, an empty ring for
    one that is not."""
    if not m['done']:
        return ''
    lines = ''.join(f'<li class="y">{ICON[bs.DONE]}<span>{e(d["line"])}</span></li>' if d['met'] else
                    f'<li><i class="ring" role="img" aria-label="Not met yet"></i><span>{e(d["line"])}</span></li>' for d in m['done'])
    return (f'<div class="dl"><div class="kicker">Done when ({sum(d["met"] for d in m["done"])} of {len(m["done"])})</div>'
            f'<ul>{lines}</ul></div><!--dl-->')


def section(snap, waits=''):
    """The main quest; `waits` is the Waits on you box (board_asks.waits_html), beside the objective (#649)."""
    q = snap.get('quest')
    top = f'<div class="duo">{board_now.objective_html(snap)}{board_now.also_html(snap)}{waits}</div><!--duo-->'
    head = '<section id="quest" class="quest"><div class="banner"><span>Main quest</span></div>'
    tail = '</section><!--quest-->'
    if q is None:
        return head + top + '<p class="quiet">The milestone is not read yet.</p>' + tail
    if not q['milestone']:
        return head + top + f'<p class="quiet">{say(board_quest.NO_MILESTONE_SAY)}</p>' + tail
    m = q['milestone']
    waiters, path_of = _links_of(q['paths'])
    columns = ''.join(f'<div class="path" data-path="{p["n"]}"><div class="tn">Path {p["n"]}</div>'
                     f'<ul class="tpath">{_items(p["items"], waiters, path_of, str(p["n"]))}</ul></div>' for p in q['paths'])
    n = max(1, min(len(q['paths']), 4))  # up to four paths a row; more wrap
    return (head + f'<div class="qname"><a href="{e(m["url"])}" target="_blank" rel="noopener">{e(m["title"])}</a></div>'
            + _done_html(m) + top + (
                f'<div class="paths" style="--n:{n}">{columns}</div>'
                f'<div class="converge" style="--n:{n}">{"<i></i>" * n}</div><!--converge-->' if q['paths'] else '' if bs.finished(snap) else
                f'<p class="quiet">{say(board_quest.PLANNED_SAY)}</p>')
            + f'<div class="reward" tabindex="0">{CHEST}<div><b>{e(m["title"])}</b><div class="muted">Every path ends here.</div>'
            f'</div>{_reward_tip(m)}</div>'
            '<!--reward-->' + tail)


# page.html's quest styles, as they are; the barrier's band and the tooltip's hidden copy are #512's
CSS = '''
.quest{border:2px solid var(--ink);border-radius:16px;padding:22px 24px;background:linear-gradient(180deg,#fffaf0 0,var(--bg) 160px)}
.banner{display:inline-block;background:#4a2c0f;color:#fff3b0;font-weight:800;letter-spacing:.14em;text-transform:uppercase;font-size:14px;padding:5px 18px;clip-path:polygon(0 0,100% 0,94% 50%,100% 100%,0 100%,6% 50%)}
.qname{font-size:38px;letter-spacing:-.01em;font-weight:800;line-height:1.15;margin:2px 0 0}
.qname a{text-decoration:none}
.dl{margin-top:12px}.dl ul{list-style:none;margin:6px 0 0;padding:0}.dl li{display:flex;gap:12px;align-items:center;padding:3px 0;font-size:19px}.dl li.y{color:var(--gold);font-weight:600}
.dl li span{min-width:0;overflow-wrap:anywhere}
.ring{width:26px;height:26px;border:2.5px dashed var(--held);border-radius:50%;flex:none;display:inline-block;box-sizing:border-box;margin:1px}
.paths{display:grid;grid-template-columns:repeat(var(--n,2),minmax(0,1fr));gap:16px;margin-top:18px}
@media (max-width:900px){.paths{grid-template-columns:repeat(2,minmax(0,1fr))}}
.converge{display:grid;grid-template-columns:repeat(var(--n,2),minmax(0,1fr));gap:16px;height:34px;border-bottom:4px solid #d9a62a;border-radius:0 0 14px 14px;margin:0}
.converge i{display:block;width:4px;margin:0 auto;background:#d9a62a;opacity:.7;height:100%}
.path{border:1.5px solid var(--rule);border-radius:12px;padding:10px 14px 4px;background:var(--bg);overflow-wrap:anywhere}
.path .tn{font-size:13px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-bottom:6px}
.tpath{list-style:none;margin:0;padding:0}
.tpath>li{position:relative;padding:2px 0 20px 46px;min-height:52px}
.tpath>li::before{content:"";position:absolute;left:14px;top:16px;bottom:-16px;width:4px;border-radius:2px;background:var(--rule);z-index:0}
.tpath>li.done::before,.tpath>li.barrier.open::before{background:#d9a62a}
.tpath>li:last-child::before{display:none}
.tpath .ttl{font-weight:700;line-height:1.3}
.tpath .done>.ttl{font-weight:600}
.tpath .held>.ttl,.tpath .pending>.ttl{color:var(--muted)}
.tpath .sub{font-size:15px;color:var(--muted);margin-top:2px}
.tpath .how{font-size:15px;margin-top:4px}
.how code{background:var(--panel);border:1px solid var(--rule);border-radius:5px;padding:0 5px;font-size:14px;display:inline-block;max-width:100%}
.seat{position:absolute;left:0;top:0;width:32px;height:32px;border-radius:50%;background:var(--bg);display:grid;place-items:center;z-index:1}
.seat .ic{width:28px;height:28px}
.step{cursor:help}.step:focus{outline:none}.step:focus-visible>.seat{outline:3px solid var(--blue);outline-offset:2px}
.step>.tip,.reward>.tip{display:none}.reward{cursor:help}
.tpath>li.barrier{padding:0 0 16px 0;padding-top:60px;min-height:0}
.tpath>li.barrier:not(.open)::before{display:block;top:0;bottom:auto;height:34px;background:var(--rule)}
.tpath>li.barrier.open::before{top:0}
.chain{position:absolute;left:-14px;top:0;display:block;width:calc(100% + 28px);height:56px;overflow:hidden;z-index:1}
.barrier .gl{position:relative;z-index:1;margin-left:46px;padding-top:22px;min-height:46px;font-size:16px;line-height:1.4}
.barrier .gl b{font-weight:800}
.barrier.open .gl{color:var(--gold)}
.tpath>li.barrier .gl{padding-top:0;min-height:0}.barrier .chain{height:66px}
.reward{margin:14px auto 0;display:flex;gap:14px;align-items:center;font-size:24px;font-weight:800;width:max-content;max-width:100%;border:2.5px solid #d9a62a;background:var(--gold-bg);border-radius:14px;padding:10px 22px}
.reward .muted{font-size:16px;font-weight:400}
.ic{display:inline-block;width:28px;height:28px;flex:none;vertical-align:middle}
.ic.sm{width:20px;height:20px}.ic.xl{width:52px;height:52px}
.mini{position:relative;z-index:1;margin:12px 0 0 -46px;border:1.5px solid var(--rule);border-radius:10px;background:var(--panel)}
.mini summary{cursor:pointer;padding:10px 12px;font-size:17px;min-height:44px}.mini summary span{font-size:15px;color:var(--muted);text-decoration:underline;margin-left:6px}
.mini[open] .c,.mini:not([open]) .o{display:none}
.mp{border-top:1.5px solid var(--rule);padding:8px 12px 0}.mp .tpath>li{padding:0 0 12px 34px;min-height:34px}.mp .ttl{font-size:16px}
.mp .seat{width:24px;height:24px;background:var(--panel)}.mp .seat .ic{width:22px;height:22px}.mp .tpath>li::before{left:10px;top:12px;bottom:-12px}
.mp .tpath>li::before{display:none}.mp .tn span{font-size:15px;font-weight:400;letter-spacing:0;text-transform:none;margin-left:6px}
@media(max-width:600px){.paths{grid-template-columns:1fr}.converge{display:none}}
'''
