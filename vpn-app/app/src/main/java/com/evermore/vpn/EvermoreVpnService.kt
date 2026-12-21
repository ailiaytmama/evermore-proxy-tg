package com.evermore.vpn

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.VpnService
import android.os.Build
import android.service.quicksettings.TileService
import android.content.ComponentName
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class EvermoreVpnService : VpnService() {

    companion object {
        const val ACTION_CONNECT = "com.evermore.vpn.CONNECT"
        const val ACTION_DISCONNECT = "com.evermore.vpn.DISCONNECT"
        private const val CHANNEL = "evermore_vpn"
        private const val NOTIF_ID = 7

        fun connect(c: Context) {
            val i = Intent(c, EvermoreVpnService::class.java).setAction(ACTION_CONNECT)
            if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i) else c.startService(i)
        }

        /** Переподключиться, чтобы применить новый список обхода. */
        fun restart(c: Context) {
            disconnect(c)
            android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({ connect(c) }, 1200)
        }

        fun disconnect(c: Context) {
            c.startService(Intent(c, EvermoreVpnService::class.java).setAction(ACTION_DISCONNECT))
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var statsJob: Job? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_DISCONNECT -> { stopVpn(); return START_NOT_STICKY }
            else -> startVpn()
        }
        return START_STICKY
    }

    private fun startVpn() {
        startForegroundCompat(buildNotification("Подключение…"))
        if (VpnState.phase.value == VpnPhase.On || VpnState.phase.value == VpnPhase.Connecting) return
        VpnState.phase.value = VpnPhase.Connecting
        VpnState.error.value = ""
        VpnState.selftest.value = -1
        scope.launch {
            val url = Prefs.url(this@EvermoreVpnService)
            if (url.isBlank()) { fail("Сначала вставь ссылку на сервер"); return@launch }
            try {
                val builder = Builder()
                    .setSession("Evermore VPN")
                    .setMtu(1500)
                    .addAddress("10.88.0.2", 30)
                    .addRoute("0.0.0.0", 0)
                    .addAddress("fd88::2", 126)
                    .addRoute("::", 0)
                    .addDnsServer("8.8.8.8")
                    .addDisallowedApplication(packageName)
                // Обход VPN: выбранные приложения идут напрямую.
                var skipped = 0
                for (pkg in Prefs.bypass(this@EvermoreVpnService)) {
                    try { builder.addDisallowedApplication(pkg); skipped++ } catch (_: Exception) {}
                }
                if (skipped > 0) Core.log("Обход VPN: $skipped прил. напрямую")
                if (Build.VERSION.SDK_INT >= 29) builder.setMetered(false)
                val pfd = builder.establish() ?: run { fail("Нет разрешения на VPN"); return@launch }
                xray = Prefs.useXray(this@EvermoreVpnService) || XrayEngine.isWs(url)
                if (xray) {
                    val err = XrayEngine.start(this@EvermoreVpnService, url, Prefs.mux(this@EvermoreVpnService), Prefs.frag(this@EvermoreVpnService))
                    if (err != null) { pfd.close(); fail(err); return@launch }
                }
                val fd = pfd.detachFd()
                val rc = if (xray) Core.startTun(fd, 1500) else Core.start(url, fd, 1500)
                if (rc != 0) { fail(Core.lastError().ifBlank { "Не удалось запустить (код $rc)" }); return@launch }
                VpnState.since.value = System.currentTimeMillis()
                VpnState.phase.value = VpnPhase.On
                updateNotification("Подключено")
                requestTileUpdate()
                startStats()
            } catch (e: Exception) {
                fail(e.message ?: "Ошибка")
            }
        }
    }

    @Volatile private var xray = false

    private fun startStats() {
        statsJob?.cancel()
        statsJob = scope.launch {
            var lastTx = 0L; var lastRx = 0L
            while (isActive) {
                delay(1000)
                if (!Core.isRunning() || (xray && !XrayEngine.isAlive())) {
                    fail(Core.lastError().ifBlank { "Соединение прервано" })
                    break
                }
                val tx = Core.tx(); val rx = Core.rx()
                VpnState.upSpeed.value = (tx - lastTx).coerceAtLeast(0)
                VpnState.downSpeed.value = (rx - lastRx).coerceAtLeast(0)
                VpnState.totalUp.value = tx; VpnState.totalDown.value = rx
                VpnState.selftest.value = Core.selftest()
                lastTx = tx; lastRx = rx
            }
        }
    }

    private fun fail(msg: String) {
        VpnState.error.value = msg
        stopVpn(error = true)
    }

    private fun stopVpn(error: Boolean = false) {
        statsJob?.cancel()
        try { Core.stop() } catch (_: Throwable) {}
        XrayEngine.stop()
        VpnState.phase.value = if (error) VpnPhase.Error else VpnPhase.Off
        VpnState.upSpeed.value = 0; VpnState.downSpeed.value = 0
        requestTileUpdate()
        if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE) else @Suppress("DEPRECATION") stopForeground(true)
        stopSelf()
    }

    override fun onRevoke() { stopVpn() }

    override fun onDestroy() {
        if (VpnState.phase.value == VpnPhase.On || VpnState.phase.value == VpnPhase.Connecting) {
            try { Core.stop() } catch (_: Throwable) {}
            XrayEngine.stop()
            VpnState.phase.value = VpnPhase.Off
        }
        scope.coroutineContext[Job]?.cancel()
        super.onDestroy()
    }

    private fun requestTileUpdate() {
        try { TileService.requestListeningState(this, ComponentName(this, VpnTileService::class.java)) } catch (_: Exception) {}
    }

    // ---------- уведомление ----------
    private fun buildNotification(text: String): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26 && nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(NotificationChannel(CHANNEL, "Evermore VPN", NotificationManager.IMPORTANCE_LOW))
        }
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val stop = PendingIntent.getService(this, 1,
            Intent(this, EvermoreVpnService::class.java).setAction(ACTION_DISCONNECT),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_vpn)
            .setContentTitle("Evermore VPN")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(null, "Отключить", stop).build())
            .build()
    }

    private fun updateNotification(text: String) {
        getSystemService(NotificationManager::class.java).notify(NOTIF_ID, buildNotification(text))
    }

    private fun startForegroundCompat(n: Notification) {
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTIF_ID, n)
        }
    }
}
