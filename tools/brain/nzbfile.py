"""An NZB's files, read from its bytes: the one parser of an NZB's subjects, shared by the Clues (clues.py) and the
evidence folder (evidence.py), which picks the failed one of a release name's NZBs by its files' names (#467). Kept apart
from clues.py, which runs KaijuFlow's code (kaijuflow_code), so evidence.py need not import it."""
import re

NZB_NS = '{http://www.newzbin.com/DTD/2003/nzb}'
SUBJECT_NAME = re.compile(r'"([^"]+)"')


def subject_name(subject):
    """The file name a subject quotes (`[n/total] - "name" yEnc ...`), or None."""
    m = SUBJECT_NAME.search(subject or '')
    return m.group(1) if m else None


def entries(body):
    """[(subject, file name, [(segment number, bytes, message-id)] in number order)] of an NZB's bytes, in the NZB's
    order; the name is the one in the subject's quotes, else the subject."""
    import xml.etree.ElementTree as ET  # an NZB is the indexer's XML: parsed only when it is read
    out = []
    for f in ET.fromstring(body).iter(NZB_NS + 'file'):
        subject = f.get('subject') or ''
        segs = sorted(((int(s.get('number') or 0), int(s.get('bytes') or 0), (s.text or '').strip())
                       for s in f.iter(NZB_NS + 'segment')), key=lambda s: s[0])
        out.append((subject, subject_name(subject) or subject, segs))
    return out


def quoted_names(body):
    """The file names an NZB's subjects quote; none when the bytes are not an NZB (an indexer's error page)."""
    import xml.etree.ElementTree as ET
    try:
        return {n for subject, _, _ in entries(body) if (n := subject_name(subject))}
    except ET.ParseError:
        return set()
