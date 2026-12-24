package com.evermore.vpn

import android.content.Context
import java.io.File
import java.net.Authenticator
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.PasswordAuthentication
import java.net.Proxy
import java.net.ServerSocket
import java.net.Socket
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * Движок Xray (тот же, что внутри Happ): отдельный процесс из libxray.so.
 * Даёт локальный SOCKS на случайном порту с паролем — им пользуется только это приложение.
 */
object XrayEngine {
    @Volatile private var proc: Process? = null
    @Volatile var socks: Profile.Socks? = null
        private set

    fun newSocks() = Profile.Socks(
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { it.localPort },
        UUID.randomUUID().toString().take(8), UUID.randomUUID().toString())

    /** Локальный вход работающего движка, чтобы обновить подписку через сам VPN. */
    fun proxy(): Proxy? {
        val s = socks?.takeIf { isAlive() } ?: return null
        Authenticator.setDefault(object : Authenticator() {
            override fun getPasswordAuthentication(): PasswordAuthentication? =
                socks?.takeIf { requestingPort == it.port }?.let { PasswordAuthentication(it.user, it.pass.toCharArray()) }
        })
        return Proxy(Proxy.Type.SOCKS, InetSocketAddress("127.0.0.1", s.port))
    }

    /** Запустить Xray и дождаться, пока откроется SOCKS. Возвращает текст ошибки или null. */
    fun start(ctx: Context, server: Server, local: Profile.Socks, mux: Boolean, frag: Boolean, verbose: Boolean): String? {
        stop()
        val bin = File(ctx.applicationInfo.nativeLibraryDir, "libxray.so")
        if (!bin.exists()) return "В приложении нет движка Xray"
        val cfg = File(ctx.filesDir, "xray.json")
        try {
            cfg.writeText(Profile.config(server, local, mux, frag, verbose) { domain ->
                try { InetAddress.getAllByName(domain).let { a -> (a.firstOrNull { it.address.size == 4 } ?: a.first()).hostAddress } }
                catch (_: Exception) { null }
            }.toString())
        } catch (e: Exception) {
            return "Не удалось прочитать профиль сервера"
        }
        Core.log("Запускаю Xray → ${server.name} · ${server.label}")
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
        socks = local
        Thread {
            try { p.inputStream.bufferedReader().forEachLine { Core.log(it.take(300)) } } catch (_: Exception) {}
        }.apply { isDaemon = true }.start()

        val deadline = System.currentTimeMillis() + 8000
        while (System.currentTimeMillis() < deadline) {
            if (!p.isAlive) return "Движок не принял профиль этого сервера — подробности в журнале"
            try {
                Socket().use { it.connect(InetSocketAddress("127.0.0.1", local.port), 300) }
                return null
            } catch (_: Exception) { Thread.sleep(100) }
        }
        return "Движок не запустился за 8 секунд"
    }

    fun isAlive() = proc?.isAlive == true

    /** Останавливает процесс и ждёт, пока он действительно завершится. */
    fun stop() {
        val p = proc ?: return
        proc = null
        socks = null
        try {
            p.destroy()
            if (!p.waitFor(1500, TimeUnit.MILLISECONDS)) p.destroyForcibly()
        } catch (_: Exception) {}
    }
}
