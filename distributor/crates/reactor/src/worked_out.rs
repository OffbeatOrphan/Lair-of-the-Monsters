//! Where the parts of a set lie that nobody opened. An archiver makes every part but the last as long as the others, so a
//! few of them tell where the film's bytes are in all. That counts only when the total comes out exactly, and each such
//! part still has to say so itself ([`WorkedOut::agrees`]) before a byte of it is given to a player.

use std::ops::Range;
use std::panic::{AssertUnwindSafe, catch_unwind};

use infinidysk_archive::Format;
use infinidysk_archive::rar::{Entry, Scanner, Step};
use infinidysk_nntp::Body;
use serde::{Deserialize, Serialize};

use crate::names::{self, Naming};
use crate::nzb::NzbFile;

/// A smaller set is opened whole: next to nothing would be left out.
const LEAST: usize = 5;
/// The first volume whose number takes two bytes in a RAR5 header: its film bytes begin one later.
const TWO_BYTES: usize = 128;
/// How far the posted sizes of two parts may be apart: this part of them. yEnc makes some bytes two, never the same number.
const APART: u64 = 64;
/// The most articles at a part's end that are read for the number there.
const MOST_ENDS: usize = 2;

/// What the parts that nobody opened have to say of themselves.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct WorkedOut {
    /// How long each of them is.
    pub size: u64,
    /// How long each of its articles is but the last.
    pub article: u64,
    /// None: they have no header of their own, as a 7z's.
    pub header: Option<Header>,
    pub parts: Vec<Unopened>,
}

/// The film, as every volume of a RAR names it.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Header {
    /// RAR4: a volume says its number only at its end.
    pub old: bool,
    pub name: String,
    pub size: u64,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Unopened {
    /// Its place among the film's parts.
    pub part: usize,
    /// Its first article.
    pub first: String,
    /// The articles that hold its number, when the first does not.
    pub ends: Vec<String>,
    pub number: Option<u32>,
    /// The film's bytes in it.
    pub data: Range<u64>,
}

/// The sizes an opened part has by its own articles.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Sizes {
    pub size: u64,
    pub article: u64,
}

/// What an opened RAR volume says.
pub struct Volume<'a> {
    pub at: usize,
    pub number: Option<u32>,
    pub entries: &'a [Entry],
    pub sizes: Sizes,
}

/// Whether the NZB lists the parts of one whole set in order, all alike but the last. A part of another length has more or
/// fewer articles, or a last one of another length.
pub fn are_alike(files: &[&NzbFile]) -> bool {
    if files.len() < LEAST {
        return false;
    }
    let parts = names::archive_parts_of(files);
    let in_order = parts.windows(2).all(|two| match two {
        [Some(a), Some(b)] => {
            a.naming == b.naming
                && a.naming != Naming::Zip
                && a.set == b.set
                && a.order.checked_add(1) == Some(b.order)
        }
        _ => false,
    });
    let near = |a: u64, b: u64, of: u64| a.abs_diff(b) <= of / APART;
    let like = files[1];
    let (Some(first), Some(last)) = (like.segments.first(), like.segments.last()) else {
        return false;
    };
    let posted = like.posted();
    in_order
        && files.iter().all(|file| {
            !file.had_duplicate_numbers
                && file.segments.first().is_some_and(|s| s.number <= 1)
                && file.segments.iter().all(|s| !s.id.is_empty())
                && (file.segments.windows(2))
                    .all(|w| w[0].number.checked_add(1) == Some(w[1].number))
        })
        && files[..files.len() - 1].iter().all(|file| {
            file.segments.len() == like.segments.len()
                && near(file.posted(), posted, posted)
                && (file.segments.last()).is_some_and(|s| near(s.bytes, last.bytes, first.bytes))
        })
}

/// The parts to open of a set of `count`: the first three, the last, and the one from which a RAR5's headers are longer.
pub fn few(count: usize, format: Option<Format>) -> Vec<usize> {
    let mut few = vec![0, 1, 2];
    if format == Some(Format::Rar5) && count > TWO_BYTES + 1 {
        few.push(TWO_BYTES);
    }
    few.push(count - 1);
    few
}

fn is_plain(entry: &Entry) -> bool {
    entry.stored && !entry.encrypted
}

/// Whether the first volume of a RAR begins with a file that is stored, not locked, and goes on in the next.
pub fn begins_plain(first: &Body) -> bool {
    let entry = catch_unwind(|| Scanner::new().next(0, &first.data));
    matches!(entry, Ok(Ok(Step::Entry(e))) if is_plain(&e) && !e.split_before && e.split_after)
}

/// The sizes of the parts that were not opened, from those that were: all but the last alike.
pub fn sizes(opened: &[(usize, Sizes)]) -> Option<Sizes> {
    let ((_, last), others) = opened.split_last()?;
    let (_, of) = others.first()?;
    (others.iter().all(|(_, o)| o == of) && last.size <= of.size && of.article > 0).then_some(*of)
}

/// Where a RAR's film lies in the volumes that were not `opened`. None: the set is not in its normal order, holds more
/// than the film, or the film's size does not come out exactly.
pub fn in_rar(files: &[&NzbFile], opened: &[Volume<'_>], format: Format) -> Option<WorkedOut> {
    let old = format == Format::Rar4;
    let count = files.len();
    let known: Vec<_> = opened.iter().map(|v| (v.at, v.sizes)).collect();
    let of = sizes(&known)?;
    let one = |v: &Volume<'_>| match v.entries {
        [only] => Some(only.clone()),
        _ => None,
    };
    let film = one(opened.first()?)?;
    let size = film.size?;
    let numbered = opened.first()?.number.is_some();
    if !numbered && !old {
        return None;
    }
    let number = |at: usize| u32::try_from(at).ok().filter(|_| numbered);
    let mut sum = 0_u64;
    for volume in opened {
        let entry = one(volume)?;
        let fits = is_plain(&entry)
            && entry.name == film.name
            && entry.size == film.size
            && entry.split_before == (volume.at > 0)
            && entry.split_after == (volume.at + 1 < count)
            && volume.number == number(volume.at)
            && entry.data.end <= volume.sizes.size;
        if !fits {
            return None;
        }
        sum = sum.checked_add(entry.data.end.checked_sub(entry.data.start)?)?;
    }
    let data = |at: usize| Some(one(opened.iter().find(|v| v.at == at)?)?.data);
    let (near, again) = (data(1)?, data(2)?);
    let far = data(TWO_BYTES).filter(|_| !old);
    if near != again {
        return None;
    }
    let articles = files[1].segments.len();
    let mut parts = Vec::new();
    for (at, file) in files.iter().enumerate() {
        if opened.iter().any(|v| v.at == at) {
            continue;
        }
        let data = if !old && at > TWO_BYTES {
            far.clone()?
        } else {
            near.clone()
        };
        sum = sum.checked_add(data.end - data.start)?;
        parts.push(unopened(file, at, number(at), data, of, old)?);
    }
    (sum == size && articles as u64 == of.size.div_ceil(of.article)).then_some(WorkedOut {
        size: of.size,
        article: of.article,
        header: Some(Header {
            old,
            name: film.name,
            size,
        }),
        parts,
    })
}

fn unopened(
    file: &NzbFile,
    at: usize,
    number: Option<u32>,
    data: Range<u64>,
    of: Sizes,
    old: bool,
) -> Option<Unopened> {
    let from = usize::try_from(data.end / of.article).ok()?;
    let from = from.min(file.segments.len().checked_sub(1)?);
    let ends = if old { &file.segments[from..] } else { &[] };
    (ends.len() <= MOST_ENDS).then(|| Unopened {
        part: at,
        first: file.segments[0].id.clone(),
        ends: ends.iter().map(|s| s.id.clone()).collect(),
        number,
        data,
    })
}

/// The parts of a set that is one file cut in pieces, when all but the `few` opened are as long as `of`.
pub fn in_pieces(files: &[&NzbFile], few: &[usize], of: Sizes) -> Option<WorkedOut> {
    if files[1].segments.len() as u64 != of.size.div_ceil(of.article) {
        return None;
    }
    let others = files.iter().enumerate().filter(|(at, _)| !few.contains(at));
    Some(WorkedOut {
        size: of.size,
        article: of.article,
        header: None,
        parts: others
            .map(|(at, file)| unopened(file, at, None, 0..of.size, of, false))
            .collect::<Option<_>>()?,
    })
}

impl WorkedOut {
    /// The same of an opened part, to see that this set's parts can be held against it.
    pub fn like(
        &self,
        file: &NzbFile,
        at: usize,
        number: Option<u32>,
        data: Range<u64>,
    ) -> Option<Unopened> {
        let of = Sizes {
            size: self.size,
            article: self.article,
        };
        let old = self.header.as_ref().is_some_and(|h| h.old);
        unopened(file, at, number, data, of, old)
    }

    /// Whether the part itself says what was worked out: its length, and in a RAR the film's place, name, size and the
    /// volume's number. `first` and `ends` are the articles that [`Unopened`] names.
    pub fn agrees(&self, part: &Unopened, first: &Body, ends: &[Body]) -> bool {
        let sized = first.offset == 0
            && first.file_size == self.size
            && first.data.len() as u64 == self.article.min(self.size);
        let Some(header) = self.header.as_ref().filter(|_| sized) else {
            return sized;
        };
        catch_unwind(AssertUnwindSafe(|| self.says(header, part, first, ends))).unwrap_or(false)
    }

    fn says(&self, header: &Header, part: &Unopened, first: &Body, ends: &[Body]) -> bool {
        let mut scanner = Scanner::new();
        let Ok(Step::Entry(entry)) = scanner.next(0, &first.data) else {
            return false;
        };
        let format = if header.old {
            Format::Rar4
        } else {
            Format::Rar5
        };
        let fits = scanner.format() == Some(format)
            && is_plain(&entry)
            && entry.name == header.name
            && entry.size == Some(header.size)
            && entry.split_before
            && entry.split_after
            && entry.data == part.data;
        if !fits {
            return false;
        }
        if header.old {
            let count = self.size.div_ceil(self.article);
            let from = count.saturating_sub(ends.len() as u64) * self.article;
            let mut bytes = Vec::new();
            for end in ends {
                if end.file_size != self.size || end.offset != from + bytes.len() as u64 {
                    return false;
                }
                bytes.extend_from_slice(&end.data);
            }
            if !matches!(scanner.next(from, &bytes), Ok(Step::End { .. })) {
                return false;
            }
        }
        scanner.volume().number == part.number
    }
}
