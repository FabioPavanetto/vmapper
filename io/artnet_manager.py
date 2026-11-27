"""Qt UDP receiver for Art-Net ArtDMX."""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QAbstractSocket, QHostAddress, QUdpSocket

from vmapper.io.artnet import ARTNET_PORT, FULL_PACKET_SIZE, in_subnet, parse_artdmx

log = logging.getLogger(__name__)


class ArtnetManager(QObject):
    dmxReceived = Signal(int, bytes)   # port_address, data
    bindFailed = Signal(str, int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._sock = QUdpSocket(self)
        self._sock.readyRead.connect(self._on_ready)
        self.network = ""                # "a.b.c.d/n" sender filter; "" = accept all
        self.min_size = FULL_PACKET_SIZE
        self.net = 0
        self.subnet = 0
        self.universe = 0
        self.accept_all_universes = False
        self.port = 0

    def start(self, port: int = ARTNET_PORT) -> bool:
        self.stop()
        ok = self._sock.bind(
            QHostAddress(QHostAddress.SpecialAddress.AnyIPv4),
            port,
            QAbstractSocket.BindFlag.ShareAddress | QAbstractSocket.BindFlag.ReuseAddressHint,
        )
        if not ok:
            reason = self._sock.errorString()
            log.error("Artnet UDP socket error: %s", reason)
            self.bindFailed.emit(reason, port)
            return False
        self.port = self._sock.localPort()
        return True

    def stop(self) -> None:
        if self._sock.state() != QAbstractSocket.SocketState.UnconnectedState:
            self._sock.close()
        self.port = 0

    def set_universe(self, net: int, subnet: int, universe: int) -> None:
        self.net, self.subnet, self.universe = net & 0x7F, subnet & 0xF, universe & 0xF

    @property
    def port_address(self) -> int:
        return (self.net << 8) | (self.subnet << 4) | self.universe

    def _on_ready(self) -> None:
        while self._sock.hasPendingDatagrams():
            dg = self._sock.receiveDatagram(self._sock.pendingDatagramSize())
            if not dg.isValid():
                continue
            if not in_subnet(dg.senderAddress().toString(), self.network):
                continue
            pkt = parse_artdmx(bytes(dg.data()), self.min_size)
            if pkt is None:
                continue
            if self.accept_all_universes or pkt.port_address == self.port_address:
                self.dmxReceived.emit(pkt.port_address, pkt.data)
