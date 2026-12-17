package com.amurcanov.tgwsproxy

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.core.content.FileProvider
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import com.amurcanov.tgwsproxy.ui.openUrlInBrowser
import java.net.HttpURLConnection
import java.net.URL

/** Скачивает APK новой версии и сразу открывает установщик — без браузера. */
object InAppUpdater {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    @Volatile private var busy = false

    fun start(context: Context, release: AppReleaseInfo) {
        val ctx = context.applicationContext
        val url = release.apkUrl
        if (url.isNullOrBlank()) { openUrlInBrowser(context, release.releaseUrl); return }
        if (Build.VERSION.SDK_INT >= 26 && !ctx.packageManager.canRequestPackageInstalls()) {
            Toast.makeText(ctx, "Разреши установку обновлений из этого приложения и нажми «Обновить» ещё раз", Toast.LENGTH_LONG).show()
            ctx.startActivity(
                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
            return
        }
        if (busy) return
        busy = true
        Toast.makeText(ctx, "Скачиваю ${release.versionTag}…", Toast.LENGTH_SHORT).show()
        scope.launch {
            val file = try { withContext(Dispatchers.IO) { download(ctx, url) } } catch (e: Exception) { null }
            busy = false
            if (file == null) {
                Toast.makeText(ctx, "Не удалось скачать — открываю страницу релиза", Toast.LENGTH_LONG).show()
                openUrlInBrowser(context, release.releaseUrl)
                return@launch
            }
            install(ctx, file)
        }
    }

    private fun download(ctx: Context, url: String): File {
        val dir = File(ctx.cacheDir, "updates").apply { mkdirs(); listFiles()?.forEach { it.delete() } }
        val out = File(dir, "EvermoreProxyTG-update.apk")
        var link = url
        repeat(5) {
            val c = URL(link).openConnection() as HttpURLConnection
            c.instanceFollowRedirects = false
            c.connectTimeout = 15_000; c.readTimeout = 30_000
            c.setRequestProperty("User-Agent", "EvermoreProxyTG")
            val code = c.responseCode
            if (code in 300..399) { link = c.getHeaderField("Location"); c.disconnect(); return@repeat }
            if (code != 200) error("HTTP $code")
            c.inputStream.use { inp -> out.outputStream().use { inp.copyTo(it) } }
            c.disconnect()
            return out
        }
        error("слишком много перенаправлений")
    }

    private fun install(ctx: Context, file: File) {
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", file)
        ctx.startActivity(
            Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        )
    }
}
