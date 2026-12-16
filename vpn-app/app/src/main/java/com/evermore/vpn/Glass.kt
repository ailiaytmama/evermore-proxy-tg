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
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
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

/** Палитра подстраивается под тему телефона: светлая бело-серая или тёмная графитовая. */
object Palette {
    var dark by mutableStateOf(false)
    private fun c(light: Long, night: Long) = Color(if (dark) night else light)
    val bgTop get() = c(0xFFFBFCFE, 0xFF171C27)
    val bgBottom get() = c(0xFFE6EAF1, 0xFF0B0E14)
    val ice get() = c(0xFFBFD6FF, 0xFF2A4A86)
    val lavender get() = c(0xFFDCD2FF, 0xFF3E3478)
    val mint get() = c(0xFFCFF1EC, 0xFF1B4C48)
    val peach get() = c(0xFFFFE1D6, 0xFF4E2F2B)
    val text get() = c(0xFF1A2030, 0xFFE9EDF5)
    val textDim get() = c(0xFF667085, 0xFF98A2B6)
    val fur get() = c(0xFF5C6C88, 0xFF8C9BB8)
    val furDark get() = c(0xFF3A4560, 0xFF4B5979)
    val good get() = c(0xFF1F9D68, 0xFF3DD68C)
    val warn get() = c(0xFFD08A12, 0xFFF0B43C)
    val bad get() = c(0xFFE0485F, 0xFFFF6B80)
    val shadow get() = c(0xFF7C8AA5, 0xFF000000)
    /** заливка стекла */
    val glass get() = c(0xFFFFFFFF, 0xFF2A3243)
    /** блик и светлая кромка */
    val highlight get() = Color.White.copy(alpha = if (dark) 0.10f else 0.55f)
    val rimLight get() = Color.White.copy(alpha = if (dark) 0.22f else 0.95f)
    val rimDim get() = if (dark) Color(0x33000000) else Color(0x59B8C1D1)
    val trackOff get() = c(0xFFD5DBE5, 0xFF3A4253)
    val bar get() = if (dark) Color(0x33FFFFFF) else Color(0x99FFFFFF)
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
    tint: Color = Palette.glass,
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
                        listOf(Palette.highlight, Color.Transparent),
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
                        Palette.rimLight,
                        Palette.rimDim,
                        Palette.rimDim,
                        Palette.rimLight
                    ),
                    start = Offset.Zero, end = Offset.Infinite
                ),
                shape
            ),
        content = content
    )
}
