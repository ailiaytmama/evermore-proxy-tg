package com.evermore.vpn

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Public
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.cos
import kotlin.math.sin

private fun c(v: Long) = Color(0xFF000000 or v)

/** Полосы: цвет и доля. */
private class Bars(val vertical: Boolean, vararg val parts: Pair<Color, Float>)

private val BARS = mapOf(
    "DE" to Bars(false, c(0x17171B) to 1f, c(0xE5383B) to 1f, c(0xFFCE2E) to 1f),
    "NL" to Bars(false, c(0xAE1C28) to 1f, c(0xFFFFFF) to 1f, c(0x21468B) to 1f),
    "RU" to Bars(false, c(0xFFFFFF) to 1f, c(0x1D4FB8) to 1f, c(0xD52B1E) to 1f),
    "AT" to Bars(false, c(0xD8232F) to 1f, c(0xFFFFFF) to 1f, c(0xD8232F) to 1f),
    "HU" to Bars(false, c(0xCE2939) to 1f, c(0xFFFFFF) to 1f, c(0x477050) to 1f),
    "BG" to Bars(false, c(0xFFFFFF) to 1f, c(0x00966E) to 1f, c(0xD62612) to 1f),
    "LT" to Bars(false, c(0xFDB913) to 1f, c(0x006A44) to 1f, c(0xC1272D) to 1f),
    "EE" to Bars(false, c(0x2F7FD6) to 1f, c(0x17171B) to 1f, c(0xFFFFFF) to 1f),
    "LV" to Bars(false, c(0x9E3039) to 2f, c(0xFFFFFF) to 1f, c(0x9E3039) to 2f),
    "PL" to Bars(false, c(0xFFFFFF) to 1f, c(0xDC143C) to 1f),
    "UA" to Bars(false, c(0x2F7FE0) to 1f, c(0xFFD500) to 1f),
    "FR" to Bars(true, c(0x1D3F9E) to 1f, c(0xFFFFFF) to 1f, c(0xE5383B) to 1f),
    "IT" to Bars(true, c(0x009246) to 1f, c(0xFFFFFF) to 1f, c(0xCE2B37) to 1f),
    "IE" to Bars(true, c(0x169B62) to 1f, c(0xFFFFFF) to 1f, c(0xFF883E) to 1f),
    "BE" to Bars(true, c(0x17171B) to 1f, c(0xFFD90C) to 1f, c(0xE5383B) to 1f),
    "RO" to Bars(true, c(0x1D3F9E) to 1f, c(0xFCD116) to 1f, c(0xCE1126) to 1f),
)

/** Скандинавский крест: фон, крест, внутренний крест. */
private val CROSS = mapOf(
    "SE" to Triple(c(0x2B7BD3), c(0xFFD42E), null),
    "FI" to Triple(c(0xFFFFFF), c(0x1B4FA0), null),
    "DK" to Triple(c(0xD0202F), c(0xFFFFFF), null),
    "NO" to Triple(c(0xD0202F), c(0xFFFFFF), c(0x1B3A78)),
)

/** Квадратный флаг со скруглением. Частые страны нарисованы, для остальных — эмодзи. */
@Composable
fun Flag(country: String, size: Dp, modifier: Modifier = Modifier) {
    val shape = RoundedCornerShape(size * 0.28f)
    val known = country in BARS || country in CROSS || country == "EU" || country == "US"
    Box(
        modifier.size(size).clip(shape)
            .background(if (known) Color.Transparent else Palette.fur.copy(alpha = 0.14f))
            .border(1.dp, if (Palette.dark) Color(0x1FFFFFFF) else Color(0x1F0A1430), shape),
        contentAlignment = Alignment.Center
    ) {
        when {
            known -> Canvas(Modifier.fillMaxSize()) { flag(country) }
            country.length == 2 -> Text(emoji(country), fontSize = (size.value * 0.56f).sp)
            else -> Icon(Icons.Rounded.Public, null, tint = Palette.fur, modifier = Modifier.size(size * 0.6f))
        }
    }
}

private fun emoji(code: String) = code.uppercase().map { String(Character.toChars(0x1F1E6 + (it - 'A'))) }.joinToString("")

private fun DrawScope.flag(code: String) {
    val w = size.width; val h = size.height
    BARS[code]?.let { b ->
        val sum = b.parts.sumOf { it.second.toDouble() }.toFloat()
        var at = 0f
        for ((color, part) in b.parts) {
            val len = part / sum
            // полпикселя внахлёст, чтобы между полосами не было щели
            if (b.vertical) drawRect(color, Offset(at * w, 0f), Size(len * w + 0.5f, h))
            else drawRect(color, Offset(0f, at * h), Size(w, len * h + 0.5f))
            at += len
        }
        return
    }
    CROSS[code]?.let { (bg, cross, inner) ->
        drawRect(bg)
        fun plus(color: Color, t: Float) {
            drawRect(color, Offset(w * 0.40f - w * t / 2, 0f), Size(w * t, h))
            drawRect(color, Offset(0f, h / 2 - h * t / 2), Size(w, h * t))
        }
        plus(cross, if (inner == null) 0.20f else 0.28f)
        inner?.let { plus(it, 0.13f) }
        return
    }
    if (code == "EU") {
        drawRect(c(0x1F4BB5))
        for (i in 0 until 12) {
            val a = i * Math.PI / 6
            drawCircle(c(0xFFD42E), w * 0.042f, Offset(w / 2 + (w * 0.29f * cos(a)).toFloat(), h / 2 + (h * 0.29f * sin(a)).toFloat()))
        }
        return
    }
    // США
    for (i in 0 until 7) drawRect(if (i % 2 == 0) c(0xC8283C) else Color.White, Offset(0f, h * i / 7), Size(w, h / 7 + 0.5f))
    drawRect(c(0x2B3F7E), Offset.Zero, Size(w * 0.52f, h * 4 / 7))
    for (y in 0 until 3) for (x in 0 until 3)
        drawCircle(Color.White, w * 0.028f, Offset(w * (0.11f + x * 0.15f), h * (0.11f + y * 0.175f)))
}
