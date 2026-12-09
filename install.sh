#!/usr/bin/env bash
# Install starcap system wide (root daemon) and start it.
set -euo pipefail
for bin in nft tc ip iw python3; do
  command -v "$bin" >/dev/null || { echo "starcap needs $bin" >&2; exit 1; }
done
here=$(cd "$(dirname "$0")" && pwd)
sudo install -m 755 "$here/starcap" /usr/local/bin/starcap
sudo install -m 644 "$here/starcap.service" /etc/systemd/system/starcap.service
sudo mkdir -p /var/lib/starcap
sudo systemctl daemon-reload
sudo systemctl enable --now starcap
sudo systemctl restart starcap
