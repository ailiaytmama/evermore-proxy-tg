package com.evermore.vpn

import android.content.Context
import com.sun.jna.Library
import com.sun.jna.Native
import com.sun.jna.Pointer
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.net.InetSocketAddress
import java.net.Socket
import java.net.URLDecoder

/** Rust-движок (libevermorevpn.so): Shadowsocks-2022 + перенаправление TUN. */
interface CoreLib : Library {
    fun evm_start(url: String, tunFd: Int, mtu: Int): Int
    fun evm_stop()
    fun evm_is_running(): Int
    fun evm_tx(): Long
    fun evm_rx(): Long
    fun evm_last_error(): Pointer?
    fun evm_free_string(p: Pointer?)
    fun evm_check_url(url: String): Int
    fun evm_start_tun(tunFd: Int, mtu: Int): Int
    fun evm_log(line: String)
    fun evm_selftest(): Long
    fun evm_logs(): Pointer?
}

object Core {
    private val lib: CoreLib by lazy { Native.load("evermorevpn", CoreLib::class.java) }

    fun start(url: String, fd: Int, mtu: Int) = lib.evm_start(url, fd, mtu)
    fun startTun(fd: Int, mtu: Int) = lib.evm_start_tun(fd, mtu)
    fun log(line: String) = try { lib.evm_log(line) } catch (_: Throwable) {}
    fun stop() = lib.evm_stop()
    fun isRunning() = lib.evm_is_running() == 1
    fun tx() = lib.evm_tx()
    fun rx() = lib.evm_rx()
    fun checkUrl(url: String) = lib.evm_check_url(url) == 0
    /** -1 — ещё проверяется, 0 — сервер не ответил, >0 — мс */
    fun selftest() = lib.evm_selftest()
    fun logs(): String {
        val p = lib.evm_logs() ?: return ""
        return try { p.getString(0, "UTF-8") } finally { lib.evm_free_string(p) }
    }
    fun lastError(): String {
        val p = lib.evm_last_error() ?: return ""
        return try { p.getString(0, "UTF-8") } finally { lib.evm_free_string(p) }
    }
}

enum class VpnPhase { Off, Connecting, On, Error }

/** Общее состояние VPN для экрана, плитки и уведомления. */
object VpnState {
    val phase = MutableStateFlow(VpnPhase.Off)
    val since = MutableStateFlow(0L)
    val upSpeed = MutableStateFlow(0L)
    val downSpeed = MutableStateFlow(0L)
    val totalUp = MutableStateFlow(0L)
    val totalDown = MutableStateFlow(0L)
    val error = MutableStateFlow("")
    /** -1 проверяется, 0 не отвечает, >0 мс */
    val selftest = MutableStateFlow(-1L)
}

/** Ссылка на сервер хранится только на телефоне. */
object Prefs {
    private fun sp(c: Context) = c.getSharedPreferences("evermore", Context.MODE_PRIVATE)
    fun url(c: Context): String = sp(c).getString("ss_url", "") ?: ""
    /** Приложения, которые ходят в интернет напрямую, мимо VPN. */
    fun bypass(c: Context): Set<String> = sp(c).getStringSet("bypass", emptySet())?.toSet() ?: emptySet()
    fun setBypass(c: Context, v: Set<String>) = sp(c).edit().putStringSet("bypass", v.toSet()).apply()
    fun setUrl(c: Context, v: String) = sp(c).edit().putString("ss_url", v.trim()).apply()
    /** true — Xray (основной, умеет дробить пакеты), false — встроенный Shadowsocks */
    fun useXray(c: Context) = sp(c).getBoolean("xray3", true)
    fun setUseXray(c: Context, v: Boolean) = sp(c).edit().putBoolean("xray3", v).apply()
    fun advanced(c: Context) = sp(c).getBoolean("advanced", false)
    fun setAdvanced(c: Context, v: Boolean) = sp(c).edit().putBoolean("advanced", v).apply()
    fun frag(c: Context) = sp(c).getBoolean("frag", true)
    fun setFrag(c: Context, v: Boolean) = sp(c).edit().putBoolean("frag", v).apply()
    fun mux(c: Context) = sp(c).getBoolean("mux", false)
    fun setMux(c: Context, v: Boolean) = sp(c).edit().putBoolean("mux", v).apply()
}

data class ServerInfo(val name: String, val host: String, val port: Int, val method: String, val ws: Boolean = false)

fun parseServer(url: String): ServerInfo? {
    if (url.startsWith("vless://") || url.startsWith("vmess://")) return XrayEngine.parse(url)?.let {
        ServerInfo(url.substringAfter('#', "Evermore VPN").let { n -> URLDecoder.decode(n, "UTF-8") }.ifBlank { "Evermore VPN" },
            it.host, it.port, it.method, true)
    }
    if (!url.startsWith("ss://")) return null
    return try {
        val name = url.substringAfter('#', "Evermore VPN").let { URLDecoder.decode(it, "UTF-8") }
        val main = url.removePrefix("ss://").substringBefore('#').substringBefore('?').trimEnd('/')
        val hostPort = main.substringAfterLast('@')
        val user = URLDecoder.decode(main.substringBeforeLast('@'), "UTF-8")
        val method = if (user.contains(':')) user.substringBefore(':') else "shadowsocks"
        val host = hostPort.substringBeforeLast(':').trim('[', ']')
        val port = hostPort.substringAfterLast(':').toInt()
        ServerInfo(name.ifBlank { "Evermore VPN" }, host, port, method, url.substringBefore('#').contains("type=ws"))
    } catch (_: Exception) { null }
}

/** Пинг = время TCP-подключения к серверу (приложение само идёт мимо VPN). */
fun tcpPing(host: String, port: Int): Long? = try {
    val t = System.nanoTime()
    Socket().use { it.connect(InetSocketAddress(host, port), 3000) }
    (System.nanoTime() - t) / 1_000_000
} catch (_: Exception) { null }

fun formatBytes(b: Long): String = when {
    b < 1024 -> "$b Б"
    b < 1024 * 1024 -> "%.1f КБ".format(b / 1024.0)
    b < 1024L * 1024 * 1024 -> "%.1f МБ".format(b / 1024.0 / 1024)
    else -> "%.2f ГБ".format(b / 1024.0 / 1024 / 1024)
}

fun formatSpeed(bps: Long): String = formatBytes(bps) + "/с"
