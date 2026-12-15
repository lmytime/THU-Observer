# THU Observer

**English** · [简体中文](README.zh-CN.md)

THU Observer is a macOS VPN client for remote observing. It starts IPsec connections over UDP 4500 and routes observatory traffic by domain. It includes a preset for Las Campanas Observatory (LCO) and supports custom profiles for other compatible observatories.

**[Download the universal macOS installer](https://github.com/lmytime/THU-Observer/releases/download/v0.2.1/THU-Observer-0.2.1-universal.pkg)** · [Release notes and checksum](https://github.com/lmytime/THU-Observer/releases/tag/v0.2.1)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/en/dark.png">
    <img src="docs/images/en/light.png" alt="THU Observer showing the LCO profile with VPN settings and the connection log collapsed by default" width="420">
  </picture>
</p>

## Get started

THU Observer runs on Apple silicon and Intel Macs with macOS 12 or later. The installer includes the runtime components. You don’t need to install Python, Docker, Homebrew or strongSwan separately.

1. If you’re upgrading, disconnect the observatory VPN and quit the previous version. Download the `.pkg` from the release page, verify its checksum and install it. This release lacks a Developer ID signature and Apple notarization, so macOS may block installation.
2. Open **THU Observer** from Applications. Select **LCO**, check the observing account and enter the password and shared secret the observatory provided for the day. You can save both in macOS Keychain.
3. Click **Connect** and approve the macOS authorization prompt. The app checks routing, DNS and the observatory portal in sequence. When you see **Portal reachable**, click **Open portal**. The website may still ask you to sign in.
4. When you finish observing, click **Disconnect** or quit the app. THU Observer removes the routes, DNS settings and system proxy exceptions it added for the session.

To verify the installer, download the `.pkg` and `SHA256SUMS` to the same directory and run this command there.

```sh
shasum -a 256 -c SHA256SUMS
```

## Set up another observatory

Click **+** to create a profile or expand [VPN settings](docs/images/en/settings.png) to edit an existing one. You can save multiple profiles and connect to one observatory at a time. Use only networks and accounts you’re authorized to access.

| Setting | What to enter |
| --- | --- |
| Server | The gateway hostname or IPv4 address provided by the observatory |
| Group name | Enter the group name if required. Leave it blank for the LCO preset |
| VPN domains | Separate domains with commas. For example, `*.example.org` includes the base domain and all its subdomains |
| VPN DNS | Enter the IPv4 address of the observatory’s DNS server. If you leave this blank, the bundled engine asks the gateway for it |
| Portal URL | Optionally enter an HTTPS URL within the VPN domains to enable automatic checks |

The gateway must support IKEv1 Main Mode over UDP 4500, a pre-shared key, XAuth and compatible IPv4 host routes. See the [compatibility guide](gui/README.md) for negotiation parameters. Confirm the settings for other observatories with their support teams.

## Split tunneling and troubleshooting

By default, the tunnel carries traffic to preset hosts and IPv4 addresses resolved from matching domains. Other traffic follows your existing network or personal proxy rules. Domains that share an IP address also share its route. Apps that use their own proxy or encrypted DNS may need separate exceptions.

**Clash Verge TUN** — Enable TUN before connecting to LCO. If Clash returns a Fake-IP for `vpn.lco.cl`, THU Observer uses the preset gateway. When a detected Fake-IP tunnel captures that gateway, the app temporarily routes only the gateway’s IPv4 address through the physical network. Disconnect and reconnect after switching TUN modes or networks.

If the log still reports a conflict, add `139.229.100.249/32` to [TUN route exclusions](https://wiki.metacubex.one/config/inbound/tun/#route-exclude-address). If the portal still resolves to a Fake-IP, exclude `+.lco.cl` from [Fake-IP allocation](https://wiki.metacubex.one/en/config/dns/#fake-ip-filter) in Clash’s default blacklist mode. Keep your existing rules. For a custom gateway, use the real IPv4 address or the domain exclusion supplied by your observatory.

**Administrator authorization** — Approve the first connection after opening the app. Reconnecting or switching profiles reuses the same helper until you quit or the helper exits. The app never saves your administrator password. Keychain storage applies only to observatory credentials.

| Symptom | What to check |
| --- | --- |
| The VPN fails to connect | Expand **Connection log**. Check gateway name resolution, whether UDP 4500 is already in use, macOS authorization and the day’s credentials |
| The VPN connects but the portal won’t open | Click **Check again** and verify the VPN DNS, VPN domains and portal URL |
| The portal check passes but the browser can’t open it | Check whether the browser’s proxy or secure DNS settings override system routing |

When [reporting an issue](https://github.com/lmytime/THU-Observer/issues), include your macOS version, processor type, app version and a redacted error message. Keep passwords, shared secrets, full connection logs and personal network settings out of public reports.

## Development

The native interface and helper processes live in [gui/src](gui/src). Python modules in the repository root manage sessions, DNS and proxy routing. The [build instructions](gui/README.md#rebuild-on-apple-silicon) list the dependencies for building the universal installer from source. The installer includes third-party license notices and a source archive in the app’s `Contents/Resources` directory.

With Python 3.14 installed, you can run the local simulations without observatory credentials.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./gui/tests/run.sh
```

After building, run `./gui/tests/run.sh dist/THU-Observer-0.2.1-universal.pkg` to also check the package contents, architectures, signatures and runtime components. This check uses dependencies installed with PyInstaller in the build environment.

To use the LCO preset from Terminal, install the app or a local copy of strongSwan, then run `./observe setup` followed by `./observe`. The command uses split tunneling by default. Press Return or Ctrl-C to disconnect.
