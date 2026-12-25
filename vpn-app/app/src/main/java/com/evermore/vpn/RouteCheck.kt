package com.evermore.vpn

import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory

/** Explicit comparison of actual, authenticated profiles. Runs locally, with no TUN switch.
 * A full HTTPS page time includes transfer time and must never be shown as ping or Mbit/s.
 */
internal object RouteCheck {
    private const val HOST = "ailiaytmama.github.io"
    private const val PATH = "/evermore-proxy-tg/app/"
    private val hosts = setOf("83.141.64.134", "147.45.40.57", "45.130.254.152")

    fun supported(s: Server): Boolean = s.host in hosts && when (s.port) {
        80 -> s.label == "VMess · WS"
        18443 -> s.label == "VLESS · gRPC · Reality"
        51820 -> s.host == "147.45.40.57" && s.label == "WireGuard"
        else -> false
    }

    /** The SOCKS connection is always to loopback. DNS of the test target runs on the exit. */
    private fun connect(local: Profile.Socks, process: Process): Socket {
        val deadline = System.nanoTime() + 2_000_000_000L
        while (process.isAlive && System.nanoTime() < deadline) {
            val s = Socket()
            try {
                s.connect(InetSocketAddress("127.0.0.1", local.port), 200)
                s.soTimeout = 8500
                return s
            } catch (_: java.io.IOException) { s.close(); Thread.sleep(40) }
        }
        error("Local proxy unavailable")
    }

    internal fun handshake(socket: Socket, local: Profile.Socks) {
        val input = DataInputStream(socket.getInputStream())
        val output = DataOutputStream(socket.getOutputStream())
        output.write(byteArrayOf(5, 1, 2))
        check(input.readUnsignedShort() == 0x0502)
        val u = local.user.toByteArray()
        val p = local.pass.toByteArray()
        output.write(byteArrayOf(1, u.size.toByte()) + u + byteArrayOf(p.size.toByte()) + p)
        check(input.readUnsignedShort() == 0x0100)
        output.write(byteArrayOf(5, 1, 0, 3, HOST.length.toByte()) + HOST.toByteArray() + byteArrayOf(1, 0xbb.toByte()))
        check(input.readUnsignedShort() == 0x0500 && input.readUnsignedByte() == 0)
        val length = when (input.readUnsignedByte()) {
            1 -> 4
            4 -> 16
            3 -> input.readUnsignedByte()
            else -> error("Invalid address")
        }
        input.readFully(ByteArray(length + 2))
    }

    internal fun validPage(bytes: ByteArray): Boolean {
        if (bytes.size !in 16384..262144) return false
        val html = bytes.toString(Charsets.UTF_8)
        return "<title>Evermore VPN</title>" in html && "</html>" in html
    }

    internal fun fetch(socket: Socket) {
        val factory = SSLSocketFactory.getDefault() as SSLSocketFactory
        val tls = factory.createSocket(socket, HOST, 443, true) as SSLSocket
        return tls.use {
            tls.soTimeout = 8500
            tls.sslParameters = tls.sslParameters.apply { endpointIdentificationAlgorithm = "HTTPS" }
            tls.startHandshake()
            val req = "GET $PATH HTTP/1.1\r\nHost: $HOST\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
            tls.outputStream.write(req.toByteArray())
            val data = tls.inputStream.buffered()
            val headers = StringBuilder()
            while (!headers.endsWith("\r\n\r\n")) {
                val n = data.read()
                check(n >= 0 && headers.length < 16384)
                headers.append(n.toChar())
            }
            val lines = headers.lines()
            check(lines.first().startsWith("HTTP/1.1 200 "))
            val length = lines.single { it.startsWith("Content-Length:", true) }.substringAfter(':').trim().toInt()
            check(length in 16384..262144)
            val bytes = ByteArray(length)
            DataInputStream(data).readFully(bytes)
            check(validPage(bytes))
            Unit
        }
    }

    /** No listener on public interfaces, no profile on disk, no inherited application logs. */
    fun run(bin: File, server: Server, local: Profile.Socks, frag: Boolean): Long {
        require(supported(server))
        val cfg = Profile.config(server, local, false, frag)
        val first = cfg.getJSONArray("outbounds").getJSONObject(0)
        check(first.optString("protocol") in setOf("vless", "vmess", "wireguard"))
        check(!cfg.has("routing") || cfg.getJSONObject("routing").optJSONArray("rules")?.length() == 0)
        return measure(bin, cfg.toString(), local)
    }

    internal fun measure(bin: File, config: String, local: Profile.Socks): Long {
        val p = ProcessBuilder(bin.absolutePath, "run", "-format", "json", "-c", "stdin:")
            .redirectErrorStream(true).redirectOutput(File("/dev/null")).start()
        try {
            p.outputStream.use { it.write(config.toByteArray()) }
            return connect(local, p).use { socket ->
                // Cap the whole check, including a stalled TLS handshake or slow response.
                val timer = java.util.Timer(true)
                try {
                    timer.schedule(object : java.util.TimerTask() {
                        override fun run() { runCatching { socket.close() } }
                    }, 12000L)
                    handshake(socket, local)
                    val started = System.nanoTime()
                    fetch(socket)
                    ((System.nanoTime() - started) / 1_000_000).coerceAtLeast(1)
                } finally { timer.cancel() }
            }
        } finally {
            p.destroy()
            if (!p.waitFor(300, TimeUnit.MILLISECONDS)) p.destroyForcibly()
        }
    }
}
