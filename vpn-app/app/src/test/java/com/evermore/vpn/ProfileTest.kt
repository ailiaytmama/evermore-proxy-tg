package com.evermore.vpn

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.util.Base64

class ProfileTest {
    private val id = "11111111-1111-4111-8111-111111111111"
    private val socks = Profile.Socks(20000, "u", "p")
    private fun b64(s: String) = Base64.getEncoder().encodeToString(s.toByteArray())
    private fun vmess(name: String, host: String) =
        "vmess://" + b64("""{"v":"2","ps":"$name","add":"$host","port":"80","id":"$id","aid":"0","scy":"auto","net":"ws","type":"none","host":"","path":"/abc","tls":""}""")

    /** Профиль, как его отдаёт сервер клиентам HAPP: полный конфиг Xray с названием в remarks. */
    private fun json(remarks: String, outbound: String, routing: String = "{}") = """{"remarks":"$remarks","log":{"access":"/var/log/x"},
        "inbounds":[{"tag":"socks-in","port":10808,"protocol":"socks","sniffing":{"enabled":true,"destOverride":["http","tls"]}},{"tag":"http","port":10809,"protocol":"http"}],
        "outbounds":[$outbound,{"tag":"direct","protocol":"freedom"},{"tag":"block","protocol":"blackhole"}],"routing":$routing}"""

    private val ws = """{"tag":"proxy","protocol":"vmess","settings":{"vnext":[{"address":"203.0.113.1","port":80,"users":[{"id":"$id"}]}]},"streamSettings":{"network":"ws","wsSettings":{"path":"/a"}}}"""
    private val grpc = """{"tag":"proxy","protocol":"vless","settings":{"vnext":[{"address":"203.0.113.1","port":8443,"users":[{"id":"$id","encryption":"none"}]}]},"streamSettings":{"network":"grpc","security":"reality","grpcSettings":{"serviceName":"s"},"realitySettings":{"serverName":"x.com","publicKey":"k","shortId":"aa"}}}"""
    private val wg = """{"tag":"proxy","protocol":"wireguard","settings":{"secretKey":"k","address":["10.0.0.2/32"],"peers":[{"publicKey":"p","endpoint":"203.0.113.2:51820"}]}}"""

    @Test fun happJsonList() {
        val list = Profile.parseSubscription(JSONArray(listOf(json("🇸🇪 Швеция #1", ws), json("🇸🇪 Швеция #2", grpc), json("🇩🇪 Германия #3", wg)).map { JSONObject(it) }).toString())
        assertEquals(listOf("Швеция #1", "Швеция #2", "Германия #3"), list.map { it.name })
        assertEquals(listOf("SE", "SE", "DE"), list.map { it.country })
        assertEquals(listOf("VMess · WS", "VLESS · gRPC · Reality", "WireGuard"), list.map { it.label })
        assertEquals(listOf("203.0.113.1:80", "203.0.113.1:8443", "203.0.113.2:51820"), list.map { "${it.host}:${it.port}" })
        assertEquals(listOf(false, false, true), list.map { it.udp })
    }

    @Test fun base64Links() {
        val list = Profile.parseSubscription(b64("#profile-title: x\n" + vmess("🇳🇱 Нидерланды", "203.0.113.3") + "\nunknown://zzz\n" + vmess("Швеция резерв", "203.0.113.4")))
        assertEquals(listOf("Нидерланды" to "NL", "Швеция резерв" to "SE"), list.map { it.name to it.country })
    }

    @Test fun sameNamesStayDistinct() {
        val a = vmess("Швеция", "203.0.113.3")
        assertEquals(2, Profile.parseSubscription("$a\n$a").map { it.key }.toSet().size)
    }

    @Test fun garbageIsIgnored() {
        assertTrue(Profile.parseSubscription("<html>502</html>").isEmpty())
        assertTrue(Profile.parseSubscription("[{\"a\":1}]").isEmpty())
        assertNull(Profile.parse("vless://broken"))
    }

    @Test fun oldLinkStillWorks() {
        val s = Profile.parse("vmess://$id@203.0.113.1:80?type=ws&path=%2Fabc#Evermore%20VPN")!!
        assertEquals("Evermore VPN", s.name)
        val o = Profile.config(s, socks).getJSONArray("outbounds").getJSONObject(0)
        assertEquals("/abc", o.getJSONObject("streamSettings").getJSONObject("wsSettings").getString("path"))
        assertTrue(o.getJSONObject("mux").getBoolean("enabled"))
    }

    @Test fun shadowsocksKeyWithPlus() {
        val o = Profile.config(Profile.parse("ss://2022-blake3-aes-128-gcm:fM2gIhFrStc5qQch%2BdM4MA%3D%3D@1.2.3.4:8388#E")!!, socks).getJSONArray("outbounds").getJSONObject(0)
        assertEquals("fM2gIhFrStc5qQch+dM4MA==", o.getJSONObject("settings").getJSONArray("servers").getJSONObject(0).getString("password"))
    }

    @Test fun onlyPlainVmessIsTuned() {
        fun main(out: String) = Profile.config(Profile.parse(json("a", out))!!, socks).getJSONArray("outbounds").getJSONObject(0)
        assertEquals("evermore-frag", main(ws).getJSONObject("streamSettings").getJSONObject("sockopt").getString("dialerProxy"))
        // Одно соединение — один поток, даже если сервер прислал другое число.
        assertEquals(1, main(ws.dropLast(1) + ""","mux":{"enabled":true,"concurrency":8}}""").getJSONObject("mux").getInt("concurrency"))
        assertFalse(main(grpc).has("mux"))
        assertFalse(main(grpc).getJSONObject("streamSettings").has("sockopt"))
        assertTrue(main(wg).getJSONObject("settings").getBoolean("noKernelTun"))
    }

    @Test fun localPortsAndLogsAreOurs() {
        val c = Profile.config(Profile.parse(json("a", grpc))!!, socks)
        assertEquals(1, c.getJSONArray("inbounds").length())
        val i = c.getJSONArray("inbounds").getJSONObject(0)
        assertEquals("127.0.0.1" to 20000, i.getString("listen") to i.getInt("port"))
        assertEquals("password", i.getJSONObject("settings").getString("auth"))
        assertEquals("socks-in", i.getString("tag"))
        assertEquals("none", c.getJSONObject("log").getString("access"))
    }

    @Test fun geoRulesAreRemoved() {
        val r = """{"rules":[{"type":"field","domain":["geosite:category-ads"],"outboundTag":"block"},{"type":"field","ip":["geoip:private"],"outboundTag":"direct"},
            {"type":"field","domain":["geosite:ru","domain:example.ru"],"outboundTag":"direct"},{"type":"field","network":"tcp,udp","outboundTag":"proxy"}]}"""
        val rules = Profile.config(Profile.parse(json("a", grpc, r))!!, socks).getJSONObject("routing").getJSONArray("rules")
        assertEquals(3, rules.length())
        assertFalse(rules.toString().contains("geo"))
        assertTrue(rules.getJSONObject(0).getJSONArray("ip").toString().contains("192.168.0.0"))
    }

    @Test fun domainServerGetsAddress() {
        val c = Profile.config(Profile.parse(json("a", grpc.replace("203.0.113.1", "se.example.com")))!!, socks) { "203.0.113.9" }
        assertEquals("203.0.113.9", c.getJSONObject("dns").getJSONObject("hosts").getString("se.example.com"))
    }

    @Test fun subscriptionSource() {
        val t = "a".repeat(64)
        val a = "https://83.141.64.134:9443/sub/$t"; val b = "https://147.45.40.57/sub/$t"
        assertEquals(Source(a, b), Servers.findSource("$a#Evermore%20VPN?providerid=x&fallback-url=" + java.net.URLEncoder.encode(b, "UTF-8")))
        assertEquals(Source(a, b), Servers.findSource("happ://add/$a"))
        assertEquals(Source(b, a), Servers.findSource(b))
        assertEquals(Source("https://203.0.113.1:9443/sub/$t", null), Servers.findSource("https://203.0.113.1:9443/sub/$t"))
        assertNull(Servers.findSource("http://83.141.64.134:8880/sub/$t"))
        assertNull(Servers.findSource("https://83.141.64.134:9443/sub/$t" + "ff"))
    }

    /** Готовит конфиги для vpn-app/test-engine.py, который проверяет их настоящим Xray. */
    @Test fun exportForEngine() {
        val dir = File(System.getenv("EVM_E2E_DIR") ?: return)
        JSONArray(File(dir, "profiles.json").readText()).let { a ->
            for (i in 0 until a.length()) {
                val s = Profile.parse(a.getString(i)) ?: error("не разобран профиль $i")
                val c = Profile.config(s, Profile.Socks(21000 + i, "user", "pass-1")) { "127.0.0.1" }
                File(dir, "client-$i.json").writeText(JSONObject().put("name", "${s.name} · ${s.label}").put("config", c).toString())
            }
        }
    }
}
