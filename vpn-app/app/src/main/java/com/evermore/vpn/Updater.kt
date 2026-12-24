package com.evermore.vpn

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import org.json.JSONArray
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * Обновление внутри приложения: ищет на GitHub релиз с тегом vpn-v1.N,
 * скачивает APK и открывает установщик Android.
 */
object Updater {
    private const val API = "https://api.github.com/repos/ailiaytmama/evermore-proxy-tg/releases?per_page=100"

    data class Release(val version: String, val number: Int, val apkUrl: String, val notes: String)

    sealed interface UpdState {
        data object Idle : UpdState
        data object Checking : UpdState
        data object UpToDate : UpdState
        data class Available(val rel: Release) : UpdState
        data class Downloading(val rel: Release, val percent: Int) : UpdState
        data class Ready(val rel: Release, val file: File) : UpdState
        data class Failed(val msg: String) : UpdState
    }

    val state = MutableStateFlow<UpdState>(UpdState.Idle)

    fun currentVersion(ctx: Context): String =
        try { ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName ?: "1.0" } catch (_: Exception) { "1.0" }

    /** "1.7" → 7 */
    private fun number(v: String): Int = v.substringAfterLast('.').filter { it.isDigit() }.toIntOrNull() ?: 0

    private fun open(url: String): HttpURLConnection =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 15000; readTimeout = 30000
            setRequestProperty("User-Agent", "EvermoreVPN")
            setRequestProperty("Accept", "application/vnd.github+json")
            instanceFollowRedirects = true
        }

    suspend fun check(ctx: Context, silent: Boolean = false) = withContext(Dispatchers.IO) {
        if (state.value is UpdState.Downloading) return@withContext
        // Проверочная сборка — отдельное приложение, обновления основного ей не подходят.
        if (ctx.packageName.endsWith(".test")) { if (!silent) state.value = UpdState.UpToDate; return@withContext }
        if (!silent) state.value = UpdState.Checking
        try {
            val body = open(API).run {
                if (responseCode != 200) error("GitHub ответил $responseCode")
                inputStream.bufferedReader().use { it.readText() }
            }
            val arr = JSONArray(body)
            var best: Release? = null
            for (i in 0 until arr.length()) {
                val r = arr.getJSONObject(i)
                val tag = r.optString("tag_name")
                if (!tag.startsWith("vpn-v") || r.optBoolean("draft")) continue
                val assets = r.optJSONArray("assets") ?: continue
                var apk: String? = null
                for (j in 0 until assets.length()) {
                    val a = assets.getJSONObject(j)
                    if (a.optString("name").endsWith(".apk")) apk = a.optString("browser_download_url")
                }
                if (apk == null) continue
                val ver = tag.removePrefix("vpn-v")
                val rel = Release(ver, number(ver), apk, r.optString("body"))
                if (best == null || rel.number > best.number) best = rel
            }
            val cur = number(currentVersion(ctx))
            state.value = if (best != null && best.number > cur) UpdState.Available(best)
            else if (silent) UpdState.Idle else UpdState.UpToDate
        } catch (e: Exception) {
            state.value = if (silent) UpdState.Idle else UpdState.Failed(e.message ?: "нет связи с GitHub")
        }
    }

    suspend fun download(ctx: Context, rel: Release) = withContext(Dispatchers.IO) {
        try {
            state.value = UpdState.Downloading(rel, 0)
            val dir = File(ctx.cacheDir, "updates").apply { mkdirs() }
            dir.listFiles()?.forEach { it.delete() }
            val out = File(dir, "EvermoreVPN-${rel.version}.apk")
            val c = open(rel.apkUrl).apply { setRequestProperty("Accept", "application/octet-stream") }
            if (c.responseCode !in 200..299) error("загрузка: код ${c.responseCode}")
            val total = c.contentLengthLong
            c.inputStream.use { input ->
                out.outputStream().use { output ->
                    val buf = ByteArray(64 * 1024)
                    var done = 0L; var last = -1
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        output.write(buf, 0, n)
                        done += n
                        val p = if (total > 0) (done * 100 / total).toInt() else 0
                        if (p != last) { last = p; state.value = UpdState.Downloading(rel, p) }
                    }
                }
            }
            state.value = UpdState.Ready(rel, out)
        } catch (e: Exception) {
            state.value = UpdState.Failed(e.message ?: "не удалось скачать")
        }
    }

    /** Открыть установщик. Если нет разрешения «Установка из этого источника» — сначала настройки. */
    fun install(ctx: Context, file: File) {
        if (!ctx.packageManager.canRequestPackageInstalls()) {
            ctx.startActivity(
                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
            VpnState.error.value = "Разреши установку из этого приложения и нажми «Установить» ещё раз"
            return
        }
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", file)
        ctx.startActivity(
            Intent(Intent.ACTION_VIEW)
                .setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        )
    }
}
