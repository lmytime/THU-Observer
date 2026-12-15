"""Exercise competing macOS TUN interfaces and Fake-IP DNS without changing routes."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dns.message
import dns.name
import dns.rcode
import dns.rrset

import lco_dns
import lco_vpn as vpn
import mac_proxy

with patch.object(vpn.socket, "gethostbyname", return_value="198.18.0.7"):
    assert vpn.resolve_gateway("vpn.lco.cl", True) == (vpn.LCO_GATEWAY_IPV4, True)
    for host, split in [("vpn.example.edu", True), ("vpn.lco.cl", False)]:
        try:
            vpn.resolve_gateway(host, split)
        except RuntimeError:
            continue
        raise AssertionError("Never send credentials to a synthetic address")
with patch.object(vpn.socket, "gethostbyname", return_value="192.0.2.7"):
    assert vpn.resolve_gateway("vpn.lco.cl", True) == ("192.0.2.7", False)

gw = vpn.LCO_GATEWAY_IPV4
tun = {"interface": "utun7", "destination": "128.0.0.0", "gateway": "198.18.0.1"}
router = "192.168.10.1"
uplink = {"interface": "en5", "gateway": router}
owned = {**uplink, "destination": gw, "flags": "<UP,GATEWAY,HOST,DONE,STATIC>"}


def command(args, **kwargs):
    if args[0] == "/sbin/ifconfig":
        return SimpleNamespace(stdout="utun7: flags\n    inet 198.18.0.1 --> 198.18.0.1\n")
    if args[0] == "/usr/sbin/netstat":
        return SimpleNamespace(stdout=f"default 198.18.0.1 UGScg utun7\ndefault {router} UGScIg en5\n")
    assert args[0] == "/sbin/route" and args[3:6] == ["-inet", "-host", gw]
    return SimpleNamespace(returncode=0, stderr="")


for final, expected in [(owned, ["add", "delete"]), (tun, ["add"])]:
    with patch.object(mac_proxy, "route_to", side_effect=[tun, uplink, uplink, owned, final]), \
            patch.object(mac_proxy, "store", return_value={"PrimaryInterface": "utun7"}), \
            patch.object(mac_proxy.subprocess, "run", side_effect=command) as run:
        with ExitStack() as stack:
            assert mac_proxy.pin_gateway(stack, gw)
        assert [c.args[0][2] for c in run.call_args_list if c.args[0][0] == "/sbin/route"] == expected

with patch.object(mac_proxy, "route_to", return_value=uplink), \
        patch.object(mac_proxy.subprocess, "run") as run, ExitStack() as stack:
    assert not mac_proxy.pin_gateway(stack, gw, True)
    run.assert_not_called()
with patch.object(mac_proxy, "route_to", return_value=tun), \
        patch.object(mac_proxy.subprocess, "run", return_value=Mock(stdout="inet 10.1.1.1")) as run, \
        ExitStack() as stack:
    assert not mac_proxy.pin_gateway(stack, gw)
    assert run.call_count == 1

host = "observer.lco.cl"
rr = dns.rrset.from_text(host + ".", 600, "IN", "A", "198.19.2.3")
result = Mock(rrset=rr, chaining_result=SimpleNamespace(minimum_ttl=600))
result.__iter__ = lambda self: iter(rr)
resolver = Mock()
resolver.resolve.return_value = result
wire = dns.message.make_query(host, "A").to_wire()
routes = []
for known in ({}, {dns.name.from_text(host): "10.88.8.21"}):
    result_wire = lco_dns.answer(wire, resolver, routes.extend, False, known=known)
    reply = dns.message.from_wire(result_wire)
    if known:
        assert reply.answer[0][0].address == "10.88.8.21" and reply.answer[0].ttl == 15
        assert routes == ["10.88.8.21"]
    else:
        assert not routes and reply.rcode() == dns.rcode.SERVFAIL
print("Gateway selection, scoped TUN route ownership and Fake-IP DNS tests passed")
