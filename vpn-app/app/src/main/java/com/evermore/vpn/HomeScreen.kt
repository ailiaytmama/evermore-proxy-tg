package com.evermore.vpn

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.rounded.AltRoute
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.ContentPaste
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.coerceIn
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Всё, что показывает главный экран. */
data class HomeUi(
    val phase: VpnPhase = VpnPhase.Off,
    val seconds: Long = 0,
    val selftest: Long = -1,
    val message: String = "",
    val server: Server? = null,
    val ping: Ping? = null,
    val serverCount: Int = 0,
    val down: Long = 0, val up: Long = 0, val totalDown: Long = 0, val totalUp: Long = 0,
    val bypass: Int = 0,
    val importing: Boolean = false,
    val updateReady: Boolean = false,
)

/** Главный экран: кнопка ровно в центре, состояние — над ней, сервер и трафик — под ней. */
@Composable
fun HomeScreen(ui: HomeUi, onToggle: () -> Unit, onServers: () -> Unit, onSettings: () -> Unit, onBypass: () -> Unit, onPaste: () -> Unit) {
    val bars = WindowInsets.systemBars.asPaddingValues()
    val dir = LocalLayoutDirection.current
    BoxWithConstraints(
        Modifier.fillMaxSize().padding(start = bars.calculateLeftPadding(dir), end = bars.calculateRightPadding(dir)),
        contentAlignment = Alignment.TopCenter
    ) {
        val screen = maxHeight
        val orb = (screen * 0.31f).coerceIn(210.dp, 280.dp)
        Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), contentAlignment = Alignment.TopCenter) {
            CenteredStage(
                Modifier.widthIn(max = 520.dp).fillMaxWidth().heightIn(min = screen).padding(horizontal = 20.dp),
                header = { Column(Modifier.padding(top = bars.calculateTopPadding() + 8.dp)) { Header(ui.updateReady, onSettings) } },
                above = { Status(ui) },
                center = { PowerOrb(ui.phase, orb, onToggle) },
                below = { if (ui.server == null) AddCard(ui.importing, onPaste) else ServerCard(ui, onServers) },
                footer = {
                    Column(Modifier.padding(bottom = bars.calculateBottomPadding() + 14.dp)) {
                        if (ui.server != null) {
                            Traffic(ui)
                            Spacer(Modifier.height(10.dp))
                            BypassLink(ui.bypass, onBypass)
                        }
                    }
                }
            )
        }
    }
}

/**
 * Ставит [center] точно в середину экрана: сверху и снизу всегда одинаковое место.
 * Если на маленьком экране содержимое не помещается, страница становится выше и прокручивается.
 */
@Composable
private fun CenteredStage(
    modifier: Modifier, header: @Composable () -> Unit, above: @Composable () -> Unit, center: @Composable () -> Unit,
    below: @Composable () -> Unit, footer: @Composable () -> Unit,
) {
    Layout(contents = listOf(header, above, center, below, footer), modifier = modifier) { slots, c ->
        val loose = Constraints(maxWidth = c.maxWidth)
        val (h, a, o, b, f) = slots.map { it.firstOrNull()?.measure(loose) }
        val gap = 10.dp.roundToPx()
        fun need(x: Int?, y: Int?) = (x ?: 0) + (y ?: 0) + gap * 2
        val orb = o?.height ?: 0
        val half = maxOf(need(h?.height, a?.height), need(b?.height, f?.height), (c.minHeight - orb) / 2)
        val total = half * 2 + orb
        layout(c.maxWidth, total) {
            fun x(w: Int) = (c.maxWidth - w) / 2
            h?.place(x(h.width), 0)
            // Состояние держится у кнопки, но не прижимается к ней вплотную.
            a?.place(x(a.width), half - gap - a.height)
            o?.place(x(o.width), half)
            b?.place(x(b.width), half + orb + gap)
            f?.place(x(f.width), total - f.height)
        }
    }
}

@Composable
private fun Header(badge: Boolean, onSettings: () -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        // Та же иконка, что на рабочем столе: тёмный фон + пиксельная «E» со щитом.
        Box(Modifier.size(46.dp).clip(CircleShape), contentAlignment = Alignment.Center) {
            Image(painterResource(R.drawable.ic_launcher_bg), null, Modifier.requiredSize(70.dp))
            Image(painterResource(R.drawable.ic_launcher_fg), null, Modifier.requiredSize(70.dp))
        }
        Spacer(Modifier.size(12.dp))
        Column(Modifier.weight(1f)) {
            Text("Evermore", color = Palette.text, fontSize = 22.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.5).sp)
            Text("VPN", fontSize = 11.sp, fontWeight = FontWeight.Bold, letterSpacing = 4.sp,
                style = TextStyle(brush = Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark))))
        }
        RoundIcon(Icons.Rounded.Settings, if (badge) "Настройки, есть обновление" else "Настройки", badge = badge, onClick = onSettings)
    }
}

@Composable
private fun Status(ui: HomeUi) {
    val on = ui.phase == VpnPhase.On
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(
            when (ui.phase) {
                VpnPhase.On -> "Подключено"
                VpnPhase.Connecting -> "Подключаемся…"
                VpnPhase.Error -> "Не получилось"
                VpnPhase.Off -> "Не подключено"
            },
            color = Palette.text, fontSize = 25.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.4).sp
        )
        Spacer(Modifier.height(3.dp))
        val (text, color) = when {
            ui.message.isNotBlank() -> ui.message to if (ui.phase == VpnPhase.Error) Palette.bad else Palette.warn
            on -> duration(ui.seconds) to Palette.textDim
            ui.phase == VpnPhase.Connecting -> (ui.server?.name ?: "") to Palette.textDim
            ui.server == null -> "Добавь подписку, чтобы начать" to Palette.textDim
            else -> "Нажми на кнопку, чтобы включить" to Palette.textDim
        }
        Text(text, color = color, fontSize = 15.sp, lineHeight = 20.sp, textAlign = TextAlign.Center, maxLines = 4, overflow = TextOverflow.Ellipsis)
        if (on) {
            val (st, stColor) = when {
                ui.selftest < 0 -> "Проверяем сервер…" to Palette.textDim
                ui.selftest == 0L -> "Проверочная страница недоступна" to Palette.warn
                else -> "Отклик через VPN · ${ui.selftest} мс" to Palette.good
            }
            Spacer(Modifier.height(4.dp))
            Text(st, color = stColor, fontSize = 14.sp, fontWeight = FontWeight.Medium)
        }
    }
}

private fun duration(s: Long) = "%02d:%02d:%02d".format(s / 3600, (s / 60) % 60, s % 60)

@Composable
private fun ServerCard(ui: HomeUi, onClick: () -> Unit) {
    val s = ui.server ?: return
    val shape = RoundedCornerShape(24.dp)
    Glass(Modifier.fillMaxWidth().clip(shape).clickable(role = Role.Button, onClickLabel = "Выбрать сервер", onClick = onClick), shape, elevation = 0.dp) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            Flag(s.country, 44.dp)
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(s.name, color = Palette.text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(s.label, color = Palette.textDim, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Spacer(Modifier.width(8.dp))
            PingText(ui.ping)
            Spacer(Modifier.width(4.dp))
            Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null, tint = Palette.textDim)
        }
    }
}

@Composable
private fun AddCard(busy: Boolean, onPaste: () -> Unit) {
    Glass(Modifier.fillMaxWidth(), RoundedCornerShape(24.dp), elevation = 0.dp) {
        Column(Modifier.padding(18.dp)) {
            Text("Добавь подписку", color = Palette.text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(4.dp))
            Text("Скопируй личную ссылку из /key в боте. Это приложение займёт место телефона.",
                color = Palette.textDim, fontSize = 14.sp, lineHeight = 19.sp)
            Spacer(Modifier.height(14.dp))
            GlassButton(if (busy) "Загружаем серверы…" else "Вставить из буфера", Icons.Rounded.ContentPaste, Modifier.fillMaxWidth(), filled = true, onClick = onPaste)
        }
    }
}

@Composable
private fun Traffic(ui: HomeUi) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        TrafficCell(Modifier.weight(1f), Icons.Rounded.ArrowDownward, "Загрузка", ui.down, ui.totalDown)
        TrafficCell(Modifier.weight(1f), Icons.Rounded.ArrowUpward, "Отдача", ui.up, ui.totalUp)
    }
}

@Composable
private fun TrafficCell(modifier: Modifier, icon: ImageVector, title: String, speed: Long, total: Long) {
    Glass(modifier, RoundedCornerShape(20.dp), elevation = 0.dp) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 11.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, title, tint = Palette.furDark, modifier = Modifier.size(20.dp))
            Spacer(Modifier.width(10.dp))
            Column {
                Text(formatSpeed(speed), color = Palette.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                Text("Всего " + formatBytes(total), color = Palette.textDim, fontSize = 12.sp, maxLines = 1)
            }
        }
    }
}

@Composable
private fun BypassLink(count: Int, onClick: () -> Unit) {
    val shape = RoundedCornerShape(20.dp)
    Glass(Modifier.fillMaxWidth().clip(shape).clickable(role = Role.Button, onClick = onClick), shape, elevation = 0.dp) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 13.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Rounded.AltRoute, null, tint = Palette.furDark, modifier = Modifier.size(20.dp))
            Spacer(Modifier.width(10.dp))
            Text("Обход VPN", color = Palette.text, fontSize = 15.sp, fontWeight = FontWeight.Medium, modifier = Modifier.weight(1f))
            Text(if (count == 0) "нет" else "$count ${plural(count)}", color = Palette.textDim, fontSize = 13.sp)
            Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, null, tint = Palette.textDim, modifier = Modifier.size(20.dp))
        }
    }
}

@Composable
private fun PowerOrb(phase: VpnPhase, size: Dp, onClick: () -> Unit) {
    val on = phase == VpnPhase.On
    val busy = phase == VpnPhase.Connecting
    val button = size * 0.72f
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

    Box(Modifier.size(size), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val r = this.size.minDimension / 2
            val ring = button.toPx() / 2 + 14.dp.toPx()
            drawCircle(
                Brush.radialGradient(listOf(glow.copy(alpha = 0.42f * (0.6f + 0.4f * fill) * breathe), Color.Transparent), radius = r),
                radius = r
            )
            drawCircle(
                Brush.sweepGradient(listOf(Palette.fur.copy(alpha = 0.55f), Palette.furDark.copy(alpha = 0.55f), Palette.fur.copy(alpha = 0.55f))),
                radius = ring, style = Stroke(1.5.dp.toPx())
            )
            // расходящиеся волны, когда подключено
            if (fill > 0.01f) for (i in 0..1) {
                val p = (wave + i * 0.5f) % 1f
                drawCircle(Palette.fur.copy(alpha = (1f - p) * 0.35f * fill), radius = ring + p * (r - ring), style = Stroke(2.dp.toPx()))
            }
            if (busy) drawArc(
                brush = Brush.sweepGradient(listOf(Color.Transparent, Palette.fur, Palette.furDark)),
                startAngle = spin, sweepAngle = 280f, useCenter = false,
                topLeft = Offset(center.x - ring, center.y - ring), size = Size(ring * 2, ring * 2),
                style = Stroke(width = 4.dp.toPx(), cap = StrokeCap.Round)
            )
        }
        Glass(
            Modifier.size(button).scale(press).clip(CircleShape)
                .clickable(interactionSource = pressed, indication = null, role = Role.Button, onClick = onClick),
            CircleShape, strength = 1.15f, elevation = 0.dp
        ) {
            Box(Modifier.fillMaxSize().background(
                Brush.linearGradient(listOf(Palette.fur.copy(alpha = 0.95f * fill), Palette.furDark.copy(alpha = 0.95f * fill)))))
            Icon(
                Icons.Rounded.PowerSettingsNew, contentDescription = if (on || busy) "Отключить VPN" else "Включить VPN",
                tint = lerp(Palette.fur, Color.White, fill),
                modifier = Modifier.align(Alignment.Center).size(button * 0.42f)
            )
        }
    }
}
