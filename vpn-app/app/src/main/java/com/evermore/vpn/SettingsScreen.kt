package com.evermore.vpn

import android.content.ClipData
import android.content.ClipboardManager
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AltRoute
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.ContentPaste
import androidx.compose.material.icons.rounded.SystemUpdate
import androidx.compose.material.icons.rounded.Terminal
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun SettingsScreen(
    message: String, version: String, upd: Updater.UpdState, bypass: Int,
    onBack: () -> Unit, onPaste: () -> Unit, onBypass: () -> Unit, onLog: () -> Unit,
    onCheck: () -> Unit, onDownload: (Updater.Release) -> Unit, onInstall: (java.io.File) -> Unit,
) {
    val ctx = LocalContext.current
    var advanced by remember { mutableStateOf(Prefs.advanced(ctx)) }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(
            Modifier.widthIn(max = 560.dp).fillMaxSize().statusBarsPadding().navigationBarsPadding()
                .verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)
        ) {
            ScreenHeader("Настройки", null, onBack)
            if (message.isNotBlank()) Text(message, color = Palette.warn, fontSize = 14.sp, modifier = Modifier.padding(start = 4.dp, bottom = 12.dp))
            UpdateCard(upd, onDownload, onInstall)
            Glass(Modifier.fillMaxWidth(), RoundedCornerShape(24.dp), elevation = 0.dp) {
                Column(Modifier.padding(vertical = 6.dp)) {
                    NavRow(Icons.Rounded.ContentPaste, "Вставить ссылку подписки", "Личная ссылка из /key в боте", onPaste)
                    NavRow(Icons.Rounded.AltRoute, "Обход VPN",
                        if (bypass == 0) "Приложения, которые пойдут напрямую" else "Напрямую: $bypass ${plural(bypass)}", onBypass)
                    NavRow(Icons.Rounded.Terminal, "Журнал", "Пригодится поддержке, если VPN не подключается", onLog)
                }
            }
            if (advanced) {
                Spacer(Modifier.height(12.dp))
                Engine()
            }
            Spacer(Modifier.height(18.dp))
            // Долгое нажатие на версию открывает и прячет настройки движка.
            Text(
                when (upd) {
                    is Updater.UpdState.Checking -> "Проверяю обновления…"
                    is Updater.UpdState.UpToDate -> "Версия $version · последняя"
                    is Updater.UpdState.Failed -> "Версия $version · не удалось проверить обновления"
                    else -> "Версия $version · проверить обновления"
                },
                color = Palette.fur, fontSize = 14.sp, fontWeight = FontWeight.Medium,
                modifier = Modifier.align(Alignment.CenterHorizontally).clip(RoundedCornerShape(12.dp))
                    .combinedClickable(onClick = onCheck, onLongClick = { advanced = !advanced; Prefs.setAdvanced(ctx, advanced) })
                    .padding(horizontal = 14.dp, vertical = 12.dp)
            )
            Spacer(Modifier.height(16.dp))
        }
    }
}

/** Скрытые настройки движка: применяются при следующем подключении. */
@Composable
private fun Engine() {
    val ctx = LocalContext.current
    var xray by remember { mutableStateOf(Prefs.useXray(ctx)) }
    var frag by remember { mutableStateOf(Prefs.frag(ctx)) }
    var mux by remember { mutableStateOf(Prefs.mux(ctx)) }
    var verbose by remember { mutableStateOf(Prefs.verbose(ctx)) }
    Glass(Modifier.fillMaxWidth(), RoundedCornerShape(24.dp), elevation = 0.dp) {
        Column(Modifier.padding(horizontal = 18.dp, vertical = 8.dp)) {
            ToggleRow("Дробить пакеты", "Для VMess и Shadowsocks без TLS. Применится при следующем подключении", frag) { frag = it; Prefs.setFrag(ctx, it) }
            ToggleRow("Подробный журнал", "Каждое соединение движка. Включай, только если просит поддержка", verbose) { verbose = it; Prefs.setVerbose(ctx, it) }
            ToggleRow("Mux для Shadowsocks", "Меньше соединений к серверу", mux) { mux = it; Prefs.setMux(ctx, it) }
            ToggleRow("Shadowsocks через Xray", "Выключи, чтобы использовать встроенный движок", xray) { xray = it; Prefs.setUseXray(ctx, it) }
        }
    }
}

@Composable
private fun UpdateCard(upd: Updater.UpdState, onDownload: (Updater.Release) -> Unit, onInstall: (java.io.File) -> Unit) {
    val ver = when (upd) {
        is Updater.UpdState.Available -> upd.rel.version
        is Updater.UpdState.Downloading -> upd.rel.version
        is Updater.UpdState.Ready -> upd.rel.version
        else -> return
    }
    Glass(Modifier.fillMaxWidth().padding(bottom = 12.dp), RoundedCornerShape(24.dp), tint = Palette.ice, elevation = 0.dp) {
        Column(Modifier.padding(18.dp)) {
            Text("Доступна версия $ver", color = Palette.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(12.dp))
            when (upd) {
                is Updater.UpdState.Available -> GlassButton("Скачать обновление", Icons.Rounded.ArrowDownward, Modifier.fillMaxWidth(), filled = true) { onDownload(upd.rel) }
                is Updater.UpdState.Downloading -> {
                    Box(Modifier.fillMaxWidth().height(10.dp).background(Palette.bar, RoundedCornerShape(50))) {
                        Box(Modifier.fillMaxWidth(upd.percent / 100f).height(10.dp)
                            .background(Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark)), RoundedCornerShape(50)))
                    }
                    Spacer(Modifier.height(6.dp))
                    Text("Скачиваю… ${upd.percent}%", color = Palette.textDim, fontSize = 13.sp)
                }
                is Updater.UpdState.Ready -> GlassButton("Установить", Icons.Rounded.SystemUpdate, Modifier.fillMaxWidth(), filled = true) { onInstall(upd.file) }
                else -> {}
            }
        }
    }
}

@Composable
fun LogScreen(onBack: () -> Unit) {
    val ctx = LocalContext.current
    var log by remember { mutableStateOf("") }
    var copied by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { while (true) { log = withContext(Dispatchers.IO) { Core.logs() }; delay(1500) } }
    LaunchedEffect(copied) { if (copied) { delay(2000); copied = false } }
    Column(Modifier.fillMaxSize().statusBarsPadding().padding(horizontal = 16.dp)) {
        ScreenHeader("Журнал", if (copied) "Скопировано" else null, onBack) {
            RoundIcon(Icons.Rounded.ContentCopy, "Скопировать журнал") {
                ctx.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("Evermore VPN log", log))
                copied = true
            }
        }
        Glass(Modifier.fillMaxSize().navigationBarsPadding().padding(bottom = 14.dp), RoundedCornerShape(22.dp), elevation = 0.dp) {
            // Новые записи внизу: список открыт с конца.
            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState(), reverseScrolling = true).padding(14.dp)) {
                Text(log.lines().takeLast(200).joinToString("\n").ifBlank { "Пока пусто. Подключись — здесь появятся записи." },
                    color = Palette.text, fontSize = 11.sp, fontFamily = FontFamily.Monospace, lineHeight = 15.sp)
            }
        }
    }
}
