#!/bin/bash
# Installe (ou met à jour) le serveur d'un rack TMCL sur un Raspberry Pi.
# Voir PROCEDURE_RASPBERRY.md. À lancer sur le Raspberry Pi, dans le dossier des fichiers copiés :
#
#   sudo bash installRaspberry.sh 10.0.20.11/24 10.0.20.254     adresse/masque, passerelle
#   sudo bash installRaspberry.sh 10.0.20.11/24                 réseau sans passerelle
#   sudo bash installRaspberry.sh                               mise à jour, adresse inchangée
#
# La configuration des axes (/var/lib/tmcl/configRack.json) n'est jamais modifiée.

set -euo pipefail
cd "$(dirname "$0")"

ADDRESS=${1:-}
GATEWAY=${2:-}
CODE=/opt/tmcl
FILES="serveurTMCL.py jsonSettings.py dummyRackTMCL.py"

fail() { echo "ERREUR : $*" >&2; exit 1; }

# --- vérifications, avant de modifier quoi que ce soit
[ "$(id -u)" = 0 ] || fail "à lancer avec sudo"
for f in $FILES serveurTMCL.service; do [ -f "$f" ] || fail "fichier manquant : $f"; done
if [ -n "$ADDRESS" ]; then
    python3 - "$ADDRESS" "$GATEWAY" <<'PY' || fail "adresse refusée"
import ipaddress, sys
try:
    if '/' not in sys.argv[1]:
        raise ValueError("indiquer le masque, par exemple 10.0.20.11/24")
    address = ipaddress.IPv4Interface(sys.argv[1])
    if address.network.prefixlen < 31 and address.ip in (address.network.network_address, address.network.broadcast_address):
        raise ValueError(f"{address.ip} est réservée dans le réseau {address.network}")
    if sys.argv[2]:
        gateway = ipaddress.IPv4Address(sys.argv[2])
        if gateway not in address.network or gateway == address.ip:
            raise ValueError(f"la passerelle {gateway} ne convient pas pour {address}")
except ValueError as e:
    sys.exit(f"{e}")
PY
fi

# --- programme
echo "== Programme dans $CODE"
id tmcl >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin tmcl
mkdir -p "$CODE"
install -m 644 $FILES "$CODE/"

if ! (cd "$CODE" && python3 -c 'from serial import Serial' 2>/dev/null); then
    if ls pyserial-*.whl >/dev/null 2>&1; then
        echo "== pyserial (copie fournie)"
        python3 -m zipfile -e pyserial-*.whl "$CODE"
        chmod -R a+rX "$CODE"
    else
        echo "== pyserial (téléchargement)"
        apt-get update && apt-get install -y python3-serial
    fi
fi
(cd "$CODE" && python3 -c 'from serial import Serial') || fail "pyserial n'est pas installé"

# --- programmes qui occuperaient la carte USB
for s in ser2net ModemManager; do
    if systemctl cat "$s" >/dev/null 2>&1; then
        echo "== Arrêt de $s"
        systemctl disable --now "$s" || true
    fi
done

# --- démarrage automatique
echo "== Service serveurTMCL"
install -m 644 serveurTMCL.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable serveurTMCL
systemctl restart serveurTMCL
sleep 3
systemctl is-active --quiet serveurTMCL || { journalctl -u serveurTMCL -n 20 --no-pager; fail "le serveur ne démarre pas"; }

# --- adresse fixe : prise en compte au redémarrage, pour ne pas couper la session SSH
if [ -n "$ADDRESS" ]; then
    echo "== Adresse fixe $ADDRESS"
    nmcli connection show tmcl >/dev/null 2>&1 ||
        nmcli connection add type ethernet ifname eth0 con-name tmcl autoconnect no
    nmcli connection modify tmcl ipv4.method manual ipv4.addresses "$ADDRESS" ipv4.gateway "$GATEWAY" \
        connection.autoconnect yes connection.autoconnect-priority 100
    echo
    echo "Terminé. Redémarrez : sudo reboot"
    echo "Le Raspberry Pi répondra ensuite à ${ADDRESS%/*}"
else
    echo
    echo "Terminé, adresse réseau inchangée."
fi
