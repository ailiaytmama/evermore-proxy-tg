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
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.cos
import kotlin.math.sin

/** Светлая бело-серая палитра; акцент — цвет шерсти волка. */
object Palette {
    val bgTop = Color(0xFFFBFCFE)
    val bgBottom = Color(0xFFE6EAF1)
    val ice = Color(0xFFBFD6FF)
    val lavender = Color(0xFFDCD2FF)
    val mint = Color(0xFFCFF1EC)
    val peach = Color(0xFFFFE1D6)
    val text = Color(0xFF1A2030)
    val textDim = Color(0xFF667085)
    val fur = Color(0xFF5C6C88)
    val furDark = Color(0xFF3A4560)
    val good = Color(0xFF1F9D68)
    val warn = Color(0xFFD08A12)
    val bad = Color(0xFFE0485F)
    val shadow = Color(0xFF7C8AA5)
}

/** Светлый «жидкий» фон: мягкие пастельные пятна медленно плавают. */
@Composable
fun LiquidBackground(energy: Float, content: @Composable BoxScope.() -> Unit) {
    val t = rememberInfiniteTransition(label = "bg")
    val phase by t.animateFloat(
        initialValue = 0f, targetValue = (2 * Math.PI).toFloat(),
        animationSpec = infiniteRepeatable(tween(28000, easing = LinearEasing), RepeatMode.Restart),
        label = "phase"
    )
    Box(
        Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(Palette.bgTop, Palette.bgBottom)))
    ) {
        Canvas(Modifier.fillMaxSize()) {
            val w = size.width; val h = size.height
            val boost = 0.75f + 0.25f * energy
            fun blob(c: Color, cx: Float, cy: Float, r: Float, a: Float) {
                drawCircle(
                    brush = Brush.radialGradient(
                        listOf(c.copy(alpha = a * boost), c.copy(alpha = 0f)),
                        center = Offset(cx, cy), radius = r
                    ),
                    radius = r, center = Offset(cx, cy)
                )
            }
            blob(Palette.ice, w * (0.20f + 0.10f * cos(phase)), h * (0.20f + 0.06f * sin(phase * 2)), w * 0.85f, 0.75f)
            blob(Palette.lavender, w * (0.90f + 0.07f * sin(phase)), h * (0.40f + 0.06f * cos(phase)), w * 0.75f, 0.70f)
            blob(Palette.mint, w * (0.30f + 0.12f * sin(phase + 1.3f)), h * (0.80f + 0.05f * cos(phase * 1.5f)), w * 0.70f, 0.65f)
            blob(Palette.peach, w * (0.95f + 0.05f * cos(phase + 2f)), h * (0.95f + 0.04f * sin(phase)), w * 0.55f, 0.55f)
        }
        content()
    }
}

/**
 * Панель «жидкое стекло» для светлой темы: молочная полупрозрачная заливка,
 * мягкая тень, белый светящийся край и блик сверху.
 */
@Composable
fun Glass(
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(28.dp),
    tint: Color = Color.White,
    strength: Float = 1f,
    elevation: Dp = 10.dp,
    content: @Composable BoxScope.() -> Unit
) {
    Box(
        modifier
            .shadow(elevation, shape, clip = false, ambientColor = Palette.shadow.copy(alpha = 0.25f), spotColor = Palette.shadow.copy(alpha = 0.30f))
            .clip(shape)
            .background(
                Brush.verticalGradient(
                    listOf(tint.copy(alpha = (0.70f * strength).coerceAtMost(1f)), tint.copy(alpha = (0.42f * strength).coerceAtMost(1f)))
                )
            )
            .drawWithContent {
                drawContent()
                drawOval(
                    brush = Brush.verticalGradient(
                        listOf(Color.White.copy(alpha = 0.55f), Color.Transparent),
                        startY = 0f, endY = size.height * 0.45f
                    ),
                    topLeft = Offset(size.width * 0.06f, -size.height * 0.20f),
                    size = Size(size.width * 0.88f, size.height * 0.55f)
                )
            }
            .border(
                1.dp,
                Brush.linearGradient(
                    listOf(
                        Color.White.copy(alpha = 0.95f),
                        Color(0xFFB8C1D1).copy(alpha = 0.35f),
                        Color(0xFFB8C1D1).copy(alpha = 0.20f),
                        Color.White.copy(alpha = 0.80f)
                    ),
                    start = Offset.Zero, end = Offset.Infinite
                ),
                shape
            ),
        content = content
    )
}
