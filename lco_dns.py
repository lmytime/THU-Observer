"""Session-local IPv4 resolver for selected VPN DNS suffixes."""
import errno
import ipaddress
import socketserver
import struct
import threading
import time
from contextlib import ExitStack

import dns.exception
import dns.flags
import dns.message
import dns.name
import dns.rcode
import dns.rdataclass
import dns.rdatatype
import dns.resolver
import dns.rrset

ZONE = dns.name.from_text("lco.cl.")
FAKE_IP_NET = ipaddress.IPv4Network("198.18.0.0/15")


def answer(packet, resolver, ensure_routes, tcp, zones=(ZONE,), known=None):
    query = dns.message.from_wire(packet)
    reply = dns.message.make_response(query)
    reply.flags |= dns.flags.RA
    if len(query.question) != 1 or query.opcode() != 0:
        reply.set_rcode(dns.rcode.FORMERR)
    else:
        q = query.question[0]
        if q.rdclass != dns.rdataclass.IN or not any(q.name.is_subdomain(zone) for zone in zones):
            reply.set_rcode(dns.rcode.REFUSED)
        elif q.rdtype not in (dns.rdatatype.AAAA, dns.rdatatype.HTTPS,
                              dns.rdatatype.SVCB, dns.rdatatype.ANY):
            fallback = (known or {}).get(q.name) if q.rdtype == dns.rdatatype.A else None
            try:
                result = resolver.resolve(q.name, q.rdtype, raise_on_no_answer=False,
                                          lifetime=1.5 if fallback else resolver.lifetime)
                if result.rrset is not None:
                    if q.rdtype == dns.rdatatype.A:
                        addresses = [item.address for item in result]
                        ttl = result.chaining_result.minimum_ttl
                        if any(ipaddress.IPv4Address(ip) in FAKE_IP_NET for ip in addresses):
                            # A TUN DNS interceptor may answer in place of the
                            # observatory. Never install an IPsec route for its fake IP.
                            if not fallback:
                                raise ValueError("TUN 返回 Fake-IP，请检查 Clash 的 fake-ip-filter。")
                            print(f"TUN: {q.name} 返回 Fake-IP，使用预设地址。", flush=True)
                            addresses = [fallback]
                            ttl = 15
                        ensure_routes(addresses)
                        # Flatten aliases so the terminal A lookup stays inside this scope.
                        reply.answer.append(dns.rrset.from_text_list(
                            q.name, ttl, "IN", "A", addresses))
                    else:
                        reply.answer.extend(result.response.answer)
            except dns.resolver.NXDOMAIN:
                reply.set_rcode(dns.rcode.NXDOMAIN)
            except (dns.exception.Timeout, dns.resolver.NoNameservers):
                # Only use a packaged, already verified /32 when the LCO resolver is unavailable.
                if fallback:
                    reply.answer.append(dns.rrset.from_text(q.name, 15, "IN", "A", fallback))
                    print(f"VPN DNS 暂不可用，{q.name} 使用已验证的预设路由。", flush=True)
                else:
                    reply.set_rcode(dns.rcode.SERVFAIL)
                    print(f"VPN DNS 未响应：{q.name}", flush=True)
            except Exception as exc:
                print(f"VPN DNS {q.name}: {exc}", flush=True)
                reply.set_rcode(dns.rcode.SERVFAIL)
    limit = 65535 if tcp else max(512, min(query.payload, 1232))
    return reply.to_wire(max_size=limit, prefer_truncation=True)


class UDPHandler(socketserver.BaseRequestHandler):
    def handle(self):
        packet, sock = self.request
        try:
            sock.sendto(self.server.respond(packet, False), self.client_address)
        except dns.exception.DNSException:
            pass


class TCPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(6)
        try:
            while len(header := self.rfile.read(2)) == 2:
                size, = struct.unpack("!H", header)
                packet = self.rfile.read(size)
                if len(packet) != size:
                    return
                data = self.server.respond(packet, True)
                self.wfile.write(struct.pack("!H", len(data)) + data)
        except (OSError, dns.exception.DNSException):
            return


def serve(cleanup, nameservers, ensure_routes, domains=("lco.cl",), hosts=None):
    known = {dns.name.from_text(host + "."): address for host, address in (hosts or {}).items()}
    zones = tuple(dns.name.from_text(domain + ".") for domain in domains)
    resolver = dns.resolver.Resolver(configure=False)
    resolver.nameservers = nameservers
    resolver.lifetime = 4
    with ExitStack() as setup:
        for attempt in range(8):
            # A port allocated for TCP can already be occupied by another UDP service.
            tcp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), TCPHandler)
            try:
                udp = socketserver.ThreadingUDPServer(tcp.server_address, UDPHandler)
            except OSError as exc:
                tcp.server_close()
                if exc.errno != errno.EADDRINUSE or attempt == 7:
                    raise
            else:
                setup.enter_context(tcp)
                setup.enter_context(udp)
                break
        for server in (tcp, udp):
            server.daemon_threads = False
            server.respond = lambda data, stream: answer(data, resolver, ensure_routes, stream, zones, known)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            setup.callback(server.shutdown)
        cleanup.enter_context(setup.pop_all())
        return tcp.server_address[1]


class DomainRoutes:
    def __init__(self, name, config, child, tunnel, route_to, gateway, control_socket="/var/run/charon.vici"):
        self.name = name
        self.config = config
        self.child = child
        self.tunnel = tunnel
        self.route_to = route_to
        self.gateway = gateway
        self.control_socket = control_socket
        self.lock = threading.Lock()

    def ensure(self, addresses):
        import socket
        import vici

        with self.lock:
            wanted = set()
            for value in addresses:
                addr = ipaddress.IPv4Address(value)
                if str(addr) == self.gateway:
                    continue  # The outer IKE transport must stay on its original path.
                if (addr in FAKE_IP_NET or addr.is_loopback or addr.is_multicast or
                        addr.is_unspecified or addr.is_reserved or addr.is_link_local):
                    raise ValueError(f"不适合 VPN 选路的地址 {addr}")
                if self.route_to(value).get("interface") != self.tunnel:
                    wanted.add(value)
            if not wanted:
                return
            with socket.socket(socket.AF_UNIX) as sock:
                sock.connect(self.control_socket)
                session = vici.Session(sock)
                for value in sorted(wanted):
                    children = self.config["children"]
                    key = self.child + "-" + value
                    selectors = [value + "/32"]
                    candidate = {**self.config, "children": {
                        **children, key: {**children[self.child], "remote_ts": selectors},
                    }}
                    # Replace only this named profile. Keep earlier children for rekeys.
                    session.load_conn({self.name: candidate})
                    try:
                        list(session.initiate({"ike": self.name, "child": key, "timeout": "10000"}))
                        sas = [sa for entry in session.list_sas({"ike": self.name})
                               for sa in entry.get(self.name, {}).get("child-sas", {}).values()
                               if sa.get("name") == key.encode() and sa.get("state") == b"INSTALLED"]
                        expected = {ipaddress.IPv4Network(selectors[0])}
                        if not sas or any({ipaddress.IPv4Network(ts.decode()) for ts in sa["remote-ts"]}
                                          != expected for sa in sas):
                            raise RuntimeError("未确认按主机限定的 IPsec 策略")
                        for delay in (0, 0.2, 0.4, 0.8):
                            time.sleep(delay)
                            if self.route_to(value).get("interface") == self.tunnel:
                                break
                        else:
                            raise RuntimeError(f"{value} 的 VPN 路由尚未就绪")
                    except Exception:
                        try:
                            list(session.terminate({"child": key, "timeout": "5000"}))
                        finally:
                            session.load_conn({self.name: self.config})
                        raise
                    self.config = candidate
                    print(f"VPN 动态路由 {value}/32 → {self.tunnel}", flush=True)
