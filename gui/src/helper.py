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


def connect_once(raw, stopped):
    fields = json.loads(raw)
    if not isinstance(fields, dict):
        raise ValueError("Invalid VPN profile.")
    for key in ("username", "IKE", "XAUTH"):
        value = fields.get(key)
        if not isinstance(value, str) or not value or any(ord(c) < 32 for c in value):
            raise ValueError("Enter all three credentials using a single line each.")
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


def serve_ui(channel):
    """One private channel per app launch. Never accept commands on a public socket."""
    thread = None
    idle = threading.Event()
    idle.set()
    stopped = threading.Event()

    def run(request, cancel):
        try:
            connect_once(request, cancel)
            result = "@LCO_STOPPED@"
        except Exception as exc:
            print("@LCO_ERROR@", " ".join(str(exc).splitlines()), flush=True)
            result = "@LCO_FAILED@"
        # Both the engine and all network changes have left their context managers.
        idle.set()
        print(result, flush=True)

    try:
        while raw := channel.readline(8193):
            if len(raw) > 8192 or not raw.endswith(b"\n"):
                raise ValueError("Missing or oversized credential message.")
            if raw == b"stop\n":
                stopped.set()
                continue
            if not idle.is_set():
                raise ValueError("A VPN session is already active.")
            if thread:
                thread.join()
            idle.clear()
            stopped = threading.Event()
            thread = threading.Thread(target=run, args=(raw, stopped))
            thread.start()
            del raw
    finally:
        # Quit, crash or a closed GUI pipe all revoke the session.
        stopped.set()
        if thread:
            thread.join()


def session():
    if os.geteuid() != 0:
        raise RuntimeError("Administrator authorization is required.")
    os.setuid(0)
    os.umask(0o077)
    os.chdir("/")
    with open(0, "rb", buffering=0, closefd=False) as channel:
        serve_ui(channel)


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
