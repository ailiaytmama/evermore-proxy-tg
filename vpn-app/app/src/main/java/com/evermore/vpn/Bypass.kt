package com.evermore.vpn

import android.app.AppOpsManager
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Bitmap
import android.graphics.Canvas
import android.net.Uri
import android.os.Build
import android.os.Process
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Insights
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.LifecycleEventObserver
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Приложение на телефоне: для списка «обход VPN». */
data class PhoneApp(val pkg: String, val label: String, val system: Boolean, val usageMs: Long)

object Apps {
    /** Есть ли разрешение «Доступ к истории использования» — без него сортируем по алфавиту. */
    fun hasUsage(c: Context): Boolean {
        val ops = c.getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager
        val mode = if (Build.VERSION.SDK_INT >= 29)
            ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.packageName)
        else @Suppress("DEPRECATION")
            ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.packageName)
        return mode == AppOpsManager.MODE_ALLOWED
    }

    fun askUsage(c: Context) {
        val i = Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= 29) i.data = Uri.parse("package:${c.packageName}")
        try { c.startActivity(i) } catch (_: Exception) {
            c.startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
    }

    /** Все приложения с иконкой на рабочем столе, самые используемые за 30 дней — первыми. */
    fun load(c: Context): List<PhoneApp> {
        val pm = c.packageManager
        val usage = HashMap<String, Long>()
        if (hasUsage(c)) {
            runCatching {
                val um = c.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
                val now = System.currentTimeMillis()
                um.queryAndAggregateUsageStats(now - 30L * 86_400_000, now)
                    .forEach { (p, s) -> usage[p] = s.totalTimeInForeground }
            }
        }
        val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        return pm.queryIntentActivities(launcher, 0)
            .map { it.activityInfo.applicationInfo }
            .distinctBy { it.packageName }
            .filter { it.packageName != c.packageName }
            .map {
                PhoneApp(
                    it.packageName,
                    it.loadLabel(pm).toString(),
                    it.flags and ApplicationInfo.FLAG_SYSTEM != 0 && it.flags and ApplicationInfo.FLAG_UPDATED_SYSTEM_APP == 0,
                    usage[it.packageName] ?: 0L
                )
            }
            .sortedWith(compareByDescending<PhoneApp> { it.usageMs }.thenBy { it.label.lowercase() })
    }

    private val iconCache = HashMap<String, ImageBitmap>()

    fun icon(c: Context, pkg: String): ImageBitmap? = iconCache[pkg] ?: runCatching {
        val d = c.packageManager.getApplicationIcon(pkg)
        val px = 96
        val bmp = Bitmap.createBitmap(px, px, Bitmap.Config.ARGB_8888)
        d.setBounds(0, 0, px, px)
        d.draw(Canvas(bmp))
        bmp.asImageBitmap().also { iconCache[pkg] = it }
    }.getOrNull()
}

/** Экран «Обход VPN»: выбранные приложения ходят в интернет напрямую. */
@Composable
fun BypassScreen(onClose: (changed: Boolean) -> Unit) {
    val ctx = LocalContext.current
    val initial = remember { Prefs.bypass(ctx) }
    var chosen by remember { mutableStateOf(initial) }
    var apps by remember { mutableStateOf<List<PhoneApp>?>(null) }
    var query by remember { mutableStateOf("") }
    var hasUsage by remember { mutableStateOf(Apps.hasUsage(ctx)) }
    var reload by remember { mutableIntStateOf(0) }

    // Вернулись из настроек с разрешением — пересортировать список.
    val owner = LocalLifecycleOwner.current
    DisposableEffect(owner) {
        val obs = LifecycleEventObserver { _, e ->
            if (e == Lifecycle.Event.ON_RESUME && Apps.hasUsage(ctx) != hasUsage) {
                hasUsage = Apps.hasUsage(ctx); reload++
            }
        }
        owner.lifecycle.addObserver(obs)
        onDispose { owner.lifecycle.removeObserver(obs) }
    }
    LaunchedEffect(reload) { apps = withContext(Dispatchers.IO) { Apps.load(ctx) } }

    fun close() = onClose(chosen != initial)
    BackHandler { close() }

    fun toggle(pkg: String) {
        chosen = if (pkg in chosen) chosen - pkg else chosen + pkg
        Prefs.setBypass(ctx, chosen)
    }

    LiquidBackground(0f) {
        Column(
            Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().padding(horizontal = 16.dp)
        ) {
            Row(Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Glass(Modifier.size(46.dp).clip(CircleShape).clickable { close() }, CircleShape, elevation = 4.dp) {
                    Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Назад", tint = Palette.text, modifier = Modifier.align(Alignment.Center))
                }
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    Text("Обход VPN", color = Palette.text, fontSize = 22.sp, fontWeight = FontWeight.Bold)
                    Text(
                        if (chosen.isEmpty()) "Все приложения идут через VPN" else "Напрямую: ${chosen.size} ${plural(chosen.size)}",
                        color = Palette.textDim, fontSize = 13.sp
                    )
                }
            }

            // Поиск
            Glass(Modifier.fillMaxWidth().height(52.dp), RoundedCornerShape(18.dp), elevation = 4.dp) {
                Row(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Rounded.Search, null, tint = Palette.textDim)
                    Spacer(Modifier.width(10.dp))
                    Box(Modifier.weight(1f)) {
                        if (query.isEmpty()) Text("Найти приложение", color = Palette.textDim, fontSize = 15.sp)
                        BasicTextField(
                            query, { query = it }, singleLine = true,
                            textStyle = TextStyle(color = Palette.text, fontSize = 15.sp),
                            cursorBrush = SolidColor(Palette.fur), modifier = Modifier.fillMaxWidth()
                        )
                    }
                    if (query.isNotEmpty()) Icon(Icons.Rounded.Close, "Очистить", tint = Palette.textDim,
                        modifier = Modifier.clip(CircleShape).clickable { query = "" }.padding(4.dp))
                }
            }

            if (!hasUsage) {
                Spacer(Modifier.height(10.dp))
                Glass(Modifier.fillMaxWidth().clickable { Apps.askUsage(ctx) }, RoundedCornerShape(18.dp), elevation = 4.dp) {
                    Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(36.dp).background(Brush.linearGradient(listOf(Palette.fur, Palette.furDark)), CircleShape),
                            contentAlignment = Alignment.Center) { Icon(Icons.Rounded.Insights, null, tint = Color.White, modifier = Modifier.size(20.dp)) }
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            Text("Частые приложения — наверх", color = Palette.text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                            Text("Разреши «Доступ к истории использования», и список отсортируется по тому, чем ты пользуешься чаще",
                                color = Palette.textDim, fontSize = 12.sp)
                        }
                    }
                }
            }

            Spacer(Modifier.height(10.dp))
            val list = apps
            if (list == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = Palette.fur) }
            } else {
                val q = query.trim().lowercase()
                val shown = list.filter { q.isEmpty() || it.label.lowercase().contains(q) || it.pkg.contains(q) }
                // Выбранные — сверху, дальше по частоте использования.
                val sorted = shown.filter { it.pkg in chosen } + shown.filter { it.pkg !in chosen }
                LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
                    items(sorted, key = { it.pkg }) { app ->
                        AppRow(app, app.pkg in chosen, hasUsage) { toggle(app.pkg) }
                    }
                    if (sorted.isEmpty()) item {
                        Text("Ничего не нашлось", color = Palette.textDim, fontSize = 14.sp,
                            modifier = Modifier.fillMaxWidth().padding(32.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun AppRow(app: PhoneApp, on: Boolean, showUsage: Boolean, onClick: () -> Unit) {
    val ctx = LocalContext.current
    val icon by produceState<ImageBitmap?>(null, app.pkg) { value = withContext(Dispatchers.IO) { Apps.icon(ctx, app.pkg) } }
    Row(
        Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(18.dp))
            .background(if (on) Palette.fur.copy(alpha = 0.10f) else Color.Transparent)
            .clickable(onClick = onClick).padding(horizontal = 10.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(42.dp)) {
            icon?.let { Image(it, null, Modifier.fillMaxSize()) }
        }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(app.label, color = Palette.text, fontSize = 15.sp, fontWeight = FontWeight.Medium,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            val sub = when {
                on -> "напрямую, без VPN"
                showUsage && app.usageMs > 0 -> usageText(app.usageMs)
                app.system -> "системное"
                else -> app.pkg
            }
            Text(sub, color = if (on) Palette.fur else Palette.textDim, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.width(10.dp))
        Switch(on)
    }
}

@Composable
private fun Switch(on: Boolean) {
    val knob by animateFloatAsState(if (on) 1f else 0f, tween(200), label = "knob")
    Box(
        Modifier.size(width = 46.dp, height = 28.dp).background(
            if (on) Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark))
            else Brush.horizontalGradient(listOf(Palette.trackOff, Palette.trackOff)),
            RoundedCornerShape(50)
        )
    ) {
        Box(Modifier.padding(start = (3 + 18 * knob).dp, top = 3.dp).size(22.dp).background(Color.White, CircleShape))
    }
}

private fun usageText(ms: Long): String {
    val h = ms / 3_600_000
    val m = ms / 60_000 % 60
    return "за месяц: " + when { h >= 1 -> "$h ч ${m} мин"; m >= 1 -> "$m мин"; else -> "меньше минуты" }
}

fun plural(n: Int): String {
    val d = n % 10; val dd = n % 100
    return when { dd in 11..14 -> "приложений"; d == 1 -> "приложение"; d in 2..4 -> "приложения"; else -> "приложений" }
}
