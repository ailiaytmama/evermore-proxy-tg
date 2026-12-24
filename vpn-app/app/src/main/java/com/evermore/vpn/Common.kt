package com.evermore.vpn

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Шапка вложенного экрана: «Назад», заголовок, кнопки справа. */
@Composable
fun ScreenHeader(title: String, subtitle: String?, onBack: () -> Unit, actions: @Composable () -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        RoundIcon(Icons.AutoMirrored.Rounded.ArrowBack, "Назад", onClick = onBack)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = Palette.text, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            if (subtitle != null) Text(subtitle, color = Palette.textDim, fontSize = 13.sp)
        }
        actions()
    }
}

/** Круглая стеклянная кнопка с иконкой, не меньше 48 dp — чтобы легко попасть пальцем. */
@Composable
fun RoundIcon(icon: ImageVector, label: String, size: Dp = 48.dp, spinning: Boolean = false, badge: Boolean = false, onClick: () -> Unit) {
    val angle = if (spinning) {
        val t = rememberInfiniteTransition(label = "spin")
        t.animateFloat(0f, 360f, infiniteRepeatable(tween(900, easing = LinearEasing)), label = "angle").value
    } else 0f
    Box {
        Glass(Modifier.size(size).clip(CircleShape).clickable(role = Role.Button, onClick = onClick), CircleShape, elevation = 0.dp) {
            Icon(icon, label, tint = Palette.text, modifier = Modifier.align(Alignment.Center).size(size * 0.46f).rotate(angle))
        }
        if (badge) Box(Modifier.align(Alignment.TopEnd).padding(3.dp).size(11.dp).background(Palette.furDark, CircleShape))
    }
}

@Composable
fun GlassButton(text: String, icon: ImageVector, modifier: Modifier = Modifier, filled: Boolean = false, onClick: () -> Unit) {
    val shape = RoundedCornerShape(18.dp)
    val content: @Composable () -> Unit = {
        Row(
            Modifier.fillMaxWidth().padding(vertical = 14.dp, horizontal = 8.dp),
            horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically
        ) {
            Icon(icon, null, tint = if (filled) Color.White else Palette.furDark, modifier = Modifier.size(18.dp))
            Spacer(Modifier.size(6.dp))
            Text(text, color = if (filled) Color.White else Palette.text, fontSize = 14.sp, fontWeight = FontWeight.Medium, maxLines = 1)
        }
    }
    if (filled) Box(modifier.clip(shape).background(Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark))).clickable(role = Role.Button, onClick = onClick)) { content() }
    else Glass(modifier.clip(shape).clickable(role = Role.Button, onClick = onClick), shape, elevation = 0.dp) { content() }
}

/** Строка-переход: иконка, заголовок, пояснение. */
@Composable
fun NavRow(icon: ImageVector, title: String, subtitle: String, onClick: () -> Unit, trailing: @Composable () -> Unit = {}) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            Modifier.size(38.dp).background(Brush.linearGradient(listOf(Palette.fur, Palette.furDark)), CircleShape),
            contentAlignment = Alignment.Center
        ) { Icon(icon, null, tint = Color.White, modifier = Modifier.size(20.dp)) }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = Palette.text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
            Text(subtitle, color = Palette.textDim, fontSize = 13.sp, lineHeight = 17.sp)
        }
        trailing()
    }
}

@Composable
fun PingText(ping: Ping?) {
    val (text, color) = when (ping) {
        null -> "" to Palette.textDim
        Ping.Running -> "…" to Palette.textDim
        Ping.None -> "н/д" to Palette.textDim
        is Ping.Ms -> "${ping.v} мс" to when { ping.v < 100 -> Palette.good; ping.v < 250 -> Palette.warn; else -> Palette.bad }
    }
    Text(text, color = color, fontSize = 14.sp, fontWeight = FontWeight.Medium, maxLines = 1)
}

@Composable
fun ToggleRow(title: String, subtitle: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(role = Role.Switch) { onChange(!checked) }.padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, color = Palette.text, fontSize = 15.sp, fontWeight = FontWeight.Medium)
            Text(subtitle, color = Palette.textDim, fontSize = 12.sp)
        }
        val knob by animateFloatAsState(if (checked) 1f else 0f, tween(220), label = "knob")
        Box(
            Modifier.size(width = 50.dp, height = 30.dp).background(
                if (checked) Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark))
                else Brush.horizontalGradient(listOf(Palette.trackOff, Palette.trackOff)),
                RoundedCornerShape(50)
            )
        ) {
            Box(Modifier.padding(start = (3 + 20 * knob).dp, top = 3.dp).size(24.dp).background(Color.White, CircleShape))
        }
    }
}
