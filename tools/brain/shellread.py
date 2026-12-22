"""Reads a shell command line once, from start to end, as bash does, and gives the simple commands in it (#615). Runs nothing.

`guard.py` judges what this finds. Quotes, `$( )`, `${ }`, backticks, comments and heredocs are followed across lines, so an
apostrophe in a comment or in a heredoc's text hides nothing after it, and a `<<EOF` inside quotes opens nothing. What bash
(5.3) does was asked of it with harmless `echo`s: a backtick span ends at the next unescaped backtick, whatever the quotes; inside
`$( )` a line that starts with the marker and holds a `)` ends the heredoc (`EOF)"`); a heredoc still waiting for its text at
a `)` gets it after the line; `<<` in `$(( ))`, `(( ))`, `$[ ]` and `a[ ]` is a bit shift.

Tested through the guard: `test_guard.py` (ReadAsBashDoesTest).
"""
import re

BLANK = ' \t'
META = ' \t\n;|&()<>'
# Words before a command, in its place: what follows them is the command. They are left out of its text.
RESERVED = {'if', 'then', 'elif', 'else', 'while', 'until', 'do', '!', '{', '}', 'fi', 'done', 'coproc'}
IDENTIFIER = re.compile(r'[A-Za-z_]\w*')


class Command:
    """One simple command: its text without the substitutions in it (each is a Command of its own, before this one) and
    without comments, and the heredocs opened on it."""

    def __init__(self, reader, text, start, end, heredocs):
        self.reader, self.text, self.start, self.end, self.heredocs = reader, text, start, end, heredocs


class Heredoc:
    """`<<EOF`: `bare` when its marker has no quotes (the shell runs the `$( )` and backticks in `body`), `ended` when a line
    ends it, `closer` what ends the substitution it was opened in, `lines` the stretches of text whose commands stand on its line or around it."""

    def __init__(self, marker, bare, tabs, closer, lines):
        self.marker, self.bare, self.tabs, self.closer, self.lines = marker, bare, tabs, closer, lines
        self.body, self.ended = '', False
        self.body_start = self.body_end = None  # char span of `body` in its reader's text
        self.carried = False  # its substitution closed before its text came: `$(cat <<EOF)`

    def neighbours(self):
        """The commands on the heredoc's line, and those around it (`eval "$(cat <<'EOF'`)."""
        return [c for reader, start, end in self.lines for c in reader.commands
                if c.reader is reader and c.start <= end and c.end >= start]


class _Found:
    """What a stretch of text holds: its commands, the heredocs still waiting for their text, and where something opened
    that never closes (None: nothing did)."""

    def __init__(self):
        self.commands, self.pending, self.unclosed = [], [], None

    def add(self, other):
        self.commands += other.commands
        self.pending += other.pending
        self.open_at(other.unclosed)

    def open_at(self, i):
        if self.unclosed is None:
            self.unclosed = i


class _Reader:
    def __init__(self, text, around=()):
        self.text, self.around = text, list(around)
        self.commands, self.seen = [], {}  # seen: what stands at an index, so that nothing is read twice

    # Quoted text and substitutions. Each takes the index where it starts and returns the index after it; the text that
    # stays part of the command goes in `out`, the commands found inside go in `found`.

    def single(self, i, found, out):
        end = self.text.find("'", i + 1)
        if end < 0:
            found.open_at(i)
            end = len(self.text)
        out.append(self.text[i:end + 1])
        return end + 1

    def single_run(self, i, found, out):
        """Single quotes that pair but protect nothing, in `(( ))` and in a `${ }` within double quotes: what is in them runs."""
        end = self.single(i, found, out)
        found.commands += body_commands(self.text[i + 1:end - 1], self.around + [(self, i, end)])
        return end

    def ansi(self, i, found, out):
        """`$'it\\'s'`, put in `out` as plain quoted text."""
        m = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.S).match(self.text, i)
        if not m:
            found.open_at(i)
            out.append(self.text[i:])
            return len(self.text)
        plain = re.sub(r'\\(.)', lambda e: ' ' if e.group(1) in 'abefnrtv' else e.group(1), m.group(1), flags=re.S)
        out.append("'" + plain.replace("'", "'\\''") + "'")
        return m.end()

    def double(self, i, found, out):
        start, i = i, i + 1
        out.append('"')
        while i < len(self.text):
            c = self.text[i]
            if c == '"':
                out.append(c)
                return i + 1
            i = self.step(i, found, out, quoted=True)
        found.open_at(start)
        return i

    def step(self, i, found, out, quoted):
        """One step in text whose quotes are seen to by the caller: a `\\` with what it escapes, a substitution, or a character."""
        text, c = self.text, self.text[i]
        if c == '\\':
            pair = text[i:i + 2]
            if pair != '\\\n':
                out.append(pair[1] if quoted and pair in ('\\$', '\\`') else pair)
            return i + 2
        if text.startswith('$$', i):
            out.append('$$')
            return i + 2
        end = self.substitution(i, found, quoted)
        if end is not None:
            return end
        if text.startswith('${', i):
            return self.parameter(i, found, out, quoted)
        if text.startswith('$[', i):
            out.append('$')
            return self.matched(i + 1, found, out, '[', ']')
        out.append(c)
        return i + 1

    def parameter(self, i, found, out, quoted):
        """`${x:-...}`, with the quotes in it."""
        start, i = i, i + 2
        out.append('${')
        while i < len(self.text):
            c = self.text[i]
            if c == '}':
                out.append(c)
                return i + 1
            if c == "'":
                i = (self.single_run if quoted else self.single)(i, found, out)
            elif c == '"':
                i = self.double(i, found, out)
            elif not quoted and self.text.startswith("$'", i):
                i = self.ansi(i, found, out)
            else:
                i = self.step(i, found, out, quoted)
        found.open_at(start)
        return i

    def matched(self, i, found, out, opener, closer):
        """From `opener` to its `closer`, none of it cut into commands: an array's words, a pattern, an index."""
        start, depth, word = i, 0, False
        while i < len(self.text):
            c = self.text[i]
            if c == '#' and opener == '(' and not word:
                i = self.comment_end(i)
                continue
            word = c not in META
            if c == "'":
                i = self.single(i, found, out)
            elif c == '"':
                i = self.double(i, found, out)
            elif self.text.startswith("$'", i):
                i = self.ansi(i, found, out)
            elif c in '<>' and self.text.startswith('(', i + 1):
                i = self.nested(i + 2, ')', found)
            elif c in (opener, closer):
                depth += 1 if c == opener else -1
                out.append(c)
                i += 1
                if not depth:
                    return i
            else:
                i = self.step(i, found, out, quoted=False)
        found.open_at(start)
        return i

    def comment_end(self, i):
        end = self.text.find('\n', i)
        return len(self.text) if end < 0 else end

    def substitution(self, i, found, quoted):
        """The index after the `$( )`, `$(( ))`, `${ command; }` or backticks that start at `i`, or None when none does."""
        text = self.text
        if text[i] == '`':
            return self.backticks(i, found, quoted)
        if text.startswith('$(', i):
            end = self.arithmetic(i + 1, found)
            return self.nested(i + 2, ')', found) if end is None else end
        if text.startswith('${', i) and text[i + 2:i + 3] in (' ', '\t', '\n', '|'):
            return self.nested(i + 3, '}', found)
        return None

    def backticks(self, i, found, quoted):
        m = re.compile(r'`((?:[^`\\]|\\.)*)(`?)', re.S).match(self.text, i)
        if not m.group(2):
            found.open_at(i)
        command = re.sub(r'\\([$`\\"])' if quoted else r'\\([$`\\])', r'\1', m.group(1))
        found.commands += _Reader(command, self.around + [(self, i, m.end())]).all().commands
        return m.end()

    def nested(self, i, closer, found):
        if (i, closer) not in self.seen:
            inner = _Found()
            self.seen[i, closer] = self.read(i, closer, inner), inner
            for heredoc in inner.pending:
                heredoc.carried = True
        end, inner = self.seen[i, closer]
        found.add(inner)
        return end

    def arithmetic(self, i, found):
        """The index after the `(( ))` that starts at `i`, or None when it is not one (`((a); b)` is two subshells)."""
        if not self.text.startswith('((', i):
            return None
        if (i, '((') not in self.seen:
            inner = _Found()
            self.seen[i, '(('] = self._arithmetic(i + 2, inner), inner
        end, inner = self.seen[i, '((']
        if end is not None:
            found.add(inner)
        return end

    def _arithmetic(self, i, found):
        depth, out = 0, []
        while i < len(self.text):
            c = self.text[i]
            if c == "'":
                i = self.single_run(i, found, out)
            elif c == '"':
                i = self.double(i, found, out)
            elif c == ')' and not depth:
                return i + 2 if self.text.startswith('))', i) else None
            elif c in '()':
                depth += 1 if c == '(' else -1
                i += 1
            else:
                i = self.step(i, found, out, quoted=False)
        return None

    # Heredocs.

    def heredoc(self, i, closer, out):
        """(the Heredoc whose `<<` is at `i`, the index after its marker)."""
        start, text = i, self.text
        i += 2
        tabs = text.startswith('-', i)
        i += tabs
        i = re.compile(r'(?:[ \t]|\\\n)*').match(text, i).end()
        marker, bare = [], True
        while i < len(text) and text[i] not in META:
            m = re.compile(r"\\\n()|\\(.)|\$?'([^']*)'|\$?\"((?:[^\"\\]|\\.)*)\"|(.)", re.S).match(text, i)
            bare = bare and (m.lastindex in (1, 5))
            marker.append(m.group(m.lastindex))
            i = m.end()
        out.append(text[start:i])
        line = text.rfind('\n', 0, start) + 1
        while line > 1 and text[line - 2] == '\\':
            line = text.rfind('\n', 0, line - 1) + 1
        return Heredoc(''.join(marker), bare, tabs, closer, self.around + [(self, line, start)]), i

    def bodies(self, i, pending):
        """Gives the heredocs in `pending` their text, from the line that starts at `i`; the index after the last one's end."""
        text, line_end = self.text, i - 1
        for heredoc in pending:
            reader, start, _ = heredoc.lines[-1]
            if reader is self:
                heredoc.lines[-1] = (self, start, line_end)
            lines = []
            body_start = body_end = i
            while i < len(text) and not heredoc.ended:
                start, end = i, self.comment_end(i)
                line = text[start:end]
                while heredoc.bare and end < len(text) and (len(line) - len(line.rstrip('\\'))) % 2:
                    start, end = end + 1, self.comment_end(end + 1)  # a `\` at its end joins the next line to it
                    line = line[:-1] + text[start:end]
                i = end + 1
                if heredoc.tabs:
                    line = line.lstrip('\t')
                if line == heredoc.marker:
                    heredoc.ended = True
                    body_end = start
                elif heredoc.closer and line.startswith(heredoc.marker) and heredoc.closer in line[len(heredoc.marker):]:
                    heredoc.ended = True
                    body_end = start
                    if heredoc.carried:
                        lines.append(line[len(heredoc.marker):])
                    else:
                        i = end - len(line) + len(heredoc.marker)  # read on from after the marker
                else:
                    lines.append(line)
                    body_end = end
            heredoc.body = '\n'.join(lines)
            heredoc.body_start, heredoc.body_end = body_start, body_end
        pending.clear()
        return min(i, len(text))

    # Commands.

    def read(self, i, closer, found):
        """Reads commands from `i` to the `closer` of the substitution they stand in (None: to the end of the text) into
        `found`, and returns the index after it."""
        text, opened = self.text, i
        out, heredocs, start = [], [], i  # the command being read
        word = None  # where the word being read starts
        first = True  # the next word is in the command's place
        name = False  # the next word is the name in `function name`
        stack = []  # the open `(`, `{` and `case`s; a case is 'subject', then 'in', then 'patterns'

        def end_word():
            nonlocal word, first, name
            if word is None:
                return
            said, word = text[word:i], None
            top = stack[-1] if stack else None
            if top == 'subject':
                stack[-1] = 'in'
            elif top == 'in':
                stack[-1] = 'patterns'
                end_command()
            elif name:
                name = False
                out.clear()
            elif not first:
                return
            elif said == 'case':
                stack.append('subject')
            elif said == 'esac' and top == 'patterns':
                stack.pop()
                out.clear()
            elif said == 'function':
                name = True
            elif said in RESERVED:
                out.clear()
                if said == '{':
                    stack.append('{')
                elif said == '}' and top == '{':
                    stack.pop()
            elif said != 'time':
                first = False

        def end_command():
            nonlocal out, heredocs, start, first
            end_word()
            command = ''.join(out).strip()
            if command or heredocs:
                found.commands.append(Command(self, command, start, i, heredocs))
            out, heredocs, start, first = [], [], i, True

        while i < len(text):
            c = text[i]
            if c == '#' and word is None:
                i = self.comment_end(i)
            elif c in BLANK:
                end_word()
                out.append(c)
                i += 1
            elif c == '\n':
                end_command()
                i = self.bodies(i + 1, found.pending)
                start = i
            elif text.startswith('&>', i):
                end_word()
                out.append('&>')
                i += 2
            elif c in ';|&':
                end_command()
                i += 1
            elif c in '<>':
                end_word()
                if text.startswith('<<<', i):
                    out.append('<<<')
                    i += 3
                elif text.startswith('<<', i):
                    heredoc, i = self.heredoc(i, closer, out)
                    heredocs.append(heredoc)
                    found.pending.append(heredoc)
                elif text.startswith('(', i + 1):
                    i = self.nested(i + 2, ')', found)
                else:
                    operator = re.compile(r'>>|[<>]&|>\||<>|[<>]').match(text, i).group()
                    out.append(operator)
                    i += len(operator)
            elif c == '(':
                if word is not None and not (first and text[word:i] in RESERVED):
                    m = re.compile(r'\(\s*\)').match(text, i)
                    if m:  # `name() { ...; }`
                        end_command()
                        i = m.end()
                    else:
                        i = self.matched(i, found, out, '(', ')')
                    continue
                end_word()
                end = self.arithmetic(i, found)
                if end is None:
                    end_command()
                    stack.append('(')
                    i += 1
                else:
                    i = end
            elif c == ')':
                end_command()
                i += 1
                if stack and stack[-1] == '(':
                    stack.pop()
                elif closer == ')' and not (stack and stack[-1] == 'patterns'):
                    return i
            elif c == '}' and closer == '}' and word is None and first and not stack:
                end_command()
                return i + 1
            elif text.startswith('\\\n', i):
                i += 2
            else:
                if word is None:
                    word = i
                if c == "'":
                    i = self.single(i, found, out)
                elif c == '"':
                    i = self.double(i, found, out)
                elif text.startswith("$'", i):
                    i = self.ansi(i, found, out)
                elif c == '[' and first and IDENTIFIER.fullmatch(text, word, i):
                    i = self.matched(i, found, out, '[', ']')
                else:
                    i = self.step(i, found, out, quoted=False)
        i = min(i, len(text))
        end_command()
        if closer:
            found.open_at(opened)
        return i

    def all(self):
        """Everything in the text, as commands (a _Found)."""
        found = _Found()
        self.read(0, None, found)
        self.commands = found.commands
        return found


def commands(text):
    """(the Commands in `text`, in the order they are read; the lines that may be commands if this reader misread `text`: what
    follows a quote or bracket that never closes, and the text of a heredoc that never ends or that comes after its `)`)."""
    found = _Reader(text).all()
    loose = [] if found.unclosed is None else text[found.unclosed + 1:].split('\n')
    for command in found.commands:
        for heredoc in command.heredocs:
            if heredoc.carried or not heredoc.ended:
                loose += heredoc.body.split('\n')
    return found.commands, loose


def body_commands(body, around=()):
    """The Commands in the `$( )` and backticks of text whose quotes mean nothing: a bare heredoc's body."""
    reader, found, i = _Reader(body, around), _Found(), 0
    while i < len(body):
        if body[i] == '\\' or body.startswith('$$', i):
            i += 2
            continue
        end = reader.substitution(i, found, False)
        i = i + 1 if end is None else end
    reader.commands = found.commands
    return found.commands


def shell_text(heredoc):
    """The text a shell that reads `heredoc` gets: in a bare one a `\\` before `$`, a backtick or `\\` is taken off first."""
    return re.sub(r'\\([$`\\])', r'\1', heredoc.body) if heredoc.bare else heredoc.body
