package com.evermore.vpn

import android.content.Intent
import android.net.VpnService
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/** Плитка в шторке быстрых настроек: включить / выключить Evermore VPN. */
class VpnTileService : TileService() {

    override fun onStartListening() { refresh() }

    override fun onClick() {
        when (VpnState.phase.value) {
            VpnPhase.On, VpnPhase.Connecting -> EvermoreVpnService.disconnect(this)
            else -> {
                if (VpnService.prepare(this) != null || Servers.selected(this) == null) {
                    // нужно разрешение или подписка — открываем приложение
                    val i = Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    if (android.os.Build.VERSION.SDK_INT >= 34) {
                        startActivityAndCollapse(
                            android.app.PendingIntent.getActivity(this, 0, i, android.app.PendingIntent.FLAG_IMMUTABLE)
                        )
                    } else {
                        @Suppress("DEPRECATION") startActivityAndCollapse(i)
                    }
                } else {
                    EvermoreVpnService.connect(this)
                }
            }
        }
        refresh()
    }

    private fun refresh() {
        val t = qsTile ?: return
        t.label = "Evermore VPN"
        t.state = when (VpnState.phase.value) {
            VpnPhase.On, VpnPhase.Connecting -> Tile.STATE_ACTIVE
            else -> Tile.STATE_INACTIVE
        }
        t.updateTile()
    }
}
