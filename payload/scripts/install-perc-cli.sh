#!/usr/bin/env bash
# Install the Broadcom MegaCLI binary for legacy PERC/MegaRAID controllers.
# Only installs the management utility and compatibility libraries; never alters RAID.
set -Eeuo pipefail
umask 077

[[ $EUID -eq 0 ]] || { echo "Execute como root." >&2; exit 1; }
command -v curl >/dev/null || { echo "curl não instalado." >&2; exit 1; }
command -v dpkg-deb >/dev/null || { echo "dpkg-deb não instalado." >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 não instalado." >&2; exit 1; }
command -v cpio >/dev/null || { echo "cpio não instalado." >&2; exit 1; }

if ! command -v rpm2cpio >/dev/null; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y rpm2cpio
fi

tmp="$(mktemp -d /var/tmp/storcore-perc-cli.XXXXXX)"
cleanup() { rm -rf -- "$tmp"; }
trap cleanup EXIT

archive="$tmp/8.07.14_MegaCLI.zip"
curl -fLsS --retry 3 --retry-delay 2 \
  'https://docs.broadcom.com/docs-and-downloads/raid-controllers/raid-controllers-common-files/8-07-14_MegaCLI.zip' \
  -o "$archive"
echo 'd9b152ae3dab76a334b9251702dba3311ceed91b58aaf52d916eb4ba1c2ab6e9  '"$archive" | sha256sum --check --status || {
  echo "Hash do pacote MegaCLI não confere; instalação cancelada." >&2; exit 1;
}

python3 - "$archive" "$tmp/MegaCli-8.07.14-1.noarch.rpm" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as package:
    data = package.read("Linux/MegaCli-8.07.14-1.noarch.rpm")
with open(sys.argv[2], "wb") as rpm:
    rpm.write(data)
PY

mkdir -p "$tmp/root"
(cd "$tmp/root" && rpm2cpio "$tmp/MegaCli-8.07.14-1.noarch.rpm" | cpio -idm --quiet --no-absolute-filenames)
test -x "$tmp/root/opt/MegaRAID/MegaCli/MegaCli64"

# Isolate the old ncurses ABI required by this legacy binary under /opt.
apt-get update
(
  cd "$tmp"
  apt-get download libncurses5 libtinfo5
)
mkdir -p "$tmp/compat-root"
for package in "$tmp"/libncurses5_*.deb "$tmp"/libtinfo5_*.deb; do
  dpkg-deb -x "$package" "$tmp/compat-root"
done

install -d -m 0700 /opt/MegaRAID/MegaCli
install -d -m 0755 /opt/MegaRAID/MegaCli/compat
install -m 0700 "$tmp/root/opt/MegaRAID/MegaCli/MegaCli64" /opt/MegaRAID/MegaCli/MegaCli64
install -m 0644 "$tmp/root/opt/MegaRAID/MegaCli/libstorelibir-2.so.14.07-0" /opt/MegaRAID/MegaCli/libstorelibir-2.so.14.07-0
for library in libncurses.so.5* libtinfo.so.5*; do
  while IFS= read -r -d '' file; do cp -a "$file" /opt/MegaRAID/MegaCli/compat/; done \
    < <(find "$tmp/compat-root" \( -type f -o -type l \) -name "$library" -print0)
done
chmod 0700 /opt/MegaRAID
chmod 0700 /opt/MegaRAID/MegaCli
chmod 0755 /opt/MegaRAID/MegaCli/compat
chmod 0644 /opt/MegaRAID/MegaCli/compat/*

LD_LIBRARY_PATH=/opt/MegaRAID/MegaCli/compat:/opt/MegaRAID/MegaCli \
  /opt/MegaRAID/MegaCli/MegaCli64 -AdpAllInfo -a0 >/dev/null
echo "MegaCLI instalado. O StorCore só expõe consultas, localização de LED, silêncio do alarme e criação de novo RAID com discos Unconfigured Good revisados."
