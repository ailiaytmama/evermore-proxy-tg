//! Evermore VPN core: Shadowsocks-2022 клиент + перенаправление TUN-интерфейса
//! Android в него (через tun2proxy). Наружу — простой C ABI для JNA.
//!
//!   evm_start(ss_url, tun_fd, mtu) -> 0 | <0 ошибка
//!   evm_stop()
//!   evm_is_running() -> 1/0
//!   evm_tx() / evm_rx() -> байты, отправлено / получено
//!   evm_last_error() -> строка (освобождать evm_free_string)
//!   evm_check_url(ss_url) -> 0 если ссылка разбирается
//!   evm_set_socks(port, user, pass) — локальный SOCKS для следующего запуска

use std::ffi::{CStr, CString, c_char, c_int};
use std::net::{SocketAddr, TcpStream};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::{Duration, Instant};

use base64::Engine;
use tokio::runtime::Runtime;
use tun2proxy::{ArgDns, Args, CancellationToken, ProxyParameters, TrafficStatus};

/// Локальный SOCKS движка: порт и, если задан, логин с паролем.
#[derive(Clone)]
struct Socks {
    port: u16,
    auth: Option<(String, String)>,
}

static SOCKS: Mutex<Socks> = Mutex::new(Socks { port: 10808, auth: None });

fn socks() -> Socks {
    SOCKS.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

static RUNNING: AtomicBool = AtomicBool::new(false);
static TX: AtomicU64 = AtomicU64::new(0);
static RX: AtomicU64 = AtomicU64::new(0);
static LAST_ERROR: Mutex<String> = Mutex::new(String::new());
static STATE: Mutex<Option<State>> = Mutex::new(None);

struct State {
    rt: Runtime,
    token: CancellationToken,
}

fn set_error(msg: impl Into<String>) {
    let m = msg.into();
    log::error!("{m}");
    let _ = &LOGS;
    if let Ok(mut e) = LAST_ERROR.lock() {
        *e = m;
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct SsServer {
    pub host: String,
    pub port: u16,
    pub method: String,
    pub password: String,
}

/// Разбор ссылки SIP002: ss://method:password@host:port#name
/// или ss://BASE64(method:password)@host:port#name, или ss://BASE64(всё)#name
pub fn parse_ss_url(s: &str) -> Result<SsServer, String> {
    let s = s.trim();
    let rest = s.strip_prefix("ss://").ok_or("ссылка должна начинаться с ss://")?;
    let rest = rest.split('#').next().unwrap_or("");
    let rest = rest.split('?').next().unwrap_or("").trim_end_matches('/');

    let b64 = |x: &str| -> Option<String> {
        let x = x.trim_end_matches('=');
        base64::engine::general_purpose::URL_SAFE_NO_PAD
            .decode(x)
            .or_else(|_| base64::engine::general_purpose::STANDARD_NO_PAD.decode(x))
            .ok()
            .and_then(|v| String::from_utf8(v).ok())
    };

    let (userinfo, hostport) = match rest.rfind('@') {
        Some(i) => (rest[..i].to_string(), rest[i + 1..].to_string()),
        None => {
            // старый формат: всё закодировано в base64
            let dec = b64(rest).ok_or("не удалось разобрать ссылку")?;
            let i = dec.rfind('@').ok_or("в ссылке нет адреса сервера")?;
            (dec[..i].to_string(), dec[i + 1..].to_string())
        }
    };

    let userinfo = percent_encoding::percent_decode_str(&userinfo)
        .decode_utf8()
        .map_err(|_| "битая кодировка ключа")?
        .to_string();
    let (method, password) = match userinfo.split_once(':') {
        Some((m, p)) => (m.to_string(), p.to_string()),
        None => {
            let dec = b64(&userinfo).ok_or("не удалось разобрать ключ")?;
            let (m, p) = dec.split_once(':').ok_or("в ключе нет метода шифрования")?;
            (m.to_string(), p.to_string())
        }
    };

    let (host, port) = if let Some(h) = hostport.strip_prefix('[') {
        let (h, p) = h.split_once("]:").ok_or("неверный IPv6-адрес")?;
        (h.to_string(), p)
    } else {
        let (h, p) = hostport.rsplit_once(':').ok_or("в ссылке нет порта")?;
        (h.to_string(), p)
    };
    let port: u16 = port.parse().map_err(|_| "неверный порт")?;
    if host.is_empty() || method.is_empty() || password.is_empty() {
        return Err("в ссылке не хватает данных".into());
    }
    Ok(SsServer { host, port, method, password })
}

fn ss_local_config(srv: &SsServer, port: u16) -> Result<shadowsocks_service::config::Config, String> {
    let json = serde_json::json!({
        "server": srv.host,
        "server_port": srv.port,
        "password": srv.password,
        "method": srv.method,
        "local_address": "127.0.0.1",
        "local_port": port,
        "mode": "tcp_and_udp",
        "timeout": 300
    })
    .to_string();
    shadowsocks_service::config::Config::load_from_str(
        &json,
        shadowsocks_service::config::ConfigType::Local,
    )
    .map_err(|e| format!("конфигурация Shadowsocks: {e}"))
}

unsafe extern "C" fn on_traffic(st: *const TrafficStatus, _ctx: *mut std::ffi::c_void) {
    if let Some(st) = unsafe { st.as_ref() } {
        TX.store(st.tx, Ordering::Relaxed);
        RX.store(st.rx, Ordering::Relaxed);
    }
}

// ---------- журнал в памяти (его показывает приложение) ----------
static LOGS: Mutex<std::collections::VecDeque<String>> = Mutex::new(std::collections::VecDeque::new());
static START: std::sync::OnceLock<Instant> = std::sync::OnceLock::new();

pub fn push_log(line: String) {
    if let Ok(mut l) = LOGS.lock() {
        if l.len() >= 300 {
            l.pop_front();
        }
        l.push_back(line);
    }
}

struct MemLogger;
impl log::Log for MemLogger {
    fn enabled(&self, m: &log::Metadata) -> bool {
        m.level() <= log::Level::Info || m.target().starts_with("evermorevpn")
    }
    fn log(&self, r: &log::Record) {
        if !self.enabled(r.metadata()) {
            return;
        }
        let t = START.get_or_init(Instant::now).elapsed().as_secs_f32();
        let target = r.target().split("::").next().unwrap_or("");
        push_log(format!("{t:7.1} {:5} {target}: {}", r.level(), r.args()));
    }
    fn flush(&self) {}
}
static LOGGER: MemLogger = MemLogger;

fn init_logging() {
    START.get_or_init(Instant::now);
    if log::set_logger(&LOGGER).is_ok() {
        log::set_max_level(log::LevelFilter::Debug);
    }
}

// ---------- самопроверка: открыть страницу через локальный SOCKS ----------
static SELFTEST: std::sync::atomic::AtomicI64 = std::sync::atomic::AtomicI64::new(-1);

async fn socks_connect(host: &str, port: u16) -> Result<tokio::net::TcpStream, String> {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let local = socks();
    let mut s = tokio::net::TcpStream::connect(("127.0.0.1", local.port))
        .await
        .map_err(|e| format!("локальный SOCKS: {e}"))?;
    let method = if local.auth.is_some() { 2 } else { 0 };
    s.write_all(&[5, 1, method]).await.map_err(|e| e.to_string())?;
    let mut b2 = [0u8; 2];
    s.read_exact(&mut b2).await.map_err(|e| format!("SOCKS приветствие: {e}"))?;
    if b2[1] != method {
        return Err("SOCKS не принял способ входа".into());
    }
    if let Some((user, pass)) = &local.auth {
        let mut a = vec![1, user.len() as u8];
        a.extend_from_slice(user.as_bytes());
        a.push(pass.len() as u8);
        a.extend_from_slice(pass.as_bytes());
        s.write_all(&a).await.map_err(|e| e.to_string())?;
        s.read_exact(&mut b2).await.map_err(|e| format!("SOCKS вход: {e}"))?;
        if b2[1] != 0 {
            return Err("SOCKS: неверный пароль".into());
        }
    }
    let mut req = vec![5, 1, 0, 3, host.len() as u8];
    req.extend_from_slice(host.as_bytes());
    req.extend_from_slice(&port.to_be_bytes());
    s.write_all(&req).await.map_err(|e| e.to_string())?;
    let mut head = [0u8; 4];
    s.read_exact(&mut head).await.map_err(|e| format!("SOCKS ответ: {e}"))?;
    if head[1] != 0 {
        return Err(format!("SOCKS отказ, код {}", head[1]));
    }
    let skip = match head[3] {
        1 => 6,
        4 => 18,
        3 => {
            let mut l = [0u8; 1];
            s.read_exact(&mut l).await.map_err(|e| e.to_string())?;
            l[0] as usize + 2
        }
        _ => 0,
    };
    let mut tmp = vec![0u8; skip];
    s.read_exact(&mut tmp).await.map_err(|e| e.to_string())?;
    Ok(s)
}

/// Тест 1: маленький запрос. Возвращает мс — время ответа по уже открытому соединению.
/// Первый запрос включает установку соединения, поэтому задержку меряем вторым.
async fn selftest_once() -> Result<u64, String> {
    let mut s = socks_connect("www.gstatic.com", 80).await?;
    let first = probe(&mut s).await?;
    match tokio::time::timeout(Duration::from_secs(3), probe(&mut s)).await {
        Ok(Ok(ms)) => Ok(ms.min(first)),
        _ => Ok(first),
    }
}

async fn probe(s: &mut tokio::net::TcpStream) -> Result<u64, String> {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let t0 = Instant::now();
    s.write_all(b"GET /generate_204 HTTP/1.1\r\nHost: www.gstatic.com\r\nConnection: keep-alive\r\n\r\n")
        .await
        .map_err(|e| e.to_string())?;
    let mut buf = [0u8; 2048];
    let n = s.read(&mut buf).await.map_err(|e| format!("ответ сервера: {e}"))?;
    if n == 0 {
        return Err("сервер закрыл соединение (неверный ключ или сервер не пускает)".into());
    }
    let line = String::from_utf8_lossy(&buf[..n]).lines().next().unwrap_or("").to_string();
    if line.starts_with("HTTP/") {
        Ok(t0.elapsed().as_millis() as u64)
    } else {
        Err(format!("странный ответ: {line}"))
    }
}

/// Тест 2: большой первый пакет (как TLS ClientHello ~2 КБ).
async fn selftest_big_first() -> Result<u64, String> {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let t0 = Instant::now();
    let mut s = socks_connect("www.gstatic.com", 80).await?;
    let pad = "a".repeat(2200);
    let req = format!("GET /generate_204 HTTP/1.1\r\nHost: www.gstatic.com\r\nX-Pad: {pad}\r\nConnection: close\r\n\r\n");
    s.write_all(req.as_bytes()).await.map_err(|e| e.to_string())?;
    let mut buf = [0u8; 64];
    let n = s.read(&mut buf).await.map_err(|e| format!("ответ: {e}"))?;
    if n == 0 {
        return Err("соединение закрыто".into());
    }
    Ok(t0.elapsed().as_millis() as u64)
}

/// Тест 3: скачать 300 КБ. Возвращает сколько байт дошло.
async fn selftest_download() -> (usize, u64) {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    let t0 = Instant::now();
    let mut got = 0usize;
    let fut = async {
        let mut s = socks_connect("speed.cloudflare.com", 80).await?;
        s.write_all(b"GET /__down?bytes=300000 HTTP/1.1\r\nHost: speed.cloudflare.com\r\nConnection: close\r\n\r\n")
            .await
            .map_err(|e| e.to_string())?;
        let mut buf = vec![0u8; 16384];
        loop {
            let n = s.read(&mut buf).await.map_err(|e| e.to_string())?;
            if n == 0 {
                break;
            }
            got += n;
        }
        Ok::<(), String>(())
    };
    let _ = tokio::time::timeout(Duration::from_secs(15), fut).await;
    (got, t0.elapsed().as_millis() as u64)
}
fn start_inner(url: &str, tun_fd: i32, mtu: u16) -> Result<(), String> {
    // url пустой → внешний SOCKS (Xray) уже слушает порт из evm_set_socks
    let socks = socks();
    let srv = if url.is_empty() { None } else { Some(parse_ss_url(url)?) };
    let cfg = match &srv { Some(s) => Some(ss_local_config(s, socks.port)?), None => None };

    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .thread_name("evermore-vpn")
        .enable_all()
        .build()
        .map_err(|e| format!("tokio: {e}"))?;
    let token = CancellationToken::new();

    // 1) локальный SOCKS5 → Shadowsocks-2022 (встроенный движок)
    if let Some(cfg) = cfg {
        let t1 = token.clone();
        rt.spawn(async move {
            tokio::select! {
                r = shadowsocks_service::run_local(cfg) => {
                    if let Err(e) = r { set_error(format!("Shadowsocks: {e}")); }
                    RUNNING.store(false, Ordering::Relaxed);
                }
                _ = t1.cancelled() => {}
            }
        });
    }

    // ждём, пока поднимется локальный SOCKS
    let local: SocketAddr = ([127, 0, 0, 1], socks.port).into();
    let started = Instant::now();
    while TcpStream::connect_timeout(&local, Duration::from_millis(200)).is_err() {
        if started.elapsed() > Duration::from_secs(5) {
            token.cancel();
            rt.shutdown_timeout(Duration::from_secs(1));
            return Err("локальный SOCKS (движок) не запустился".into());
        }
        std::thread::sleep(Duration::from_millis(100));
    }

    // 2) TUN → SOCKS5 (весь трафик телефона)
    let auth = socks.auth.as_ref().map(|(u, p)| format!("{u}:{p}@")).unwrap_or_default();
    let proxy = ProxyParameters::try_from(format!("socks5://{auth}127.0.0.1:{}", socks.port).as_str())
        .map_err(|e| format!("tun2proxy proxy: {e}"))?;
    let mut args = Args::default();
    args.proxy(proxy)
        .tun_fd(Some(tun_fd))
        .close_fd_on_drop(true)
        .dns(ArgDns::Virtual)
        .ipv6_enabled(false)
        .verbosity(log::LevelFilter::Info);

    TX.store(0, Ordering::Relaxed);
    RX.store(0, Ordering::Relaxed);
    unsafe { tun2proxy::tun2proxy_set_traffic_status_callback(1, Some(on_traffic), std::ptr::null_mut()) };

    let t2 = token.clone();
    rt.spawn(async move {
        match tun2proxy::general_run_async(args, mtu, false, t2.clone()).await {
            Ok(_) => {}
            Err(e) => set_error(format!("tun2proxy: {e}")),
        }
        RUNNING.store(false, Ordering::Relaxed);
        t2.cancel();
    });

    SELFTEST.store(-1, Ordering::Relaxed);
    rt.spawn(async {
        // При старте телефон разом открывает десятки соединений, и первая
        // проверка может утонуть в этой толпе. Даём до трёх попыток.
        let mut ok = false;
        for attempt in 1..=6u32 {
            if attempt > 1 {
                tokio::time::sleep(Duration::from_secs(2)).await;
            }
            log::info!("Проверка {attempt}/6: открываю тестовую страницу через сервер…");
            match tokio::time::timeout(Duration::from_secs(8), selftest_once()).await {
                Ok(Ok(ms)) => {
                    log::info!("Проверка: сервер отвечает, {ms} мс");
                    SELFTEST.store(ms.max(1) as i64, Ordering::Relaxed);
                    ok = true;
                    break;
                }
                Ok(Err(e)) => log::warn!("Проверка {attempt}/6 не прошла: {e}"),
                Err(_) => log::warn!("Проверка {attempt}/6: нет ответа за 8 секунд"),
            }
        }
        if !ok {
            log::error!("Сервер не ответил на шесть проверок подряд");
            SELFTEST.store(0, Ordering::Relaxed);
        } else {
        tokio::time::sleep(Duration::from_secs(4)).await;
        match tokio::time::timeout(Duration::from_secs(10), selftest_big_first()).await {
            Ok(Ok(ms)) => log::info!("Тест «большой пакет»: OK, {ms} мс"),
            Ok(Err(e)) => log::error!("Тест «большой пакет»: ОШИБКА — {e}"),
            Err(_) => log::error!("Тест «большой пакет»: нет ответа за 10 с"),
        }
        let (got, ms) = selftest_download().await;
        log::info!("Тест «скачивание 300 КБ»: получено {} КБ за {} мс", got / 1024, ms);
        }
        // Дальше тихо перепроверяем раз в минуту, чтобы значок показывал
        // текущее состояние, а не результат первых секунд.
        loop {
            tokio::time::sleep(Duration::from_secs(60)).await;
            // Как и приложения, пробуем несколько раз: провайдер иногда
            // рвёт отдельные соединения, но со второй-третьей попытки всё идёт.
            let mut got = None;
            for i in 0..4 {
                if i > 0 {
                    tokio::time::sleep(Duration::from_secs(2)).await;
                }
                if let Ok(Ok(ms)) = tokio::time::timeout(Duration::from_secs(6), selftest_once()).await {
                    got = Some(ms);
                    break;
                }
            }
            match got {
                Some(ms) => SELFTEST.store(ms.max(1) as i64, Ordering::Relaxed),
                None => {
                    log::warn!("Плановая проверка: сервер не ответил 4 раза подряд");
                    SELFTEST.store(0, Ordering::Relaxed);
                }
            }
        }
    });

    match &srv {
        Some(srv) => log::info!("Движок: встроенный Shadowsocks · {}:{} · {}", srv.host, srv.port, srv.method),
        None => log::info!("Движок: Xray (как в Happ)"),
    }
    RUNNING.store(true, Ordering::Relaxed);
    *STATE.lock().map_err(|_| "lock")? = Some(State { rt, token });
    Ok(())
}

/// # Safety
/// `ss_url` — валидная C-строка.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn evm_start(ss_url: *const c_char, tun_fd: c_int, mtu: c_int) -> c_int {
    init_logging();
    if ss_url.is_null() {
        set_error("пустая ссылка");
        return -1;
    }
    if RUNNING.load(Ordering::Relaxed) {
        evm_stop();
    }
    let url = unsafe { CStr::from_ptr(ss_url) }.to_string_lossy().into_owned();
    let mtu = if mtu <= 0 { 1500 } else { mtu as u16 };
    match start_inner(&url, tun_fd, mtu) {
        Ok(()) => 0,
        Err(e) => {
            set_error(e);
            -2
        }
    }
}

/// Порт и пароль локального SOCKS для следующего запуска. Пустой логин — без пароля.
/// Логин и пароль — только латиница, цифры и дефис: они идут в адрес socks5://.
/// # Safety
/// `user` и `pass` — валидные C-строки.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn evm_set_socks(port: c_int, user: *const c_char, pass: *const c_char) {
    let text = |p: *const c_char| {
        if p.is_null() { String::new() } else { unsafe { CStr::from_ptr(p) }.to_string_lossy().into_owned() }
    };
    let (user, pass) = (text(user), text(pass));
    let auth = if user.is_empty() { None } else { Some((user, pass)) };
    *SOCKS.lock().unwrap_or_else(|e| e.into_inner()) = Socks { port: port as u16, auth };
}

/// Только перенаправление TUN → локальный SOCKS (его даёт Xray).
#[unsafe(no_mangle)]
pub extern "C" fn evm_start_tun(tun_fd: c_int, mtu: c_int) -> c_int {
    init_logging();
    if RUNNING.load(Ordering::Relaxed) {
        evm_stop();
    }
    let mtu = if mtu <= 0 { 1500 } else { mtu as u16 };
    match start_inner("", tun_fd, mtu) {
        Ok(()) => 0,
        Err(e) => {
            set_error(e);
            -2
        }
    }
}

/// Добавить строку в журнал (из Kotlin, например вывод Xray).
/// # Safety
/// `line` — валидная C-строка.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn evm_log(line: *const c_char) {
    if line.is_null() {
        return;
    }
    init_logging();
    let l = unsafe { CStr::from_ptr(line) }.to_string_lossy().into_owned();
    let t = START.get_or_init(Instant::now).elapsed().as_secs_f32();
    push_log(format!("{t:7.1} XRAY  {l}"));
}

#[unsafe(no_mangle)]
pub extern "C" fn evm_stop() {
    let st = STATE.lock().ok().and_then(|mut g| g.take());
    if let Some(st) = st {
        st.token.cancel();
        st.rt.shutdown_timeout(Duration::from_secs(2));
    }
    RUNNING.store(false, Ordering::Relaxed);
}

#[unsafe(no_mangle)]
pub extern "C" fn evm_is_running() -> c_int {
    RUNNING.load(Ordering::Relaxed) as c_int
}

#[unsafe(no_mangle)]
pub extern "C" fn evm_tx() -> i64 {
    TX.load(Ordering::Relaxed) as i64
}

#[unsafe(no_mangle)]
pub extern "C" fn evm_rx() -> i64 {
    RX.load(Ordering::Relaxed) as i64
}

#[unsafe(no_mangle)]
pub extern "C" fn evm_selftest() -> i64 {
    SELFTEST.load(Ordering::Relaxed)
}

/// Журнал (последние строки). Освобождать через evm_free_string.
#[unsafe(no_mangle)]
pub extern "C" fn evm_logs() -> *mut c_char {
    let s = LOGS
        .lock()
        .map(|l| l.iter().cloned().collect::<Vec<_>>().join("\n"))
        .unwrap_or_default();
    CString::new(s.replace('\0', " ")).unwrap_or_default().into_raw()
}

#[unsafe(no_mangle)]
pub extern "C" fn evm_last_error() -> *mut c_char {
    let s = LAST_ERROR.lock().map(|e| e.clone()).unwrap_or_default();
    CString::new(s).unwrap_or_default().into_raw()
}

/// # Safety
/// Указатель, полученный из evm_last_error.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn evm_free_string(p: *mut c_char) {
    if !p.is_null() {
        drop(unsafe { CString::from_raw(p) });
    }
}

/// # Safety
/// `ss_url` — валидная C-строка.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn evm_check_url(ss_url: *const c_char) -> c_int {
    if ss_url.is_null() {
        return -1;
    }
    let url = unsafe { CStr::from_ptr(ss_url) }.to_string_lossy().into_owned();
    match parse_ss_url(&url) {
        Ok(_) => 0,
        Err(e) => {
            set_error(e);
            -1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_2022_plain() {
        let s = parse_ss_url(
            "ss://2022-blake3-aes-128-gcm:fM2gIhFrStc5qQch%2BdM4MA%3D%3D@1.2.3.4:8388#Evermore%20VPN",
        )
        .unwrap();
        assert_eq!(s.method, "2022-blake3-aes-128-gcm");
        assert_eq!(s.password, "fM2gIhFrStc5qQch+dM4MA==");
        assert_eq!(s.host, "1.2.3.4");
        assert_eq!(s.port, 8388);
    }

    #[test]
    fn parse_b64_userinfo() {
        let ui = base64::engine::general_purpose::URL_SAFE_NO_PAD.encode("aes-256-gcm:pa:ss");
        let s = parse_ss_url(&format!("ss://{ui}@example.com:443/?plugin=x#n")).unwrap();
        assert_eq!(s.method, "aes-256-gcm");
        assert_eq!(s.password, "pa:ss");
        assert_eq!(s.host, "example.com");
    }

    #[test]
    fn config_builds() {
        let s = parse_ss_url(
            "ss://2022-blake3-aes-128-gcm:fM2gIhFrStc5qQch%2BdM4MA%3D%3D@1.2.3.4:8388",
        )
        .unwrap();
        ss_local_config(&s, 10808).unwrap();
    }

    /// Самопроверка входит в SOCKS с паролем. Внешний SOCKS передаётся через EVM_SOCKS=порт:логин:пароль.
    #[test]
    fn socks_with_password() {
        let Ok(v) = std::env::var("EVM_SOCKS") else { return };
        let p: Vec<&str> = v.split(':').collect();
        let c = |s: &str| CString::new(s).unwrap();
        let (u, w) = (c(p[1]), c(p[2]));
        unsafe { evm_set_socks(p[0].parse().unwrap(), u.as_ptr(), w.as_ptr()) };
        let rt = Runtime::new().unwrap();
        assert!(rt.block_on(selftest_once()).unwrap() < 8000);
        let bad = c("nope");
        unsafe { evm_set_socks(p[0].parse().unwrap(), u.as_ptr(), bad.as_ptr()) };
        assert!(rt.block_on(selftest_once()).is_err());
    }

    #[test]
    fn bad_urls() {
        assert!(parse_ss_url("vless://x").is_err());
        assert!(parse_ss_url("ss://abc").is_err());
    }
}
