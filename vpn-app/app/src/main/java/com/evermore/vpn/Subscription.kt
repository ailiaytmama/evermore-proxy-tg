package com.evermore.vpn

import android.content.Context
import android.net.Uri
import android.util.Base64
import java.net.URL
import java.util.UUID
import javax.net.ssl.HttpsURLConnection
import org.json.JSONObject

internal val subscriptionPattern = Regex("""https://(?:[0-9]{1,3}\.){3}[0-9]{1,3}:9443/sub/[0-9a-f]{64}""")
internal class ProfileDenied : Exception()
internal class ProfileExpired : Exception()

// Private, per installation and server. Android backups are disabled in the manifest.
@Synchronized
private fun installationId(ctx: Context, host: String): String {
    val prefs = ctx.getSharedPreferences("evermore_devices", Context.MODE_PRIVATE)
    prefs.getString(host, null)?.let { return it }
    val id = UUID.randomUUID().toString()
    check(prefs.edit().putString(host, id).commit())
    return id
}

internal fun resolveSubscription(ctx: Context, address: String): String {
    require(subscriptionPattern.matches(address))
    val endpoint = URL(address)
    val conn = endpoint.openConnection() as HttpsURLConnection
    try {
        conn.instanceFollowRedirects = false
        conn.useCaches = false
        conn.connectTimeout = 8000
        conn.readTimeout = 15000
        conn.setRequestProperty("X-HWID", installationId(ctx, endpoint.host))
        conn.setRequestProperty("X-Device-OS", "Android")
        conn.setRequestProperty("User-Agent", "Evermore-Android")
        when (conn.responseCode) {
            403 -> throw ProfileDenied()
            404 -> throw ProfileExpired()
            200 -> Unit
            else -> error("Subscription unavailable")
        }
        val count = conn.contentLength
        require(count in 1..65536)
        val data = ByteArray(count)
        java.io.DataInputStream(conn.inputStream).use { it.readFully(data) }
        val line = String(Base64.decode(data, Base64.DEFAULT), Charsets.UTF_8).trim()
        require(line.startsWith("vmess://"))
        val cfg = JSONObject(String(Base64.decode(line.removePrefix("vmess://"), Base64.DEFAULT), Charsets.UTF_8))
        require(cfg.getString("add") == endpoint.host && cfg.getString("net") == "ws" && cfg.getInt("port") == 80)
        val id = UUID.fromString(cfg.getString("id"))
        val path = Uri.encode(cfg.getString("path"))
        return "vmess://$id@${endpoint.host}:80?type=ws&path=$path#Evermore%20VPN"
    } finally {
        conn.disconnect()
    }
}
