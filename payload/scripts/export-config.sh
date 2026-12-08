#!/usr/bin/env bash
# Export configuration/inventory only. Does not copy user data.
set -euo pipefail
umask 077

GPG_PASSPHRASE=""
if [[ "${R510_ENCRYPT:-ask}" == "1" ]]; then
  IFS= read -r GPG_PASSPHRASE || { echo "Senha de criptografia não recebida." >&2; exit 1; }
  [[ -n "$GPG_PASSPHRASE" ]] || { echo "Senha de criptografia vazia." >&2; exit 1; }
fi
TARGET_CONFIG="/etc/rtslib-fb-target/saveconfig.json"
[[ -e "$TARGET_CONFIG" ]] || TARGET_CONFIG="/etc/target/saveconfig.json"
if [[ -s "$TARGET_CONFIG" ]] && grep -Eiq 'chap_password|mutual_password' "$TARGET_CONFIG" && [[ "${R510_ENCRYPT:-ask}" != "1" ]]; then
  echo "A configuração iSCSI contém segredo CHAP; a exportação exige criptografia GPG." >&2
  exit 1
fi

OUT_DIR="${1:-/root}"
STAMP="$(date +%Y%m%d-%H%M%S)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
BUNDLE="r510-config-${STAMP}"
ROOT="${WORK}/${BUNDLE}"
mkdir -p "$ROOT"/{system,storage,network,iscsi,packages,security,metadata}

need_root() {
  if [[ "${EUID}" -ne 0 ]]; then
    echo "Execute como root: sudo $0 [diretorio-de-saida]" >&2
    exit 1
  fi
}
need_root

capture() {
  local file="$1"; shift
  if command -v "$1" >/dev/null 2>&1; then
    "$@" >"${ROOT}/${file}" 2>&1 || true
  else
    echo "Comando não instalado: $1" >"${ROOT}/${file}"
  fi
}

cp_if_exists() {
  local src="$1" dst="$2"
  if [[ -e "$src" ]]; then
    mkdir -p "$(dirname "${ROOT}/${dst}")"
    cp -a "$src" "${ROOT}/${dst}"
  fi
}

# System identity and package inventory
cp_if_exists /etc/os-release system/os-release
cp_if_exists /etc/hostname system/hostname
cp_if_exists /etc/hosts system/hosts
capture system/uname.txt uname -a
capture system/uptime.txt uptime
capture system/systemctl-enabled.txt systemctl list-unit-files --state=enabled
capture packages/dpkg-selections.txt dpkg --get-selections
capture packages/apt-manual.txt apt-mark showmanual

# Storage topology and identifiers. These are records, not restore commands.
capture storage/lsblk.json lsblk -J -O
capture storage/blkid.txt blkid
capture storage/findmnt.txt findmnt --all
capture storage/lsscsi.txt lsscsi -g
capture storage/pci.txt lspci -nnk
capture storage/pvs.txt pvs --reportformat json
capture storage/vgs.txt vgs --reportformat json
capture storage/lvs.txt lvs --reportformat json -a -o +devices,segtype,cache_mode,cache_policy
capture storage/pvdisplay.txt pvdisplay
capture storage/vgdisplay.txt vgdisplay
capture storage/lvdisplay.txt lvdisplay
if command -v vgcfgbackup >/dev/null 2>&1; then
  mkdir -p "${ROOT}/storage/lvm-metadata"
  vgcfgbackup -f "${ROOT}/storage/lvm-metadata/%s.conf" || true
fi

# Configuration files. Exclude private keys and password stores by default.
cp_if_exists /etc/fstab storage/fstab
cp_if_exists /etc/crypttab storage/crypttab
cp_if_exists /etc/lvm storage/lvm-config
cp_if_exists /etc/rtslib-fb-target iscsi/target-config
cp_if_exists /etc/target iscsi/legacy-target-config
cp_if_exists /etc/netplan network/netplan
cp_if_exists /etc/systemd/network network/systemd-network
cp_if_exists /etc/sysctl.conf system/sysctl.conf
cp_if_exists /etc/sysctl.d system/sysctl.d
cp_if_exists /etc/modprobe.d system/modprobe.d
cp_if_exists /etc/udev/rules.d system/udev-rules
cp_if_exists /etc/r510-storage metadata/r510-storage

# Export targetcli state in a text form, if available.
if command -v targetcli >/dev/null 2>&1; then
  targetcli ls >"${ROOT}/iscsi/targetcli-tree.txt" 2>&1 || true
  targetcli / saveconfig "${ROOT}/iscsi/targetcli-saveconfig.json" >/dev/null 2>&1 || true
  chmod 0600 "${ROOT}/iscsi/targetcli-saveconfig.json" 2>/dev/null || true
fi

# Network and runtime inventory
capture network/ip-address.txt ip -details address show
capture network/ip-route.txt ip route show table all
capture network/ip-link.txt ip -details link show
capture network/resolvectl.txt resolvectl status

# H700 read-only inventory when MegaCLI/perccli exists.
if command -v perccli64 >/dev/null 2>&1; then
  perccli64 /call show all >"${ROOT}/storage/perccli-controller.txt" 2>&1 || true
  perccli64 /call/eall/sall show all >"${ROOT}/storage/perccli-physical-disks.txt" 2>&1 || true
  perccli64 /call/vall show all >"${ROOT}/storage/perccli-virtual-disks.txt" 2>&1 || true
elif command -v MegaCli64 >/dev/null 2>&1; then
  MegaCli64 -AdpAllInfo -aALL >"${ROOT}/storage/megacli-controller.txt" 2>&1 || true
  MegaCli64 -PDList -aALL >"${ROOT}/storage/megacli-physical-disks.txt" 2>&1 || true
  MegaCli64 -LDInfo -Lall -aALL >"${ROOT}/storage/megacli-virtual-disks.txt" 2>&1 || true
fi

cat >"${ROOT}/metadata/README-RESTORE.txt" <<'EOF'
StorCore configuration export — Dell R510 reference platform.
This bundle contains configuration and inventory records, NOT user data.
Review device serial/WWN, RAID virtual disks, LVM UUIDs, filesystem UUIDs,
network interfaces, iSCSI IQNs and target backstore paths before restoring.
Do not run mkfs, wipefs, pvcreate, vgcreate, lvcreate or RAID initialization
as part of a restore unless deliberately creating new empty storage.
Some files may contain network topology or iSCSI credentials. Protect this bundle.
The restore helper stages files for review and does not overwrite active config.
EOF

(
  cd "$ROOT"
  find . -type f -print0 | sort -z | xargs -0 sha256sum >"${ROOT}/metadata/SHA256SUMS"
)

mkdir -p "$OUT_DIR"
ARCHIVE="${OUT_DIR}/${BUNDLE}.tar.gz"
tar -C "$WORK" -czf "$ARCHIVE" "$BUNDLE"
chmod 600 "$ARCHIVE"

if [[ "${R510_ENCRYPT:-ask}" == "1" ]]; then
  command -v gpg >/dev/null 2>&1 || { echo "GPG não instalado; não é possível criptografar." >&2; exit 1; }
  printf "%s" "$GPG_PASSPHRASE" | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 --symmetric --cipher-algo AES256 --output "${ARCHIVE}.gpg" "$ARCHIVE"
  chmod 600 "${ARCHIVE}.gpg"
  rm -f "$ARCHIVE"
  ARCHIVE="${ARCHIVE}.gpg"
elif [[ "${R510_ENCRYPT:-ask}" == "ask" ]] && command -v gpg >/dev/null 2>&1; then
  echo
  read -r -p "Criptografar exportação com senha GPG? [S/n] " ans
  if [[ "${ans,,}" != "n" ]]; then
    gpg --symmetric --cipher-algo AES256 --output "${ARCHIVE}.gpg" "$ARCHIVE"
    chmod 600 "${ARCHIVE}.gpg"
    rm -f "$ARCHIVE"
    ARCHIVE="${ARCHIVE}.gpg"
  fi
fi

echo "Exportação concluída: $ARCHIVE"
echo "Contém configurações/inventário, NÃO contém os dados dos volumes."
