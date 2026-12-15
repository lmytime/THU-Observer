"""Keep local proxies active and temporarily bypass them for LCO."""
import fcntl
import ipaddress
import os
import re
import signal
import subprocess
import sys
from contextlib import ExitStack
from uuid import UUID

PROXIES = ("HTTP", "HTTPS", "SOCKS")


def store(key):
    output = subprocess.run(["/usr/sbin/scutil"], input=f"show {key}\n", text=True,
                            capture_output=True, check=True).stdout
    fields = {}
    for line in output.splitlines():
        key, separator, value = line.strip().partition(" : ")
        if separator:
            fields[key] = value
    return fields


def is_local(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def bypass_domains(service):
    result = subprocess.run(["/usr/sbin/networksetup", "-getproxybypassdomains", service],
                            check=True, text=True, capture_output=True, env={**os.environ, "LC_ALL": "C"})
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if len(lines) == 1 and lines[0].startswith("There aren't any bypass domains set on "):
        return []
    if any(any(c.isspace() for c in line) for line in lines):
        raise RuntimeError(f"无法读取 {service} 的代理例外列表。")
    return lines


def set_bypass(service, domains):
    subprocess.run(["/usr/sbin/networksetup", "-setproxybypassdomains", service,
                    *(domains or ["Empty"])], check=True, stdout=sys.stderr)


def restore(service, added):
    current = bypass_domains(service)
    remaining = [d for d in current if d not in added]
    if remaining != current:
        set_bypass(service, remaining)


def active_services(primary):
    output = subprocess.run(["/usr/sbin/scutil"], input="list State:/Network/Service/.*/IPv[46]\n",
                            text=True, capture_output=True, check=True).stdout
    # A Network Extension may publish a non-UUID or no primary service.
    ids = set()
    if re.fullmatch(r"[0-9A-Fa-f-]{36}", primary) and primary.count("-") == 4:
        try:
            ids.add(str(UUID(primary)).upper())
        except ValueError:
            pass
    for sid in re.findall(r"Service/([0-9A-Fa-f-]{36})/IPv[46]", output):
        interface = store(f"Setup:/Network/Service/{sid}/Interface")
        if re.fullmatch(r"(?:en|bridge|bond|vlan)[0-9]+", interface.get("DeviceName", "")):
            ids.add(sid)
    return sorted(ids)


def add_lco_exceptions(service, cleanup, exceptions=("lco.cl", "*.lco.cl")):
    current = bypass_domains(service)
    added = [d for d in exceptions if d not in current]
    if added:
        cleanup.callback(restore, service, added)
        set_bypass(service, current + added)
        if not set(added).issubset(bypass_domains(service)):
            raise RuntimeError(f"{service} 未应用观测域名代理例外")


def proxy_endpoints(fields):
    for kind in PROXIES:
        host = fields.get(kind + "Proxy")
        port = fields.get(kind + "Port", "")
        if fields.get(kind + "Enable") == "1" and host and port.isdecimal() and 0 < int(port) <= 65535:
            yield kind, host, int(port)


def proxy_peers():
    # Full mode only: preserve known transports before replacing the default route.
    import socket
    peers = set()
    pids = set()
    fields = store("State:/Network/Global/Proxies")
    for _, host, port in set(proxy_endpoints(fields)):
        if not is_local(host):
            peers.update(item[4][0] for item in socket.getaddrinfo(host, port, socket.AF_INET,
                                                                    socket.SOCK_STREAM))
            continue
        result = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", f"-iTCP:{port}", "-sTCP:LISTEN",
                                 "-Fpn"], capture_output=True, text=True)
        pid = ""
        for line in result.stdout.splitlines():
            if line.startswith("p"):
                pid = line[1:]
            elif line.startswith("n") and pid.isdecimal():
                bind = line[1:].rsplit(":", 1)[0].strip("[]")
                if bind == "*" or is_local(bind):
                    pids.add(pid)
    for pid in pids:
        result = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", pid, "-i4TCP",
                                 "-sTCP:ESTABLISHED", "-Fn"], capture_output=True, text=True)
        for ip in re.findall(r"^n[^\n]*->([\d.]+):\d+$", result.stdout, re.M):
            if ipaddress.IPv4Address(ip).is_global:
                peers.add(ip)
    return peers


def route_to(ip, interface=None):
    scope = ["-ifscope", interface] if interface else []
    result = subprocess.run(["/sbin/route", "-n", "get", "-inet", *scope, ip], text=True,
                            capture_output=True, check=True)
    return dict(re.findall(r"^\s*(destination|gateway|interface|flags):\s*(\S+)",
                           result.stdout, re.M))


def static_host(route, ip):
    flags = set(route.get("flags", "").strip("<>").split(","))
    return (route.get("destination") == ip and {"HOST", "STATIC"} <= flags
            and not flags.intersection({"IFSCOPE", "WASCLONED"}))


def release_route(ip, gateway, interface):
    current = route_to(ip)
    if (static_host(current, ip) and current.get("gateway") == gateway
            and current.get("interface") == interface):
        subprocess.run(["/sbin/route", "-n", "delete", "-inet", "-host", ip, gateway],
                       check=True, stdout=sys.stderr)


def physical_path(ip):
    """Choose a real macOS uplink, including an interface-scoped default route."""
    table = subprocess.run(["/usr/sbin/netstat", "-rn", "-f", "inet"],
                           text=True, capture_output=True, check=True).stdout
    paths = []
    for line in table.splitlines():
        fields = line.split()
        if len(fields) < 4 or fields[0] != "default":
            continue
        _, router, flags, interface = fields[:4]
        if not re.fullmatch(r"(?:en|bridge|bond|vlan)\d+", interface) or not {"U", "G"} <= set(flags):
            continue
        try:
            router = str(ipaddress.IPv4Address(router))
            scoped = route_to(ip, interface)
            if scoped.get("interface") != interface or scoped.get("gateway") != router:
                continue
            if route_to(router).get("interface") != interface:
                continue
        except (ValueError, subprocess.CalledProcessError):
            continue
        paths.append((interface, router))
    if not paths:
        raise RuntimeError("TUN: 无法确认物理网关。请在 Clash 的 TUN 路由排除中加入 " + ip + "/32。")
    primary = store("State:/Network/Global/IPv4").get("PrimaryInterface")
    return next((p for p in paths if p[0] == primary), paths[0])


def pin_gateway(cleanup, ip, synthetic=False):
    """Keep only the outer transport off a fake-IP TUN. Leave other VPNs alone."""
    current = route_to(ip)
    device = current.get("interface", "")
    if not re.fullmatch(r"utun\d+", device) or not ipaddress.IPv4Address(ip).is_global:
        return False
    info = subprocess.run(["/sbin/ifconfig", device], text=True, capture_output=True, check=True)
    if not synthetic and not re.search(r"\binet 198\.1[89]\.\d+\.\d+\b", info.stdout):
        return False
    if static_host(current, ip):
        raise RuntimeError(f"TUN: 已有 {ip}/32 的静态路由，请在 Clash 中排除此地址。")
    interface, router = physical_path(ip)
    result = subprocess.run(["/sbin/route", "-n", "add", "-inet", "-host", ip, router],
                            text=True, capture_output=True)
    if result.returncode or "file exists" in result.stderr.lower():
        raise RuntimeError(f"TUN: 无法添加 VPN 网关路由，请在 Clash 中排除 {ip}/32。")
    cleanup.callback(release_route, ip, router, interface)
    route = route_to(ip)
    if (not static_host(route, ip) or route.get("interface") != interface or
            route.get("gateway") != router):
        raise RuntimeError(f"TUN: 未确认 {ip}/32 的物理路由，请在 Clash 中排除此地址。")
    print(f"TUN: 仅 VPN 网关 {ip}/32 → {interface}，其他流量保留原路由。", flush=True)
    return True


def pin_proxy_routes(cleanup):
    routes = []
    for ip in sorted(proxy_peers()):
        old = route_to(ip)
        interface = old.get("interface", "")
        if not re.fullmatch(r"en\d+", interface):
            raise RuntimeError(f"代理上游 {ip} 当前走 {interface}；请先断开旧的 LCO 隧道。")
        gateway = str(ipaddress.IPv4Address(old["gateway"]))
        if not static_host(old, ip):
            subprocess.run(["/sbin/route", "-n", "add", "-inet", "-host", ip, gateway],
                           check=True, stdout=sys.stderr)
            cleanup.callback(release_route, ip, gateway, interface)
            current = route_to(ip)
            if not static_host(current, ip) or current.get("interface") != interface:
                raise RuntimeError(f"未确认 {ip} 的校园网主机路由，已取消拨号。")
        routes.append(f"{ip} → {interface}")
    return routes


def guard(service_id, exceptions=()):
    with open("/var/run/lco-observe-proxy.lock", "a") as lock, ExitStack() as cleanup:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        routes = [] if exceptions else pin_proxy_routes(cleanup)
        configured = []
        for sid in active_services(service_id):
            key = f"Setup:/Network/Service/{sid}"
            fields = store(key + "/Proxies")
            if any(fields.get(k + "Enable") == "1" for k in (*PROXIES, "ProxyAutoConfig", "ProxyAutoDiscovery")):
                service = store(key).get("UserDefinedName")
                if not service:
                    continue
                add_lco_exceptions(service, cleanup, exceptions or ("lco.cl", "*.lco.cl"))
                configured.append(service)
        notice = ("观测域名直连；个人代理保持启用：" + "、".join(configured)
                  if configured else "沿用系统直连或现有 VPN 路由。")
        if routes:
            notice += "；代理上游走校园网：" + "，".join(routes)
        print(notice, flush=True)
        sys.stdin.buffer.read()


def bypass_lco(cleanup, service_id, exceptions=()):
    launcher = ([sys.executable, "proxy-guard"] if getattr(sys, "frozen", False)
                else [sys.executable, "-I", os.path.abspath(__file__)])
    proc = subprocess.Popen([*launcher, service_id, *exceptions],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                            start_new_session=True)
    cleanup.callback(proc.stdout.close)
    def wait_for_restore():
        if proc.wait():
            print("请检查系统代理是否已恢复。", file=sys.stderr)

    cleanup.callback(wait_for_restore)
    cleanup.callback(proc.stdin.close)
    message = proc.stdout.readline().strip()
    if not message:
        raise RuntimeError("无法配置代理例外。请检查网络服务权限或是否有其他观测会话。")
    if message.startswith("ERROR "):
        raise RuntimeError(message[6:])
    print(message, flush=True)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        guard(sys.argv[1], sys.argv[2:])
    except Exception as exc:
        print(f"ERROR {exc}", flush=True)
        sys.exit(1)
