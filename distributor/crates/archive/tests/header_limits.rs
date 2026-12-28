//! Ours, not upstream's (`distributor/VENDORED.md`): a size a header states is checked before it is used.

use infinidysk_archive::Error;
use infinidysk_archive::crypt::{BLOCK, Cipher, Derived};
use infinidysk_archive::rar::{Scanner, Step};

fn fixture(name: &str) -> Vec<u8> {
    std::fs::read(format!(
        "{}/tests/fixtures/{name}",
        env!("CARGO_MANIFEST_DIR")
    ))
    .expect("fixture exists")
}

/// A RAR5 number of ten bytes, the longest there is.
fn vint10(n: u64) -> [u8; 10] {
    let mut out = [0; 10];
    for (i, byte) in out.iter_mut().enumerate() {
        *byte = u8::try_from((n >> (7 * i)) & 0x7f).expect("7 bits") | 0x80;
    }
    out[9] &= 0x7f;
    out
}

/// Where each header of `aes-5hp.rar` starts once its headers are encrypted, and their key.
fn encrypted_headers(vol: &[u8]) -> (Vec<usize>, Derived) {
    let mut scanner = Scanner::new();
    let (mut at, mut buf) = (0, &vol[..0]);
    let (mut starts, mut key) = (Vec::new(), None);
    // Given only the bytes it asks for, the scanner asks for each header where it starts.
    loop {
        match scanner.next(at as u64, buf).expect("a sound archive") {
            Step::Need { offset, len } => {
                let start = usize::try_from(offset).expect("small");
                let end = (start + usize::try_from(len).expect("small")).min(vol.len());
                if key.is_some() && starts.last() != Some(&start) {
                    starts.push(start);
                }
                (at, buf) = (start, &vol[start..end]);
            }
            Step::Key(kdf) => {
                let derived = kdf.derive("test").expect("its password");
                scanner.add_key(kdf, derived.clone());
                key = Some(derived);
            }
            Step::Entry(_) => {}
            Step::End { .. } => return (starts, key.expect("its headers are encrypted")),
        }
    }
}

/// The volume, with the first block of the encrypted header at `at` reading as `first`.
fn with_first_block(vol: &[u8], at: usize, key: &Derived, first: [u8; BLOCK]) -> Vec<u8> {
    let mut vol = vol.to_vec();
    // CBC: a block's plain bytes are its decryption XOR the IV before it, so the IV sets what it reads as.
    let mut plain: [u8; BLOCK] = vol[at + BLOCK..at + 2 * BLOCK].try_into().expect("a block");
    Cipher::new(&key.key).decrypt(&mut [0; BLOCK], &mut plain);
    for i in 0..BLOCK {
        vol[at + i] = plain[i] ^ first[i];
    }
    vol
}

fn scan(vol: &[u8], key: &Derived) -> Result<(), Error> {
    let mut scanner = Scanner::new();
    loop {
        match scanner.next(0, vol)? {
            Step::Key(kdf) => scanner.add_key(kdf, key.clone()),
            Step::Entry(_) => {}
            Step::Need { .. } | Step::End { .. } => return Ok(()),
        }
    }
}

#[test]
fn an_encrypted_rar5_header_as_long_as_a_number_can_say_is_refused() {
    let vol = fixture("aes-5hp.rar");
    let (starts, key) = encrypted_headers(&vol);
    assert!(starts.len() >= 2, "{starts:?}");
    assert_eq!(scan(&vol, &key), Ok(()));
    // Lengths that no header has, written in the ten bytes a length may take.
    for size in [u64::MAX - 12, u64::MAX] {
        let mut first = [0; BLOCK];
        first[4..14].copy_from_slice(&vint10(size));
        first[14] = 1;
        // The first encrypted header cannot tell such a length from a wrong key; a later one can.
        assert_eq!(
            scan(&with_first_block(&vol, starts[0], &key, first), &key),
            Err(Error::WrongPassword),
            "{size}"
        );
        assert_eq!(
            scan(&with_first_block(&vol, starts[1], &key, first), &key),
            Err(Error::Corrupt {
                offset: starts[1] as u64,
                reason: "header size",
            }),
            "{size} in a later header"
        );
    }
}
