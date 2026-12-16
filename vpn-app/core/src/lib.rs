//! Evermore VPN core: Shadowsocks-2022 клиент + перенаправление TUN-интерфейса
//! Android в него (через tun2proxy). Наружу — простой C ABI для JNA.
//!
//!   evm_start(ss_url, tun_fd, mtu) -> 0 | <0 ошибка
//!   evm_stop()
//!   evm_is_running() -> 1/0
//!   evm_tx() / evm_rx() -> байты, отправлено / получено
//!   evm_last_error() -> строка (освобождать evm_free_string)
//!   evm_check_url(ss_url) -> 0 если ссылка разбирается

use std::ffi::{CStr, CString, c_char, c_int};
use std::net::{SocketAddr, TcpStream};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::{Duration, Instant};

use base64::Engine;
use tokio::runtime::Runtime;
use tun2proxy::{ArgDns, Args, CancellationToken, ProxyParameters, TrafficStatus};

const LOCAL_SOCKS_PORT: u16 = 10808;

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

fn ss_local_config(srv: &SsServer) -> Result<shadowsocks_service::config::Config, String> {
    let json = serde_json::json!({
        "server": srv.host,
        "server_port": srv.port,
        "password": srv.password,
        "method": srv.method,
        "local_address": "127.0.0.1",
        "local_port": LOCAL_SOCKS_PORT,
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

fn init_logging() {
    #[cfg(target_os = "android")]
    android_logger::init_once(
        android_logger::Config::default()
            .with_tag("EvermoreVPN")
            .with_max_level(log::LevelFilter::Info),
    );
}

fn start_inner(url: &str, tun_fd: i32, mtu: u16) -> Result<(), String> {
    let srv = parse_ss_url(url)?;
    let cfg = ss_local_config(&srv)?;

    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .thread_name("evermore-vpn")
        .enable_all()
        .build()
        .map_err(|e| format!("tokio: {e}"))?;
    let token = CancellationToken::new();

    // 1) локальный SOCKS5 → Shadowsocks-2022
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

    // ждём, пока поднимется локальный SOCKS
    let local: SocketAddr = ([127, 0, 0, 1], LOCAL_SOCKS_PORT).into();
    let started = Instant::now();
    while TcpStream::connect_timeout(&local, Duration::from_millis(200)).is_err() {
        if started.elapsed() > Duration::from_secs(5) {
            token.cancel();
            rt.shutdown_timeout(Duration::from_secs(1));
            return Err("локальный Shadowsocks не запустился".into());
        }
        std::thread::sleep(Duration::from_millis(100));
    }

    // 2) TUN → SOCKS5 (весь трафик телефона)
    let proxy = ProxyParameters::try_from(format!("socks5://127.0.0.1:{LOCAL_SOCKS_PORT}").as_str())
        .map_err(|e| format!("tun2proxy proxy: {e}"))?;
    let mut args = Args::default();
    args.proxy(proxy)
        .tun_fd(Some(tun_fd))
        .close_fd_on_drop(true)
        .dns(ArgDns::Virtual)
        .ipv6_enabled(false)
        .verbosity(log::LevelFilter::Warn);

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
        ss_local_config(&s).unwrap();
    }

    #[test]
    fn bad_urls() {
        assert!(parse_ss_url("vless://x").is_err());
        assert!(parse_ss_url("ss://abc").is_err());
    }
}
