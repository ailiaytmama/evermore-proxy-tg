package com.evermore.vpn

import android.content.Context
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.InetSocketAddress
import java.net.Socket
import java.net.URLDecoder

/**
 * Движок Xray (тот же, что внутри Happ): запускается отдельным процессом
 * из libxray.so и даёт локальный SOCKS 127.0.0.1:10808 → Shadowsocks-2022.
 */
object XrayEngine {
    const val SOCKS_PORT = 10808
    @Volatile private var proc: Process? = null

    data class Ss(val host: String, val port: Int, val method: String, val password: String,
                  val ws: Boolean = false, val path: String = "/", val wsHost: String = "",
                  val vless: Boolean = false)

    fun parse(url: String): Ss? =
        if (url.trim().startsWith("vless://") || url.trim().startsWith("vmess://")) parseVless(url.trim()) else parseSs(url)

    /** vless://UUID@host:port?type=ws&path=…#имя */
    private fun parseVless(url: String): Ss? = try {
        val proto = url.substringBefore("://")
        val main = url.substringAfter("://").substringBefore('#')
        val id = main.substringBefore('@')
        val hostPort = main.substringAfter('@').substringBefore('?').trimEnd('/')
        val q = query(url)
        Ss(hostPort.substringBeforeLast(':').trim('[', ']'), hostPort.substringAfterLast(':').toInt(),
            proto, id, ws = q["type"] == "ws", path = q["path"] ?: "/", wsHost = q["host"] ?: "", vless = true)
    } catch (_: Exception) { null }

    private fun query(url: String): Map<String, String> =
        url.substringBefore('#').substringAfter('?', "").split('&')
            .mapNotNull { kv -> kv.split('=', limit = 2).takeIf { it.size == 2 }?.let { it[0] to URLDecoder.decode(it[1], "UTF-8") } }
            .toMap()

    private fun parseSs(url: String): Ss? = try {
        val main = url.trim().removePrefix("ss://").substringBefore('#').substringBefore('?').trimEnd('/')
        val (user, hostPort) = if (main.contains('@')) {
            main.substringBeforeLast('@') to main.substringAfterLast('@')
        } else {
            val dec = String(Base64.decode(main, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP))
            dec.substringBeforeLast('@') to dec.substringAfterLast('@')
        }
        val ui = URLDecoder.decode(user, "UTF-8")
        val (m, p) = if (ui.contains(':')) ui.substringBefore(':') to ui.substringAfter(':') else {
            val d = String(Base64.decode(ui, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP))
            d.substringBefore(':') to d.substringAfter(':')
        }
        val host = hostPort.substringBeforeLast(':').trim('[', ']')
        val port = hostPort.substringAfterLast(':').toInt()
        val q = query(url)
        Ss(host, port, m, p, ws = q["type"] == "ws", path = q["path"] ?: "/", wsHost = q["host"] ?: "")
    } catch (_: Exception) { null }

    private fun config(ss: Ss, mux: Boolean, frag: Boolean): String {
        val outbound = JSONObject().put("tag", "proxy")
        if (ss.vless) {
            // VMess сам шифрует трафик, поэтому Xray разрешает его без TLS.
            val user = if (ss.method == "vmess") JSONObject().put("id", ss.password).put("security", "aes-128-gcm")
                       else JSONObject().put("id", ss.password).put("encryption", "none")
            outbound.put("protocol", ss.method).put("settings", JSONObject().put("vnext", JSONArray().put(
                JSONObject().put("address", ss.host).put("port", ss.port).put("users", JSONArray().put(user)))))
        } else {
            outbound.put("protocol", "shadowsocks").put("settings", JSONObject().put("servers", JSONArray().put(
                JSONObject().put("address", ss.host).put("port", ss.port)
                    .put("method", ss.method).put("password", ss.password))))
        }
            .put("streamSettings", JSONObject().apply {
                if (ss.ws) {
                    // Маскировка: соединение начинается как обычный HTTP-запрос к сайту.
                    put("network", "ws")
                    put("wsSettings", JSONObject().put("path", ss.path).apply {
                        if (ss.wsHost.isNotBlank()) put("host", ss.wsHost)
                    })
                }
            }.put("sockopt", JSONObject().put("tcpNoDelay", true).apply {
                // Провайдер выбрасывает первый пакет Shadowsocks целиком (сервер видит
                // «failed to read complete handshake header»). Режем начало соединения
                // на мелкие кусочки с паузами — так DPI его не узнаёт.
                if (frag) put("dialerProxy", "frag")
            }))
        val fragOut = JSONObject().put("tag", "frag").put("protocol", "freedom")
            .put("settings", JSONObject().put("fragment", JSONObject()
                .put("packets", "1-3").put("length", "10-40").put("interval", "3-8")))
            .put("streamSettings", JSONObject().put("sockopt", JSONObject().put("tcpNoDelay", true)))
        // VLESS: всё идёт через несколько долгоживущих соединений (mux).
        // Провайдер рвёт именно новые соединения, а уже открытые живут долго.
        if (ss.vless) outbound.put("mux", JSONObject().put("enabled", true).put("concurrency", 16)
            .put("xudpConcurrency", 16).put("xudpProxyUDP443", "reject"))
        else if (mux) outbound.put("mux", JSONObject().put("enabled", true).put("concurrency", 8).put("xudpConcurrency", 8))
        return JSONObject()
            .put("log", JSONObject().put("loglevel", "info"))
            .put("inbounds", JSONArray().put(
                JSONObject().put("tag", "socks").put("listen", "127.0.0.1").put("port", SOCKS_PORT)
                    .put("protocol", "socks")
                    .put("settings", JSONObject().put("udp", true).put("auth", "noauth"))
                    .put("sniffing", JSONObject().put("enabled", false))
            ))
            .put("outbounds", JSONArray().put(outbound).put(fragOut).put(JSONObject().put("tag", "direct").put("protocol", "freedom")))
            .toString(2)
    }

    /** Запустить Xray и дождаться, пока откроется SOCKS. Возвращает текст ошибки или null. */
    fun isWs(url: String) = parse(url)?.let { it.ws || it.vless } == true

    fun start(ctx: Context, url: String, mux: Boolean, frag: Boolean): String? {
        stop()
        val ss = parse(url) ?: return "Не удалось разобрать ссылку"
        val bin = File(ctx.applicationInfo.nativeLibraryDir, "libxray.so")
        if (!bin.exists()) return "В приложении нет движка Xray"
        val cfg = File(ctx.filesDir, "xray.json").apply { writeText(config(ss, mux, frag)) }
        Core.log("Запускаю Xray → ${ss.host}:${ss.port} · ${ss.method}" + (if (ss.vless) " · mux" else "") + (if (ss.ws) " · WebSocket" else "") + (if (mux) " · mux" else "") + (if (frag) " · дробление" else ""))
        val p = try {
            ProcessBuilder(bin.absolutePath, "run", "-c", cfg.absolutePath)
                .directory(ctx.filesDir)
                .redirectErrorStream(true)
                .apply { environment()["XRAY_LOCATION_ASSET"] = ctx.filesDir.absolutePath }
                .start()
        } catch (e: Exception) {
            return "Xray не запустился: ${e.message}"
        }
        proc = p
        Thread {
            try {
                p.inputStream.bufferedReader().forEachLine { Core.log(it.take(300)) }
            } catch (_: Exception) {}
        }.apply { isDaemon = true }.start()

        val deadline = System.currentTimeMillis() + 6000
        while (System.currentTimeMillis() < deadline) {
            if (!p.isAlive) return "Xray завершился (код ${p.exitValue()}) — см. журнал"
            try {
                Socket().use { it.connect(InetSocketAddress("127.0.0.1", SOCKS_PORT), 300) }
                return null
            } catch (_: Exception) { Thread.sleep(150) }
        }
        return "Xray не открыл порт за 6 с"
    }

    fun isAlive() = proc?.isAlive == true

    fun stop() {
        proc?.let { try { it.destroy() } catch (_: Exception) {} }
        proc = null
    }
}
