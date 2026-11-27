"""Qt UDP wrapper around the OSC parser."""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QAbstractSocket, QHostAddress, QUdpSocket

from vmapper.io.osc import OscError, encode_bundle, encode_message, parse_packet

log = logging.getLogger(__name__)


class OscManager(QObject):
    messageReceived = Signal(str, tuple)   # address, args
    bindFailed = Signal(str, int)          # reason, port
    invalidDatagram = Signal(str)          # sender

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._in = QUdpSocket(self)
        self._out = QUdpSocket(self)
        self._in.readyRead.connect(self._on_ready)
        self._out_target: tuple[QHostAddress, int] | None = None
        self.port = 0

    # ---- lifecycle -------------------------------------------------------
    def start(self, input_port: int, output_ip: str = "", output_port: int = 0) -> bool:
        self.stop()
        ok = self._in.bind(
            QHostAddress(QHostAddress.SpecialAddress.AnyIPv4),
            input_port,
            QAbstractSocket.BindFlag.ShareAddress | QAbstractSocket.BindFlag.ReuseAddressHint,
        )
        if not ok:
            reason = self._in.errorString()
            log.error("OSC input socket bind failed: %s (port %d)", reason, input_port)
            self.bindFailed.emit(reason, input_port)
            return False
        self.port = self._in.localPort()
        if output_ip and output_port:
            addr = QHostAddress(output_ip)
            if addr.isNull():
                log.error("OSC output IP address could not be parsed as an IP literal: %s", output_ip)
            else:
                self._out_target = (addr, output_port)
        return True

    def stop(self) -> None:
        if self._in.state() != QAbstractSocket.SocketState.UnconnectedState:
            self._in.close()
        self._out_target = None
        self.port = 0

    # ---- receive ---------------------------------------------------------
    def _on_ready(self) -> None:
        while self._in.hasPendingDatagrams():
            dg = self._in.receiveDatagram(self._in.pendingDatagramSize())
            if not dg.isValid():
                log.warning("OSC datagram invalid: %s", self._in.errorString())
                continue
            sender = dg.senderAddress().toString()
            try:
                msgs = parse_packet(bytes(dg.data()))
            except OscError as exc:
                log.warning("OSC datagram parse failed: %s", exc)
                self.invalidDatagram.emit(sender)
                continue
            for m in msgs:
                self.messageReceived.emit(m.address, m.args)

    # ---- send ------------------------------------------------------------
    def send(self, address: str, *args) -> bool:
        if self._out_target is None:
            return False
        addr, port = self._out_target
        data = encode_message(address, *args)
        return self._out.writeDatagram(data, addr, port) == len(data)

    def send_bundle(self, messages: list[tuple]) -> bool:
        if self._out_target is None:
            return False
        addr, port = self._out_target
        data = encode_bundle([encode_message(a, *rest) for a, *rest in messages])
        return self._out.writeDatagram(data, addr, port) == len(data)
