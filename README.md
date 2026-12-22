# openhab-ssdp-relay

Sonos in one VLAN, openHAB in another, and openHAB never finds the players? Discovery is the problem:
Sonos is found by multicast and broadcast, and neither crosses a VLAN boundary by itself. Some Wi-Fi
systems drop the multicast even inside the VLAN.

This repository has two small services for a Linux host next to the players. Python standard library only.

| you want | you need | file |
|---|---|---|
| **openHAB** to find the players (Sonos binding, audio sinks) | the SSDP relay | `ssdp_relay.py` |
| the **Sonos app** and **Spotify Connect** to find them from another VLAN | the mDNS repeater, optional | `mdns_repeater.py` |

They are two services because openHAB searches with SSDP (UDP 1900), and the apps with mDNS (UDP 5353). The
relay does nothing for the apps, and the repeater does nothing for openHAB.

Both only help with *finding* a player. The connections afterwards are ordinary unicast through your router,
so you also need the [firewall rules](#firewall).

## Which setup is yours?

| your network | relay host | set in `config.json` |
|---|---|---|
| openHAB in another VLAN than the players; phones with the players, or no need for the apps | one interface, in the players' VLAN | `upstream`, `local_net` |
| the same, and the phones are in another VLAN too | two interfaces: phones' VLAN and players' VLAN | `upstream`, `player_legs`, `mdns.legs` |
| players in several VLANs | one interface in each | `upstream`, `player_legs` |
| players at another site, behind a VPN | any host with a route to them | `upstream`, `announce` |

The relay host should be **wired**. Behind a Wi-Fi system that filters multicast, a wireless host is subject to
the same filtering as the players.

## Requirements

- Linux with Python 3.9 or newer and systemd.
- An address in the players' VLAN. With two interfaces, only one may have a default gateway, and IP forwarding
  must stay off (Linux' default), or the host becomes a way around your firewall.
- openHAB must search from a fixed port, so the relay knows where to send the answers. In
  `/var/lib/openhab/etc/org.jupnp.cfg` (`userdata/etc/` in a manual install):

  ```
  multicastResponsePort=1901
  ```

  Then restart the openHAB **process** (`sudo systemctl restart openhab`). If the file is changed while openHAB
  runs, discovery works but the players' events are lost.
  **An upgrade of the openHAB package puts the default back without asking:** check the line after every upgrade.

## Install

```bash
git clone https://github.com/Prinsessen/openhab-ssdp-relay.git
cd openhab-ssdp-relay
cp config.example.json config.json      # edit it, see below
sudo bash install.sh
```

It installs to `/opt/openhab-ssdp-relay` and starts `openhab-ssdp-relay`. If `mdns.legs` names two legs it also
starts `openhab-mdns-repeater`; otherwise that one stays off. Run it again after every change or `git pull`.

### Example 1: openHAB only

Players in 192.0.2.0/24, openHAB at 198.51.100.21:

```json
{
  "upstream": ["198.51.100.21"],
  "local_net": "192.0.2."
}
```

### Example 2: openHAB, the Sonos app and Spotify

The phones are in 192.0.2.0/24 and the players in 203.0.113.0/24. The relay host is 192.0.2.22 and 203.0.113.40:

```json
{
  "upstream": ["198.51.100.21"],
  "bind_ip": "192.0.2.22",
  "player_legs": { "203.0.113.40": "203.0.113.0/24" },
  "mdns": { "legs": { "192.0.2.22": "192.0.2.0/24", "203.0.113.40": "203.0.113.0/24" } }
}
```

`player_legs` lists only the VLANs **with players**. `mdns.legs` lists **both** sides, phones and players.

### All settings

| key | meaning | default |
|---|---|---|
| `upstream` | openHAB host(s), required | `[]` |
| `bind_ip` | the relay host's own address, on the side openHAB reaches it | taken from the default route |
| `local_net` | start of the players' addresses, e.g. `"192.168.10."`; `""` = any. Ignored when `player_legs` is set | `""` |
| `player_legs` | `{"<this host's address in the VLAN>": "<that VLAN's net>"}` for each VLAN with players | `{}` |
| `announce` | IPs of Sonos players at another site | `[]` |
| `filters` | the relay forwards only datagrams containing one of these; add a string for another UPnP device | `["RINCON", "Sonos"]` |
| `search_interval` | seconds between the relay's own searches; `0` = off (do not, see [below](#how-the-relay-works)) | `300` |
| `mx` | seconds the players may wait before they answer; answers are taken for `mx + 2` s | `3` |
| `upstream_notify_port` | where openHAB listens for announcements | `1900` |
| `upstream_response_port` | openHAB's `multicastResponsePort` | `1901` |
| `mdns.legs` | the mDNS repeater's legs, two or more; fewer = off | `{}` |
| `mdns.filters` | the repeater forwards only datagrams containing one of these | `["_sonos", "_spotify-connect", "RINCON_", "Sonos-"]` |

## Firewall

| from | to | port | for |
|---|---|---|---|
| players | relay host | UDP 1900 | answers and announcements |
| relay host | openHAB | UDP 1900, 1901 | the same, forwarded |
| openHAB | players | TCP 1400 | control |
| players | openHAB | TCP 8080 | events, and the sound openHAB plays on them |
| relay host | players in `announce` | TCP 1400 | their description page |
| openHAB | 239.255.255.250 in the relay host's VLAN | UDP 1900 multicast | optional: openHAB's own search |

With the mDNS repeater also:

| from | to | port | for |
|---|---|---|---|
| phones **and** players | relay host, its leg in their VLAN | UDP 5353 | mDNS |
| phones | players | TCP 1400-1443 | the Sonos app and Spotify Connect |

Remember the firewalls on the hosts themselves: UDP 1900 (and 5353) in on the relay host, UDP 1900 and 1901
in on the openHAB host. The players opened no connection to the phone in our tests, so that direction can stay
closed.

## Is it working?

**1. The relay runs.** `journalctl -u openhab-ssdp-relay` shows `listening on ...` at start and one summary an hour:

```
last hour: {'search': 0, 'response': 84, 'notify': 264, 'dropped': 424, 'announce': 12}
```

| count | meaning |
|---|---|
| `response` | players' answers forwarded to openHAB. **The number to look at:** about 12 per player and hour with the default interval |
| `notify` | players' own announcements forwarded |
| `search` | openHAB's own searches. **0 is normal**: openHAB searches when it starts and when you scan |
| `dropped` | datagrams from other devices, or outside the time window: normal |
| `announce` | announcements sent for players in `announce`, three each time |

**2. openHAB sees the players.** They show up in the inbox, and things go ONLINE within `search_interval`.

**3. The phone sees the players** (mDNS repeater). `journalctl -u openhab-mdns-repeater` shows `repeating mDNS
between ...` at start and an hourly summary; `forwarded` rises when somebody uses the app.

| symptom | look at |
|---|---|
| `response` is 0 | UDP 1900 in on the relay host; is it in the players' VLAN? is it wired? |
| `response` counts, but nothing in openHAB | UDP 1901 from the relay host to openHAB, both firewalls; `multicastResponsePort=1901`, and openHAB restarted since |
| things ONLINE, but volume and title never update | the players' way to openHAB TCP 8080; and restart the openHAB process if `org.jupnp.cfg` was changed while it ran |
| all players go OFFLINE together after about 30 minutes | the relay stopped: a player is forgotten 30 minutes after openHAB last heard of it |
| openHAB works, the app finds nothing | the mDNS repeater is off or has one leg; UDP 5353 in on both legs |
| the app shows a player but cannot play | TCP 1400-1443 from the phones to the players |
| a player is missing after you moved it to another VLAN | it may have kept its old address: take its power for ten seconds |

`Environment=SONOS_RELAY_DEBUG=1` in either unit logs one line per datagram.
`tcpdump -ni any 'udp port 1900 or udp port 5353'` shows the traffic itself.

## How the relay works

One UDP socket on port 1900 does four jobs:

1. **openHAB's search.** If your router passes openHAB's multicast search to the relay host, it is sent on as a
   *broadcast*, which also gets through Wi-Fi systems that drop multicast. The answers go to the port openHAB
   searched from.
2. **The players' announcements** (`ssdp:alive` / `ssdp:byebye`) are forwarded to openHAB's port 1900.
3. **The relay's own search**, every 5 minutes; the answers go to openHAB's port 1901. This is what carries the
   setup in daily use: it works when openHAB's multicast never gets here, and it keeps the players from expiring.
4. **Players at another site** (`announce`). VPNs rarely carry multicast or broadcast, and a player does not answer
   a search sent to it directly, but its description page (`http://<ip>:1400/xml/device_description.xml`) can be
   read. The relay reads it every `search_interval` and announces the player to openHAB. A player that does not
   answer is not announced, so openHAB sees it go offline.

Nothing is rewritten: openHAB gets the player's own datagram, with the player's own address in it. Searches from
other hosts than `upstream` are ignored.

With `player_legs` each search goes out on every leg listed. Without it a broadcast leaves by the interface
with the default route only.

## How the mDNS repeater works

Every mDNS datagram that names Sonos or Spotify Connect is sent on, byte for byte, to the other legs. Everything
else stays in its VLAN. Nothing is cached.

That is the difference from Avahi's reflector, which was tried first: it answered the phone from its own cache
without the player's address, and the app found the players only now and then. Do not run both.

## Limits

- Proved in one house: seven Sonos players at home and one across a site-to-site VPN, openHAB 5.2, a FortiGate
  between the VLANs, the relay on a small Debian VM. The players were first on a FortiWLC controller that drops
  multicast, later on Zyxel access points in a VLAN of their own.
- The mDNS repeater is proved with the Sonos app and Spotify on a phone. The Sonos app on a computer is not
  tested; players were seen trying TCP 3400 towards a Mac.
- Other UPnP devices should work with a string added to `filters`, but only Sonos is tested. `announce` is for
  Sonos only.
- No IPv6.

## Uninstall

```bash
sudo systemctl disable --now openhab-ssdp-relay openhab-mdns-repeater
sudo rm -r /opt/openhab-ssdp-relay /etc/systemd/system/openhab-ssdp-relay.service /etc/systemd/system/openhab-mdns-repeater.service
sudo systemctl daemon-reload
```

## Tests

```bash
python3 -m unittest discover -s tests
```

37 offline tests cover the logic of both services. The socket loops and the reading of the description page are
not covered.

## Origin

Written in November 2026 for a house where the Sonos binding had never found its players. The original runs
there; fixes are made there first and copied here.

License: EPL-2.0. Author: Nanna Agesen.
