#!/bin/bash
# Prépare la carte SD du Raspberry Pi d'un rack TMCL, sur le PC Linux.
# Écrit Raspberry Pi OS Lite, puis les réglages : au premier démarrage, le Raspberry Pi prend
# son adresse fixe et installe le serveur tout seul. Voir PROCEDURE_RASPBERRY.md
#
#   sudo bash ecrireCarteSD.sh IMAGE.img.xz rack1 10.0.20.11/16 10.0.8.1 /dev/sda
#                              image        nom   adresse/masque passerelle carte SD
#
# LA CARTE EST ENTIÈREMENT EFFACÉE. Le script demande confirmation, puis le mot de passe du
# compte "labo" du Raspberry Pi. La clé SSH du PC, s'il y en a une, est aussi autorisée.

set -euo pipefail

LOGIN=labo
FILES="serveurTMCL.py jsonSettings.py dummyRackTMCL.py serveurTMCL.service installRaspberry.sh"

fail() { echo "ERREUR : $*" >&2; exit 1; }

[ $# = 5 ] || fail "usage : sudo bash ecrireCarteSD.sh IMAGE.img.xz rack1 10.0.20.11/16 10.0.8.1 /dev/sdX"
IMAGE=$(readlink -f "$1") RACK=$2 ADDRESS=$3 GATEWAY=$4 DISK=$5
HERE=$(dirname "$(readlink -f "$0")")
HOME_DIR=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)

# --- vérifications, avant de modifier quoi que ce soit
[ "$(id -u)" = 0 ] || fail "à lancer avec sudo"
[ -f "$IMAGE" ] || fail "image introuvable : $IMAGE"
[[ $RACK =~ ^[A-Za-z0-9-]+$ ]] || fail "nom de rack : lettres, chiffres et tirets seulement"
for f in $FILES; do [ -f "$HERE/$f" ] || fail "fichier manquant : $f"; done
WHEEL=$(ls "$HERE"/pyserial-*.whl "$HOME_DIR"/kit_tmcl/pyserial-*.whl 2>/dev/null | head -n 1 || true)
[ -n "$WHEEL" ] || fail "pyserial manquant : pip download --no-deps -d ~/kit_tmcl pyserial"
python3 -I - "$ADDRESS" "$GATEWAY" <<'PY' || fail "adresse refusée"
import ipaddress, sys
try:
    if '/' not in sys.argv[1]:
        raise ValueError("indiquer le masque, par exemple 10.0.20.11/16")
    address, gateway = ipaddress.IPv4Interface(sys.argv[1]), ipaddress.IPv4Address(sys.argv[2])
    if address.ip in (address.network.network_address, address.network.broadcast_address):
        raise ValueError(f"{address.ip} est réservée dans le réseau {address.network}")
    if gateway not in address.network or gateway == address.ip:
        raise ValueError(f"la passerelle {gateway} ne convient pas pour {address}")
except ValueError as e:
    sys.exit(f"{e}")
PY
if ping -c 2 -W 1 "${ADDRESS%/*}" >/dev/null 2>&1; then
    fail "${ADDRESS%/*} répond déjà sur le réseau : adresse utilisée par un autre appareil (ou ce rack est déjà allumé)"
fi

# --- la carte : jamais un disque interne
[ -b "$DISK" ] || fail "$DISK n'existe pas"
[ "$(lsblk -dno TYPE "$DISK")" = disk ] || fail "$DISK n'est pas un disque entier (donner /dev/sda, pas /dev/sda1)"
[ "$(lsblk -dno RM "$DISK" | tr -d ' ')" = 1 ] || [[ $DISK == /dev/mmcblk* ]] || fail "$DISK n'est pas une carte amovible"
SIZE=$(blockdev --getsize64 "$DISK")
[ "$SIZE" -gt 4000000000 ] || fail "carte absente ou trop petite"
[ "$SIZE" -lt 140000000000 ] || fail "$DISK fait plus de 128 Go : ce n'est sans doute pas la carte SD"
if lsblk -nro MOUNTPOINTS "$DISK" | grep -qE '^/($|boot|home|usr|var)'; then fail "$DISK contient le système de ce PC"; fi

echo "Carte : $DISK"
lsblk -o NAME,SIZE,FSTYPE,LABEL,VENDOR,MODEL "$DISK"
echo
echo "Elle sera ENTIÈREMENT EFFACÉE pour devenir : $RACK, adresse $ADDRESS, passerelle $GATEWAY"
read -rp "Taper oui pour continuer : " answer
[ "$answer" = oui ] || fail "abandon, rien n'a été modifié"

while :; do
    read -rsp "Mot de passe à donner au compte $LOGIN : " password; echo
    read -rsp "Encore une fois : " again; echo
    [ -n "$password" ] && [ "$password" = "$again" ] && break
    echo "Vide ou différent, recommencez."
done
HASH=$(openssl passwd -6 -stdin <<< "$password")
unset password again

unmountAll() { for p in $(lsblk -nrpo NAME "$DISK" | tail -n +2); do umount -q "$p" 2>/dev/null || true; done; }

# --- écriture et relecture
unmountAll
echo "== Écriture (quelques minutes)"
xz -dc "$IMAGE" | dd of="$DISK" bs=4M iflag=fullblock conv=fsync status=progress
echo "== Vérification"
blockdev --flushbufs "$DISK"
BYTES=$(xz --robot -l "$IMAGE" | awk '$1 == "totals" {print $5}')
cmp -n "$BYTES" <(xz -dc "$IMAGE") "$DISK" || fail "la carte ne relit pas ce qui a été écrit : carte défectueuse ?"

# --- réglages, sur la première partition
echo "== Réglages"
blockdev --rereadpt "$DISK" 2>/dev/null || partprobe "$DISK" || true
udevadm settle
sleep 2
unmountAll # le bureau a pu l'ouvrir
BOOT_PART=$(lsblk -nrpo NAME "$DISK" | sed -n 2p)
[ -n "$BOOT_PART" ] || fail "partition de démarrage introuvable"
BOOT=$(mktemp -d)
trap 'umount -q "$BOOT" 2>/dev/null || true; rmdir "$BOOT" 2>/dev/null || true' EXIT
mount -t vfat "$BOOT_PART" "$BOOT"
[ -f "$BOOT/cmdline.txt" ] && [ -f "$BOOT/user-data" ] || fail "cette image n'est pas un Raspberry Pi OS récent (Trixie)"

mkdir -p "$BOOT/tmcl"
for f in $FILES; do cp "$HERE/$f" "$BOOT/tmcl/"; done
cp "$WHEEL" "$BOOT/tmcl/"

# lancé une fois, au premier démarrage ; le compte rendu reste lisible sur la carte
cat > "$BOOT/tmcl/premierDemarrage.sh" <<EOF
#!/bin/bash
cd "\$(dirname "\$0")"
{
    date
    args=""
    for i in {1..30}; do ip -4 addr show eth0 | grep -qF "inet ${ADDRESS%/*}/" && break; sleep 1; done
    ip -4 addr show eth0 | grep -qF "inet ${ADDRESS%/*}/" || args="$ADDRESS $GATEWAY"
    if bash installRaspberry.sh \$args; then echo "INSTALLATION OK"; else echo "INSTALLATION EN ECHEC"; fi
    ip -br addr
} > installation.log 2>&1
sync
EOF

INSTANCE="tmcl-$RACK-$(date +%s)"
printf 'dsmode: local\ninstance-id: %s\n' "$INSTANCE" > "$BOOT/meta-data"
sed -i "1s/\$/ ds=nocloud;i=$INSTANCE/" "$BOOT/cmdline.txt"

cat > "$BOOT/network-config" <<EOF
network:
  version: 2
  ethernets:
    eth0:
      dhcp4: false
      addresses: ["$ADDRESS"]
      routes:
        - to: default
          via: "$GATEWAY"
      nameservers:
        addresses: ["$GATEWAY"]
      optional: true
EOF

{
    cat <<EOF
#cloud-config
manage_resolv_conf: false
hostname: "tmcl-$RACK"
manage_etc_hosts: true
timezone: "Europe/Paris"
keyboard:
  model: pc105
  layout: "fr"
user:
  name: "$LOGIN"
  shell: /bin/bash
  lock_passwd: false
  passwd: "$HASH"
  sudo: null
EOF
    if ls "$HOME_DIR"/.ssh/id_*.pub >/dev/null 2>&1; then
        echo "  ssh_authorized_keys:"
        cat "$HOME_DIR"/.ssh/id_*.pub | sed 's/["\\]//g; s/^/    - "/; s/$/"/'
    fi
    cat <<EOF
ssh_pwauth: true
runcmd:
  - [ systemctl, enable, --now, ssh ]
  - [ bash, /boot/firmware/tmcl/premierDemarrage.sh ]
EOF
} > "$BOOT/user-data"

sync
umount "$BOOT"
unmountAll
echo
echo "Terminé : la carte de $RACK est prête, vous pouvez la retirer."
echo "Mettez-la dans le Raspberry Pi, branchez le câble réseau puis l'alimentation."
echo "Après 3 à 5 minutes : curl http://${ADDRESS%/*}:4001/config   doit afficher {}"
