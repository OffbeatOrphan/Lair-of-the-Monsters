"""The expected settings file (expected-settings.json) and how a test copy's settings are compared with it (#109): the
preflight (brainrun.py) names a copy's differences, and `testbed.py apply` the changes it writes, with the same words. Its
own module (#952), so testbed.py reaches no brainrun."""
import json
import os
import re

import brainreport as br
import testbed

# The settings every test copy is expected to have (sort and filter rules); the preflight compares each copy with it (#109).
EXPECTED_SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'expected-settings.json')


def load_expected_settings(path=EXPECTED_SETTINGS_FILE):
    """The entries of the expected settings file: [{'copies': [side, ...], 'settings': {setting name: value}}].
    ValueError with a plain reason when the file or one of its entries cannot be used."""
    name = os.path.basename(path)
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(f'{name} cannot be read: {type(e).__name__}') from None
    entries = data.get('expected') if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f'{name} cannot be read: it has no "expected" list')
    for i, entry in enumerate(entries, 1):
        copies, wanted = (entry.get('copies'), entry.get('settings')) if isinstance(entry, dict) else (None, None)
        unknown_copy = next((c for c in copies if not isinstance(c, str) or c not in testbed.SETTINGS), None) if isinstance(copies, list) else None
        # the file is in the repository: the settings reader's own test for a secret name keeps keys and logins out of it
        secret = next((k for k, v in br.flatten(wanted).items() if v == '***'), None) if isinstance(wanted, dict) else None
        if not isinstance(copies, list) or not copies:
            why = 'it names no copies'
        elif unknown_copy is not None:
            why = f'"{unknown_copy}" is not a test copy ({_list(testbed.SETTINGS_SIDES)})'
        elif not isinstance(wanted, dict) or not wanted:
            why = 'it names no settings'
        elif secret:
            why = f'{secret} is a key, a login or a password, which does not belong in this file'
        else:
            continue
        raise ValueError(f'{name}, entry {i}: {why}')
    return entries


def _settings_at(flat, name):
    """The settings at or below `name` in a flat settings map. A list of plain values (an order such as `sortOrder`, which the
    map holds as sortOrder[0], sortOrder[1], ...) is one setting, with the list as its value; so is a list of such lists (a
    Biome's levels: sharpness[0][0], sharpness[1][0], ...)."""
    out, lists = {}, {}
    for k, v in flat.items():
        if k != name and not k.startswith((name + '.', name + '[')):
            continue
        value = [] if v == '[]' else v  # the map's way of writing an empty list
        entry = re.search(r'(?:\[\d+\])+$', k[len(name):])
        if entry:
            at = [int(n) for n in re.findall(r'\d+', entry.group())]
            lists.setdefault(k[:-len(entry.group())], []).append((at, value))
            out.setdefault(k[:-len(entry.group())], None)  # its place among the settings, filled in below
        else:
            out[k] = value
    return {k: _nested(lists[k]) if k in lists else v for k, v in out.items()}


def _nested(entries):
    """The list whose entries are given as ([position, position inside that, ...], value)."""
    out = {}
    for (first, *rest), v in entries:
        out.setdefault(first, []).append((rest, v))
    return [_nested(found) if found[0][0] else found[0][1] for _, found in sorted(out.items())]


EMPTY = ([], '{}')  # how a settings map writes an empty list or section


def _holds_nothing(settings):
    """True when a level of a settings map has no setting, or only an empty list or section (`custom_formats: []`)."""
    return all(v in EMPTY for v in settings.values())


def _whole_gap(key, name, other):
    """The highest level of the setting `key`, from `name` down, that `other` has nothing of: a section or a rule that is
    missing as a whole is named once, not once per value in it. a.b[c].d is tried as a, a.b, a.b[c], a.b[c].d."""
    ends = [m.end() for m in re.finditer(r'\[.*?\](?=[.\[]|$)|[^.\[]+', key)]
    return next((key[:e] for e in ends if e >= len(name) and _holds_nothing(_settings_at(other, key[:e]))), key)


def _show(value):
    return json.dumps(value, ensure_ascii=False)


def expand_names(name, flat):
    """A setting name of the expected settings file as the copy's settings name it: `indexers[*].timeout` is one
    name per entry the copy has (`indexers[NinjaCentral].timeout`, ...), so a rule holds for every indexer without
    the file naming one; any other name is itself."""
    if '[*]' not in name:
        return [name]
    head, _, tail = name.partition('[*]')
    found = re.compile(re.escape(head) + r'\[([^\]]+)\]')
    entries = sorted({m.group(1) for k in flat for m in [found.match(k)] if m})
    return [f'{head}[{e}]{tail}' for e in entries]


def _list(items):
    return ', '.join(items) if items else 'none'
