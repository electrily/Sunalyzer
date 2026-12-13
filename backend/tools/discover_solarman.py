'''Finds Solarman WiFi/LAN data loggers (Deye, Sunsynk, Sol-Ark, some Solis)
on the local network and prints their IP address, MAC and logger serial -
the values needed for the "solarman" connection in config.yml.

Usage (on the host, or inside the container):
    python backend/tools/discover_solarman.py [broadcast_address]

The loggers answer a UDP broadcast on port 48899. Run this from the same
network segment as the dongle (Docker: use host networking or run it on the
host), as broadcasts are not routed.
'''
import socket
import sys

DISCOVERY_PORT = 48899
DISCOVERY_MESSAGE = b"WIFIKIT-214028-READ"


def parse_reply(data):
    '''Parses an "ip,mac,serial" reply. Returns a dict or None.'''
    try:
        ip, mac, serial = data.decode('ascii').strip().split(',')[:3]
        return {'ip': ip, 'mac': mac, 'serial': int(serial)}
    except (UnicodeDecodeError, ValueError):
        return None


def discover(broadcast='255.255.255.255', timeout_s=3.0):
    found = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(timeout_s)
    try:
        sock.sendto(DISCOVERY_MESSAGE, (broadcast, DISCOVERY_PORT))
        while True:
            try:
                data, _ = sock.recvfrom(1024)
            except socket.timeout:
                break
            logger = parse_reply(data)
            if logger:
                found[logger['serial']] = logger
    finally:
        sock.close()
    return list(found.values())


def local_ip():
    '''Returns this computer's LAN address (no packets are sent).'''
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(('192.0.2.1', 9))  # TEST-NET address, never contacted
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


def broadcast_hint():
    '''Suggests the /24 broadcast address for this computer's network.'''
    ip = local_ip()
    if not ip:
        return "your subnet's broadcast address, e.g. 192.168.1.255"
    return f"{ip.rsplit('.', 1)[0]}.255 (this computer is {ip}, assuming a /24 network)"


if __name__ == '__main__':
    try:
        loggers = discover(*sys.argv[1:2])
    except OSError as e:
        sys.exit(
            f"Could not send the discovery broadcast: {e}\n"
            "Check that this computer is on the same network (router/WiFi)\n"
            "as the data logger, not on a phone hotspot or VPN. On macOS,\n"
            "also allow your terminal app under System Settings > Privacy &\n"
            "Security > Local Network, then reopen it. Or pass the broadcast\n"
            f"address explicitly: {broadcast_hint()}")
    if not loggers:
        print("No Solarman loggers answered. Check that the logger is on the "
              f"same network as this computer ({local_ip() or 'unknown IP'}).")
    for logger in loggers:
        print(f"host_name: {logger['ip']}  logger_serial: {logger['serial']}"
              f"  (mac {logger['mac']})")
