"""Privileged THU Observer session worker. The UI owns the full-duplex control pipe."""
import json
import os
import signal
import socket
import sys
import threading

import lco_dns
import lco_vpn
import mac_proxy
import vici

from vpn_engine import engine, packaged_daemon


def session():
    if os.geteuid() != 0:
        raise RuntimeError("Administrator authorization is required.")
    os.setuid(0)
    os.umask(0o077)
    os.chdir("/")
    channel = open(0, "rb", buffering=0, closefd=False)
    raw = channel.readline(8193)
    if len(raw) > 8192 or not raw.endswith(b"\n"):
        raise ValueError("Missing or oversized credential message.")
    fields = json.loads(raw)
    for key in ("username", "IKE", "XAUTH"):
        value = fields[key]
        if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
            raise ValueError("Enter all three credentials using a single line each.")
    stopped = threading.Event()

    def watch_ui():
        # EOF also covers forced quit or a crash of the GUI.
        try:
            channel.read(1)
        finally:
            stopped.set()

    threading.Thread(target=watch_ui, daemon=True).start()
    profile = lco_vpn.profile_settings(fields)
    with engine(request_dns=not profile["dns"]) as control:
        def ready(name):
            nonlocal active_name
            active_name = name
            print("@LCO_READY@", flush=True)

        def wait():
            while not stopped.wait(4):
                with socket.socket(socket.AF_UNIX) as ctl:
                    ctl.settimeout(4)
                    ctl.connect(control)
                    sas = vici.Session(ctl).list_sas({"ike": active_name})
                    if not any(sa.get(active_name, {}).get("state") == b"ESTABLISHED" for sa in sas):
                        raise RuntimeError("The observatory disconnected. Connect again to resume.")

        active_name = None
        if not stopped.is_set():
            lco_vpn.connect(split=True, credentials=fields, profile=profile, on_ready=ready,
                            wait_for_disconnect=wait, control_socket=control)
    print("@LCO_STOPPED@", flush=True)


def main():
    sys.stdout.reconfigure(line_buffering=True)
    if sys.argv[1:] == ["self-test"]:
        import dns.message
        query = dns.message.make_query("observer.lco.cl", "A")
        assert lco_dns.ZONE.is_superdomain(query.question[0].name)
        assert lco_vpn.split_hosts()
        assert packaged_daemon().is_file()
        print("THU Observer runtime OK")
    elif sys.argv[1:] == ["session"]:
        session()
    elif sys.argv[1:2] == ["proxy-guard"] and len(sys.argv) >= 3:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
        mac_proxy.guard(sys.argv[2], sys.argv[3:])
    else:
        raise ValueError("Unknown helper command.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        prefix = "ERROR" if sys.argv[1:2] == ["proxy-guard"] else "@LCO_ERROR@"
        print(f"{prefix} {exc}", flush=True)
        sys.exit(1)
