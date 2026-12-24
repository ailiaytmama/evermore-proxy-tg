package com.evermore.vpn

import android.Manifest
import android.app.Activity
import android.content.ClipboardManager
import android.content.Context
import android.content.pm.PackageManager
import android.net.VpnService
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {

    private val vpnPermission = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        if (it.resultCode == Activity.RESULT_OK) EvermoreVpnService.connect(this)
        else VpnState.error.value = "Без разрешения VPN не запустится"
    }

    private val notifPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Servers.init(this)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.auto(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
        )
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) notifPermission.launch(Manifest.permission.POST_NOTIFICATIONS)

        setContent {
            val dark = isSystemInDarkTheme()
            Palette.dark = dark
            MaterialTheme(colorScheme = if (dark) darkColorScheme() else lightColorScheme()) {
                EvermoreApp(onToggle = { toggle() })
            }
        }
    }

    private fun toggle() {
        when (VpnState.phase.value) {
            VpnPhase.On, VpnPhase.Connecting -> EvermoreVpnService.disconnect(this)
            else -> {
                if (Servers.selected(this) == null) {
                    VpnState.error.value = "Сначала добавь подписку"
                    return
                }
                val intent = VpnService.prepare(this)
                if (intent != null) vpnPermission.launch(intent) else EvermoreVpnService.connect(this)
            }
        }
    }
}

private enum class Screen { Home, Servers, Settings, Bypass, Log }

@Composable
private fun EvermoreApp(onToggle: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val phase by VpnState.phase.collectAsState()
    val since by VpnState.since.collectAsState()
    val up by VpnState.upSpeed.collectAsState()
    val down by VpnState.downSpeed.collectAsState()
    val totalUp by VpnState.totalUp.collectAsState()
    val totalDown by VpnState.totalDown.collectAsState()
    val message by VpnState.error.collectAsState()
    val selftest by VpnState.selftest.collectAsState()
    val upd by Updater.state.collectAsState()
    val sub by Servers.state.collectAsState()
    val pings by Servers.pings.collectAsState()
    val version = remember { Updater.currentVersion(ctx) }

    var screen by rememberSaveable { mutableStateOf(Screen.Home) }
    var bypassFrom by rememberSaveable { mutableStateOf(Screen.Home) }
    var importing by remember { mutableStateOf(false) }
    var bypass by remember { mutableIntStateOf(Prefs.bypass(ctx).size) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val on = phase == VpnPhase.On
    val energy by animateFloatAsState(if (on) 1f else 0f, tween(900), label = "energy")

    fun open(s: Screen) { if (VpnState.phase.value != VpnPhase.Error) VpnState.error.value = ""; screen = s }

    /** Загрузить подписку и показать понятную причину, если не вышло. */
    fun subscription(work: suspend () -> String) {
        if (importing) return
        importing = true
        scope.launch {
            try {
                VpnState.error.value = work()
                Servers.pingAll()
            } catch (e: CancellationException) { throw e
            } catch (e: Exception) {
                VpnState.error.value = when (e) {
                    is ProfileDenied -> "Место для телефона занято или устройство отключено. Проверь /devices в боте и повтори."
                    is ProfileExpired -> "Подписка закончилась или ссылка устарела. Запроси /key в боте заново."
                    else -> "Не удалось загрузить подписку. Проверь интернет и повтори."
                }
            } finally { importing = false }
        }
    }
    fun paste() = subscription {
        val text = ctx.getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.coerceToText(ctx)?.toString().orEmpty()
        val n = Servers.import(ctx, text)
        if (n == 0) "В буфере нет ссылки подписки. Скопируй её из /key в боте." else "Добавлено серверов: $n"
    }
    fun pick(s: Server) {
        val changed = Servers.state.value.selected?.key != s.key
        Servers.select(ctx, s)
        VpnState.error.value = ""
        screen = Screen.Home
        if (changed && VpnState.phase.value in setOf(VpnPhase.On, VpnPhase.Connecting)) EvermoreVpnService.restart(ctx)
        else if (VpnState.phase.value == VpnPhase.Error) VpnState.phase.value = VpnPhase.Off
    }

    LaunchedEffect(Unit) { Updater.check(ctx, silent = true) }
    LaunchedEffect(on) { while (on) { now = System.currentTimeMillis(); delay(1000) } }
    // Пока приложение открыто, подписка обновляется сама по расписанию сервера.
    val life = LocalLifecycleOwner.current
    LaunchedEffect(life) {
        life.repeatOnLifecycle(Lifecycle.State.STARTED) {
            launch { Servers.pingAll() }
            while (true) {
                if (Servers.stale() && !importing) try {
                    Servers.refresh(ctx)
                    Servers.pingAll()
                } catch (e: CancellationException) { throw e } catch (_: Exception) {}
                delay(5 * 60_000)
            }
        }
    }

    BackHandler(screen != Screen.Home) { open(if (screen == Screen.Log) Screen.Settings else Screen.Home) }

    LiquidBackground(energy) {
        AnimatedContent(
            screen, label = "screen",
            transitionSpec = {
                val dir = if (targetState > initialState) 1 else -1
                (slideInHorizontally(tween(260)) { dir * it / 5 } + fadeIn(tween(220))) togetherWith
                    (slideOutHorizontally(tween(220)) { -dir * it / 5 } + fadeOut(tween(140)))
            }
        ) { s ->
            when (s) {
                Screen.Home -> HomeScreen(
                    HomeUi(
                        phase = phase, seconds = ((now - since) / 1000).coerceAtLeast(0), selftest = selftest, message = message,
                        server = sub.selected, ping = sub.selected?.let { pings[it.key] }, serverCount = sub.servers.size,
                        down = down, up = up, totalDown = totalDown, totalUp = totalUp, bypass = bypass, importing = importing,
                        updateReady = upd is Updater.UpdState.Available || upd is Updater.UpdState.Ready),
                    onToggle = onToggle, onServers = { open(Screen.Servers) }, onSettings = { open(Screen.Settings) },
                    onBypass = { bypassFrom = Screen.Home; open(Screen.Bypass) }, onPaste = { paste() })
                Screen.Servers -> ServersScreen(
                    message, onBack = { open(Screen.Home) }, onPick = { pick(it) },
                    onRefresh = { subscription { Servers.refresh(ctx); "" } },
                    onPing = { scope.launch { Servers.pingAll() } }, onPaste = { paste() })
                Screen.Settings -> SettingsScreen(
                    message, version, upd, bypass, onBack = { open(Screen.Home) }, onPaste = { paste() },
                    onBypass = { bypassFrom = Screen.Settings; open(Screen.Bypass) }, onLog = { open(Screen.Log) },
                    onCheck = { scope.launch { Updater.check(ctx) } },
                    onDownload = { rel -> scope.launch { Updater.download(ctx, rel) } }, onInstall = { Updater.install(ctx, it) })
                Screen.Log -> LogScreen { open(Screen.Settings) }
                Screen.Bypass -> BypassScreen { changed ->
                    bypass = Prefs.bypass(ctx).size
                    open(bypassFrom)
                    if (changed && VpnState.phase.value == VpnPhase.On) EvermoreVpnService.restart(ctx)
                }
            }
        }
    }
}
