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
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.concurrent.atomic.AtomicInteger

class EvermoreVpnService : VpnService() {

    companion object {
        const val ACTION_CONNECT = "com.evermore.vpn.CONNECT"
        const val ACTION_DISCONNECT = "com.evermore.vpn.DISCONNECT"
        const val ACTION_RESTART = "com.evermore.vpn.RESTART"
        private const val CHANNEL = "evermore_vpn"
        private const val NOTIF_ID = 7

        fun connect(c: Context) {
            c.startForegroundService(Intent(c, EvermoreVpnService::class.java).setAction(ACTION_CONNECT))
        }

        /** Переподключиться: сменился сервер или список обхода. Трафик в это время ждёт, а не идёт мимо VPN. */
        fun restart(c: Context) {
            c.startForegroundService(Intent(c, EvermoreVpnService::class.java).setAction(ACTION_RESTART))
        }

        fun disconnect(c: Context) {
            c.startService(Intent(c, EvermoreVpnService::class.java).setAction(ACTION_DISCONNECT))
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var statsJob: Job? = null

    /** Запуск и остановка движка идут строго по очереди. */
    private val lock = Mutex()
    /** Номер последней команды: устаревшая команда замечает, что её отменили, и ничего не меняет. */
    private val turn = AtomicInteger()

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_DISCONNECT -> { stopVpn(); return START_NOT_STICKY }
            ACTION_RESTART -> startVpn(force = true)
            else -> startVpn(force = false)
        }
        return START_STICKY
    }

    private fun startVpn(force: Boolean) {
        startForegroundCompat(buildNotification("Подключение…"))
        val phase = VpnState.phase.value
        if (!force && (phase == VpnPhase.On || phase == VpnPhase.Connecting)) {
            if (phase == VpnPhase.On) updateNotification(connectedText())
            return
        }
        val my = turn.incrementAndGet()
        VpnState.phase.value = VpnPhase.Connecting
        VpnState.error.value = ""
        VpnState.selftest.value = -1
        requestTileUpdate()
        scope.launch {
            lock.withLock {
                if (turn.get() != my) return@withLock
                val err = try { connectNow() } catch (e: Exception) { e.message ?: "Ошибка" }
                if (turn.get() != my) { stopEngine(); return@withLock }
                if (err != null) {
                    stopEngine()
                    VpnState.error.value = err
                    finish(VpnPhase.Error)
                    return@withLock
                }
                VpnState.since.value = System.currentTimeMillis()
                VpnState.phase.value = VpnPhase.On
                updateNotification(connectedText())
                requestTileUpdate()
                startStats(my)
            }
        }
    }

    private fun connectedText() = "Подключено" + (VpnState.server.value.ifBlank { null }?.let { " · $it" } ?: "")

    /** Возвращает текст ошибки или null. */
    private fun connectNow(): String? {
        val server = Servers.selected(this) ?: return "Сначала добавь подписку"
        // Адрес IPv6 не добавляем намеренно: Android тогда сам блокирует IPv6, мимо VPN он не уходит,
        // а приложения сразу идут по IPv4. Раньше они ждали ответа IPv6 по 1–2 секунды: у серверов его нет.
        val builder = Builder()
            .setSession("Evermore VPN")
            .setMtu(1500)
            .addAddress("10.88.0.2", 30)
            .addRoute("0.0.0.0", 0)
            .addDnsServer("8.8.8.8")
            .addDisallowedApplication(packageName)
        // Обход VPN: выбранные приложения идут напрямую.
        var skipped = 0
        for (pkg in Prefs.bypass(this)) {
            try { builder.addDisallowedApplication(pkg); skipped++ } catch (_: Exception) {}
        }
        if (skipped > 0) Core.log("Обход VPN: $skipped прил. напрямую")
        if (Build.VERSION.SDK_INT >= 29) builder.setMetered(false)
        // Новый туннель создаём до остановки старого движка: при смене сервера трафик не утекает мимо VPN.
        val pfd = builder.establish() ?: return "Нет разрешения на VPN"
        stopEngine()
        val socks = XrayEngine.newSocks()
        val xray = Prefs.useXray(this) || !server.raw.startsWith("ss://")
        Core.setSocks(socks, auth = xray)
        if (xray) XrayEngine.start(this, server, socks, Prefs.mux(this), Prefs.frag(this), Prefs.verbose(this))?.let { pfd.close(); return it }
        usesXray = xray
        val fd = pfd.detachFd()
        val rc = if (xray) Core.startTun(fd, 1500) else Core.start(server.raw, fd, 1500)
        if (rc != 0) return Core.lastError().ifBlank { "Не удалось запустить (код $rc)" }
        VpnState.server.value = server.name
        return null
    }

    @Volatile private var usesXray = false

    private fun startStats(my: Int) {
        statsJob?.cancel()
        statsJob = scope.launch {
            var lastTx = 0L; var lastRx = 0L
            while (isActive) {
                delay(1000)
                if (turn.get() != my) break
                if (!Core.isRunning() || (usesXray && !XrayEngine.isAlive())) {
                    if (!turn.compareAndSet(my, my + 1)) break
                    lock.withLock {
                        stopEngine()
                        if (turn.get() == my + 1) {
                            VpnState.error.value = Core.lastError().ifBlank { "Соединение прервано" }
                            finish(VpnPhase.Error)
                        }
                    }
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

    private fun stopEngine() {
        try { Core.stop() } catch (_: Throwable) {}
        XrayEngine.stop()
    }

    private fun finish(phase: VpnPhase) {
        VpnState.phase.value = phase
        VpnState.upSpeed.value = 0; VpnState.downSpeed.value = 0
        VpnState.server.value = ""
        requestTileUpdate()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun stopVpn() {
        val my = turn.incrementAndGet()
        statsJob?.cancel()
        VpnState.phase.value = VpnPhase.Off
        VpnState.upSpeed.value = 0; VpnState.downSpeed.value = 0
        requestTileUpdate()
        scope.launch {
            lock.withLock {
                stopEngine()
                if (turn.get() == my) finish(VpnPhase.Off)
            }
        }
    }

    override fun onRevoke() { stopVpn() }

    override fun onDestroy() {
        turn.incrementAndGet()
        scope.coroutineContext[Job]?.cancel()
        if (VpnState.phase.value == VpnPhase.On || VpnState.phase.value == VpnPhase.Connecting) {
            stopEngine()
            VpnState.phase.value = VpnPhase.Off
        }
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
