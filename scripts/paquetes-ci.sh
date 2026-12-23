#!/usr/bin/env bash
# The system packages the CI tests need, on GitHub's Ubuntu runner.
#
# The runner's first mirror usually takes 20 seconds and some days 20 minutes: after two minutes it is dropped and the
# download starts again from Ubuntu's own. Only the download has a time limit, because cutting an installation in the
# middle leaves dpkg broken.
set -euo pipefail

PAQUETES=(mediainfo mkvtoolnix ffmpeg)
MIRRORS=/etc/apt/apt-mirrors.txt

descargar() {
  sudo timeout --kill-after=10 "$1" apt-get update -qq &&
    sudo timeout --kill-after=10 "$1" apt-get install -y -qq --no-install-recommends --download-only "${PAQUETES[@]}"
}

if ! descargar 120; then
  echo "::notice::The runner's package mirror is slow or down: trying Ubuntu's own"
  if [ -f "$MIRRORS" ]; then echo "https://archive.ubuntu.com/ubuntu/" | sudo tee "$MIRRORS" >/dev/null; fi
  descargar 300
fi
sudo apt-get install -y -qq --no-install-recommends "${PAQUETES[@]}"
