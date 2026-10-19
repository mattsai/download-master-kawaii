"""Tor as an HTTP proxy, started on demand (desktop only: the APK ships no tor).

Tor listens with an HTTP CONNECT port (HTTPTunnelPort) because urllib, which the
resolvers use, cannot talk SOCKS. Direct .onion downloads use a separate SOCKS5
listener with remote DNS; yt-dlp and the browser fallback accept either proxy.
DNS goes through Tor in both cases.
IPv4 only: an exit may reach a dual-stack site over IPv6 and its IPv4-only file
server over IPv4, and hosts that tie a link to one IP (katfile) then refuse it.
tor.exe: TOR_EXE env var, else the Tor Browser one (winget TorProject.TorBrowser).
"""
from __future__ import annotations

import atexit
import json
import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path

HTTP_PORT = 9080
TOR_PROXY = f"http://127.0.0.1:{HTTP_PORT}"
SOCKS_PORT = 9050
SOCKS_PROXY = f"socks5h://127.0.0.1:{SOCKS_PORT}"
DATA_DIR = Path(__file__).resolve().parent.parent / ".tor_data"
SOCKS_DATA_DIR = Path(__file__).resolve().parent.parent / ".tor_socks_data"
BOOTSTRAP_TIMEOUT = 180  # ponytail: a censored network needs bridges, not a longer wait
_CANDIDATES = (
    r"D:\programfiles\Tor Browser\Browser\TorBrowser\Tor\tor.exe",
    r"%LOCALAPPDATA%\Tor Browser\Browser\TorBrowser\Tor\tor.exe",
    r"%PROGRAMFILES%\Tor Browser\Browser\TorBrowser\Tor\tor.exe",
)
_lock = threading.Lock()
_process: subprocess.Popen | None = None
_socks_process: subprocess.Popen | None = None


def _port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def find_tor() -> str:
    for candidate in (os.environ.get("TOR_EXE", ""), *(os.path.expandvars(c) for c in _CANDIDATES)):
        if candidate and Path(candidate).is_file():
            return candidate
    return "tor"  # on PATH, or FileNotFoundError below explains what to install


# Exits must allow these ports: katfile's file servers listen on 183, which only about
# 40% of exits allow, and on any other exit Tor sends that stream out another IP.
EXIT_PORTS = (443, 183)
ONIONOO = "https://onionoo.torproject.org/details?search=flag:exit&running=true&fields=fingerprint,exit_policy_summary"


def _allows(summary: dict, port: int) -> bool:
    """Onionoo's exit_policy_summary is {"accept": ["80", "443-445"]} or {"reject": [...]}."""
    for kind, ranges in summary.items():
        hit = any(int(r.split("-")[0]) <= port <= int(r.split("-")[-1]) for r in ranges)
        return hit if kind == "accept" else not hit
    return False


def _exit_nodes() -> list[str]:
    """Fingerprints of running exits that allow every EXIT_PORTS, cached for a day. [] if unknown."""
    cache = DATA_DIR / "exit_nodes.txt"
    if cache.exists() and time.time() - cache.stat().st_mtime < 86400:
        return cache.read_text().split()
    try:
        from urllib.request import urlopen
        with urlopen(ONIONOO, timeout=30) as response:
            relays = json.loads(response.read())["relays"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"[TOR] exit list unavailable, any exit will do: {exc!a}")
        return cache.read_text().split() if cache.exists() else []
    nodes = [r["fingerprint"] for r in relays if all(_allows(r.get("exit_policy_summary") or {}, p) for p in EXIT_PORTS)]
    if len(nodes) >= 50:  # a broken answer must not pin Tor to a handful of exits
        DATA_DIR.mkdir(exist_ok=True)
        cache.write_text("\n".join(nodes))
    return nodes if len(nodes) >= 50 else []


def ensure_tor() -> str:
    """The proxy URL, starting tor first when nothing listens on its port yet.

    Thread-safe: several downloads asking at once start a single tor. Raises
    RuntimeError with a message fit for the user when tor cannot come up.
    """
    global _process
    with _lock:
        if _port_open(HTTP_PORT):
            return TOR_PROXY
        exe = find_tor()
        print(f"[TOR] starting {exe}")
        # The list is too long for a Windows command line (~35 KB): a torrc carries it.
        torrc = DATA_DIR / "torrc"
        DATA_DIR.mkdir(exist_ok=True)
        nodes = _exit_nodes()
        torrc.write_text(f"ExitNodes {','.join('$' + n for n in nodes)}\n" if nodes else "")
        try:
            process = subprocess.Popen(
                [exe, "-f", str(torrc), "--SocksPort", "0", "--HTTPTunnelPort", f"{HTTP_PORT} NoIPv6Traffic",
                 "--DataDirectory", str(DATA_DIR)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except FileNotFoundError:
            raise RuntimeError("Tor is not installed: run  winget install TorProject.TorBrowser  or set TOR_EXE") from None
        deadline = time.monotonic() + BOOTSTRAP_TIMEOUT
        for line in process.stdout:
            if "Bootstrapped" in line:
                print("[TOR] " + line.split("]", 1)[-1].strip())
            if "Bootstrapped 100%" in line:
                break
            if time.monotonic() > deadline:
                process.kill()
                raise RuntimeError(f"Tor could not connect within {BOOTSTRAP_TIMEOUT}s: the network may block it")
        else:
            raise RuntimeError("Tor exited before connecting (another tor using the same ports or data folder?)")
        # Keep reading its log: a full pipe would freeze tor mid-download.
        threading.Thread(target=lambda: [None for _ in process.stdout], daemon=True).start()
        _process = process
        return TOR_PROXY


def ensure_tor_socks() -> str:
    """Start a SOCKS listener for onion URLs; HTTPTunnelPort only accepts CONNECT."""
    global _socks_process
    with _lock:
        if _port_open(SOCKS_PORT):
            return SOCKS_PROXY
        exe = find_tor()
        print(f"[TOR] starting SOCKS listener on {SOCKS_PORT}")
        SOCKS_DATA_DIR.mkdir(exist_ok=True)
        torrc = SOCKS_DATA_DIR / "torrc"
        torrc.write_text("")
        try:
            process = subprocess.Popen(
                [exe, "-f", str(torrc), "--SocksPort", f"{SOCKS_PORT} NoIPv6Traffic",
                 "--HTTPTunnelPort", "0", "--DataDirectory", str(SOCKS_DATA_DIR)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except FileNotFoundError:
            raise RuntimeError("Tor is not installed: run  winget install TorProject.TorBrowser  or set TOR_EXE") from None
        deadline = time.monotonic() + BOOTSTRAP_TIMEOUT
        for line in process.stdout:
            if "Bootstrapped" in line:
                print("[TOR] " + line.split("]", 1)[-1].strip())
            if "Bootstrapped 100%" in line:
                break
            if time.monotonic() > deadline:
                process.kill()
                raise RuntimeError(f"Tor could not connect within {BOOTSTRAP_TIMEOUT}s: the network may block it")
        else:
            raise RuntimeError("Tor exited before connecting (another tor using the same ports or data folder?)")
        threading.Thread(target=lambda: [None for _ in process.stdout], daemon=True).start()
        _socks_process = process
        return SOCKS_PROXY


def fresh_exit() -> str:
    """The proxy URL on a new exit IP, at once. Tor gives each proxy username its own
    circuit (IsolateSOCKSAuth), so random credentials are a new identity; NEWNYM
    was tried and kept the same exit here."""
    return f"http://{secrets.token_hex(6)}:x@127.0.0.1:{HTTP_PORT}"


@atexit.register
def stop_tor() -> None:
    """Stop the tor we started (one already running before us is left alone)."""
    global _process, _socks_process
    if _process and _process.poll() is None:
        _process.terminate()
    _process = None
    if _socks_process and _socks_process.poll() is None:
        _socks_process.terminate()
    _socks_process = None
