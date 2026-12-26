package com.evermore.vpn

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.net.ServerSocket

class RouteCheckTest {
    @Test fun fallbackUsesKnownOriginEvenIfClipboardContainsOtherUrl() {
        val token = "a".repeat(64)
        val a = "https://83.141.64.134:9443/sub/$token"
        val b = "https://147.45.40.57/sub/$token"
        val other = "https://other.invalid/sub/$token"
        assertEquals(Source(a,b), Servers.findSource("$a#Evermore?fallback-url=$other"))
        assertEquals(listOf(a,b), Servers.directUrls(Source(a,other), null))
        assertEquals(listOf(b,a), Servers.directUrls(Source(a,other), "https://147.45.40.57"))
        assertEquals(listOf(b,a), Servers.directUrls(Source(b,null), null))
    }

    @Test fun onlyFleetPorts() {
        val de = Server("DE", "DE", "WireGuard", "147.45.40.57", 51820, true, "")
        assertTrue(RouteCheck.supported(de))
        assertFalse(RouteCheck.supported(de.copy(host="127.0.0.1")))
        assertFalse(RouteCheck.supported(de.copy(port=443)))
        assertFalse(RouteCheck.supported(de.copy(host="45.130.254.152")))
    }

    @Test fun rejectPortalOrShortResponse() {
        val html = "<title>Evermore VPN</title>"+"a".repeat(20000)+"</html>"
        assertTrue(RouteCheck.validPage(html.toByteArray()))
        assertFalse(RouteCheck.validPage(html.take(15000).toByteArray()))
        assertFalse(RouteCheck.validPage(html.dropLast(10).toByteArray()))
        assertFalse(RouteCheck.validPage("Login".repeat(6000).toByteArray()))
    }

    // Only CI supplies a pinned Xray. No production credentials, no VPN server.
    @Test fun verifyHttpsViaLocalProxy() {
        val bin = System.getenv("XRAY") ?: return
        val local = Profile.Socks(ServerSocket(0).use { it.localPort }, "local", "fixture")
        val cfg = JSONObject("""{"inbounds":[{"listen":"127.0.0.1","port":${local.port},"protocol":"socks","settings":{"auth":"password","accounts":[{"user":"local","pass":"fixture"}]}}],"outbounds":[{"protocol":"freedom"}]}""")
        assertTrue(RouteCheck.measure(File(bin), cfg.toString(), local) > 0L)
        assertThrows(IllegalStateException::class.java) {
            RouteCheck.measure(File(bin), cfg.toString(), local.copy(pass="invalid"))
        }
    }
}
