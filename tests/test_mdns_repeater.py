"""Offline tests for the mDNS repeater (mdns_repeater.Repeater). No sockets.
Run: python3 -m unittest discover -s tests
"""
import os, struct, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from mdns_repeater import Repeater, MDNS_GROUP, MDNS_PORT  # noqa: E402

SERVER_LEG = '192.0.2.22'; IOT_LEG = '203.0.113.40'
LEGS = {SERVER_LEG: '192.0.2.0/24', IOT_LEG: '203.0.113.0/24'}
PHONE = ('203.0.113.31', 5353); PLAYER = ('192.0.2.174', 5353); MAC = ('192.0.2.34', 5353)


def name(*labels):
    return b''.join(bytes([len(l)]) + l for l in labels) + b'\x00'


def query(*labels):
    return struct.pack('>6H', 0, 0, 1, 0, 0, 0) + name(*labels) + struct.pack('>HH', 12, 0x8001)


def answer(*labels):   # a response header + one SRV-ish name, enough for the filter
    return struct.pack('>6H', 0, 0x8400, 0, 1, 0, 0) + name(*labels) + struct.pack('>HHIH', 33, 0x8001, 120, 0)


SONOS_Q = query(b'_sonos', b'_tcp', b'local')
SPOTIFY_Q = query(b'_spotify-connect', b'_tcp', b'local')
SONOS_A = answer(b'Sonos-000E58AA0BB0', b'local')
CAST_Q = query(b'_googlecast', b'_tcp', b'local')
HOST_Q = query(b'fileserver', b'example', b'local')


def rep(**over):
    cfg = dict(legs=LEGS)
    cfg.update(over)
    return Repeater(cfg)


class Forwarding(unittest.TestCase):
    def test_a_phone_query_for_sonos_goes_out_on_the_server_leg_only(self):
        self.assertEqual(rep().on_packet(SONOS_Q, PHONE), [(SONOS_Q, SERVER_LEG)])

    def test_a_player_answer_goes_out_on_the_iot_leg_unchanged(self):
        out = rep().on_packet(SONOS_A, PLAYER)
        self.assertEqual(out, [(SONOS_A, IOT_LEG)])
        self.assertIs(out[0][0], SONOS_A)      # the same bytes: additional records (the A) stay in

    def test_spotify_connect_is_forwarded_too(self):
        self.assertEqual(rep().on_packet(SPOTIFY_Q, PHONE), [(SPOTIFY_Q, SERVER_LEG)])

    def test_other_services_and_hosts_stay_in_their_vlan(self):
        r = rep()
        self.assertEqual(r.on_packet(CAST_Q, PHONE), [])
        self.assertEqual(r.on_packet(HOST_Q, MAC), [])

    def test_its_own_datagrams_are_never_repeated(self):
        r = rep()
        self.assertEqual(r.on_packet(SONOS_Q, (SERVER_LEG, 5353)), [])
        self.assertEqual(r.on_packet(SONOS_A, (IOT_LEG, 5353)), [])

    def test_a_source_on_neither_leg_is_ignored(self):
        self.assertEqual(rep().on_packet(SONOS_Q, ('198.51.100.21', 5353)), [])

    def test_the_filter_is_configurable(self):
        self.assertEqual(rep(filters=[b'_googlecast']).on_packet(CAST_Q, PHONE), [(CAST_Q, SERVER_LEG)])

    def test_three_legs_get_it_on_both_others(self):
        r = rep(legs=dict(LEGS, **{'198.51.100.40': '198.51.100.0/24'}))
        self.assertEqual({t for _, t in r.on_packet(SONOS_Q, PHONE)}, {'198.51.100.40', SERVER_LEG})

    def test_counts(self):
        r = rep()
        r.on_packet(SONOS_Q, PHONE); r.on_packet(SONOS_A, PLAYER); r.on_packet(CAST_Q, PHONE)
        self.assertEqual(r.counts, {'forwarded': 2, 'filtered': 1, 'own': 0, 'foreign': 0})

    def test_mdns_constants(self):
        self.assertEqual((MDNS_GROUP, MDNS_PORT), ('224.0.0.251', 5353))


class Config(unittest.TestCase):
    def test_the_example_config_leaves_the_repeater_off(self):
        import json
        with open(os.path.join(os.path.dirname(__file__), '..', 'config.example.json')) as f:
            self.assertEqual(json.load(f)['mdns']['legs'], {})


if __name__ == '__main__':
    unittest.main()
