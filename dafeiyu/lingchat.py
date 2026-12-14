from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import time


class BridgeUnavailable(Exception):
    pass


class BridgeActionError(Exception):
    pass


class BridgeStarting(BridgeActionError):
    pass


@dataclass(frozen=True)
class BridgeStatus:
    model_configured: bool
    character_ready: bool
    character_visible: bool


class LocalBridge:
    """Client for the dedicated LingChat instance's private loopback endpoint."""

    def __init__(self, executable=None, *, endpoint=None):
        self.executable = executable
        self.endpoint = endpoint or (
            Path(os.environ.get("LOCALAPPDATA", Path.home()))
            / "com.quellisya.dafeiyu-lingchat" / "bridge.json"
        )
        self.process = None

    def status(self):
        return self._request("GET", "/v1/status")

    def connect(self):
        try:
            return self.status()
        except BridgeUnavailable:
            if self.executable is None:
                raise
        if self.process is None or self.process.poll() is not None:
            try:
                self.process = subprocess.Popen([str(self.executable.resolve())])
            except OSError as error:
                raise BridgeActionError("无法启动指定的 LingChat 桥接版。") from error
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and self.process.poll() is None:
            try:
                return self.status()
            except BridgeUnavailable:
                time.sleep(0.25)
        raise BridgeUnavailable("LingChat 桥接版未就绪，请检查它是否已启动。")

    def character(self, *, visible=None, calendar=None):
        payload = {}
        if visible is not None:
            payload["visible"] = visible
        if calendar is not None:
            payload["calendar"] = calendar
        deadline = time.monotonic() + 20
        while True:
            try:
                return self._request("POST", "/v1/character", payload)
            except BridgeStarting:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)

    def settings(self):
        return self._request("POST", "/v1/settings")

    def _request(self, method, path, payload=None):
        connection = None
        try:
            endpoint = json.loads(self.endpoint.read_text(encoding="utf-8"))
            port, token = endpoint["port"], endpoint["token"]
            if endpoint["version"] != 1 or type(port) is not int or not 0 < port < 65536:
                raise ValueError("invalid bridge endpoint")
            if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
                raise ValueError("invalid bridge token")
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.75)
            headers = {"Authorization": f"Bearer {token}"}
            if payload is not None:
                headers["Content-Type"] = "application/json"
            connection.request(method, path, None if payload is None else json.dumps(payload), headers)
            response = connection.getresponse()
            data = json.loads(response.read(8192))
            if data.get("bridge") != "dafeiyu-lingchat" or data.get("version") != 1:
                raise ValueError("unexpected listener")
            if response.status != 200:
                error_type = BridgeStarting if data.get("starting") is True else BridgeActionError
                raise error_type(data.get("error", "LingChat 未能完成此操作。"))
            fields = ("model_configured", "character_ready", "character_visible")
            if any(type(data[name]) is not bool for name in fields):
                raise ValueError("invalid bridge status")
            return BridgeStatus(*(data[name] for name in fields))
        except (OSError, ValueError, KeyError, AttributeError, TypeError, http.client.HTTPException) as error:
            raise BridgeUnavailable("未连接 LingChat 桥接版，请启动后重试。") from error
        finally:
            if connection is not None:
                connection.close()
