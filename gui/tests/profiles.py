"""Exercise split routing, engine startup and cleanup without a live VPN."""
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
import tempfile
import dns.message
import dns.rrset
import dns.name
import dns.rcode
import lco_vpn as vpn
import lco_dns
import vpn_engine
import vici

fields = dict(
    server="vpn.example.edu",
    domains="*.Example.EDU., test.example.net，example.edu",
    group="Observer",
    dns="10.8.0.2",
)
profile = vpn.profile_settings(fields)
assert profile["domains"] == ["example.edu", "test.example.net"]
assert vpn.profile_hosts(profile) == {"resolver": "10.8.0.2"}
assert vpn.profile_settings(dict(fields, dns=""))["dns"] == ""
assert (
    vpn.connection("192.0.2.3", "u", "c", ["10.8.0.2/32"], "Observer")["local-1"]["id"]
    == "keyid:Observer"
)
for bad in (
    "*",
    "https://example.org",
    "example.org\nset State:/",
    ".com",
    "-invalid.net",
    "1.2.3.4",
    "",
):
    try:
        vpn.profile_settings(dict(fields, domains=bad))
    except ValueError:
        continue
    raise AssertionError(bad)
lco = vpn.profile_settings(
    dict(fields, server="vpn.lco.cl", domains="*.lco.cl", dns="10.8.8.11", group="")
)
assert set(vpn.profile_hosts(lco).values()) == set(vpn.split_hosts().values())
assert len(vpn.profile_hosts(dict(lco, domains=["observer.lco.cl"]))) == 2
zones = tuple(dns.name.from_text(zone + ".") for zone in profile["domains"])
resolver = Mock()
rr = dns.rrset.from_text("foo.example.edu.", 30, "IN", "A", "10.1.1.2")
resolver.resolve.return_value = type(
    "Answer",
    (),
    {
        "rrset": rr,
        "chaining_result": SimpleNamespace(minimum_ttl=30),
        "__iter__": lambda self: iter(rr),
    },
)()
for host, matches in (
    ("example.edu", True),
    ("foo.bar.Example.edu", True),
    ("a.test.example.net", True),
    ("b.example.net", False),
    ("notexample.edu", False),
    ("example.edu.other.org", False),
    ("lco.cl", False),
):
    routed = []
    wire = dns.message.make_query(host, "A").to_wire()
    response = dns.message.from_wire(lco_dns.answer(wire, resolver, routed.extend, False, zones))
    assert (response.rcode() == dns.rcode.NOERROR) == matches
    assert routed == (["10.1.1.2"] if matches else [])
print("Domain filtering, routing, invalid inputs and LCO compatibility OK")
with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    private = tmp / "charon.vici"
    with patch.object(vpn_engine, "RUNTIME", tmp), patch.object(
        vpn_engine, "DNS_FILE", tmp / "resolv.conf"
    ), patch.object(vpn_engine, "responsive", side_effect=[False, False, True]), patch.object(
        vpn_engine, "packaged_daemon", return_value=tmp / "charon"
    ), patch.object(
        vpn_engine.subprocess, "Popen"
    ) as launch, patch.object(
        Path, "lstat", return_value=SimpleNamespace(st_uid=0, st_mode=0o40700)
    ):
        launch.return_value.poll.return_value = None
        with vpn_engine.engine(True) as control:
            assert control == str(private)
            assert "resolve" in (tmp / "strongswan.conf").read_text()
        launch.return_value.terminate.assert_called_once()
        launch.return_value.wait.assert_called_once()
    with patch.object(vpn_engine, "RUNTIME", tmp), patch.object(
        vpn_engine, "responsive", return_value=True
    ), patch.object(vpn_engine.subprocess, "Popen") as launch, patch.object(
        Path, "lstat", return_value=SimpleNamespace(st_uid=0, st_mode=0o40700)
    ):
        with vpn_engine.engine() as control:
            assert control == str(vpn_engine.SHARED)
        launch.assert_not_called()
    (tmp / "resolv.conf").write_text("nameserver 10.8.0.2\n")
    session = Mock()
    session.initiate.return_value = []
    assert vpn.discover_dns(session, "sample", str(private)) == "10.8.0.2"
    for current in (lco, profile, dict(profile, dns="")):
        with ExitStack() as stack:
            client = Mock()
            stack.enter_context(patch.object(vici, "Session", return_value=client))
            stack.enter_context(patch.object(vpn.socket, "socket"))
            stack.enter_context(patch.object(vpn.socket, "gethostbyname", return_value="192.0.2.3"))
            stack.enter_context(patch.object(vpn, "check_split", return_value="utun9"))
            scutil = stack.enter_context(patch.object(vpn.subprocess, "run"))
            bypass = Mock()
            serve = Mock(return_value=8888)
            proxy = {
                "store": lambda key: {"PrimaryService": "Service", "ServerPort": "8888"},
                "route_to": lambda ip: {},
                "pin_gateway": Mock(return_value=False),
                "bypass_lco": bypass,
            }
            stack.enter_context(
                patch.object(
                    vpn.runpy,
                    "run_path",
                    side_effect=[proxy, {"serve": serve, "DomainRoutes": Mock()}],
                )
            )
            client.initiate.return_value = []
            client.list_sas.return_value = []
            ready = Mock()
            vpn.connect(
                split=True,
                credentials={"username": "test", "IKE": "dummy", "XAUTH": "example"},
                profile=current,
                on_ready=ready,
                wait_for_disconnect=lambda: None,
                control_socket=str(private),
            )
            ready.assert_called_once()
            assert serve.call_args.args[3] == current["domains"]
            for domain in current["domains"]:
                assert "*." + domain in bypass.call_args.args[-1]
            assert " ".join(current["domains"]) in scutil.call_args_list[0].kwargs["input"]
            assert "remove State:" in scutil.call_args_list[1].kwargs["input"]
            assert client.unload_shared.call_count == 2
            for call in client.load_conn.call_args_list:
                conf = next(iter(call.args[0].values()))
                assert conf["remote_port"] == "4500" and conf["local_port"] == "4500"
                for child in conf["children"].values():
                    assert all(ts.endswith("/32") for ts in child["remote_ts"])
print("Simulated cold start, reuse, DNS discovery, profile connection and cleanup OK")
