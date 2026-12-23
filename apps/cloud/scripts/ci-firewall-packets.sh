#!/usr/bin/env bash
# Only after the kernel fixture has installed the scoped policy in a fresh
# disposable network namespace. All addresses and listeners are synthetic.
set -Eeuo pipefail
trap 'echo "FAIL: packet fixture line $LINENO (exit $?)" >&2' ERR
self_ns=$(readlink /proc/self/ns/net)
main_ns=$(readlink /proc/1/ns/net)
[[ -n "$self_ns" && -n "$main_ns" && "$self_ns" != "$main_ns" ]]
[[ "$(/usr/sbin/ip -j link show | /usr/bin/python3 -c 'import json,sys; print(",".join(i["ifname"] for i in json.load(sys.stdin)))')" == lo ]]
/usr/sbin/iptables -C DOCKER-USER -i kcp-out -j KCP_REVIEW
/usr/sbin/ip6tables -C DOCKER-USER -i kcp-out -j DROP
children=()
cleanup() {
  for pid in "${children[@]}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${children[@]}"; do wait "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
/usr/bin/unshare --net -- /usr/bin/sleep 90 & app=$!; children+=("$app")
/usr/bin/unshare --net -- /usr/bin/sleep 90 & remote=$!; children+=("$remote")
wait_namespace() {
  local pid=$1 observed=''
  for _ in $(seq 1 20); do
    observed=$(/usr/bin/nsenter --target "$pid" --net -- /usr/bin/readlink /proc/self/ns/net 2>/dev/null || true)
    [[ -n "$observed" && "$observed" != "$self_ns" && "$observed" != "$main_ns" ]] && return 0
    sleep 0.1
  done
  return 1
}
wait_namespace "$app"
wait_namespace "$remote"
[[ "$(/usr/bin/nsenter --target "$app" --net -- /usr/bin/readlink /proc/self/ns/net)" != "$(/usr/bin/nsenter --target "$remote" --net -- /usr/bin/readlink /proc/self/ns/net)" ]]
app_ip(){ /usr/bin/nsenter --target "$app" --net -- /usr/sbin/ip "$@"; }
remote_ip(){ /usr/bin/nsenter --target "$remote" --net -- /usr/sbin/ip "$@"; }
/usr/sbin/ip link add kcp-out type veth peer name app0
/usr/sbin/ip link add eth0 type veth peer name remote0
/usr/sbin/ip link set app0 netns "$app"
/usr/sbin/ip link set remote0 netns "$remote"
/usr/sbin/ip link set lo up
/usr/sbin/ip addr add 10.200.0.1/24 dev kcp-out
/usr/sbin/ip addr add 10.201.0.1/24 dev eth0
/usr/sbin/ip -6 addr add fd42:1::1/64 dev kcp-out nodad
/usr/sbin/ip -6 addr add fd42:2::1/64 dev eth0 nodad
/usr/sbin/ip link set kcp-out up
/usr/sbin/ip link set eth0 up
app_ip link set lo up
app_ip addr add 10.200.0.2/24 dev app0
app_ip -6 addr add fd42:1::2/64 dev app0 nodad
app_ip link set app0 up
app_ip route add default via 10.200.0.1
app_ip -6 route add default via fd42:1::1
remote_ip link set lo up
remote_ip addr add 10.201.0.2/24 dev remote0
remote_ip addr add 11.0.0.2/32 dev lo
remote_ip addr add 192.0.2.2/32 dev lo
remote_ip -6 addr add fd42:2::2/64 dev remote0 nodad
remote_ip link set remote0 up
remote_ip route add 10.200.0.0/24 via 10.201.0.1
remote_ip -6 route add fd42:1::/64 via fd42:2::1
# INPUT intentionally drops all IPv6 from the app interface, including
# neighbor discovery. Seed only this isolated fixture's next-hop neighbor
# so the forwarded IPv6 packet actually reaches the FORWARD rule.
gateway_mac=$(/usr/sbin/ip -j link show dev kcp-out | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["address"])')
app_ip -6 neigh replace fd42:1::1 lladdr "$gateway_mac" nud permanent dev app0
# No physical device exists here: even the synthetic public-range address
# terminates on a local veth peer and cannot contact the Internet.
/usr/sbin/ip route add default via 10.201.0.2
/usr/sbin/sysctl -qw net.ipv4.ip_forward=1
/usr/sbin/sysctl -qw net.ipv6.conf.all.forwarding=1

/usr/bin/nsenter --target "$remote" --net -- /usr/bin/python3 -c '
import socket, select
listeners=[]
for family,address,port in [(socket.AF_INET,"11.0.0.2",443),(socket.AF_INET,"11.0.0.2",444),(socket.AF_INET,"192.0.2.2",443),(socket.AF_INET6,"fd42:2::2",443)]:
    listener=socket.socket(family,socket.SOCK_STREAM)
    listener.bind((address,port))
    listener.listen(8)
    listeners.append(listener)
while True:
    ready,_,_=select.select(listeners,[],[],1)
    for listener in ready:
        conn,_=listener.accept()
        with conn: conn.sendall(b"fixture")
' >/dev/null 2>&1 & children+=("$!")
/usr/bin/python3 -m http.server 443 --bind 10.200.0.1 >/dev/null 2>&1 & children+=("$!")
probe='import socket,sys
try:
    with socket.create_connection((sys.argv[1],int(sys.argv[2])),timeout=1) as connection:
        if sys.argv[3]=="fixture" and connection.recv(7)!=b"fixture": sys.exit(4)
except TimeoutError:
    sys.exit(3)
except OSError:
    sys.exit(4)
'
# Verify all four remote listeners exist independent of forwarding; establish
# positive control for the local listener too.
for _ in $(seq 1 15); do
  if /usr/bin/nsenter --target "$remote" --net -- /usr/bin/python3 -c "$probe" 11.0.0.2 443 fixture; then break; fi
  sleep 0.1
done
for endpoint in '11.0.0.2 443' '11.0.0.2 444' '192.0.2.2 443' 'fd42:2::2 443'; do
  read -r address port <<< "$endpoint"
  /usr/bin/nsenter --target "$remote" --net -- /usr/bin/python3 -c "$probe" "$address" "$port" fixture
done
# The local http.server also starts in the background and can still be binding.
for _ in $(seq 1 50); do
  if /usr/bin/python3 -c "$probe" 10.200.0.1 443 local; then break; fi
  sleep 0.1
done
/usr/bin/python3 -c "$probe" 10.200.0.1 443 local
/usr/bin/nsenter --target "$app" --net -- /usr/bin/python3 -c "$probe" 11.0.0.2 443 fixture
echo "PASS: TCP/443 positive control"
expect_drop() {
  local address=$1 port=$2 rc=0
  /usr/bin/nsenter --target "$app" --net -- /usr/bin/python3 -c "$probe" "$address" "$port" local || rc=$?
  [[ "$rc" == 3 ]]
  echo "PASS: $address:$port timed out (drop candidate)"
}
expect_drop 192.0.2.2 443
expect_drop 11.0.0.2 444
expect_drop 10.200.0.1 443
expect_drop fd42:2::2 443
# Match complete rule identities in save output rather than the display
# table's column positions. Every negative probe must increment its rule.
v4=$(/usr/sbin/iptables-save -c -t filter)
v6=$(/usr/sbin/ip6tables-save -c -t filter)
require_counter() {
  local table=$1 pattern=$2 label=$3
  if ! grep -Eq "^\[[1-9][0-9]*:[1-9][0-9]*\] $pattern$" <<< "$table"; then
    printf 'FAIL: no packet counter for %s\n%s\n' "$label" "$table" >&2
    return 1
  fi
  echo "PASS: counter $label"
}
require_counter "$v4" '-A KCP_REVIEW .*--dport 443 .* -j RETURN' 'TCP/443'
require_counter "$v4" '-A KCP_REVIEW -d 192\.0\.2\.0/24 -j DROP' 'reserved IPv4'
require_counter "$v4" '-A KCP_REVIEW -j DROP' 'terminal drop'
require_counter "$v4" '-A INPUT -i kcp-out -j DROP' 'host INPUT'
require_counter "$v6" '-A DOCKER-USER -i kcp-out -j DROP' 'IPv6 forwarding'
echo 'PASS: synthetic public IPv4 TCP/443 reaches listener; reserved IPv4, other port, host INPUT and IPv6 blocked with kernel counters'
