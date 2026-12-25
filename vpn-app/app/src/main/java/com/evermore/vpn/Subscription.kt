package com.evermore.vpn

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.net.InetAddress
import java.net.Proxy
import java.net.URL
import java.net.URLDecoder
import java.util.UUID
import javax.net.ssl.HttpsURLConnection

internal class ProfileDenied : Exception()
internal class ProfileExpired : Exception()

/** Адрес подписки и запасной адрес той же подписки на другом сервере. */
data class Source(val main: String, val backup: String?)

/** Подписка со списком серверов: то, что показывает экран «Серверы». */
data class Subscription(
    val source: Source? = null,
    val title: String = "Evermore VPN",
    val updated: Long = 0,
    /** секунды Unix, 0 — неизвестно */
    val expires: Long = 0,
    val used: Long = 0,
    val total: Long = 0,
    val everyHours: Int = 1,
    val servers: List<Server> = emptyList(),
    val selectedKey: String = "",
) {
    val selected: Server? get() = servers.firstOrNull { it.key == selectedKey } ?: servers.firstOrNull()
}

sealed interface Ping {
    data object Running : Ping
    data object None : Ping
    data class Ms(val v: Long) : Ping
}

object Servers {
    private const val FILE = "servers.json"
    private val subUrl = Regex("""https://[0-9A-Za-z.\-]+(?::\d{1,5})?/sub/[0-9a-f]{64}(?![0-9A-Za-z])""")
    /** Основной и запасной адреса Evermore: один и тот же ключ работает на обоих. */
    private val origins = listOf("https://83.141.64.134:9443", "https://147.45.40.57")

    val state = MutableStateFlow(Subscription())
    val pings = MutableStateFlow<Map<String, Ping>>(emptyMap())
    val loading = MutableStateFlow(false)
    private val lock = Mutex()
    private val pingLock = Mutex()
    @Volatile private var lastWorkingOrigin: String? = null
    @Volatile private var ready = false

    /** Прочитать сохранённый список. Вызывается из экрана, плитки и сервиса; повторный вызов ничего не делает. */
    @Synchronized
    fun init(c: Context) {
        if (ready) return
        state.value = read(c) ?: migrate(c)
        ready = true
    }

    fun selected(c: Context): Server? { init(c); return state.value.selected }

    fun select(c: Context, s: Server) {
        state.update { it.copy(selectedKey = s.key) }
        save(c)
    }

    // ---------- добавление и обновление ----------

    /** Найти в тексте ссылку подписки, в том числе в формате HAPP с fallback-url. */
    fun findSource(text: String): Source? {
        val main = subUrl.find(text)?.value ?: return null
        val token = main.substringAfter("/sub/")
        val given = Regex("""fallback-url=([^&\s]+)""").find(text)?.groupValues?.get(1)
            ?.let { runCatching { URLDecoder.decode(it, "UTF-8") }.getOrNull() }
            ?.takeIf { subUrl.matches(it) && it.endsWith("/sub/$token") && it != main }
        val known = origins.firstOrNull { main == "$it/sub/$token" }
            ?.let { o -> origins.first { it != o } + "/sub/$token" }
        // For Evermore, never send a token or device ID to a third origin from pasted text.
        return Source(main, known ?: given)
    }

    /** Добавить подписку или отдельные ссылки из буфера обмена. Возвращает число серверов. */
    suspend fun import(c: Context, text: String): Int = withContext(Dispatchers.IO) {
        init(c)
        val source = findSource(text)
        if (source != null) return@withContext load(c, source)
        val list = Profile.parseSubscription(text)
        if (list.isNotEmpty()) lock.withLock {
            put(c, Subscription(updated = System.currentTimeMillis(), servers = list, selectedKey = keep(list)))
        }
        list.size
    }

    /** Обновить подписку. false — обновлять нечего (серверы добавлены отдельными ссылками). */
    suspend fun refresh(c: Context): Boolean = withContext(Dispatchers.IO) {
        init(c)
        val src = state.value.source ?: return@withContext false
        load(c, src)
        true
    }

    fun stale(): Boolean = state.value.let {
        it.source != null && System.currentTimeMillis() - it.updated !in 0 until it.everyHours * 3_600_000L
    }

    private suspend fun load(c: Context, source: Source): Int = lock.withLock {
        loading.value = true
        try {
            val sub = fetch(c, source)
            put(c, sub.copy(source = source, updated = System.currentTimeMillis(), selectedKey = keep(sub.servers)))
            sub.servers.size
        } finally { loading.value = false }
    }

    /** Сохранить выбор после обновления: тот же сервер, иначе сервер с тем же именем, иначе первый. */
    private fun keep(list: List<Server>): String {
        val old = state.value.selected ?: return list.first().key
        return (list.firstOrNull { it.key == old.key } ?: list.firstOrNull { it.name == old.name }
            ?: list.firstOrNull { it.country.isNotEmpty() && it.country == old.country } ?: list.first()).key
    }

    private fun put(c: Context, s: Subscription) { state.value = s; pings.value = emptyMap(); save(c) }

    // ---------- загрузка ----------

    /** Reuse the working endpoint until the network stops reaching it.
     * Keep only the origin in memory and never retry explicit subscription denials.
     */
    internal fun directUrls(source: Source, preferred: String?): List<String> {
        val alternate = findSource(source.main)?.backup ?: source.backup?.takeIf {
            subUrl.matches(it) && it.substringAfter("/sub/") == source.main.substringAfter("/sub/")
        }
        val urls = listOfNotNull(source.main, alternate).distinct()
        return urls.sortedByDescending { it.substringBefore("/sub/") == preferred }
    }

    private fun fetch(c: Context, source: Source): Subscription {
        val id = installationId(c, source.main)
        val ways = buildList<Pair<String, Proxy?>> {
            directUrls(source, lastWorkingOrigin).forEach { add(it to null) }
            XrayEngine.proxy()?.let { add(source.main to it) }
        }
        var last: Exception? = null
        for ((url, proxy) in ways) try {
            // Полный список сервер отдаёт клиентам формата HAPP, старый формат — только один сервер.
            for (agent in listOf("Happ/3.0 (Evermore-VPN/${Updater.currentVersion(c)}; Android)", "Evermore-Android")) {
                val sub = request(url, proxy, id, agent)
                if (sub.servers.isNotEmpty()) {
                    if (proxy == null) lastWorkingOrigin = url.substringBefore("/sub/")
                    Core.log("Подписка: серверов ${sub.servers.size}" + when { proxy != null -> ", через VPN"; url != source.main -> ", запасной адрес"; else -> "" })
                    return sub
                }
            }
            last = IllegalStateException("в подписке нет серверов")
        } catch (e: ProfileDenied) { throw e
        } catch (e: ProfileExpired) { throw e
        } catch (e: Exception) {
            Core.log("Подписка: адрес не ответил (${e.javaClass.simpleName})")
            last = e
        }
        throw last ?: IllegalStateException()
    }

    private fun request(url: String, proxy: Proxy?, id: String, agent: String): Subscription {
        val conn = (if (proxy != null) URL(url).openConnection(proxy) else URL(url).openConnection()) as HttpsURLConnection
        try {
            conn.instanceFollowRedirects = false
            conn.useCaches = false
            conn.connectTimeout = 8000
            conn.readTimeout = 15000
            conn.setRequestProperty("X-HWID", id)
            conn.setRequestProperty("X-Device-OS", "Android")
            conn.setRequestProperty("User-Agent", agent)
            when (conn.responseCode) {
                403 -> throw ProfileDenied()
                404 -> throw ProfileExpired()
                200 -> Unit
                else -> error("код ${conn.responseCode}")
            }
            val body = ByteArrayOutputStream()
            conn.inputStream.use { input ->
                val buf = ByteArray(16384)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    body.write(buf, 0, n)
                    check(body.size() <= 4 shl 20) { "слишком большой ответ" }
                }
            }
            val info = conn.getHeaderField("Subscription-Userinfo").orEmpty().split(';')
                .mapNotNull { p -> p.split('=').takeIf { it.size == 2 }?.let { it[0].trim() to (it[1].trim().toLongOrNull() ?: 0L) } }.toMap()
            val title = conn.getHeaderField("Profile-Title").orEmpty()
                .let { if (it.startsWith("base64:")) Profile.decodeBase64(it.removePrefix("base64:")).orEmpty() else it }
            return Subscription(
                title = title.trim().ifBlank { "Evermore VPN" },
                expires = info["expire"] ?: 0, used = (info["upload"] ?: 0) + (info["download"] ?: 0), total = info["total"] ?: 0,
                everyHours = conn.getHeaderField("Profile-Update-Interval")?.trim()?.toIntOrNull()?.coerceIn(1, 168) ?: 1,
                servers = Profile.parseSubscription(body.toString("UTF-8")))
        } finally { conn.disconnect() }
    }

    /**
     * Номер этой установки. Для основного и запасного адреса он один:
     * иначе приложение заняло бы два места в лимите устройств.
     */
    @Synchronized
    private fun installationId(c: Context, url: String): String {
        val host = URL(if (origins.any { url.startsWith("$it/") }) origins[0] else url).host
        val prefs = c.getSharedPreferences("evermore_devices", Context.MODE_PRIVATE)
        prefs.getString(host, null)?.let { return it }
        val id = UUID.randomUUID().toString()
        check(prefs.edit().putString(host, id).commit())
        return id
    }

    // ---------- пинг ----------

    suspend fun pingAll(only: Server? = null) {
        if (!pingLock.tryLock()) return
        try {
            do {
                val snapshot = state.value.servers
                pingBatch(only?.let { listOf(it) } ?: snapshot, snapshot)
            } while (only == null && state.value.servers !== snapshot)
        } finally { pingLock.unlock() }
    }

    private suspend fun pingBatch(list: List<Server>, snapshot: List<Server>) = coroutineScope {
        pings.update { it + list.associate { s -> s.key to Ping.Running } }
        list.map { s ->
            async(Dispatchers.IO) {
                val ms = if (s.udp) icmpPing(s.host) else listOfNotNull(tcpPing(s.host, s.port), tcpPing(s.host, s.port)).minOrNull()
                if (state.value.servers !== snapshot) return@async
                pings.update { it + (s.key to (ms?.let { v -> Ping.Ms(v.coerceAtLeast(1)) } ?: Ping.None)) }
            }
        }.awaitAll()
        Unit
    }

    /** Для протоколов поверх UDP порт не проверить, поэтому меряем обычный ping до сервера. */
    private fun icmpPing(host: String): Long? = try {
        val a = InetAddress.getByName(host)
        (1..2).mapNotNull {
            val t = System.nanoTime()
            if (a.isReachable(2000)) (System.nanoTime() - t) / 1_000_000 else null
        }.minOrNull()
    } catch (_: Exception) { null }

    // ---------- хранение: только в памяти приложения, резервные копии выключены ----------

    @Synchronized
    private fun save(c: Context) {
        val s = state.value
        val o = JSONObject().put("title", s.title).put("updated", s.updated).put("expires", s.expires)
            .put("used", s.used).put("total", s.total).put("every", s.everyHours).put("selected", s.selectedKey)
            .put("servers", JSONArray(s.servers.map { it.raw }))
        s.source?.let { o.put("url", it.main).put("backup", it.backup ?: "") }
        val f = File(c.filesDir, FILE)
        val tmp = File(c.filesDir, "$FILE.tmp")
        tmp.writeText(o.toString())
        if (!tmp.renameTo(f)) f.writeText(o.toString())
    }

    private fun read(c: Context): Subscription? = try {
        val o = JSONObject(File(c.filesDir, FILE).readText())
        val raw = o.getJSONArray("servers")
        Subscription(
            source = o.optString("url").ifBlank { null }?.let { Source(it, o.optString("backup").ifBlank { null }) },
            title = o.optString("title"), updated = o.optLong("updated"), expires = o.optLong("expires"),
            used = o.optLong("used"), total = o.optLong("total"), everyHours = o.optInt("every", 1).coerceIn(1, 168),
            servers = (0 until raw.length()).mapNotNull { Profile.parse(raw.getString(it)) },
            selectedKey = o.optString("selected"))
    } catch (_: Exception) { null }

    /** До версии со списком хранилась одна ссылка: переносим её, чтобы VPN продолжил работать. */
    private fun migrate(c: Context): Subscription {
        val s = Profile.parse(Prefs.oldUrl(c)) ?: return Subscription()
        return Subscription(servers = listOf(s), selectedKey = s.key)
    }
}
