//! A stand-in Usenet provider: one password, and one article, `here@x`.

use std::io::{BufRead, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::thread;

pub const BYTES: &[u8] = b"kaiju";

pub struct Provider {
    pub port: u16,
}

pub fn start(password: &'static str) -> Provider {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            thread::spawn(move || serve(stream, password));
        }
    });
    Provider { port }
}

fn serve(stream: TcpStream, password: &str) -> Option<()> {
    let mut out = stream.try_clone().ok()?;
    out.write_all(b"200 hello\r\n").ok()?;
    for line in BufReader::new(stream).lines() {
        let line = line.ok()?;
        let answer = if line.starts_with("AUTHINFO USER") {
            "381 go on\r\n".to_owned()
        } else if let Some(given) = line.strip_prefix("AUTHINFO PASS ") {
            // As some providers do, a refusal repeats what it was sent.
            if given == password {
                "281 welcome\r\n".to_owned()
            } else {
                format!("481 no such login {given}\r\n")
            }
        } else if line.contains("<gone@x>") {
            "430 no such article\r\n".to_owned()
        } else if line.starts_with("STAT") {
            "223 0 <here@x>\r\n".to_owned()
        } else if line.starts_with("BODY") {
            let coded: String = BYTES.iter().map(|b| char::from(b + 42)).collect();
            let (size, crc) = (BYTES.len(), crc32fast::hash(BYTES));
            // yEnc of these letters is over 127, so the bytes are written one by one.
            out.write_all(
                format!("222 0 <here@x>\r\n=ybegin line=128 size={size} name=x\r\n").as_bytes(),
            )
            .ok()?;
            out.write_all(&coded.chars().map(|c| c as u8).collect::<Vec<_>>())
                .ok()?;
            format!("\r\n=yend size={size} crc32={crc:08x}\r\n.\r\n")
        } else if line.starts_with("QUIT") {
            "205 bye\r\n".to_owned()
        } else {
            "500 what\r\n".to_owned()
        };
        out.write_all(answer.as_bytes()).ok()?;
    }
    Some(())
}
