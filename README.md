# starcap

Hold a Linux machine to a metered data budget **without making it feel slow**.

Built for Starlink's roam plans (a fixed number of GB a month). It works on any capped
link: a phone hotspot, rural LTE, hotel Wi-Fi.

While you're on a capped network, starcap does two things system-wide:

- **Fast lane / heavy lane.** Every connection starts fast. Once a single connection
  has pulled 25 MB (or pushed 100 MB), it moves to a 4 Mbit/s lane for the rest of its
  life. Web pages, chat, ssh and API calls never get there, so they stay at full speed.
  Model pulls, video downloads, OS updates and backups crawl.
- **Budget paced per day.** `100G` over a 31-day cycle allows 3.23 GB by the end of
  day 1, 6.45 GB by day 2, and so on. Unused days roll forward. Go past what's allowed
  so far and the whole link drops to 2 Mbit/s until tomorrow's share lands, or until
  you run `starcap bump 10G`. Desktop popups fire at 50%, 80% and 100%.

On any other network it does nothing at all.

## Install

Needs Linux with `nft`, `tc`, `ip`, `iw` and Python 3. No pip packages.

```sh
git clone https://github.com/1Aa1k/starcap && cd starcap
./install.sh                  # installs /usr/local/bin/starcap + a systemd service
starcap budget 100G           # your plan's data per billing cycle
starcap cycle-day 11          # day of the month it renews
starcap set-used 4.2G         # seed from your provider's app (optional)
```

## Use

```
starcap status            # usage, today's allowance, lanes
starcap bump 10G          # extra on top of the daily pace, this cycle only
starcap heavy-rate 4mbit  # slow-lane speed
starcap heavy-after 25M   # when a download counts as heavy
starcap exempt 100.64.0.5 47998,47999,48000  # connections to this host on these UDP ports never turn heavy
starcap unexempt 100.64.0.5
starcap is-capped         # exit 0 on a capped network (for scripts)
starcap pause 30d         # limits off until then (or a YYYY-MM-DD); re-arms itself
starcap resume            # end a pause early
starcap is-paused         # exit 0 while paused
starcap off               # remove shaping now (the service re-applies it; stop the service to keep it off)
```

## Configure: which networks are capped

Settings live in `/var/lib/starcap/config.json`. The default detects Starlink by SSID,
or by the dish's port, which answers behind your own router even if you renamed the
network:

```json
{
  "capped_when": {"ssid_contains": ["starlink"], "tcp_reachable": ["192.168.100.1:9200"]},
  "iface": "auto",
  "also_shape": ["tailscale0"],
  "touch_while_active": []
}
```

- **Phone hotspot:** `{"ssid_contains": ["iPhone", "Pixel"]}`
- **Machine that is always metered:** `{"always": true}`
- `iface: auto` follows the default route.
- `also_shape` lists tunnels riding the link. Flows inside Tailscale are classified
  too, so a big copy over the tailnet still lands in the heavy lane.
- Some connections must hold their speed however much they carry. A Moonlight game
  stream is one: it would drop into the heavy lane after `heavy_down` bytes, about
  half a minute of play. `starcap exempt <address> <udp ports>` keeps every
  connection to that host on those ports in the fast lane, on the physical link and
  inside a tunnel (`starcap unexempt <address>` undoes it). Only an IP address or
  prefix and port numbers are accepted. The bytes still count against the budget:
  a stream at 8 Mbit/s uses about 3.6 GB an hour.

## Stop background jobs from eating the budget

`starcap is-capped` makes any scheduled job skip on a capped network.

**Cron:**

```
0 */6 * * * starcap is-capped || /path/to/backup.sh
```

**Systemd unit** (apt-daily, fwupd-refresh, your backup): add
`/etc/systemd/system/<unit>.service.d/starcap.conf`:

```ini
[Service]
ExecCondition=/bin/sh -c "! /usr/local/bin/starcap is-capped"
```

Use the `/usr/local/bin` path. Hardened units with `ProtectHome=yes` can't see a
script in your home directory, so the check fails and the job runs anyway.

## How it works

- nftables marks a connection's conntrack entry once its byte count passes the
  threshold.
- **Egress:** an HTB `fw` filter sends marked packets to the slow class.
- **Ingress:** tc runs before netfilter, so an ingress filter uses `action connmark`
  to pull the mark onto the packet. It then redirects the packet to an IFB device
  carrying the same HTB.
- Classes use `fq_codel`. The tc root handle is `5:`, so other shapers that assume
  `1:` don't clobber it.
- A 2-second loop counts bytes on the interface, re-applies shaping if anything wipes
  it, and switches modes.

## Limits

- **Shaping doesn't refuse bytes.** Slowing inbound traffic makes the sender back off;
  it doesn't block the download. A heavy download left running still uses about
  1.8 GB an hour at 4 Mbit/s. It buys you time to notice, not a hard wall.
- **Only this machine is counted.** Phones and other devices on the same network are
  not.
- **Sent and received both count** against the budget. Most plans count both.

## License

MIT
