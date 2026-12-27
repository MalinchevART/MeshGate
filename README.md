# MeshGate

**An MQTT server with a firewall for Meshtastic and MeshCore networks.** Self-hosted, in Docker, with its own web interface in English and Bulgarian. · [Български](README.bg.md)

> **0.1.2 beta.** Everything described here works and is covered by tests, but it has not yet been run for a long time in an official environment.

An ordinary MQTT server passes everything to everyone. In MeshGate every place through which traffic enters or leaves (a gateway, a program, another broker) is a **point** with a trust level and filters. You see what happens in the network and decide what may pass.

![Dashboard](docs/images/dashboard.png)

## What it does

- **Firewall for mesh traffic.** Trust levels 1–7, ready factory filters, your own filters per point and direction, limits per minute. A new filter first only counts; it starts to stop when you say so.
- **Learning.** An unknown point is only listened to at first, then the shared channels enter, then the secondary ones. An unknown channel waits for a person.
- **Bridges to other brokers**, in both directions, with protection against loops, duplicates, stale and oversized packets.
- **Network tree and map.** Core → bridge → gateway → nodes, with filters, history and packet paths.
- **Air analysis.** Which router wastes airtime, which gateway hears nothing new, which node is key, when the air is busy.
- **Notifications and automation.** Telegram, email, ntfy, Discord, Matrix, Signal, webhook and more; rules “when … do …”; Home Assistant; n8n and Grafana if you want them.
- **People and rights** per screen, an audit log, and a rescue sign-in that opens only on the computer itself.
- **It never transmits.** MeshGate listens, protects and connects brokers. See below.

| Network tree | Filters along the packet's path |
|---|---|
| ![Network tree](docs/images/gateways.png) | ![Filters along the packet's path](docs/images/filters.png) |
| **Map** | **Packets in plain words** |
| ![Map](docs/images/map.png) | ![Packets in plain words](docs/images/packets.png) |
| **Nodes** | **Trust zones** |
| ![Nodes](docs/images/nodes.png) | ![Trust zones](docs/images/zones.png) |
| **Points and trust levels** | **Time and usefulness** |
| ![Points and trust levels](docs/images/points.png) | ![Time and usefulness](docs/images/time.png) |
| **Metro look** |  |
| ![Metro look](docs/images/metro.png) |  |

There are two looks, **NOC** and **Metro**. The pictures show made-up gateways and nodes.

## What it does not do, on purpose

A tool that writes into other people's channels can flood a radio network in minutes. That is why this software has no code for:

- carrying messages from one channel, gateway or broker into a different channel;
- sending text or requests on air through a gateway, by hand, by rule or from another program;
- changing the channel or root topic of a packet on its way through a bridge;
- generating fake nodes and traffic.

Routing rules work only with topics outside `msh/`. A bridge carries a packet exactly as it came, or stops it.

If you give a gateway *downlink* on a channel, the radio itself will transmit what reaches that MQTT topic, as with every MQTT server. Keep downlink off unless you need it.

## Install

### Windows 10 (22H2) or 11

Download `MeshGate-Setup.exe` from [Releases](../../releases) and run it. It checks the computer, tells you what is missing and what it is for (usually WSL 2 and Docker Desktop), installs it after you agree, starts the containers and opens **First start**.

The program is not code-signed yet, so Windows may show “Windows protected your PC”: *More info → Run anyway*.

### Linux, Raspberry Pi 5

```bash
git clone https://github.com/MalinchevART/MeshGate.git
bash MeshGate/deploy/install-linux.sh            # add --service to start with the system
```

Needs 8 GB RAM recommended (4 GB with the Raspberry Pi profile), about 15 GB of disk, and free ports 80, 1883 and 8977.

Open `http://localhost/` and sign in with `admin` / `admin`. **Change the password at once**, before you let others reach the computer.

## How it is built

| Container | What it is | Port |
|---|---|---|
| `traefik` | the door: sends pages and data where they belong | 80 |
| `web` | nginx with the interface (React, TypeScript) | – |
| `api` | the brain: decoding, filters, bridges, statistics, notifications (Python, FastAPI) | 8977, this computer only |
| `emqx` | the MQTT broker: accounts and rights of gateways and programs | 1883 |
| `postgres` | the database (PostgreSQL 16) | – |

The full manual is in Bulgarian for now: [docs/manual](docs/manual/MeshGate-rykovodstvo.html). The API for other programs is in [docs](docs/18b-federation-contract.md).

## Backup and moving

- The database is backed up and verified every night at 03:30; the last 7 are kept.
- `MeshGate-Backup.exe` downloads the database, the settings and the MQTT accounts from another computer.
- `MeshGate-Export.exe` puts the whole server into one folder. Run `MeshGate-Setup.exe` from that folder on a new computer and you get a separate copy with new passwords, a new key and its own name. The old server keeps working.

The Windows programs are built from [tools/desktop](tools/desktop) with `build.sh` (Go).

## Tests

```bash
cd deploy
docker compose run --rm --no-deps -v "../apps/api/tests:/srv/tests" api python -m pytest tests/unit -q
```

1300 unit tests, among them `test_never_transmits.py`, which fails if any way to write into the mesh appears.

## Known limits

- Not tested for a long time in an official environment.
- Notifications sent to Telegram, email and the other channels are in Bulgarian, also with the English interface.
- No HTTPS out of the box: use it in your own network or put it behind a VPN or a TLS proxy.

[Changelog](CHANGELOG.md) · [Version numbers](docs/21-versions.md)

## License

All rights reserved by the owner, N&M Control.
