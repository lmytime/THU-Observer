#!/bin/sh
set -eu
# Keep IKE packets and replies to the published browser port on the Docker bridge.
gateway_ip=$(getent ahostsv4 vpn.lco.cl | awk 'NR==1 {print $1}')
test -n "$gateway_ip"
# Query the resolver assigned to the observing VPN directly from this namespace.
printf 'nameserver 10.8.8.11\noptions timeout:3 attempts:2\n' > /etc/resolv.conf
ip rule add priority 90 to "$gateway_ip/32" lookup main
ip rule add priority 91 ipproto tcp sport 1080 lookup main
/usr/lib/ipsec/charon >/tmp/charon.log 2>&1 &
for wait_step in 1 2 3 4 5 6 7 8 9 10; do
    [ -S /var/run/charon.vici ] && break
    sleep 0.3
done
if [ ! -S /var/run/charon.vici ]; then cat /tmp/charon.log >&2; exit 1; fi
exec python -I /app/lco_vpn.py connect
