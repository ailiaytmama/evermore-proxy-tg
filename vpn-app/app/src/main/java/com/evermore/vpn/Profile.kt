package com.evermore.vpn

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.net.URLDecoder
import java.util.Base64

/**
 * Один сервер из подписки. [raw] — исходная запись: ссылка (vmess://, vless://, …)
 * или целый JSON-конфиг Xray, как его получает HAPP.
 */
data class Server(
    val name: String,
    /** Код страны для флага: "SE", "DE", "EU"… или пусто. */
    val country: String,
    /** Подпись под названием: «VLESS · gRPC · Reality». */
    val label: String,
    val host: String,
    val port: Int,
    /** Протокол поверх UDP: пинг через TCP для него невозможен. */
    val udp: Boolean,
    val raw: String,
) {
    val key: String get() = "$name|$label|$host:$port"
}

/** Разбор подписки и сборка конфига для движка. Без зависимостей от Android — проверяется обычными тестами. */
object Profile {

    // ------------------------------------------------------------------ подписка

    /**
     * Тело подписки: массив JSON-конфигов, один JSON-конфиг, список ссылок
     * или тот же список в base64. Непонятные строки пропускаются.
     */
    fun parseSubscription(body: String): List<Server> {
        val text = body.trim().removePrefix("\uFEFF")
        parseJson(text)?.let { return it }
        val plain = if (text.contains("://")) text else decodeBase64(text)?.trim() ?: return emptyList()
        parseJson(plain)?.let { return it }
        return unique(plain.lineSequence().map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") }
            .mapNotNull { parse(it) }.toList())
    }

    private fun parseJson(text: String): List<Server>? = try {
        when {
            text.startsWith("[") -> JSONArray(text).let { a ->
                unique((0 until a.length()).mapNotNull { i ->
                    when (val v = a.opt(i)) {
                        is JSONObject -> parse(v.toString())
                        is String -> parse(v.trim())
                        else -> null
                    }
                })
            }
            text.startsWith("{") -> listOfNotNull(parse(text))
            else -> null
        }
    } catch (_: JSONException) { null }

    /** Одинаковые названия получают номер, чтобы выбор сервера не путался. */
    private fun unique(list: List<Server>): List<Server> {
        val seen = HashSet<String>()
        return list.map { s ->
            var out = s; var n = 2
            while (!seen.add(out.key)) out = s.copy(name = "${s.name} (${n++})")
            out
        }
    }

    /** Одна запись → сервер, или null, если такой протокол движок не умеет. */
    fun parse(raw: String): Server? = try {
        if (raw.startsWith("{")) fromConfig(raw) else fromLink(raw)
    } catch (_: Exception) { null }

    private fun fromConfig(raw: String): Server? {
        val cfg = JSONObject(raw)
        val out = mainOutbound(cfg.optJSONArray("outbounds") ?: return null) ?: return null
        val (host, port) = endpoint(out) ?: return null
        val title = cfg.optString("remarks").ifBlank { out.optString("tag") }.ifBlank { host }
        return server(title, out, host, port, raw)
    }

    private fun fromLink(raw: String): Server? {
        val (title, out) = outbound(raw) ?: return null
        val (host, port) = endpoint(out) ?: return null
        return server(title.ifBlank { host }, out, host, port, raw)
    }

    private fun server(title: String, out: JSONObject, host: String, port: Int, raw: String): Server {
        val (name, country) = splitFlag(title)
        return Server(name, country, label(out), host, port, isUdp(out), raw)
    }

    private val SERVICE = setOf("freedom", "blackhole", "dns", "loopback")

    private fun mainOutbound(list: JSONArray): JSONObject? =
        (0 until list.length()).mapNotNull { list.optJSONObject(it) }
            .firstOrNull { it.optString("protocol").lowercase() !in SERVICE && endpoint(it) != null }

    /** Адрес сервера: у разных протоколов он лежит в разных местах. */
    private fun endpoint(out: JSONObject): Pair<String, Int>? {
        val s = out.optJSONObject("settings") ?: return null
        s.optJSONArray("peers")?.optJSONObject(0)?.optString("endpoint")?.takeIf { it.isNotBlank() }?.let { return hostPort(it) }
        val node = s.optJSONArray("vnext")?.optJSONObject(0) ?: s.optJSONArray("servers")?.optJSONObject(0) ?: s
        val host = node.optString("address")
        val port = node.optInt("port")
        return if (host.isBlank() || port !in 1..65535) null else host to port
    }

    private fun isUdp(out: JSONObject): Boolean {
        val net = out.optJSONObject("streamSettings")?.optString("network").orEmpty().lowercase()
        return out.optString("protocol").lowercase() in setOf("wireguard", "hysteria") || net in setOf("kcp", "mkcp", "hysteria")
    }

    private fun label(out: JSONObject): String {
        val proto = when (val p = out.optString("protocol").lowercase()) {
            "vmess" -> "VMess"; "vless" -> "VLESS"; "trojan" -> "Trojan"; "shadowsocks" -> "Shadowsocks"
            "wireguard" -> "WireGuard"; "hysteria" -> "Hysteria2"; "socks" -> "SOCKS"; "http" -> "HTTP"
            else -> p.uppercase()
        }
        if (proto == "WireGuard" || proto == "Hysteria2") return proto
        val stream = out.optJSONObject("streamSettings")
        val net = when (val n = stream?.optString("network").orEmpty().lowercase()) {
            "", "tcp", "raw" -> if (proto == "Shadowsocks") "" else "TCP"
            "ws", "websocket" -> "WS"; "grpc" -> "gRPC"; "xhttp", "splithttp" -> "XHTTP"
            "httpupgrade" -> "HTTPUpgrade"; "kcp", "mkcp" -> "mKCP"; else -> n.uppercase()
        }
        val sec = when (stream?.optString("security").orEmpty().lowercase()) { "tls" -> "TLS"; "reality" -> "Reality"; else -> "" }
        return listOf(proto, net, sec).filter { it.isNotEmpty() }.joinToString(" · ")
    }

    private val COUNTRIES = listOf(
        "SE" to listOf("швеци", "sweden"), "DE" to listOf("герман", "germany"),
        "NL" to listOf("нидерланд", "голланд", "netherlands"), "FI" to listOf("финлянд", "finland"),
        "FR" to listOf("франци", "france"), "PL" to listOf("польш", "poland"), "LV" to listOf("латви", "latvia"),
        "EE" to listOf("эстони", "estonia"), "LT" to listOf("литв", "lithuania"), "US" to listOf("сша", "usa", "united states"),
        "GB" to listOf("британ", "англи", "united kingdom"), "TR" to listOf("турци", "turkey"),
        "KZ" to listOf("казахстан", "kazakhstan"), "RU" to listOf("росси", "russia"), "EU" to listOf("европ", "europe"),
    )

    /** «🇸🇪 Швеция #1» → («Швеция #1», "SE"). Без флага страна угадывается по названию. */
    fun splitFlag(title: String): Pair<String, String> {
        val cp = title.trim().codePoints().toArray()
        val i = cp.indices.firstOrNull { it + 1 < cp.size && cp[it] in 0x1F1E6..0x1F1FF && cp[it + 1] in 0x1F1E6..0x1F1FF }
        if (i != null) {
            val code = "" + ('A' + (cp[i] - 0x1F1E6)) + ('A' + (cp[i + 1] - 0x1F1E6))
            val rest = cp.filterIndexed { n, _ -> n != i && n != i + 1 }.toIntArray()
            val name = String(rest, 0, rest.size).trim().trim('|', '-', '·', ' ').replace(Regex(" {2,}"), " ")
            return name.ifBlank { code } to code
        }
        val low = title.lowercase()
        return title.trim() to (COUNTRIES.firstOrNull { (_, w) -> w.any { it in low } }?.first ?: "")
    }

    // ------------------------------------------------------------------ ссылки → outbound

    private fun outbound(link: String): Pair<String, JSONObject>? = when (link.substringBefore("://").lowercase()) {
        "vmess" -> vmess(link)
        "vless" -> vless(link)
        "trojan" -> trojan(link)
        "ss" -> shadowsocks(link)
        "wireguard", "wg" -> wireguard(link)
        "hysteria2", "hy2" -> hysteria(link)
        else -> null
    }

    private class Link(val user: String, val host: String, val port: Int, val q: Map<String, String>, val name: String)

    private fun link(url: String): Link {
        val name = url.substringAfter('#', "").let(::dec)
        val main = url.substringAfter("://").substringBefore('#')
        val q = main.substringAfter('?', "").split('&').mapNotNull { kv ->
            kv.split('=', limit = 2).takeIf { it.size == 2 }?.let { it[0].lowercase() to dec(it[1]) }
        }.toMap()
        val auth = main.substringBefore('?').trimEnd('/')
        val (host, port) = hostPort(auth.substringAfterLast('@')) ?: error("адрес")
        return Link(auth.substringBeforeLast('@', ""), host, port, q, name)
    }

    private fun vmess(url: String): Pair<String, JSONObject> {
        val body = url.substringAfter("://").substringBefore('#')
        if (body.contains('@')) {
            val l = link(url)
            return l.name to vmessOut(l.host, l.port, l.user, "aes-128-gcm", stream(l.q, l.host))
        }
        val c = JSONObject(decodeBase64(body) ?: error("base64"))
        val q = mapOf(
            "type" to c.optString("net"), "security" to c.optString("tls"), "path" to c.optString("path"),
            "host" to c.optString("host"), "sni" to c.optString("sni"), "alpn" to c.optString("alpn"),
            "fp" to c.optString("fp"), "servicename" to c.optString("path"),
            "headertype" to c.optString("type"), "mode" to c.optString("type"),
        ).filterValues { it.isNotBlank() }
        val host = c.getString("add")
        val scy = c.optString("scy").ifBlank { "auto" }
        return c.optString("ps") to vmessOut(host, c.getInt("port"), c.getString("id"), if (scy == "auto") "aes-128-gcm" else scy, stream(q, host))
    }

    private fun vmessOut(host: String, port: Int, id: String, scy: String, stream: JSONObject) =
        out("vmess", vnext(host, port, obj("id" to id, "security" to scy)), stream)

    private fun vless(url: String): Pair<String, JSONObject> {
        val l = link(url)
        val user = obj("id" to dec(l.user), "encryption" to (l.q["encryption"] ?: "none"))
        l.q["flow"]?.takeIf { it.isNotBlank() }?.let { user.put("flow", it) }
        return l.name to out("vless", vnext(l.host, l.port, user), stream(l.q, l.host))
    }

    private fun trojan(url: String): Pair<String, JSONObject> {
        val l = link(url)
        val q = if (l.q["security"].isNullOrBlank()) l.q + ("security" to "tls") else l.q
        return l.name to out("trojan", servers(obj("address" to l.host, "port" to l.port, "password" to dec(l.user))), stream(q, l.host))
    }

    private fun shadowsocks(url: String): Pair<String, JSONObject> {
        val body = url.substringAfter("://").substringBefore('#')
        val full = if (body.contains('@')) url else "ss://" + (decodeBase64(body.substringBefore('?')) ?: error("base64")) + "#" + url.substringAfter('#', "")
        val l = link(full)
        val ui = dec(l.user).let { if (it.contains(':')) it else decodeBase64(it) ?: error("ключ") }
        return l.name to out("shadowsocks",
            servers(obj("address" to l.host, "port" to l.port, "method" to ui.substringBefore(':'), "password" to ui.substringAfter(':'))),
            stream(l.q, l.host))
    }

    private fun wireguard(url: String): Pair<String, JSONObject> {
        val l = link(url)
        val peer = obj("publicKey" to (l.q["publickey"] ?: error("ключ")), "endpoint" to join(l.host, l.port), "keepAlive" to 25)
        l.q["presharedkey"]?.takeIf { it.isNotBlank() }?.let { peer.put("preSharedKey", it) }
        val s = obj("secretKey" to dec(l.user), "peers" to JSONArray().put(peer))
        l.q["address"]?.split(',')?.map { it.trim() }?.filter { it.isNotEmpty() }?.let { s.put("address", JSONArray(it)) }
        l.q["mtu"]?.toIntOrNull()?.let { s.put("mtu", it) }
        l.q["reserved"]?.split(',')?.mapNotNull { it.trim().toIntOrNull() }?.takeIf { it.size == 3 }?.let { s.put("reserved", JSONArray(it)) }
        return l.name to obj("protocol" to "wireguard", "settings" to s)
    }

    private fun hysteria(url: String): Pair<String, JSONObject> {
        val l = link(url)
        val tls = obj("serverName" to (l.q["sni"]?.ifBlank { null } ?: l.host), "alpn" to JSONArray().put("h3"))
        l.q["pinsha256"]?.takeIf { it.isNotBlank() }?.let { tls.put("pinnedPeerCertSha256", it.replace(":", "")) }
        val st = obj("network" to "hysteria", "security" to "tls", "tlsSettings" to tls,
            "hysteriaSettings" to obj("version" to 2, "auth" to dec(l.user)))
        if (l.q["obfs"] == "salamander") st.put("finalmask", obj("udp" to JSONArray().put(
            obj("type" to "salamander", "settings" to obj("password" to l.q["obfs-password"].orEmpty())))))
        return l.name to out("hysteria", obj("version" to 2, "address" to l.host, "port" to l.port), st)
    }

    /** Транспорт и защита из параметров ссылки. */
    private fun stream(q: Map<String, String>, host: String): JSONObject {
        fun v(k: String) = q[k]?.takeIf { it.isNotBlank() }
        val net = when (val t = (v("type") ?: "tcp").lowercase()) { "raw" -> "tcp"; "splithttp" -> "xhttp"; "websocket" -> "ws"; else -> t }
        val s = JSONObject().put("network", net)
        when (net) {
            "ws" -> s.put("wsSettings", obj("path" to (v("path") ?: "/")).putIf("host", v("host")))
            "httpupgrade" -> s.put("httpupgradeSettings", obj("path" to (v("path") ?: "/")).putIf("host", v("host")))
            "grpc" -> s.put("grpcSettings", obj("serviceName" to (v("servicename") ?: ""), "multiMode" to (v("mode") == "multi")).putIf("authority", v("authority")))
            "xhttp" -> s.put("xhttpSettings", obj("path" to (v("path") ?: "/"), "mode" to (v("mode") ?: "auto")).putIf("host", v("host"))
                .also { x -> v("extra")?.let { e -> runCatching { x.put("extra", JSONObject(e)) } } })
            "tcp" -> if (v("headertype") == "http") s.put("tcpSettings", obj("header" to obj("type" to "http",
                "request" to obj("path" to JSONArray().put(v("path") ?: "/"), "headers" to obj("Host" to JSONArray().put(v("host") ?: host))))))
        }
        when (v("security")?.lowercase()) {
            "tls" -> s.put("security", "tls").put("tlsSettings",
                obj("serverName" to (v("sni") ?: v("host") ?: host), "fingerprint" to (v("fp") ?: "chrome"))
                    .also { t -> v("alpn")?.let { t.put("alpn", JSONArray(it.split(','))) } })
            "reality" -> s.put("security", "reality").put("realitySettings",
                obj("serverName" to (v("sni") ?: host), "fingerprint" to (v("fp") ?: "chrome"),
                    "publicKey" to (v("pbk") ?: ""), "shortId" to (v("sid") ?: ""), "spiderX" to (v("spx") ?: ""))
                    .putIf("mldsa65Verify", v("pqv")))
        }
        return s
    }

    // ------------------------------------------------------------------ конфиг для движка

    /** Локальный вход для движка: случайный порт и пароль, чтобы другие приложения не могли им пользоваться. */
    data class Socks(val port: Int, val user: String, val pass: String)

    private const val FRAG = "evermore-frag"

    /**
     * Готовый конфиг Xray. Из присланного JSON остаются серверы, маршруты и DNS,
     * а локальный вход, журнал и служебные порты — всегда свои.
     */
    fun config(server: Server, socks: Socks, mux: Boolean = false, frag: Boolean = true, verbose: Boolean = false, resolve: (String) -> String? = { null }): JSONObject {
        val src = if (server.raw.startsWith("{")) JSONObject(server.raw) else
            obj("outbounds" to JSONArray().put(outbound(server.raw)!!.second.put("tag", "proxy"))
                .put(obj("tag" to "direct", "protocol" to "freedom")))
        val outs = src.getJSONArray("outbounds")
        val cfg = JSONObject()
        for (k in listOf("routing", "dns", "policy", "observatory", "burstObservatory", "fakedns", "fakeDns"))
            src.opt(k)?.takeIf { it is JSONObject || it is JSONArray }?.let { cfg.put(k, it) }

        cleanGeo(cfg)
        val dns = cfg.optJSONObject("dns") ?: JSONObject().also { cfg.put("dns", it) }
        fixDns(dns)

        val main = mainOutbound(outs) ?: error("В профиле нет сервера")
        for (i in 0 until outs.length()) {
            val o = outs.optJSONObject(i) ?: continue
            val proto = o.optString("protocol").lowercase()
            if (proto == "wireguard") o.getJSONObject("settings").put("noKernelTun", true)
            val st = o.optJSONObject("streamSettings")
            st?.optJSONObject("tlsSettings")?.remove("allowInsecure") // в новых версиях Xray с ним не запускается
            st?.optJSONObject("sockopt")?.apply { remove("mark"); remove("interface"); remove("tproxy") } // нужны права root
            if (proto == "freedom") {
                val fs = o.optJSONObject("settings") ?: JSONObject().also { o.put("settings", it) }
                if (fs.optString("domainStrategy").let { it.isBlank() || it.equals("AsIs", true) }) fs.put("domainStrategy", "UseIP")
            } else endpoint(o)?.first?.takeIf { !isIp(it) }?.let { domain ->
                // У процесса движка на Android нет системного DNS — адрес узнаём заранее.
                resolve(domain)?.let { ip ->
                    val hosts = dns.optJSONObject("hosts") ?: JSONObject().also { dns.put("hosts", it) }
                    hosts.put(domain, ip)
                    val stream = o.optJSONObject("streamSettings") ?: JSONObject().also { o.put("streamSettings", it) }
                    val so = stream.optJSONObject("sockopt") ?: JSONObject().also { stream.put("sockopt", it) }
                    so.put("domainStrategy", "UseIP")
                }
            }
        }
        tune(main, outs, mux, frag)

        val old = src.optJSONArray("inbounds")?.let { a -> (0 until a.length()).mapNotNull { a.optJSONObject(it) } }.orEmpty()
        val was = old.firstOrNull { it.optString("protocol") == "socks" } ?: old.firstOrNull()
        val inbound = obj(
            "tag" to (was?.optString("tag")?.ifBlank { null } ?: "socks"), "listen" to "127.0.0.1", "port" to socks.port, "protocol" to "socks",
            "settings" to obj("udp" to true, "auth" to "password",
                "accounts" to JSONArray().put(obj("user" to socks.user, "pass" to socks.pass))))
        inbound.put("sniffing", was?.optJSONObject("sniffing") ?: obj("enabled" to false))
        return cfg.put("log", obj("loglevel" to if (verbose) "info" else "warning", "access" to "none"))
            .put("inbounds", JSONArray().put(inbound)).put("outbounds", outs)
    }

    /**
     * Незашифрованный снаружи VMess/WS провайдер рвёт на новых соединениях: помогает
     * дробление первых пакетов и mux. Reality, gRPC, TLS и WireGuard идут как прислал сервер.
     */
    private fun tune(main: JSONObject, outs: JSONArray, mux: Boolean, frag: Boolean) {
        val proto = main.optString("protocol").lowercase()
        val st = main.optJSONObject("streamSettings") ?: JSONObject()
        val open = st.optString("security").lowercase().let { it.isEmpty() || it == "none" }
        val ws = st.optString("network").lowercase() in setOf("ws", "websocket")
        val plain = open && ((proto == "vmess" || proto == "vless") && ws || proto == "shadowsocks")
        if (!plain) return
        // concurrency 1: готовое соединение с сервером переиспользуется, но не делится. Если пустить несколько
        // потоков в одно, видео на паузе останавливает их все. Движку для этого нужна xray-mux.patch.
        if (proto != "shadowsocks" || mux)
            main.put("mux", obj("enabled" to true, "concurrency" to 1, "xudpConcurrency" to 16, "xudpProxyUDP443" to "reject"))
        val so = st.optJSONObject("sockopt") ?: JSONObject().also { st.put("sockopt", it) }
        so.put("tcpNoDelay", true)
        // Shadowsocks-2022 обязан получить заголовок одним куском: с дроблением сервер рвёт соединение.
        val whole = proto == "shadowsocks" && main.toString().contains("\"2022-")
        if (frag && !whole && so.optString("dialerProxy").isBlank()) {
            so.put("dialerProxy", FRAG)
            // Режем только первый пакет, открытый HTTP-запрос. Дальше всё уже зашифровано, а дробление
            // второго и третьего пакетов добавляло к каждому новому соединению около 0,45 с.
            outs.put(obj("tag" to FRAG, "protocol" to "freedom",
                "settings" to obj("domainStrategy" to "UseIP", "fragment" to obj("packets" to "1-1", "length" to "10-40", "interval" to "3-8")),
                "streamSettings" to obj("sockopt" to obj("tcpNoDelay" to true))))
        }
        main.put("streamSettings", st)
    }

    private val PRIVATE = listOf("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
        "192.168.0.0/16", "224.0.0.0/3", "::1/128", "fc00::/7", "fe80::/10", "ff00::/8")

    /** Баз geoip/geosite в приложении нет, и с такими правилами движок не стартует: их убираем, локальные сети пишем явно. */
    private fun cleanGeo(cfg: JSONObject) {
        val routing = cfg.optJSONObject("routing") ?: return
        val rules = routing.optJSONArray("rules") ?: return
        val keep = JSONArray()
        for (i in 0 until rules.length()) {
            val r = rules.optJSONObject(i) ?: continue
            if (listOf("domain", "domains", "ip", "source", "sourceIP", "localIP").all { filterGeo(r, it) }) keep.put(r)
        }
        routing.put("rules", keep)
    }

    /** false — от условия ничего не осталось, и правило целиком нужно убрать. */
    private fun filterGeo(o: JSONObject, field: String): Boolean {
        val list = when (val v = o.opt(field)) {
            is JSONArray -> (0 until v.length()).map { v.optString(it) }
            is String -> v.split(',').map { it.trim() }
            else -> return true
        }
        if (list.isEmpty()) return true
        val out = list.flatMap {
            when {
                it == "geoip:private" -> PRIVATE
                it == "geosite:private" -> listOf("domain:local", "domain:lan", "full:localhost")
                Regex("^!?(geoip|geosite|ext|ext-ip|ext-domain|ext-site):.*").matches(it) -> emptyList()
                else -> listOf(it)
            }
        }
        o.put(field, JSONArray(out))
        return out.isNotEmpty()
    }

    private fun fixDns(dns: JSONObject) {
        val good = JSONArray()
        dns.optJSONArray("servers")?.let { a ->
            for (i in 0 until a.length()) when (val s = a.opt(i)) {
                is String -> if (s != "localhost") good.put(s)
                is JSONObject -> if (s.optString("address") != "localhost" &&
                    listOf("domains", "expectIPs", "expectedIPs", "unexpectedIPs").all { filterGeo(s, it) }) good.put(s)
            }
        }
        if (good.length() == 0) good.put("1.1.1.1").put("8.8.8.8")
        dns.put("servers", good)
        dns.optJSONObject("hosts")?.let { h -> h.keys().asSequence().toList().filter { it.startsWith("geosite:") || it.startsWith("ext") }.forEach { h.remove(it) } }
    }

    // ------------------------------------------------------------------ мелочи

    private fun isIp(h: String) = Regex("""\d{1,3}(\.\d{1,3}){3}""").matches(h) || h.contains(':')
    private fun join(h: String, p: Int) = if (h.contains(':')) "[$h]:$p" else "$h:$p"
    private fun hostPort(s: String): Pair<String, Int>? {
        val port = s.substringAfterLast(':').toIntOrNull()?.takeIf { it in 1..65535 } ?: return null
        val host = s.substringBeforeLast(':').trim('[', ']')
        return if (host.isBlank()) null else host to port
    }

    /** «+» в ключах и паролях — это плюс, а не пробел. */
    private fun dec(s: String): String = try { URLDecoder.decode(s.replace("+", "%2B"), "UTF-8") } catch (_: Exception) { s }

    fun decodeBase64(s: String): String? = try {
        val clean = s.filterNot { it.isWhitespace() }.trimEnd('=').replace('-', '+').replace('_', '/')
        String(Base64.getDecoder().decode(clean + "=".repeat((4 - clean.length % 4) % 4)), Charsets.UTF_8)
    } catch (_: IllegalArgumentException) { null }

    private fun obj(vararg p: Pair<String, Any?>) = JSONObject().apply { p.forEach { (k, v) -> put(k, v) } }
    private fun JSONObject.putIf(k: String, v: String?): JSONObject = apply { if (v != null) put(k, v) }
    private fun out(proto: String, settings: JSONObject, stream: JSONObject) = obj("protocol" to proto, "settings" to settings, "streamSettings" to stream)
    private fun vnext(host: String, port: Int, user: JSONObject) =
        obj("vnext" to JSONArray().put(obj("address" to host, "port" to port, "users" to JSONArray().put(user))))
    private fun servers(s: JSONObject) = obj("servers" to JSONArray().put(s))
}
