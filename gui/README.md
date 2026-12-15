# THU Observer 0.2.1

Install the universal package on Intel or Apple Silicon Macs running macOS 12 or later. Quit the previous version before installing. Open THU Observer from Applications. The older LCO Observer app can coexist with this release. Disconnect other observing sessions before connecting. An existing personal proxy can stay enabled.

Select **LCO** for the working Las Campanas settings. Enter the current password and shared secret. Leave the group field blank to use the original LCO handshake. Select **Connect**, authorize the system prompt, then wait for **Connected**. **Open portal** opens the configured website. Disconnect or quit to release the session. Cancellation during negotiation can take until the handshake times out.

Open **VPN settings** to edit the selected profile. Use **+** to create another VPN. Enter its display name, server host or IPv4, account, group name if required, and routing domains. **Save** stores the configuration. Use **−** to remove the selected configuration and its saved credentials. You can connect to one observatory VPN at a time.

The gateway must accept IKEv1 Main Mode over UDP 4500 with a shared secret, XAuth, AES-256/SHA-256 and MODP 1024, and IPv4 host selectors. A supplied group name is sent as an IKE key ID. Check the gateway settings with the observatory. Other sites, including CTIO, require their own settings and have not been verified.

## Connection checks

The header shows the VPN state. For a configured portal inside the routing domains, the app checks an HTTPS HEAD request without following login redirects. If it fails, the app compares the result with a direct IPv4 request. **Check again** repeats this test. **Connection log** shows the negotiation and network diagnostics. The log may include account names, addresses and hostnames.

A local proxy may use synthetic DNS results. Set the gateway domain to resolve to its real address. If only the browser fails, check its own proxy and secure DNS overrides. When the LCO resolver times out, only bundled hostnames with verified VPN routes get a short-lived fallback address.

For Clash Verge, enable TUN before starting the observatory session. The LCO preset recognizes Fake-IP results in 198.18.0.0/15. It uses the known gateway 139.229.100.249 if the gateway name returns a synthetic address. A temporary host route keeps the outer IPsec connection on the physical network when a detected Fake-IP TUN captures it. The app removes its own host route on disconnect. If Clash still takes over, exclude the gateway /32 from TUN routing and exempt the observatory domains from Fake-IP allocation. Reconnect after changing networks or toggling TUN.

## Routing

Enter comma-separated DNS suffixes. Both example.org and *.example.org include the base domain and all subdomains. Use a single hostname to narrow the scope. Ordinary traffic continues to use the existing network and proxy rules. The optional portal must use HTTPS.

When known, enter the observatory DNS IPv4 address. With a blank DNS field the bundled engine first requests a server from the gateway. If discovery fails or a system strongSwan daemon is already in use, supply the address manually. LCO includes its DNS and host routes. Other destinations get host routes on demand through the macOS resolver. Names sharing a destination IP share its route. Applications using independent proxies or DNS over HTTPS may need matching exceptions.

## Credentials

Saving is off by default. Check **Save password and shared secret in Keychain** and click **Save** or **Connect** to store both values in your macOS login keychain. Uncheck and save to remove them. Changing the server, account or group clears previously loaded credentials. Administrator authorization for VPN setup is handled by macOS.

The first connection starts an authorized helper dedicated to the running app. Disconnecting releases the VPN session and network settings. Reconnects reuse the helper until you quit or the helper exits. The app does not store the administrator password.

The installer places the app in Applications and private executables under /Library/PrivilegedHelperTools/org.thu-observer.client. A responsive local charon service is reused. Otherwise the bundled process runs for the session. The installer is unsigned. The executables have local ad hoc signatures.

## Rebuild on Apple Silicon

Use Xcode command line tools, Rosetta 2 for Intel build checks, pkg-config and Homebrew Python 3.14 with openssl@3, zstd, mpdecimal and xz. The build extracts the checksum-verified universal Python framework locally and compiles GMP and strongSwan for both architectures. From the extracted source directory run

    python3.14 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt pyinstaller==6.22.3
    ./gui/build.sh

The installer includes component licenses and sources in THU Observer.app/Contents/Resources.
