// Evermore Proxy TG — серверная версия (тот же движок, что в приложении).
// Настройки берутся из переменных окружения (их пишет установщик в
// /etc/evermore/server.env):
//   EVERMORE_HOST       адрес для прослушивания (по умолчанию 0.0.0.0)
//   EVERMORE_PORT       порт (по умолчанию 443)
//   EVERMORE_SECRET     32 hex-символа, обязательный
//   EVERMORE_FAKETLS    домен маскировки FakeTLS (ee-ссылка); пусто — dd-ссылка
//   EVERMORE_DC_IPS     DC→IP для прямого WS, например 2:149.154.167.220,4:149.154.167.220
//   EVERMORE_WORKER     домены личного CF Worker через запятую (необязательно)
//   EVERMORE_CF         1/0 — общие CF-домены как запасной путь (по умолчанию 1)
//   EVERMORE_CACHE      папка кеша (по умолчанию /var/lib/evermore)
//   EVERMORE_POOL       размер WS-пула (по умолчанию 4)
//   EVERMORE_VERBOSE    1 — подробный лог

use std::ffi::{CStr, CString};
use std::time::Duration;

fn env(name: &str, default: &str) -> String {
    std::env::var(name)
        .ok()
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
        .unwrap_or_else(|| default.to_string())
}

fn c(s: &str) -> CString {
    CString::new(s).unwrap_or_default()
}

fn main() {
    let host = env("EVERMORE_HOST", "0.0.0.0");
    let port: i32 = env("EVERMORE_PORT", "443").parse().unwrap_or(443);
    let secret = env("EVERMORE_SECRET", "");
    let faketls = env("EVERMORE_FAKETLS", "");
    let dc_ips = env("EVERMORE_DC_IPS", "2:149.154.167.220,4:149.154.167.220");
    let worker = env("EVERMORE_WORKER", "");
    let cf = env("EVERMORE_CF", "1") != "0";
    let cache = env("EVERMORE_CACHE", "/var/lib/evermore");
    let pool: i32 = env("EVERMORE_POOL", "4").parse().unwrap_or(4);
    let verbose = env("EVERMORE_VERBOSE", "0") == "1";

    if secret.len() != 32 || hex::decode(&secret).is_err() {
        eprintln!("EVERMORE_SECRET должен быть 32 hex-символа");
        std::process::exit(2);
    }
    let _ = std::fs::create_dir_all(&cache);

    unsafe {
        tgwsproxy::SetPoolSize(pool);
        tgwsproxy::SetCfProxyCacheDir(c(&cache).as_ptr());
        tgwsproxy::SetCfProxyConfig(if cf { 1 } else { 0 }, 1, c("").as_ptr());
        tgwsproxy::SetCfWorkerDomains(c(&worker).as_ptr());
        tgwsproxy::SetFakeTlsDomain(c(&faketls).as_ptr());
        let rc = tgwsproxy::StartProxy(
            c(&host).as_ptr(),
            port,
            c(&dc_ips).as_ptr(),
            c(&secret).as_ptr(),
            if verbose { 1 } else { 0 },
        );
        if rc != 0 {
            eprintln!("Не удалось запустить прокси (код {}): порт {} занят?", rc, port);
            std::process::exit(1);
        }
        let p = tgwsproxy::GetSecretWithPrefix();
        if !p.is_null() {
            let full = CStr::from_ptr(p).to_string_lossy().into_owned();
            tgwsproxy::FreeString(p);
            eprintln!("Evermore Proxy TG server: слушаю {}:{} (секрет {}…)", host, port, &full[..6.min(full.len())]);
        }
    }

    // Раз в 10 минут пишем статистику; процесс живёт, пока его не остановит systemd.
    loop {
        std::thread::sleep(Duration::from_secs(600));
        let p = tgwsproxy::GetStats();
        if !p.is_null() {
            let s = unsafe { CStr::from_ptr(p) }.to_string_lossy().into_owned();
            unsafe { tgwsproxy::FreeString(p) };
            eprintln!("stats: {}", s);
        }
    }
}
