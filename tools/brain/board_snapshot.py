"""The status board's snapshot (#501): its written shape, the one contract between the gatherer (statusboard.Gatherer,
which runs each part's reader) and the page builder (statusboard.page, which runs each part's section). Every fact has
sample data in board_samples.py, made up, which the tests and every builder of #501 use.

One snapshot is a dict:

    taken        ISO UTC time the facts were gathered
    repo         'owner/name'
    now          NowFile or None              the lead session's now-file (#505); None: no live session leads
    leads        [NowFile]                    every live lead's now-file, newest first (`now` is the first; #620)
    left         [Left]                       what closed helpers left for the owner, not read yet (#674)
    quest        Quest or None                the main quest (#506); None: the tracker not read yet
    agents       [Agent]                      KaijuFlow's agents (#509)
    side_quests  [SideQuest]                  free work off the Road (#510)
    stuck_prs    [StuckPr]                    open PRs off the Road that cannot merge (#711)
    chores       [Chore]                      `chore` issues (#510)
    prs          [Pr]                         open PRs as the tracker gives them (#510)
    check        dict or None                 the running check (#496; board_checks.read_check; #508)
    allowance    dict or None                 the indexer allowance and the quick and full check cards (#496; #508)
    feeds      {name: Feed}               each feed's freshness (#511)
    errors       [str]                        a problem a part reports itself, one line each (a feed the board
                                              cannot read is in `feeds`, said in its own section)

NowFile (written by `kf-now`, one per session, #505):
    session      the session's name (herdr's), or its pane's id          at        ISO UTC time written
    called       only for a session with no name: its title in the terminal, what the page calls it (board_who.called)
    doing        what it is doing                       ticket    int or None: the ticket (or spec) it is on
    next         what comes next                        waits_on  'owner', 'agent', an int (a ticket) or None
    story        "How you got here", one sentence       how       "What to do": the words or command to type
    paused       what the owner paused, or None ("paused by you: say go to carry on")

Left (written by `kf-close-panes` when a helper's lead is gone, #674): name; ticket (int or None); at (ISO); text (its words,
    whole); read (None until the owner has read it)

Quest (the map labelled `milestone:current`, #506):
    milestone    {'number', 'title', 'url', 'done', 'finished'} or None (None: the owner has set no milestone); `done` its
                 Done list, [{'line', 'proof', 'met'}]; `finished` the day the owner said it is finished (ISO, or ''), or None:
                 not finished. Finished, it has no objective and nothing the owner starts (#652)
    paths        [Path], in order: the one holding the objective first, then by lowest ticket number
    owner_starts [{'what', 'say'}]: what only the owner can start and nobody is on: a step or a ticket under one labelled
                 for the owner, a spec to build, a piece ready to become a ticket (#620; Waits on you)
    objective    Step or None: the first step that needs the owner, else the first an agent can do (the fallback
                 when no session leads; the step a live lead is on wins over it, board_now.objective)
    tickets      {n: {'title', 'url', 'step', 'part_of', 'side'}}: the open tickets the leads and agents name, on the
                 Road or off it (`step`: the step it is or is under, or None; `part_of`: the spec over it, or itself)

Path:   {'n': 1, 'items': [Item]}  ("Path 1", "Path 2": no titles)
Item:   a Step ({'kind': 'step', ...}) or a Barrier ({'kind': 'barrier', ...}), in path order: done steps first, then
        steps nothing open in the path holds, then each barrier followed (inside it) by the steps behind it, nested.
Step:   kind 'step'; number (int, or None for a piece not a ticket yet); title (no "(spec #n)"); purpose; url;
        state (one of STATES); what_to_do ("What to do", its own words: a held step's is said "Then: …" by the
        page; commands in backticks: board_words.say); story ("How you got here"); waits_on [{'number', 'title'}]; closed_at (ISO or None);
        since (ISO or None: when a claimed step was assigned); left_over (True: not done when its Milestone was finished);
        tickets (an open step with tickets under it only, #656): {'built', 'of', 'steps'}, its tickets in steps
        [{'n', 'items'}] (#767), each with after (the numbers of the spec's tickets it waits on) and, one not started while a
        session builds the spec, turn (how it starts, in place of its state and what to do); a ticket is DONE once it is closed or in the spec's integration branch
Barrier: kind 'barrier'; holder {'number', 'title'} (the step whose being done lifts it); lifted (bool);
        closed_at (ISO or None: when the holder closed, for the one-time animation within 24 hours); items [Item]

Agent (#509; `kf-agent`'s record joined with herdr; only agents in the KaijuFlow repo, its worktrees or the notes,
never the newest lead session, whose now-file is `now`):
    name (or its pane's id); called (the title of one with no name, or ''); ticket (int or None: from its kf-agent record only, never its title); doing (what it is doing); status (one of AGENT_STATUS: 'working' and
    'asking' (blocked) from herdr; an agent with a report is else judged by kf_wait_agent.py (#607, #620): 'finished',
    'missing', 'stopped', 'quiet', 'working' between turns, 'checking' until judged; one without is 'idle'; another live
    lead is 'leading'); why (the first reason of that answer in plain words, or ''); branch (its worktree's, or None); commit (a finished one's, from its report's DONE line, or None); report (its report
    path: the last it was asked for, or None); progress ({'updated': ISO, 'last': str}, the newest `<report>-progress.md` of those it was asked for, or None); cwd

SideQuest (#510, #653; off the Road and off a paused Milestone): number; title; url;
    state (FREE, HELD: it waits on another, NEXT: picked by the owner and it waits on another picked one (#656), WORKING, CLAIMED: no session is on it, or DONE: since the
    Milestone was set); on (who is on it or what it waits on, in words, or ''; board_who.py); say (the words that start it or
    pick it up, or ''); saved (where a saved one stands, or ''); accepted (started, in line, saved or picked: the box's first
    part, #656); linked (the next one waits on it); place (the number a free one is accepted by, or None). In the box's order

StuckPr (#711; off the Road and off a paused Milestone): number; title; url; state (STUCK; WORKING: someone
    fixes it or its failed checks run again; NEEDS_YOU: who is on it waits on the owner); words (how it stands); say (the words
    that get it fixed, or '')

Chore (#510, a `chore` issue): number; title; url; say (the body's "Say: `<words>`", with its number)

Feed (#511, board_feeds.Keeper): name ('GitHub', 'herdr', 'the now-file', 'the milestone', 'the PRs',
    'the checks'); ok (bool); read_at (ISO: its last good read, or None); since (ISO: failing since, or None); error
    (str); owner_fix (what the owner types, for the strip, or None); fixed (what the board fixed by itself and when,
    for an hour, or None); agent (the fixing agent asked for on this problem, {'name', 'at', 'said'}, or None)
"""

# a step's states (#501, "States"), in the order the facts decide them
DONE, WORKING, CLAIMED, NEEDS_YOU, HELD, NOT_A_TICKET, FREE, STUCK, NEXT = (  # NEXT: a side quest's only
    'done', 'working', 'claimed', 'needs-you', 'held', 'not-a-ticket', 'free', 'stuck', 'next')
STATES = {DONE: 'done', WORKING: 'being worked on', CLAIMED: 'claimed, waiting', NEEDS_YOU: 'needs you', HELD: 'held back',
          NOT_A_TICKET: 'not a ticket yet', FREE: 'free to start', STUCK: 'stuck', NEXT: 'next in line'}

AGENT_STATUS = {'working': 'working', 'asking': 'asking you', 'finished': 'finished', 'idle': 'idle', 'leading': 'leads',
                'missing': 'says finished, but something is missing', 'stopped': 'stopped', 'quiet': 'is quiet too long',
                'checking': 'being checked'}


def milestone_of(snap):
    """The snapshot's current Milestone, or None."""
    return (snap.get('quest') or {}).get('milestone')


def finished(snap):
    """Whether the current Milestone is finished: the owner said so, and has not set the next one."""
    m = milestone_of(snap)
    return bool(m) and m['finished'] is not None


def all_met(snap):
    """Whether the current Milestone has a Done list and every line of it is met."""
    m = milestone_of(snap)
    return bool(m and m['done']) and all(d['met'] for d in m['done'])


def empty(taken='', repo=''):
    """A snapshot with no facts yet: what each part shows before its feed is read."""
    return {'taken': taken, 'repo': repo, 'now': None, 'leads': [], 'left': [], 'quest': None, 'agents': [], 'side_quests': [], 'stuck_prs': [], 'chores': [],
            'prs': [], 'check': None, 'allowance': None, 'feeds': {}, 'errors': []}


def steps(items):
    """Every step of a path's items, barriers opened, in path order."""
    for it in items:
        if it['kind'] == 'barrier':
            yield from steps(it['items'])
        else:
            yield it


def barriers(items):
    """Every barrier of a path's items, outer first."""
    for it in items:
        if it['kind'] == 'barrier':
            yield it
            yield from barriers(it['items'])
