"""Use a responsive system charon or run an isolated worker for this session."""
import contextlib
import fcntl
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import time

import vici
from vici.exception import SessionException

RUNTIME = Path("/var/run/lco-observer-app")
SHARED = Path("/var/run/charon.vici")
DNS_FILE = RUNTIME / "resolv.conf"


def responsive(path):
    try:
        info = path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0:
            return False
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(2)
            sock.connect(str(path))
            return bool(vici.Session(sock).version())
    except (OSError, EOFError, SessionException):
        return False


def packaged_daemon():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).with_name("lco-charon")
    for product in ("thu", "lco"):
        directory = Path("/Library/PrivilegedHelperTools") / f"org.{product}-observer.client"
        binary = directory / "lco-charon"
        if binary.is_file() and binary.stat().st_uid == 0:
            return binary
    return None


def config(path, request_dns):
    dns_plugin = " resolve" if request_dns else ""
    return (
        "charon {\n cisco_unity = yes\n port = 0\n port_nat_t = 4500\n"
        " load = aes sha2 sha1 md5 random nonce hmac kdf gmp kernel-pfkey "
        f"kernel-pfroute socket-default vici xauth-generic unity{dns_plugin}\n"
        f" plugins {{\n  vici {{\n   socket = unix://{path}\n  }}\n"
        f"  resolve {{\n   file = {DNS_FILE}\n  }}\n }}\n}}\n"
    )


@contextlib.contextmanager
def engine(request_dns=False):
    RUNTIME.mkdir(mode=0o700, exist_ok=True)
    info = RUNTIME.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid or info.st_mode & 0o077:
        raise RuntimeError("Unsafe VPN runtime directory.")
    with (RUNTIME / "session.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("请先断开正在运行的观测 VPN。") from None
        if responsive(SHARED):
            print("使用本机 strongSwan 服务。", flush=True)
            yield str(SHARED)
            return
        daemon = packaged_daemon()
        if not daemon:
            ipsec = next((Path(prefix) / "bin/ipsec" for prefix in ("/opt/homebrew", "/usr/local")
                          if (Path(prefix) / "bin/ipsec").is_file()), None)
            if not ipsec:
                raise RuntimeError("请安装 THU Observer 或 strongSwan。")
            print("正在启动本机 strongSwan 服务…", flush=True)
            subprocess.run([str(ipsec), "start"], check=True, timeout=15)
            for _ in range(80):
                if responsive(SHARED):
                    yield str(SHARED)
                    return
                time.sleep(0.1)
            raise RuntimeError("本机 strongSwan 已启动但 VICI 未响应，请检查 strongSwan 配置。")
        path = RUNTIME / "charon.vici"
        conf = RUNTIME / "strongswan.conf"
        conf.write_text(config(path, request_dns))
        DNS_FILE.unlink(missing_ok=True)
        print("正在启动内置 strongSwan…", flush=True)
        log_path = RUNTIME / "engine.log"
        with log_path.open("w") as log:
            proc = subprocess.Popen([str(daemon)], stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=log, env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                                                     "STRONGSWAN_CONF": str(conf)})
            try:
                for _ in range(100):
                    if proc.poll() is not None:
                        detail = log_path.read_text(errors="replace")[-900:].strip()
                        raise RuntimeError(f"内置 charon 启动失败（{proc.returncode}）。{detail}")
                    if responsive(path):
                        if "could not open IPv4 NAT-T socket" in log_path.read_text(errors="replace"):
                            raise RuntimeError("UDP 4500 NAT-T socket unavailable. 请检查是否已有 IPsec 会话。")
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError(f"内置 charon 未响应，请检查 {log_path}")
                yield str(path)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                DNS_FILE.unlink(missing_ok=True)
