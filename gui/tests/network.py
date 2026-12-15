"""Check interface enumeration, delayed routing and the local DNS server."""
from contextlib import ExitStack
from unittest.mock import Mock, patch
import errno
import socket
import socketserver
import subprocess
import dns.query
import dns.name
import dns.message
import dns.rcode
import dns.exception
import dns.resolver
import lco_dns
import mac_proxy
import lco_vpn


def services(primary):
    with patch.object(
        mac_proxy.subprocess,
        "run",
        return_value=Mock(
            stdout="State:/Network/Service/7E868B3E-1516-4502-93E6-E20F81CCFFD1/IPv4"
        ),
    ), patch.object(mac_proxy, "store", return_value={"DeviceName": "bridge1"}):
        assert mac_proxy.active_services(primary) == ["7E868B3E-1516-4502-93E6-E20F81CCFFD1"]


for primary in ["", "VPN-Service", "7E868B3E-1516-4502-93E6-E20F81CCFFD1"]:
    services(primary)
print("Missing primary service, non-UUID service and bridged interface passed")
with ExitStack() as cleanup:
    real_udp = socketserver.ThreadingUDPServer
    udp = Mock(side_effect=[OSError(errno.EADDRINUSE, "Busy"), None])

    def bind(*args):
        udp(*args)
        return real_udp(*args)

    cleanup.enter_context(patch.object(socketserver, "ThreadingUDPServer", side_effect=bind))
    lookup = cleanup.enter_context(
        patch.object(dns.resolver.Resolver, "resolve", side_effect=dns.exception.Timeout)
    )
    port = lco_dns.serve(
        cleanup, ["10.8.8.11"], lambda ips: None, ["lco.cl"], {"observer.lco.cl": "10.88.8.21"}
    )
    assert udp.call_count == 2
    for method in (dns.query.udp, dns.query.tcp):

        def query(host):
            return method(dns.message.make_query(host, "A"), "127.0.0.1", port=port, timeout=2)

        assert query("observer.lco.cl").answer[0][0].address == "10.88.8.21"
        assert query("unknown.lco.cl").rcode() == dns.rcode.SERVFAIL
        assert query("outsidelco.cl").rcode() == dns.rcode.REFUSED
    lookup.side_effect = dns.resolver.NXDOMAIN
    assert query("observer.lco.cl").rcode() == dns.rcode.NXDOMAIN
print("UDP/TCP port collision retry, seeded fallback, timeout, NXDOMAIN and refusal passed")
session = Mock()
session.list_sas.return_value = [
    {
        "name": {
            "local-vips": [b"10.2.3.4"],
            "child-sas": {
                "a": {"name": b"child", "state": b"INSTALLED", "remote-ts": [b"10.8.8.11/32"]}
            },
        }
    }
]
route = Mock(side_effect=[{"interface": "lo0"}, {"interface": "en5"}, {"interface": "utun12"}])
with patch.object(
    subprocess, "run", return_value=Mock(stdout="utun12: flags\n    inet 10.2.3.4 --> 10.2.3.4\n")
):
    assert lco_vpn.check_split(session, "name", "child", ["10.8.8.11/32"], route, {}) == "utun12"
print("Loopback virtual IP and delayed host route passed")
