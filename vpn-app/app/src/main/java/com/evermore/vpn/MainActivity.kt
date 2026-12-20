package com.evermore.vpn

import android.Manifest
import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.pm.PackageManager
import android.net.VpnService
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.ContentPaste
import androidx.compose.material.icons.rounded.NetworkPing
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Public
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Shield
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material.icons.rounded.SystemUpdate
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.lightColorScheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.rounded.AltRoute
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.animation.core.LinearEasing
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.draw.clip
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {

    private val vpnPermission = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        if (it.resultCode == Activity.RESULT_OK) EvermoreVpnService.connect(this)
        else VpnState.error.value = "Без разрешения VPN не запустится"
    }

    private val notifPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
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
                EvermoreScreen(onToggle = { toggle() })
            }
        }
    }

    private fun toggle() {
        when (VpnState.phase.value) {
            VpnPhase.On, VpnPhase.Connecting -> EvermoreVpnService.disconnect(this)
            else -> {
                if (Prefs.url(this).isBlank()) {
                    VpnState.error.value = "Сначала вставь ссылку на сервер"
                    return
                }
                val intent = VpnService.prepare(this)
                if (intent != null) vpnPermission.launch(intent) else EvermoreVpnService.connect(this)
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun EvermoreScreen(onToggle: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val phase by VpnState.phase.collectAsState()
    val since by VpnState.since.collectAsState()
    val up by VpnState.upSpeed.collectAsState()
    val down by VpnState.downSpeed.collectAsState()
    val totalUp by VpnState.totalUp.collectAsState()
    val totalDown by VpnState.totalDown.collectAsState()
    val error by VpnState.error.collectAsState()
    val selftest by VpnState.selftest.collectAsState()
    val upd by Updater.state.collectAsState()
    val appVersion = remember { Updater.currentVersion(ctx) }
    LaunchedEffect(Unit) { Updater.check(ctx, silent = true) }

    var url by remember { mutableStateOf(Prefs.url(ctx)) }
    var importing by remember { mutableStateOf(false) }
    fun importProfile() {
        if (importing) return
        importing = true
        scope.launch {
            try {
                pasteUrl(ctx)?.let { url = it }
            } finally {
                importing = false
            }
        }
    }
    val server = remember(url) { parseServer(url) }
    var ping by remember { mutableStateOf<Long?>(null) }
    var pinging by remember { mutableStateOf(false) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var showLog by remember { mutableStateOf(false) }
    var showBypass by remember { mutableStateOf(false) }
    var bypassCount by remember { mutableIntStateOf(Prefs.bypass(ctx).size) }
    var advanced by remember { mutableStateOf(Prefs.advanced(ctx)) }
    var useXray by remember { mutableStateOf(Prefs.useXray(ctx)) }
    var mux by remember { mutableStateOf(Prefs.mux(ctx)) }
    var frag by remember { mutableStateOf(Prefs.frag(ctx)) }
    var logText by remember { mutableStateOf("") }

    val on = phase == VpnPhase.On
    val energy by animateFloatAsState(if (on) 1f else 0f, tween(900), label = "energy")

    LaunchedEffect(on) { while (on) { now = System.currentTimeMillis(); delay(1000) } }
    LaunchedEffect(showLog) {
        while (showLog) { logText = withContext(Dispatchers.IO) { Core.logs() }; delay(1500) }
    }

    fun doPing() {
        val s = server ?: return
        pinging = true
        scope.launch {
            ping = withContext(Dispatchers.IO) { tcpPing(s.host, s.port) }
            pinging = false
        }
    }
    LaunchedEffect(server) { doPing() }

    if (showBypass) {
        BypassScreen { changed ->
            showBypass = false
            bypassCount = Prefs.bypass(ctx).size
            if (changed && VpnState.phase.value == VpnPhase.On) {
                VpnState.error.value = "Применяю обход VPN — переподключаюсь"
                EvermoreVpnService.restart(ctx)
            }
        }
        return
    }

    LiquidBackground(energy) {
        Column(
            Modifier
                .fillMaxSize()
                .systemBarsPadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 12.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Column(Modifier.widthIn(max = 520.dp).fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {

                // ---------- шапка ----------
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    // Долгое нажатие на волка открывает/прячет настройки движка.
                    Glass(
                        Modifier.size(56.dp).clip(CircleShape).combinedClickable(
                            onClick = {},
                            onLongClick = {
                                advanced = !advanced; Prefs.setAdvanced(ctx, advanced)
                                VpnState.error.value = if (advanced) "Настройки движка открыты" else "Настройки движка скрыты"
                            }
                        ),
                        CircleShape, elevation = 6.dp
                    ) {
                        // Та же иконка, что на рабочем столе: тёмный фон + пиксельная «E» со щитом.
                        Box(Modifier.align(Alignment.Center).size(52.dp).clip(CircleShape), contentAlignment = Alignment.Center) {
                            Image(painterResource(R.drawable.ic_launcher_bg), null, Modifier.requiredSize(80.dp))
                            Image(painterResource(R.drawable.ic_launcher_fg), null, Modifier.requiredSize(80.dp))
                        }
                    }
                    Spacer(Modifier.size(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text("Evermore", color = Palette.text, fontSize = 26.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.6).sp)
                        Text("VPN", fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 5.sp,
                            style = androidx.compose.ui.text.TextStyle(brush = Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark))))
                    }
                    StatusPill(phase)
                }

                Spacer(Modifier.height(34.dp))

                PowerOrb(phase = phase, onClick = onToggle)

                Spacer(Modifier.height(22.dp))

                val title = when (phase) {
                    VpnPhase.On -> "Подключено"
                    VpnPhase.Connecting -> "Подключаемся…"
                    VpnPhase.Error -> "Не получилось"
                    VpnPhase.Off -> "Нажми, чтобы подключиться"
                }
                Text(title, color = Palette.text, fontSize = 22.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.3).sp)
                Spacer(Modifier.height(4.dp))
                Text(
                    if (on) formatDuration(now - since) else if (phase == VpnPhase.Error) error else "Трафик пойдёт через твой сервер",
                    color = if (phase == VpnPhase.Error) Palette.bad else Palette.textDim,
                    fontSize = 15.sp, textAlign = TextAlign.Center
                )
                if (on) {
                    Spacer(Modifier.height(10.dp))
                    val (st, stColor) = when {
                        selftest < 0 -> "Проверяем сервер…" to Palette.textDim
                        selftest == 0L -> "Связь с сервером прерывается" to Palette.warn
                        else -> "Сервер отвечает · $selftest мс" to Palette.good
                    }
                    Glass(shape = RoundedCornerShape(50), elevation = 4.dp) {
                        Text(st, color = stColor, fontSize = 13.sp, fontWeight = FontWeight.Medium,
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 7.dp))
                    }
                }

                Spacer(Modifier.height(26.dp))

                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    StatCard(Modifier.weight(1f), Icons.Rounded.ArrowDownward, "Загрузка", formatSpeed(down), formatBytes(totalDown))
                    StatCard(Modifier.weight(1f), Icons.Rounded.ArrowUpward, "Отдача", formatSpeed(up), formatBytes(totalUp))
                }

                Spacer(Modifier.height(14.dp))

                if (server == null) {
                    Glass(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(20.dp)) {
                            Text("Добавь свой сервер", color = Palette.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                            Spacer(Modifier.height(6.dp))
                            Text(
                                "Скопируй личную ссылку из /key в боте. При добавлении эта установка займёт место телефона.",
                                color = Palette.textDim, fontSize = 14.sp, lineHeight = 19.sp
                            )
                            Spacer(Modifier.height(16.dp))
                            GlassButton("Вставить из буфера", Icons.Rounded.ContentPaste, Modifier.fillMaxWidth()) {
                                importProfile()
                            }
                        }
                    }
                } else {
                    Glass(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(18.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Glass(Modifier.size(44.dp), CircleShape, tint = Palette.ice, strength = 1.2f, elevation = 3.dp) {
                                    Icon(Icons.Rounded.Public, null, tint = Palette.furDark, modifier = Modifier.align(Alignment.Center).size(24.dp))
                                }
                                Spacer(Modifier.size(12.dp))
                                Column(Modifier.weight(1f)) {
                                    Text(server.name, color = Palette.text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
                                    Text("${maskHost(server.host)} · " + if (server.ws) "маскировка под сайт" else "Shadowsocks-2022", color = Palette.textDim, fontSize = 13.sp)
                                }
                                PingBadge(ping, pinging)
                            }
                            Spacer(Modifier.height(16.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                GlassButton("Пинг", Icons.Rounded.NetworkPing, Modifier.weight(1f)) { doPing() }
                                GlassButton("Ссылка", Icons.Rounded.ContentPaste, Modifier.weight(1f)) {
                                    if (on) VpnState.error.value = "Сначала отключись"
                                    else importProfile()
                                }
                                GlassButton("Журнал", Icons.Rounded.Terminal, Modifier.weight(1f)) { showLog = !showLog }
                            }
                        }
                    }
                }

                if (server != null) {
                    Glass(
                        Modifier.fillMaxWidth().padding(top = 14.dp).clip(RoundedCornerShape(28.dp))
                            .clickable { showBypass = true }
                    ) {
                        Row(Modifier.padding(18.dp), verticalAlignment = Alignment.CenterVertically) {
                            Box(
                                Modifier.size(44.dp).background(Brush.linearGradient(listOf(Palette.fur, Palette.furDark)), CircleShape),
                                contentAlignment = Alignment.Center
                            ) { Icon(Icons.Rounded.AltRoute, null, tint = Color.White) }
                            Spacer(Modifier.width(14.dp))
                            Column(Modifier.weight(1f)) {
                                Text("Обход VPN", color = Palette.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                                Text(
                                    if (bypassCount == 0) "Выбери приложения, которые пойдут напрямую"
                                    else "Напрямую: $bypassCount ${plural(bypassCount)}",
                                    color = Palette.textDim, fontSize = 13.sp
                                )
                            }
                            Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null, tint = Palette.textDim)
                        }
                    }
                }

                if (server != null && advanced) {
                    Glass(Modifier.fillMaxWidth().padding(top = 14.dp)) {
                        Column(Modifier.padding(horizontal = 18.dp, vertical = 8.dp)) {
                            ToggleRow("Движок Xray", if (useXray) "Включён Xray" else "Включён встроенный движок", useXray) {
                                if (on) VpnState.error.value = "Сначала отключись"
                                else { useXray = it; Prefs.setUseXray(ctx, it) }
                            }
                            if (useXray) ToggleRow("Дробить пакеты", "Обход блокировки: начало соединения уходит мелкими кусочками", frag) {
                                if (on) VpnState.error.value = "Сначала отключись"
                                else { frag = it; Prefs.setFrag(ctx, it) }
                            }
                            if (useXray) ToggleRow("Объединять соединения", "Mux: меньше соединений к серверу", mux) {
                                if (on) VpnState.error.value = "Сначала отключись"
                                else { mux = it; Prefs.setMux(ctx, it) }
                            }
                        }
                    }
                }

                AnimatedVisibility(showLog, enter = fadeIn() + expandVertically(), exit = fadeOut() + shrinkVertically()) {
                    Glass(Modifier.fillMaxWidth().padding(top = 14.dp)) {
                        Column(Modifier.padding(16.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text("Журнал", color = Palette.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                                SmallGlassIcon(Icons.Rounded.Refresh) { scope.launch { logText = withContext(Dispatchers.IO) { Core.logs() } } }
                                Spacer(Modifier.size(8.dp))
                                SmallGlassIcon(Icons.Rounded.ContentCopy) {
                                    val cm = ctx.getSystemService(ClipboardManager::class.java)
                                    cm.setPrimaryClip(ClipData.newPlainText("Evermore VPN log", logText))
                                    VpnState.error.value = "Журнал скопирован"
                                }
                            }
                            Spacer(Modifier.height(10.dp))
                            Box(Modifier.fillMaxWidth().heightIn(max = 280.dp).verticalScroll(rememberScrollState())) {
                                Text(
                                    logText.lines().takeLast(80).joinToString("\n").ifBlank { "Пока пусто. Подключись — здесь появятся записи." },
                                    color = Palette.furDark, fontSize = 11.sp, fontFamily = FontFamily.Monospace, lineHeight = 14.sp
                                )
                            }
                        }
                    }
                }

                UpdateBanner(upd,
                    onDownload = { rel -> scope.launch { Updater.download(ctx, rel) } },
                    onInstall = { f -> Updater.install(ctx, f) })

                AnimatedVisibility(error.isNotBlank() && phase != VpnPhase.Error, enter = fadeIn(), exit = fadeOut()) {
                    Text(error, color = Palette.warn, fontSize = 14.sp, textAlign = TextAlign.Center,
                        modifier = Modifier.padding(top = 14.dp))
                }

                Spacer(Modifier.height(24.dp))
                Text("Личный сервер · доступ только по твоей ссылке", color = Palette.textDim.copy(alpha = 0.6f), fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                val updLabel = when (upd) {
                    is Updater.UpdState.Checking -> "Проверяю обновления…"
                    is Updater.UpdState.UpToDate -> "Версия $appVersion · последняя"
                    is Updater.UpdState.Failed -> "Версия $appVersion · не удалось проверить"
                    else -> "Версия $appVersion · проверить обновления"
                }
                Text(updLabel, color = Palette.fur, fontSize = 12.sp, fontWeight = FontWeight.Medium,
                    modifier = Modifier.clickable { scope.launch { Updater.check(ctx) } }.padding(6.dp))
                Spacer(Modifier.height(8.dp))
            }
        }
    }
}

private suspend fun pasteUrl(ctx: Context): String? {
    val cm = ctx.getSystemService(ClipboardManager::class.java)
    val text = cm.primaryClip?.getItemAt(0)?.coerceToText(ctx)?.toString()?.trim().orEmpty()
    val link = if (subscriptionPattern.matches(text)) {
        VpnState.error.value = "Проверяем подписку…"
        try {
            withContext(Dispatchers.IO) { resolveSubscription(ctx, text) }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            VpnState.error.value = when (e) {
                is ProfileDenied -> "Проверь лимит и блокировки в /devices. Если место есть, повтори через 15 секунд."
                is ProfileExpired -> "Проверь срок подписки и запроси /key заново"
                else -> "Не удалось загрузить подписку. Проверь интернет и повтори."
            }
            return null
        }
    } else Regex("(ss|vless|vmess)://\\S+").find(text)?.value
    if (link == null || parseServer(link) == null) {
        VpnState.error.value = "В буфере нет ссылки на сервер"
        return null
    }
    Prefs.setUrl(ctx, link)
    VpnState.error.value = ""
    return link
}

private fun maskHost(h: String): String {
    val p = h.split('.')
    return if (p.size == 4) "${p[0]}.${p[1]}.•••.${p[3]}" else h
}

private fun formatDuration(ms: Long): String {
    val s = (ms / 1000).coerceAtLeast(0)
    return "%02d:%02d:%02d".format(s / 3600, (s / 60) % 60, s % 60)
}

@Composable
private fun StatusPill(phase: VpnPhase) {
    val (label, color) = when (phase) {
        VpnPhase.On -> "Защищено" to Palette.good
        VpnPhase.Connecting -> "Соединение" to Palette.warn
        VpnPhase.Error -> "Ошибка" to Palette.bad
        VpnPhase.Off -> "Выключен" to Palette.textDim
    }
    Glass(shape = RoundedCornerShape(50), elevation = 6.dp) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(8.dp).background(color, CircleShape))
            Spacer(Modifier.size(8.dp))
            Text(label, color = Palette.text, fontSize = 13.sp, fontWeight = FontWeight.Medium)
        }
    }
}

@Composable
private fun PowerOrb(phase: VpnPhase, onClick: () -> Unit) {
    val on = phase == VpnPhase.On
    val busy = phase == VpnPhase.Connecting
    val t = rememberInfiniteTransition(label = "orb")
    val wave by t.animateFloat(0f, 1f, infiniteRepeatable(tween(2600, easing = LinearEasing)), label = "wave")
    val spin by t.animateFloat(0f, 360f, infiniteRepeatable(tween(1300, easing = LinearEasing)), label = "spin")
    val breathe by t.animateFloat(0.96f, 1.04f, infiniteRepeatable(tween(2200, easing = FastOutSlowInEasing), RepeatMode.Reverse), label = "breathe")
    val glow by animateColorAsState(
        when (phase) { VpnPhase.On -> Palette.fur; VpnPhase.Connecting -> Palette.lavender; VpnPhase.Error -> Palette.bad; else -> Palette.ice },
        tween(600), label = "glow"
    )
    val fill by animateFloatAsState(if (on) 1f else 0f, tween(700, easing = FastOutSlowInEasing), label = "fill")
    val pressed = remember { MutableInteractionSource() }
    val isPressed by pressed.collectIsPressedAsState()
    val press by animateFloatAsState(if (isPressed) 0.94f else 1f, tween(160), label = "press")

    Box(Modifier.size(270.dp), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val r = size.minDimension / 2
            val core = 95.dp.toPx()
            // мягкое свечение
            drawCircle(
                Brush.radialGradient(listOf(glow.copy(alpha = 0.42f * (0.6f + 0.4f * fill) * breathe), Color.Transparent), radius = r),
                radius = r
            )
            // тонкое кольцо-ореол
            drawCircle(
                Brush.sweepGradient(listOf(Palette.fur.copy(alpha = 0.55f), Palette.furDark.copy(alpha = 0.55f), Palette.fur.copy(alpha = 0.55f))),
                radius = core + 16.dp.toPx(), style = Stroke(1.5.dp.toPx())
            )
            // расходящиеся волны, когда подключено
            if (fill > 0.01f) {
                for (i in 0..1) {
                    val p = (wave + i * 0.5f) % 1f
                    drawCircle(
                        Palette.fur.copy(alpha = (1f - p) * 0.35f * fill),
                        radius = core + 16.dp.toPx() + p * (r - core - 16.dp.toPx()),
                        style = Stroke(2.dp.toPx())
                    )
                }
            }
            if (busy) {
                drawArc(
                    brush = Brush.sweepGradient(listOf(Color.Transparent, Palette.fur, Palette.furDark)),
                    startAngle = spin, sweepAngle = 280f, useCenter = false,
                    topLeft = Offset(center.x - core - 16.dp.toPx(), center.y - core - 16.dp.toPx()),
                    size = androidx.compose.ui.geometry.Size((core + 16.dp.toPx()) * 2, (core + 16.dp.toPx()) * 2),
                    style = Stroke(width = 4.dp.toPx(), cap = StrokeCap.Round)
                )
            }
        }
        Glass(
            Modifier
                .size(190.dp)
                .scale(press)
                .clickable(interactionSource = pressed, indication = null, onClick = onClick),
            CircleShape,
            strength = 1.15f,
            elevation = 20.dp
        ) {
            Box(
                Modifier.fillMaxSize().background(
                    Brush.linearGradient(listOf(Palette.fur.copy(alpha = 0.95f * fill), Palette.furDark.copy(alpha = 0.95f * fill)))
                )
            )
            Icon(
                Icons.Rounded.PowerSettingsNew, contentDescription = "Подключить",
                tint = androidx.compose.ui.graphics.lerp(Palette.fur, Color.White, fill),
                modifier = Modifier.align(Alignment.Center).size(70.dp)
            )
        }
    }
}

@Composable
private fun StatCard(modifier: Modifier, icon: ImageVector, label: String, speed: String, total: String) {
    Glass(modifier) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier.size(28.dp).background(
                        Brush.linearGradient(listOf(Palette.fur, Palette.furDark)), CircleShape
                    ),
                    contentAlignment = Alignment.Center
                ) { Icon(icon, null, tint = Color.White, modifier = Modifier.size(16.dp)) }
                Spacer(Modifier.size(8.dp))
                Text(label, color = Palette.textDim, fontSize = 13.sp, fontWeight = FontWeight.Medium)
            }
            Spacer(Modifier.height(10.dp))
            Text(speed, color = Palette.text, fontSize = 21.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.3).sp)
            Text("всего $total", color = Palette.textDim, fontSize = 12.sp)
        }
    }
}

@Composable
private fun PingBadge(ping: Long?, pinging: Boolean) {
    val (text, color) = when {
        pinging -> "…" to Palette.textDim
        ping == null -> "нет связи" to Palette.bad
        ping < 80 -> "$ping мс" to Palette.good
        ping < 200 -> "$ping мс" to Palette.warn
        else -> "$ping мс" to Palette.bad
    }
    Glass(shape = RoundedCornerShape(50), elevation = 3.dp) {
        Row(Modifier.padding(horizontal = 10.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Rounded.Shield, null, tint = color, modifier = Modifier.size(14.dp))
            Spacer(Modifier.size(4.dp))
            Text(text, color = Palette.text, fontSize = 13.sp, fontWeight = FontWeight.Medium)
        }
    }
}

@Composable
private fun GlassButton(text: String, icon: ImageVector, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Glass(modifier.clickable(onClick = onClick), RoundedCornerShape(18.dp), elevation = 4.dp) {
        Row(
            Modifier.fillMaxWidth().padding(vertical = 13.dp, horizontal = 8.dp),
            horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically
        ) {
            Icon(icon, null, tint = Palette.furDark, modifier = Modifier.size(18.dp))
            Spacer(Modifier.size(6.dp))
            Text(text, color = Palette.text, fontSize = 14.sp, fontWeight = FontWeight.Medium, maxLines = 1)
        }
    }
}

@Composable
private fun SmallGlassIcon(icon: ImageVector, onClick: () -> Unit) {
    Glass(Modifier.size(36.dp).clickable(onClick = onClick), CircleShape, elevation = 3.dp) {
        Icon(icon, null, tint = Palette.furDark, modifier = Modifier.align(Alignment.Center).size(18.dp))
    }
}

@Composable
private fun UpdateBanner(
    upd: Updater.UpdState,
    onDownload: (Updater.Release) -> Unit,
    onInstall: (java.io.File) -> Unit
) {
    val visible = upd is Updater.UpdState.Available || upd is Updater.UpdState.Downloading || upd is Updater.UpdState.Ready
    AnimatedVisibility(visible, enter = fadeIn() + expandVertically(), exit = fadeOut() + shrinkVertically()) {
        Glass(Modifier.fillMaxWidth().padding(top = 14.dp), tint = Palette.ice, strength = 1.1f) {
            Column(Modifier.padding(18.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Rounded.SystemUpdate, null, tint = Palette.furDark, modifier = Modifier.size(22.dp))
                    Spacer(Modifier.size(10.dp))
                    val ver = when (upd) {
                        is Updater.UpdState.Available -> upd.rel.version
                        is Updater.UpdState.Downloading -> upd.rel.version
                        is Updater.UpdState.Ready -> upd.rel.version
                        else -> ""
                    }
                    Text("Доступна версия $ver", color = Palette.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                }
                Spacer(Modifier.height(12.dp))
                when (upd) {
                    is Updater.UpdState.Available ->
                        GlassButton("Скачать обновление", Icons.Rounded.ArrowDownward, Modifier.fillMaxWidth()) { onDownload(upd.rel) }
                    is Updater.UpdState.Downloading -> {
                        Box(Modifier.fillMaxWidth().height(10.dp).background(Palette.bar, RoundedCornerShape(50))) {
                            Box(
                                Modifier.fillMaxWidth(upd.percent / 100f).height(10.dp)
                                    .background(Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark)), RoundedCornerShape(50))
                            )
                        }
                        Spacer(Modifier.height(6.dp))
                        Text("Скачиваю… ${upd.percent}%", color = Palette.textDim, fontSize = 13.sp)
                    }
                    is Updater.UpdState.Ready ->
                        GlassButton("Установить", Icons.Rounded.SystemUpdate, Modifier.fillMaxWidth()) { onInstall(upd.file) }
                    else -> {}
                }
            }
        }
    }
}

@Composable
private fun ToggleRow(title: String, subtitle: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable { onChange(!checked) }.padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, color = Palette.text, fontSize = 15.sp, fontWeight = FontWeight.Medium)
            Text(subtitle, color = Palette.textDim, fontSize = 12.sp)
        }
        val knob by animateFloatAsState(if (checked) 1f else 0f, tween(220), label = "knob")
        Box(
            Modifier.size(width = 50.dp, height = 30.dp)
                .background(
                    if (checked) Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark))
                    else Brush.horizontalGradient(listOf(Palette.trackOff, Palette.trackOff)),
                    RoundedCornerShape(50)
                )
        ) {
            Box(
                Modifier.padding(start = (3 + 20 * knob).dp, top = 3.dp).size(24.dp)
                    .background(Color.White, CircleShape)
            )
        }
    }
}
