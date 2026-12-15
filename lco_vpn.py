"""Connect directly to the LCO observing VPN using IKEv1 over UDP 4500."""
import argparse
import getpass
import ipaddress
import os
import re
import runpy
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from contextlib import ExitStack
from uuid import uuid4

GATEWAY = "vpn.lco.cl"
# Public endpoint of the bundled preset. Only used when a local fake-IP
# resolver substitutes a benchmark address for this exact hostname.
LCO_GATEWAY_IPV4 = "139.229.100.249"
FAKE_IP_NET = ipaddress.IPv4Network("198.18.0.0/15")
PORT = 4500
HEADER = struct.Struct("!8s8sBBBBII")
MARKER = bytes(4)


def payload(next_type, data):
    return struct.pack("!BBH", next_type, 0, len(data) + 4) + data


def first_exchange(cookie):
    # Oakley attributes matching LCO's Main Mode, XAuth/PSK proposal.
    attributes = [(1, 7), (14, 256), (2, 4), (3, 65001), (4, 2), (11, 1)]
    attrs = b"".join(struct.pack("!HH", 0x8000 | key, value) for key, value in attributes)
    attrs += struct.pack("!HHI", 12, 4, 86400)
    transform = payload(0, bytes([1, 1, 0, 0]) + attrs)
    proposal = payload(0, bytes([1, 1, 0, 1]) + transform)
    sa = payload(13, struct.pack("!II", 1, 1) + proposal)
    # NAT-T RFC 3947 and XAuth vendor IDs.
    body = sa + payload(13, bytes.fromhex("4a131c81070358455c5728f20e95452f"))
    body += payload(0, bytes.fromhex("09002689dfd6b712"))
    return MARKER + HEADER.pack(cookie, bytes(8), 1, 0x10, 2, 0, 0, HEADER.size + len(body)) + body


def check():
    cookie = os.urandom(8)
    packet = first_exchange(cookie)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((GATEWAY, PORT))
        for timeout in (3, 6):
            sock.send(packet)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                sock.settimeout(max(0.001, deadline - time.monotonic()))
                try:
                    data = sock.recv(65535)
                except socket.timeout:
                    break
                if len(data) < 4 + HEADER.size + 4 or not data.startswith(MARKER):
                    continue
                initiator, responder, kind, version, mode, flags, msgid, length = HEADER.unpack_from(data, 4)
                if initiator != cookie or version != 0x10 or length != len(data) - 4:
                    continue
                if responder != bytes(8) and (kind, mode, flags, msgid) == (1, 2, 0, 0):
                    print("LCO 网关在 UDP 4500 回复了 Main Mode SA 协商。尚未进行身份认证。")
                    return 0
                print("UDP 4500 收到匹配的 IKE 回复，但未确认接受 Main Mode 提议。")
                return 2
    print("两次握手均未收到匹配回复。可能是路径丢包、过滤，或网关未接受初始协商。")
    return 2


def portal(url="https://observer.lco.cl/"):
    result = subprocess.run([
        "/usr/bin/curl", "-q", "-4", "--noproxy", "*", "--connect-timeout", "4",
        "--max-time", "8", "--silent", "--show-error", "--fail", "--output", "/dev/null",
        "--write-out", "%{http_code}", url,
    ], capture_output=True, text=True)
    if result.returncode == 0:
        print(f"{url} IPv4 直连返回 HTTP {result.stdout}。", flush=True)
    elif result.returncode == 6:
        print(f"{url} 域名解析失败。", flush=True)
    else:
        print(f"直连 {url} 失败：{result.stderr.strip()}")
    return result.returncode


def split_hosts():
    hosts = {}
    for line in Path(__file__).with_name("lco-hosts.txt").read_text().splitlines():
        entry = line.partition("#")[0].split()
        if not entry:
            continue
        address, host = entry
        if not host.endswith(".lco.cl") or host in hosts:
            raise ValueError(f"LCO 地址表中域名无效或重复：{host}")
        hosts[host] = str(ipaddress.IPv4Address(address))
    if "observer.lco.cl" not in hosts or "dns-01.lco.cl" not in hosts:
        raise ValueError("LCO 地址表缺少观测入口或内部 DNS。")
    return hosts


def hostname(value):
    name = value.strip().lower().removesuffix(".")
    labels = name.split(".")
    if (len(name) > 253 or len(labels) < 2 or labels[-1].isdecimal() or
            not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in labels)):
        raise ValueError("请输入有效域名，例如 example.org 或 *.example.org。")
    return name


def usable_ipv4(value):
    address = ipaddress.IPv4Address(value)
    if address in FAKE_IP_NET:
        raise ValueError("不能使用代理的虚拟地址，请提供真实 IPv4 地址。")
    if (address.is_loopback or address.is_multicast or address.is_unspecified or
            address.is_reserved or address.is_link_local):
        raise ValueError("服务器或 DNS 地址无效。")
    return str(address)


def resolve_gateway(server, split):
    try:
        address = socket.gethostbyname(server)
    except socket.gaierror as exc:
        raise RuntimeError("无法解析 VPN 服务器，请检查服务器地址和当前网络的 DNS。") from exc
    if ipaddress.IPv4Address(address) in FAKE_IP_NET:
        if split and server == GATEWAY:
            print(f"TUN: {server} 返回 Fake-IP，使用 LCO 预设网关 {LCO_GATEWAY_IPV4}。", flush=True)
            return LCO_GATEWAY_IPV4, True
        raise RuntimeError(f"VPN 网关 {server} 解析到了代理的虚拟地址，请在 Clash 的 fake-ip-filter 中排除此域名。")
    return usable_ipv4(address), False


def profile_settings(fields):
    server = fields["server"].strip()
    try:
        ipaddress.IPv4Address(server)
    except ValueError:
        server = hostname(server)
    else:
        server = usable_ipv4(server)
    domains = list(dict.fromkeys(hostname(item.removeprefix("*."))
                                for item in re.split(r"[\s,，;；]+", fields["domains"]) if item))
    if not 1 <= len(domains) <= 64:
        raise ValueError("请填写 1 至 64 个分流域名。")
    group = fields.get("group", "").strip()
    if len(group) > 128 or not group.isprintable() and group:
        raise ValueError("组名无效。")
    dns = fields.get("dns", "").strip()
    return {"server": server, "domains": domains, "group": group,
            "dns": usable_ipv4(dns) if dns else ""}


def profile_hosts(profile):
    hosts = {}
    if profile["server"] == GATEWAY:
        hosts = {host: address for host, address in split_hosts().items()
                 if any(host == zone or host.endswith("." + zone) for zone in profile["domains"])}
    if profile["dns"]:
        hosts["resolver"] = profile["dns"]
    return hosts


def discover_dns(session, name, control_socket):
    if control_socket == "/var/run/charon.vici":
        raise ValueError("使用系统 strongSwan 时，请在配置中填写天文台 DNS 的 IPv4 地址。")
    # Negotiate IKE and Mode Config first. No default route or CHILD_SA is installed.
    for event in session.initiate({"ike": name, "timeout": "40000"}):
        if "msg" in event:
            print(event["msg"].decode(errors="replace"), flush=True)
    path = Path(control_socket).with_name("resolv.conf")
    for _ in range(120):
        try:
            lines = path.read_text().splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "nameserver" and ":" not in parts[1]:
                return usable_ipv4(parts[1])
        time.sleep(0.1)
    raise RuntimeError("未收到 VPN DNS，请在配置中填写天文台 DNS 的 IPv4 地址。")


def connection(ip, username, child, selectors=None, group=""):
    local = {"auth": "psk"}
    if group:
        local["id"] = "keyid:" + group
    return {
        "version": "1", "remote_addrs": [ip], "local_port": "4500", "remote_port": "4500",
        "aggressive": "no", "encap": "yes", "proposals": ["aes256-sha256-modp1024"],
        "vips": ["0.0.0.0"], "rekey_time": "24h", "local-1": local,
        "remote-1": {"auth": "psk", "id": ip},
        "local-2": {"auth": "xauth", "xauth_id": username},
        "children": {child: {"remote_ts": selectors or ["0.0.0.0/0"], "life_time": "1h",
                             "esp_proposals": ["aes256-sha256"]}},
    }


def disconnect(session, name):
    # A timeout or interrupt can leave an IKE_SA negotiating.
    if list(session.list_sas({"ike": name})):
        list(session.terminate({"ike": name, "timeout": "8000"}))


def application_checks():
    checks = [
        ("LCO IPv4 直连", "https://observer.lco.cl/", ["-4", "--noproxy", "*"]),
        ("Apple 网络检测（双栈直连）", "http://captive.apple.com/hotspot-detect.html",
         ["--noproxy", "*"]),
    ]
    with tempfile.NamedTemporaryFile(mode="w", prefix="lco-network-", suffix=".txt",
                                     dir="/private/tmp", delete=False) as log:
        if os.geteuid() == 0 and "SUDO_UID" in os.environ:
            os.fchown(log.fileno(), int(os.environ["SUDO_UID"]), -1)
        print(f"断开后可查看本次检测：{log.name}", flush=True)
        # NSURLSession evaluates the user's effective system settings, including PAC.
        try:
            result = subprocess.run(["/usr/bin/nscurl", "-D", "-", "-o", "/dev/null",
                                     "https://www.google.com/"], capture_output=True,
                                    text=True, timeout=10)
            statuses = [line.strip() for line in result.stdout.splitlines() if line.startswith("HTTP/")]
            status = statuses[-1] if statuses else f"nscurl 返回 {result.returncode}"
        except subprocess.TimeoutExpired:
            status = "超时"
        line = f"Google 经系统网络设置：{status}"
        print(line, flush=True)
        print(line, file=log, flush=True)
        for label, url, options in checks:
            result = subprocess.run(["/usr/bin/curl", "-q", *options, "--max-time", "8", "-sS",
                                     "--max-filesize", "2097152", "-w", "\n%{http_code}",
                                     url], capture_output=True)
            body, _, code = result.stdout.rpartition(b"\n")
            status = "HTTP " + code.decode("ascii", errors="replace")
            if result.returncode:
                status = result.stderr.decode(errors="replace").strip()
            elif label.startswith("Apple"):
                status += "，返回 Success" if b"<body>success</body>" in body.lower() else "，返回内容异常"
            line = f"{label}：{status}"
            print(line, flush=True)
            print(line, file=log, flush=True)


def full_tunnel_status(session, name, child, gateway, dns_servers):
    entries = list(session.list_sas({"ike": name}))
    sa = next((entry[name] for entry in entries if name in entry), {})
    children = sa.get("child-sas", {}).values()
    if not any(item.get("name") == child.encode() and
               item.get("state") == b"INSTALLED" and b"0.0.0.0/0" in item.get("remote-ts", [])
               for item in children):
        raise RuntimeError("网关没有建立覆盖 0.0.0.0/0 的 IPv4 子隧道，正在断开。")
    print("已协商 IPv4 全隧道。系统选路如下：", flush=True)
    for label, dest in [("VPN 网关（外层连接）", gateway), ("公网", "1.1.1.1"),
                        ("公网", "208.67.222.222"), *(("内网 DNS", ip) for ip in dns_servers)]:
        result = subprocess.run(["/sbin/route", "-n", "get", dest], capture_output=True, text=True)
        iface = next((line.split(":", 1)[1].strip() for line in result.stdout.splitlines()
                      if line.strip().startswith("interface:")), "未知")
        print(f"  {label} {dest} → {iface}", flush=True)
    trace = subprocess.run(["/usr/bin/curl", "-q", "-4", "--noproxy", "*", "--max-time",
                            "8", "-fsS", "https://1.1.1.1/cdn-cgi/trace"],
                           capture_output=True, text=True)
    exit_ip = next((line[3:] for line in trace.stdout.splitlines() if line.startswith("ip=")), "")
    if trace.returncode == 0 and exit_ip:
        print(f"公网实测出口 IPv4：{exit_ip}", flush=True)
    else:
        print("公网出口探测未成功，当前只能确认隧道已协商。", flush=True)


def check_split(session, name, child, expected, route_to, baseline):
    installed = set()
    vips = []
    for entry in session.list_sas({"ike": name}):
        ike = entry.get(name, {})
        vips.extend(addr.decode() for addr in ike.get("local-vips", []))
        for sa in ike.get("child-sas", {}).values():
            if sa.get("name") == child.encode() and sa.get("state") == b"INSTALLED":
                installed.update(str(ipaddress.IPv4Network(ts.decode())) for ts in sa["remote-ts"])
    if installed != set(expected):
        raise RuntimeError("实际 IPsec 流量范围与目标地址不符，正在断开。实际范围：" +
                           ", ".join(sorted(installed)))
    for dest, before in baseline.items():
        after = route_to(dest)
        if (after.get("interface"), after.get("gateway")) != before:
            raise RuntimeError(f"{dest} 的公网路由发生变化，正在断开分流会话。")
    if not vips:
        raise RuntimeError("无法核对本次会话的虚拟 IP，正在断开。")
    # A different TUN can claim the route to our VIP. Find the interface
    # actually assigned the negotiated address, never trust the route alone.
    tunnel = ""
    for delay in (0, 0.15, 0.35, 0.7):
        time.sleep(delay)
        interfaces = subprocess.run(["/sbin/ifconfig", "-a"], capture_output=True,
                                    text=True, check=True).stdout
        current = ""
        owners = set()
        for line in interfaces.splitlines():
            if line and not line[0].isspace():
                current = line.partition(":")[0]
            if line.split()[:2] == ["inet", vips[0]] and re.fullmatch(r"utun\d+", current):
                owners.add(current)
        if len(owners) == 1:
            tunnel = owners.pop()
            break
    if not tunnel:
        raise RuntimeError(f"无法确定持有虚拟 IP {vips[0]} 的观测 VPN 网卡，请检查其他 TUN。")
    pending = {str(ipaddress.IPv4Network(selector).network_address) for selector in installed}
    for delay in (0, 0.15, 0.35, 0.7, 1):
        if not pending:
            break
        time.sleep(delay)
        pending = {ip for ip in pending if route_to(ip).get("interface") != tunnel}
    if pending:
        raise RuntimeError(f"目标地址 {sorted(pending)[0]} 未通过 {tunnel}，请检查其他 VPN 的路由。")
    print(f"已核实 {len(installed)} 条 VPN 主机路由 → {tunnel}；普通公网保持原路由。", flush=True)
    return tunnel


def connect(full=False, split=False, *, credentials=None, profile=None, on_ready=None,
            wait_for_disconnect=input, control_socket="/var/run/charon.vici"):
    import vici

    if credentials is None and not sys.stdin.isatty():
        raise ValueError("请在交互终端运行 connect，以便安全输入当日凭据。")
    name = "lco-4500-" + uuid4().hex[:12]
    child = name + "-net"
    profile = profile or {"server": GATEWAY, "domains": ["lco.cl"], "dns": "10.8.8.11", "group": ""}
    ip, synthetic = resolve_gateway(profile["server"], split)
    hosts = profile_hosts(profile) if split else {}
    if ip in hosts.values():
        raise ValueError("VPN 网关不能同时用作隧道内的 DNS 或目标地址。")
    selectors = sorted({address + "/32" for address in hosts.values()})
    if full or split:
        mac_proxy = runpy.run_path(os.path.join(os.path.dirname(__file__), "mac_proxy.py"))
        service_id = mac_proxy["store"]("State:/Network/Global/IPv4").get("PrimaryService", "")
    if split:
        baseline = {}
        for dest in ("1.1.1.1", "208.67.222.222"):
            route = mac_proxy["route_to"](dest)
            baseline[dest] = route.get("interface"), route.get("gateway")
    with socket.socket(socket.AF_UNIX) as ctl, ExitStack() as cleanup:
        if split:
            pinned = mac_proxy["pin_gateway"](cleanup, ip, synthetic)
            tun_mode = pinned or synthetic or any((v[0] or "").startswith("utun") for v in baseline.values())
        ctl.connect(control_socket)
        session = vici.Session(ctl)
        username = credentials["username"] if credentials is not None else (
            input("观测账号 [baade.observer]: ").strip() or "baade.observer")
        for kind, owner, prompt in [("IKE", ip, "当天的预共享密钥"), ("XAUTH", username, "当天的观测密码")]:
            secret = credentials[kind] if credentials is not None else getpass.getpass(prompt + ": ")
            if not secret:
                raise ValueError("凭据为空。")
            key = name + "-" + kind
            session.load_shared({"id": key, "type": kind, "data": secret, "owners": [owner]})
            cleanup.callback(session.unload_shared, {"id": key})
        config = connection(ip, username, child, selectors, profile["group"])
        if split and not profile["dns"]:
            config["children"] = {}
        session.load_conn({name: config})
        cleanup.callback(session.unload_conn, {"name": name})
        # Use a fresh control connection for cleanup if Ctrl-C interrupts streaming.
        def stop():
            with socket.socket(socket.AF_UNIX) as other:
                other.connect(control_socket)
                disconnect(vici.Session(other), name)

        cleanup.callback(stop)
        if split and not profile["dns"]:
            with socket.socket(socket.AF_UNIX) as discovery:
                discovery.connect(control_socket)
                address = discover_dns(vici.Session(discovery), name, control_socket)
            if address == ip:
                raise ValueError("VPN 网关不能同时用作隧道内 DNS。")
            profile = {**profile, "dns": address}
            hosts["resolver"] = address
            selectors = sorted({value + "/32" for value in hosts.values()})
            config = connection(ip, username, child, selectors, profile["group"])
            session.load_conn({name: config})
        if full or split:
            exceptions = []
            if split:
                for domain in profile["domains"]:
                    exceptions.extend([domain, "*." + domain])
                exceptions.extend(sorted(set(hosts.values())))
            mac_proxy["bypass_lco"](cleanup, service_id, exceptions)
        dns_servers = []
        with socket.socket(socket.AF_UNIX) as starter:
            starter.connect(control_socket)
            for event in vici.Session(starter).initiate({"child": child, "timeout": "40000"}):
                if "msg" in event:
                    message = event["msg"].decode(errors="replace")
                    print(message, flush=True)
                    if (full or split) and message.startswith("installing ") and message.endswith(" as DNS server"):
                        address = ipaddress.ip_address(message.split()[1])
                        if address.version == 4:
                            dns_servers.append(str(address))
        if on_ready is None:
            print("VPN 已建立。保持本窗口打开，按回车或 Ctrl-C 断开。", flush=True)
        if full or split:
            if split:
                tunnel = check_split(session, name, child, selectors, mac_proxy["route_to"], baseline)
                if pinned and mac_proxy["route_to"](ip).get("interface", "").startswith("utun"):
                    raise RuntimeError(f"TUN: 网关路由被其他 VPN 接管，请在 Clash 中排除 {ip}/32。")
                dns_servers = [profile["dns"]]
            if dns_servers:
                resolver_options = "d.add ServerAddresses * " + " ".join(dns_servers)
                if split:
                    dns_module = runpy.run_path(str(Path(__file__).with_name("lco_dns.py")))
                    routes = dns_module["DomainRoutes"](name, config, child, tunnel,
                                                       mac_proxy["route_to"], ip, control_socket)
                    port = dns_module["serve"](cleanup, dns_servers, routes.ensure, profile["domains"],
                                               {k: v for k, v in hosts.items() if k != "resolver"})
                    resolver_options = f"d.add ServerAddresses * 127.0.0.1\nd.add ServerPort # {port}"
                    print(f"VPN 域名解析器已启动：127.0.0.1:{port}（UDP/TCP）。", flush=True)
                domains = '"" lco.cl' if full else " ".join(profile["domains"])
                if split and tun_mode:
                    # Exact names outrank a competing TUN's broader DNS scope.
                    # Only include hosts already covered by the selected profile.
                    exact = [h for h in hosts if h != "resolver" and h not in profile["domains"]]
                    domains = " ".join([domains, *exact])
                    print("TUN: 优先通过观测 VPN 解析匹配的主机名。", flush=True)
                key = f"State:/Network/Service/{name}/DNS"
                cleanup.callback(subprocess.run, ["/usr/sbin/scutil"], input=f"remove {key}\n",
                                 text=True, check=False)
                subprocess.run(["/usr/sbin/scutil"], text=True, check=True,
                               input="d.init\n" + resolver_options +
                                     f"\nd.add SupplementalMatchDomains * {domains}\n"
                                     "d.add SupplementalMatchDomainsNoSearch # 1\n"
                                     "d.add SearchOrder # 1\nset " + key + "\n")
                if split:
                    for delay in (0.05, 0.2, 0.5, 1):
                        time.sleep(delay)
                        if mac_proxy["store"](key).get("ServerPort") == str(port):
                            break
                    else:
                        raise RuntimeError("分流 DNS 设置未生效，请检查是否有其他 VPN 重新配置了 DNS。")
            if full:
                full_tunnel_status(session, name, child, ip, dns_servers)
            if on_ready is None:
                application_checks()
            effective = mac_proxy["store"]("State:/Network/Global/Proxies")
            active = [kind for kind in ("HTTP", "HTTPS", "SOCKS", "ProxyAutoConfig", "ProxyAutoDiscovery")
                      if effective.get(kind + "Enable") == "1"]
            print("系统仍启用代理：" + "、".join(active) if active else "macOS 系统代理已关闭。",
                  flush=True)
        else:
            portal()
        if sys.platform == "linux" and os.environ.get("LCO_BROWSER_PROXY") == "1":
            proxy = subprocess.Popen(["/usr/bin/microsocks", "-p", "1080"])
            cleanup.callback(proxy.terminate)
            time.sleep(0.15)
            if proxy.poll() is not None:
                raise RuntimeError("观测浏览器的本机代理启动失败。")
            with open("/tmp/observer-proxy-ready", "x"):
                pass
            print("请在 Mac 的另一个终端运行 ./observe browser 打开观测网页。", flush=True)
        if on_ready is not None:
            on_ready(name)
        wait_for_disconnect()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "connect", "portal", "split", "full"])
    args = parser.parse_args()
    if args.action == "check":
        return check()
    if args.action == "portal":
        return portal()
    if args.action in ("full", "split") and sys.platform != "darwin":
        parser.error("此模式需要在 Mac 本机运行。")
    def interrupt(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    if sys.platform == "darwin":
        engine = runpy.run_path(str(Path(__file__).with_name("vpn_engine.py")))["engine"]
        with engine() as control:
            return connect(full=args.action == "full", split=args.action == "split", control_socket=control)
    return connect()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit(130)
    except Exception as error:
        sys.exit(str(error))
