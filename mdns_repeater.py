#!/usr/bin/env python3
"""mdns_repeater - optional companion to ssdp_relay.py: lets the Sonos app and Spotify Connect find
the players from another VLAN. See README.md.

Runs on a host with one leg in each VLAN. Every mDNS datagram (UDP 5353) that arrives from a host on
one leg's net and mentions a Sonos or Spotify Connect name is sent, byte for byte, to
224.0.0.251:5353 on every other leg. Nothing is parsed, cached or rewritten.

Why not avahi's reflector: on the original installation it answered the phone from its own cache - TXT
and SRV but no A record, so the app knew the player's name and not its address - and it added its cached
records to the forwarded query as known answers, so the players kept quiet. The app found the players
now and then. Forwarding the datagrams themselves keeps the players' own answers, additional records
(the A) included.

A query sent with the unicast-response bit is answered by the player to this host (it sent the
query on), which arrives here from the player's net and goes out on the other legs as multicast:
the phone takes a multicast answer as well. All logic is in `Repeater` (pure, unit-tested in
tests/test_mdns_repeater.py); `main()` is the socket loop. Standard library only; Python 3.9+; Linux.
"""
import ipaddress, json, logging, os, select, socket, struct, sys, time

LOG = logging.getLogger('mdns-repeater')
MDNS_GROUP = '224.0.0.251'
MDNS_PORT = 5353
IP_PKTINFO = 8

DEFAULT_CONFIG = {
    'legs': {},          # this host's address on each leg -> that leg's net, e.g. {"192.0.2.22": "192.0.2.0/24"}
    # a datagram is repeated only if it contains one of these: the services, and the players' names
    # in answers to an instance or host question (RINCON_... instance, Sonos-xxxx.local host)
    'filters': [b'_sonos', b'_spotify-connect', b'RINCON_', b'Sonos-'],
}


class Repeater:
    def __init__(self, cfg):
        self.cfg = dict(DEFAULT_CONFIG)
        self.cfg.update(cfg)
        self.legs = {ip: ipaddress.ip_network(net) for ip, net in self.cfg['legs'].items()}
        self.filters = [f if isinstance(f, bytes) else f.encode() for f in self.cfg['filters']]
        self.counts = {'forwarded': 0, 'filtered': 0, 'own': 0, 'foreign': 0}

    def leg_of(self, ip):
        a = ipaddress.ip_address(ip)
        for leg, net in self.legs.items():
            if a in net:
                return leg
        return None

    def on_packet(self, data, src):
        """-> [(data, leg_ip)]: send `data` to the mDNS group out of the leg with that address."""
        if src[0] in self.legs:
            self.counts['own'] += 1
            return []
        came_in = self.leg_of(src[0])
        if came_in is None:
            self.counts['foreign'] += 1
            return []
        if not any(f in data for f in self.filters):
            self.counts['filtered'] += 1
            return []
        self.counts['forwarded'] += 1
        return [(data, leg) for leg in self.legs if leg != came_in]


def open_socket(legs):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('', MDNS_PORT))
    for ip in legs:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                     struct.pack('4s4s', socket.inet_aton(MDNS_GROUP), socket.inet_aton(ip)))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)   # RFC 6762: mDNS is sent with TTL 255
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)    # never hear our own sends
    return s


def main(argv):
    cfg_path = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json')
    with open(cfg_path) as f:
        cfg = json.load(f).get('mdns', {})
    logging.basicConfig(level=logging.DEBUG if os.environ.get('SONOS_RELAY_DEBUG') else logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s', stream=sys.stdout)
    rep = Repeater(cfg)
    if len(rep.legs) < 2:
        LOG.error('need two legs in config "mdns.legs", have %s', cfg.get('legs'))
        sys.exit(2)
    sock = open_socket(rep.legs)
    LOG.info('repeating mDNS between %s, filters %s', ', '.join('%s (%s)' % kv for kv in rep.legs.items()),
             [f.decode() for f in rep.filters])
    last_summary = time.time()
    while True:
        rl, _, _ = select.select([sock], [], [], 5.0)
        if rl:
            data, src = sock.recvfrom(9000)
            for payload, leg in rep.on_packet(data, src):
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(leg))
                    sock.sendto(payload, (MDNS_GROUP, MDNS_PORT))
                    LOG.debug('%d bytes from %s -> %s', len(payload), src[0], leg)
                except OSError as e:
                    LOG.warning('send via %s failed: %s', leg, e)
        now = time.time()
        if now - last_summary >= 3600:
            LOG.info('last hour: %s', rep.counts)
            rep.counts = {k: 0 for k in rep.counts}
            last_summary = now


if __name__ == '__main__':
    main(sys.argv)
