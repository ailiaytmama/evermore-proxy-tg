package com.evermore.vpn

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.dp
import kotlin.math.cos
import kotlin.math.sin

object Palette {
    val night = Color(0xFF070B1A)
    val night2 = Color(0xFF0E1430)
    val sky = Color(0xFF2FA8F5)
    val violet = Color(0xFF7A5CFF)
    val aqua = Color(0xFF39E1D6)
    val rose = Color(0xFFFF5FA8)
    val text = Color(0xFFF4F7FF)
    val textDim = Color(0xB3E6ECFF)
    val good = Color(0xFF5BF2B0)
    val warn = Color(0xFFFFC25B)
    val bad = Color(0xFFFF6B81)
}

/**
 * Живой фон: медленно плавающие цветные «капли» под матовым стеклом.
 * [energy] 0..1 — насколько ярко (при включённом VPN фон оживает).
 */
@Composable
fun LiquidBackground(energy: Float, content: @Composable BoxScope.() -> Unit) {
    val t = rememberInfiniteTransition(label = "bg")
    val phase by t.animateFloat(
        initialValue = 0f, targetValue = (2 * Math.PI).toFloat(),
        animationSpec = infiniteRepeatable(tween(26000, easing = LinearEasing), RepeatMode.Restart),
        label = "phase"
    )
    Box(
        Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(Palette.night2, Palette.night)))
    ) {
        Canvas(Modifier.fillMaxSize()) {
            val w = size.width; val h = size.height
            val boost = 0.55f + 0.45f * energy
            fun blob(c: Color, cx: Float, cy: Float, r: Float, a: Float) {
                drawCircle(
                    brush = Brush.radialGradient(
                        listOf(c.copy(alpha = a * boost), c.copy(alpha = 0f)),
                        center = Offset(cx, cy), radius = r
                    ),
                    radius = r, center = Offset(cx, cy)
                )
            }
            blob(Palette.sky, w * (0.25f + 0.10f * cos(phase)), h * (0.22f + 0.06f * sin(phase * 2)), w * 0.85f, 0.55f)
            blob(Palette.violet, w * (0.85f + 0.08f * sin(phase)), h * (0.38f + 0.07f * cos(phase)), w * 0.75f, 0.50f)
            blob(Palette.aqua, w * (0.35f + 0.12f * sin(phase + 1.3f)), h * (0.78f + 0.05f * cos(phase * 1.5f)), w * 0.70f, 0.32f)
            blob(Palette.rose, w * (0.95f + 0.05f * cos(phase + 2f)), h * (0.92f + 0.04f * sin(phase)), w * 0.55f, 0.22f)
        }
        content()
    }
}

/**
 * Панель «жидкое стекло»: полупрозрачная заливка, светящийся край
 * и блик сверху, как у стеклянной капли.
 */
@Composable
fun Glass(
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(28.dp),
    tint: Color = Color.White,
    strength: Float = 1f,
    content: @Composable BoxScope.() -> Unit
) {
    Box(
        modifier
            .clip(shape)
            .background(
                Brush.verticalGradient(
                    listOf(tint.copy(alpha = 0.17f * strength), tint.copy(alpha = 0.06f * strength))
                )
            )
            .drawWithContent {
                drawContent()
                // блик в верхней части стекла
                drawOval(
                    brush = Brush.verticalGradient(
                        listOf(Color.White.copy(alpha = 0.16f * strength), Color.Transparent),
                        startY = 0f, endY = size.height * 0.45f
                    ),
                    topLeft = Offset(size.width * 0.06f, -size.height * 0.18f),
                    size = Size(size.width * 0.88f, size.height * 0.55f)
                )
            }
            .border(
                1.dp,
                Brush.linearGradient(
                    listOf(
                        Color.White.copy(alpha = 0.60f),
                        Color.White.copy(alpha = 0.08f),
                        Color.White.copy(alpha = 0.04f),
                        Color.White.copy(alpha = 0.30f)
                    ),
                    start = Offset.Zero, end = Offset.Infinite
                ),
                shape
            ),
        content = content
    )
}
