//! Where the parts of a set lie that nobody opened. An archiver makes every part but the last as long as the others, so a
//! few of them tell where the film's bytes are in all. That counts only when the total comes out exactly, and each such
//! part still has to say so itself ([`WorkedOut::agrees`]) before a byte of it is given to a player. When one does not,
//! all of them say where they lie ([`WorkedOut::moved`]).
//!
//! Not seen: after a seek only the part reached is asked. When two parts of another length make up for each other
//! exactly, one between them is as long as it should be and lies elsewhere all the same.

use std::collections::BTreeSet;
use std::ops::Range;
use std::panic::{AssertUnwindSafe, catch_unwind};

use infinidysk_archive::Format;
use infinidysk_archive::rar::{Entry, Scanner, Step};
use infinidysk_core::{ByteRange, FilePart, Segments};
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

/// What there is of a part's own articles. A piece that is missing or damaged is None.
pub struct Articles {
    pub first: Option<Body>,
    /// Those that [`Unopened::ends`] names.
    pub ends: Vec<Option<Body>>,
    /// In place of the first: another one, and its number in the part, counted from 0.
    pub other: Option<(u64, Body)>,
}

/// A part's number.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Number {
    /// The article that holds it is not there.
    Unsaid,
    /// None: it has none.
    Is(Option<u32>),
}

/// What a part says of itself, as far as its articles are there.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Told {
    sizes: Option<Sizes>,
    /// The film's bytes in it, by its header.
    data: Option<Range<u64>>,
    number: Number,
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
        let told = self.told(&Articles {
            first: Some(first.clone()),
            ends: ends.iter().cloned().map(Some).collect(),
            other: None,
        });
        told.is_some_and(|told| self.is_as_told(part, &told))
    }

    /// What a part says of itself. None: it is no part of this film.
    pub fn told(&self, articles: &Articles) -> Option<Told> {
        let read = || self.read(articles);
        catch_unwind(AssertUnwindSafe(read)).ok().flatten()
    }

    fn read(&self, articles: &Articles) -> Option<Told> {
        let sizes = match (&articles.first, &articles.other) {
            (Some(first), _) => Some(Sizes {
                size: first.file_size,
                article: (first.offset == 0).then_some(first.data.len() as u64)?,
            }),
            (None, Some((at, other))) => Some(Sizes {
                size: other.file_size,
                article: (other.offset % at == 0).then_some(other.offset / at)?,
            }),
            (None, None) => None,
        };
        let count = self.size.div_ceil(self.article);
        let many = |of: Sizes| of.article > 0 && of.size.div_ceil(of.article) == count;
        if !sizes.is_none_or(many) {
            return None;
        }
        let Some(header) = &self.header else {
            return Some(Told {
                sizes,
                data: None,
                number: Number::Is(None),
            });
        };
        let Some((first, of)) = articles.first.as_ref().zip(sizes) else {
            return Some(Told {
                sizes,
                data: None,
                number: Number::Unsaid,
            });
        };
        let mut scanner = Scanner::new();
        let Ok(Step::Entry(entry)) = scanner.next(0, &first.data) else {
            return None;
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
            && entry.split_after;
        if !fits {
            return None;
        }
        let mut told = Told {
            sizes,
            data: Some(entry.data),
            number: Number::Unsaid,
        };
        if header.old {
            let from = count.saturating_sub(articles.ends.len() as u64) * of.article;
            let mut bytes = Vec::new();
            for end in &articles.ends {
                let Some(end) = end else {
                    return Some(told);
                };
                if end.file_size != of.size || end.offset != from + bytes.len() as u64 {
                    return None;
                }
                bytes.extend_from_slice(&end.data);
            }
            if !matches!(scanner.next(from, &bytes), Ok(Step::End { .. })) {
                return None;
            }
        }
        told.number = Number::Is(scanner.volume().number);
        Some(told)
    }

    /// What `part` says when it lies where it was worked out to.
    pub fn as_told(&self, part: &Unopened) -> Told {
        Told {
            sizes: Some(Sizes {
                size: self.size,
                article: self.article,
            }),
            data: self.header.as_ref().map(|_| part.data.clone()),
            number: Number::Is(part.number),
        }
    }

    /// Whether that is what the part says, as far as it matters: a volume of a set without numbers needs to say none.
    pub fn is_as_told(&self, part: &Unopened, told: &Told) -> bool {
        let all = self.as_told(part);
        told.sizes == all.sizes
            && told.data == all.data
            && (told.number == all.number || part.number.is_none() && told.number == Number::Unsaid)
    }

    /// Where the film's `parts` lie by what those that were not opened say of themselves, `told` in the order of
    /// [`Self::parts`]. What one could not say comes from all the others. None: it does not come out exactly, or leaves
    /// open which part is which.
    pub fn moved(&self, parts: &[FilePart], told: &[Told]) -> Option<Vec<FilePart>> {
        let long = |of: &FilePart| of.data.end.checked_sub(of.data.start);
        let sum =
            |of: &[FilePart]| (of.iter()).try_fold(0_u64, |sum, part| sum.checked_add(long(part)?));
        let film = sum(parts)?;
        let silent = told.iter().filter(|t| t.sizes.is_none()).count();
        if told.len() != self.parts.len() || silent > 1 {
            return None;
        }
        let told_all = silent == 0;
        let places = self.places(told)?;
        let mut out = parts.to_vec();
        for ((part, told), place) in self.parts.iter().zip(told).zip(places) {
            let old = parts.get(part.part)?;
            let of = told.sizes.unwrap_or(Sizes {
                size: self.size,
                article: self.article,
            });
            let data = match (&told.data, &self.header) {
                (Some(data), _) => data.clone(),
                // The header is as long as the others': all that is more or less is the film's.
                (None, Some(_)) => {
                    part.data.start..(part.data.end.checked_add(of.size)?).checked_sub(self.size)?
                }
                // The film can end in the last one. Those before it are in their places by now.
                (None, None) if place + 1 == parts.len() => {
                    // Nothing else says then how long one is that could not.
                    if !told_all {
                        return None;
                    }
                    let left = film.checked_sub(sum(out.get(..place)?)?)?;
                    old.data.start..old.data.start.checked_add(left)?
                }
                (None, None) => old.data.start..of.size,
            };
            *out.get_mut(place)? = laid(part, old, of, data, parts.get(place)?.split_after)?;
        }
        (sum(&out)? == film).then_some(out)
    }

    /// The place of each part that was not opened, by the number it says. One alone may not say it: it has the place that
    /// is left.
    fn places(&self, told: &[Told]) -> Option<Vec<usize>> {
        let planned: Vec<usize> = self.parts.iter().map(|p| p.part).collect();
        if self.parts.iter().all(|p| p.number.is_none()) {
            return Some(planned);
        }
        let mut free: BTreeSet<usize> = planned.into_iter().collect();
        let mut places = Vec::with_capacity(told.len());
        for (part, told) in self.parts.iter().zip(told) {
            if part.number.map(usize::try_from) != Some(Ok(part.part)) {
                return None;
            }
            let place = match told.number {
                Number::Is(number) => Some(usize::try_from(number?).ok()?),
                Number::Unsaid => None,
            };
            if place.is_some_and(|place| !free.remove(&place)) {
                return None;
            }
            places.push(place);
        }
        if free.len() > 1 {
            return None;
        }
        places
            .into_iter()
            .map(|place| place.or_else(|| free.first().copied()))
            .collect()
    }
}

/// An unopened part of the film that has these sizes, with the film's bytes at `data`.
fn laid(
    part: &Unopened,
    old: &FilePart,
    of: Sizes,
    data: Range<u64>,
    split_after: bool,
) -> Option<FilePart> {
    let count = usize::try_from(data.end.div_ceil(of.article)).ok()?;
    let mut items = old.segments.items.get(..count)?.to_vec();
    if old.offset != 0
        || items.first()?.id != part.first
        || data.start >= data.end
        || data.end > of.size
    {
        return None;
    }
    let mut at = 0;
    for item in &mut items {
        item.size = u32::try_from(of.article.min(of.size - at)).ok()?;
        at += u64::from(item.size);
    }
    Some(FilePart {
        segments: Segments {
            items,
            sizes_trusted: true,
            ..Segments::default()
        },
        offset: 0,
        data: ByteRange {
            start: data.start,
            end: data.end,
        },
        split_after,
        proof: None,
    })
}
