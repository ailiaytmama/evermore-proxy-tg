// Evermore: встроенный обход DPI (аналог zapret "tlsrec + split").
//
// TLS: первый ClientHello режется на две TLS-записи посередине имени сервера
// (SNI), а записи уходят отдельными TCP-сегментами с короткой паузой.
// Серверы (Cloudflare, Telegram) такой ClientHello принимают по стандарту,
// а DPI, который ищет имя сайта в одном пакете, его не видит.
//
// HTTP: запрос отправляется двумя сегментами с разрывом посередине Host.

use std::future::Future;
use std::io;
use std::pin::Pin;
use std::task::{Context, Poll};
use std::time::Duration;
use tokio::io::{AsyncRead, AsyncWrite, ReadBuf};
use tokio::net::TcpStream;

const SEGMENT_GAP_MS: u64 = 8;

pub struct FragStream {
    inner: TcpStream,
    first_done: bool,
    segs: Vec<Vec<u8>>,
    seg_idx: usize,
    seg_off: usize,
    orig_len: usize,
    sleep: Option<Pin<Box<tokio::time::Sleep>>>,
}

impl FragStream {
    pub fn new(inner: TcpStream) -> Self {
        FragStream {
            inner,
            first_done: false,
            segs: Vec::new(),
            seg_idx: 0,
            seg_off: 0,
            orig_len: 0,
            sleep: None,
        }
    }
}

/// Ищет смещение и длину имени из расширения server_name внутри тела
/// TLS-записи (начиная с байта типа handshake).
fn find_sni(body: &[u8]) -> Option<(usize, usize)> {
    // handshake: type(1) len(3) version(2) random(32)
    if body.len() < 38 || body[0] != 0x01 {
        return None;
    }
    let mut p = 38;
    // session id
    let sid = *body.get(p)? as usize;
    p += 1 + sid;
    // cipher suites
    let cs = u16::from_be_bytes([*body.get(p)?, *body.get(p + 1)?]) as usize;
    p += 2 + cs;
    // compression
    let cm = *body.get(p)? as usize;
    p += 1 + cm;
    // extensions
    let ext_total = u16::from_be_bytes([*body.get(p)?, *body.get(p + 1)?]) as usize;
    p += 2;
    let end = (p + ext_total).min(body.len());
    while p + 4 <= end {
        let et = u16::from_be_bytes([body[p], body[p + 1]]);
        let el = u16::from_be_bytes([body[p + 2], body[p + 3]]) as usize;
        let data = p + 4;
        if et == 0x0000 {
            // list_len(2) name_type(1) name_len(2) name
            let nl = u16::from_be_bytes([*body.get(data + 3)?, *body.get(data + 4)?]) as usize;
            let off = data + 5;
            if off + nl <= body.len() && nl > 0 {
                return Some((off, nl));
            }
            return None;
        }
        p = data + el;
    }
    None
}

/// Превращает первую TLS-запись с ClientHello в набор TCP-сегментов.
pub fn split_client_hello(buf: &[u8]) -> Option<Vec<Vec<u8>>> {
    if buf.len() < 6 || buf[0] != 0x16 || buf[1] != 0x03 {
        return None;
    }
    let rec_len = u16::from_be_bytes([buf[3], buf[4]]) as usize;
    if rec_len < 8 || buf.len() < 5 + rec_len {
        return None;
    }
    let body = &buf[5..5 + rec_len];
    let k = match find_sni(body) {
        Some((off, len)) => off + (len / 2).max(1),
        None => rec_len / 2,
    };
    let k = k.clamp(1, rec_len - 1);

    let mut rec1 = Vec::with_capacity(5 + k);
    rec1.extend_from_slice(&[0x16, buf[1], buf[2]]);
    rec1.extend_from_slice(&(k as u16).to_be_bytes());
    rec1.extend_from_slice(&body[..k]);

    let mut rec2 = Vec::with_capacity(5 + rec_len - k + buf.len() - 5 - rec_len);
    rec2.extend_from_slice(&[0x16, buf[1], buf[2]]);
    rec2.extend_from_slice(&((rec_len - k) as u16).to_be_bytes());
    rec2.extend_from_slice(&body[k..]);
    // всё, что шло после первой записи, отправляем вместе со второй
    rec2.extend_from_slice(&buf[5 + rec_len..]);

    // Первую запись дополнительно режем на два TCP-сегмента.
    let cut = 2.min(rec1.len() - 1);
    let a = rec1[..cut].to_vec();
    let b = rec1[cut..].to_vec();
    Some(vec![a, b, rec2])
}

impl AsyncRead for FragStream {
    fn poll_read(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &mut ReadBuf<'_>,
    ) -> Poll<io::Result<()>> {
        Pin::new(&mut self.get_mut().inner).poll_read(cx, buf)
    }
}

impl AsyncWrite for FragStream {
    fn poll_write(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &[u8],
    ) -> Poll<io::Result<usize>> {
        let this = self.get_mut();
        if !this.first_done && this.segs.is_empty() {
            match split_client_hello(buf) {
                Some(segs) => {
                    this.segs = segs;
                    this.seg_idx = 0;
                    this.seg_off = 0;
                    this.orig_len = buf.len();
                }
                None => this.first_done = true,
            }
        }
        if !this.segs.is_empty() {
            loop {
                if let Some(s) = this.sleep.as_mut() {
                    match s.as_mut().poll(cx) {
                        Poll::Pending => return Poll::Pending,
                        Poll::Ready(()) => this.sleep = None,
                    }
                }
                if this.seg_idx >= this.segs.len() {
                    let n = this.orig_len;
                    this.segs.clear();
                    this.first_done = true;
                    return Poll::Ready(Ok(n));
                }
                let idx = this.seg_idx;
                let off = this.seg_off;
                match Pin::new(&mut this.inner).poll_write(cx, &this.segs[idx][off..]) {
                    Poll::Ready(Ok(0)) => {
                        return Poll::Ready(Err(io::Error::new(
                            io::ErrorKind::WriteZero,
                            "write zero",
                        )))
                    }
                    Poll::Ready(Ok(n)) => {
                        this.seg_off += n;
                        if this.seg_off >= this.segs[idx].len() {
                            this.seg_idx += 1;
                            this.seg_off = 0;
                            if this.seg_idx < this.segs.len() {
                                this.sleep = Some(Box::pin(tokio::time::sleep(
                                    Duration::from_millis(SEGMENT_GAP_MS),
                                )));
                            }
                        }
                    }
                    Poll::Ready(Err(e)) => return Poll::Ready(Err(e)),
                    Poll::Pending => return Poll::Pending,
                }
            }
        }
        Pin::new(&mut this.inner).poll_write(cx, buf)
    }

    fn poll_flush(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        Pin::new(&mut self.get_mut().inner).poll_flush(cx)
    }

    fn poll_shutdown(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        Pin::new(&mut self.get_mut().inner).poll_shutdown(cx)
    }
}

/// Делит HTTP-запрос на две части с разрывом посередине значения Host.
pub fn split_http_request(req: &[u8]) -> (Vec<u8>, Vec<u8>) {
    let s = req;
    let needle = b"\r\nhOSt: ";
    if let Some(pos) = s.windows(needle.len()).position(|w| w == needle) {
        let start = pos + needle.len();
        let end = s[start..]
            .iter()
            .position(|&c| c == b'\r')
            .map(|e| start + e)
            .unwrap_or(s.len());
        let mid = start + ((end - start) / 2).max(1).min(end - start);
        return (s[..mid].to_vec(), s[mid..].to_vec());
    }
    let mid = s.len() / 2;
    (s[..mid].to_vec(), s[mid..].to_vec())
}

pub async fn gap() {
    tokio::time::sleep(Duration::from_millis(SEGMENT_GAP_MS)).await;
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn http_split_in_host() {
        let req = b"GET /apiws HTTP/1.1\r\nhOSt: abc.workers.dev\r\nUpgrade: websocket\r\n\r\n";
        let (a, b) = split_http_request(req);
        let mut j = a.clone();
        j.extend_from_slice(&b);
        assert_eq!(&j[..], &req[..]);
        assert!(String::from_utf8_lossy(&a).ends_with("abc.wor"));
    }

    #[test]
    fn non_tls_passthrough() {
        assert!(split_client_hello(b"hello world").is_none());
    }
}
