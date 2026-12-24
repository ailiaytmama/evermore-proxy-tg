package com.evermore.vpn

import android.text.format.DateFormat
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.ContentPaste
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Speed
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.util.Date

/** Список серверов подписки: нажатие выбирает сервер, а при включённом VPN сразу переключает на него. */
@Composable
fun ServersScreen(
    message: String,
    onBack: () -> Unit, onPick: (Server) -> Unit, onRefresh: () -> Unit, onPing: () -> Unit, onPaste: () -> Unit,
) {
    val sub by Servers.state.collectAsState()
    val pings by Servers.pings.collectAsState()
    val loading by Servers.loading.collectAsState()
    LaunchedEffect(sub.servers) { if (pings.isEmpty()) onPing() }

    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = 560.dp).fillMaxSize().statusBarsPadding().padding(horizontal = 16.dp)) {
            ScreenHeader("Серверы", null, onBack) {
                RoundIcon(Icons.Rounded.ContentPaste, "Вставить ссылку подписки", onClick = onPaste)
                if (sub.source != null) {
                    Spacer(Modifier.width(8.dp))
                    RoundIcon(Icons.Rounded.Refresh, "Обновить подписку", spinning = loading, onClick = onRefresh)
                }
                Spacer(Modifier.width(8.dp))
                RoundIcon(Icons.Rounded.Speed, "Проверить пинг", onClick = onPing)
            }
            SubscriptionInfo(sub)
            if (message.isNotBlank()) Text(message, color = Palette.warn, fontSize = 14.sp, modifier = Modifier.padding(top = 10.dp, start = 4.dp, end = 4.dp))
            Spacer(Modifier.height(12.dp))
            LazyColumn(
                Modifier.fillMaxSize().navigationBarsPadding(),
                contentPadding = PaddingValues(bottom = 20.dp), verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                items(sub.servers, key = { it.key }) { s -> ServerRow(s, s.key == sub.selected?.key, pings[s.key]) { onPick(s) } }
            }
        }
    }
}

/** Название, время обновления, трафик и срок — как в карточке подписки HAPP. */
@Composable
private fun SubscriptionInfo(sub: Subscription) {
    val ctx = LocalContext.current
    Glass(Modifier.fillMaxWidth(), RoundedCornerShape(22.dp), elevation = 0.dp) {
        Column(Modifier.padding(horizontal = 16.dp, vertical = 14.dp)) {
            Text(if (sub.source != null) sub.title else "Отдельный сервер", color = Palette.text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
            Text(
                when {
                    sub.source == null -> "Вставь ссылку из /key, чтобы появились все серверы"
                    sub.updated == 0L -> "Ещё не обновлялась"
                    else -> "Обновлено " + DateFormat.getDateFormat(ctx).format(Date(sub.updated)) + " " + DateFormat.getTimeFormat(ctx).format(Date(sub.updated)) +
                        if (sub.everyHours == 1) " · каждый час" else " · раз в ${sub.everyHours} ч"
                },
                color = Palette.textDim, fontSize = 13.sp
            )
            if (sub.source != null) {
                Spacer(Modifier.height(12.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f).height(26.dp).clip(RoundedCornerShape(9.dp)).background(Palette.trackOff.copy(alpha = 0.6f))) {
                        if (sub.total > 0) Box(
                            Modifier.fillMaxWidth((sub.used.toFloat() / sub.total).coerceIn(0f, 1f)).fillMaxHeight()
                                .background(Brush.horizontalGradient(listOf(Palette.fur, Palette.furDark)))
                        )
                        Text(formatBytes(sub.used) + " / " + if (sub.total > 0) formatBytes(sub.total) else "∞",
                            color = Palette.text, fontSize = 13.sp, fontWeight = FontWeight.Medium, modifier = Modifier.align(Alignment.Center))
                    }
                    Spacer(Modifier.width(12.dp))
                    Text(expiry(sub) { DateFormat.getDateFormat(ctx).format(Date(it)) }, color = Palette.text, fontSize = 13.sp)
                }
            }
        }
    }
}

/** Бессрочную подписку сервер обозначает датой 01.01.2100. */
fun expiry(sub: Subscription, date: (Long) -> String): String = when {
    sub.expires <= 0 -> "Срок неизвестен"
    sub.expires >= 4_000_000_000 -> "Бессрочно"
    sub.expires * 1000 < System.currentTimeMillis() -> "Закончилась " + date(sub.expires * 1000)
    else -> "До " + date(sub.expires * 1000)
}

@Composable
private fun ServerRow(s: Server, selected: Boolean, ping: Ping?, onClick: () -> Unit) {
    val shape = RoundedCornerShape(20.dp)
    Row(
        Modifier.fillMaxWidth().clip(shape)
            .background(if (selected) Palette.fur.copy(alpha = if (Palette.dark) 0.22f else 0.14f) else Palette.glass.copy(alpha = if (Palette.dark) 0.45f else 0.6f))
            .border(1.5.dp, if (selected) Palette.fur.copy(alpha = 0.75f) else Color.Transparent, shape)
            .clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Flag(s.country, 40.dp)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(s.name, color = Palette.text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(s.label, color = Palette.textDim, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.width(10.dp))
        PingText(ping)
        Spacer(Modifier.width(12.dp))
        Box(
            Modifier.size(24.dp).then(
                if (selected) Modifier.background(Brush.linearGradient(listOf(Palette.fur, Palette.furDark)), CircleShape)
                else Modifier.border(1.5.dp, Palette.textDim.copy(alpha = 0.45f), CircleShape)),
            contentAlignment = Alignment.Center
        ) { if (selected) Icon(Icons.Rounded.Check, "Выбран", tint = Color.White, modifier = Modifier.size(16.dp)) }
    }
}
