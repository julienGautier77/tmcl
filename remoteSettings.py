# -*- coding: utf-8 -*-
"""
Configuration des axes d'un rack, gardée sur le Raspberry Pi par serveurTMCL.py pour que
tous les PC utilisent la même.

MotorSettings a la même API que JsonSettings ("rack1_axe0/Name"...) et choisit pour chaque rack :
    - le Raspberry Pi, s'il a une configuration pour ce rack ;
    - sinon le fichier de ce PC (configMoteurTMCL.json) : rack branché en USB sur ce PC,
      simulation, ou Raspberry Pi sans serveur de configuration (ser2net).
Si le Raspberry Pi ne répond pas, c'est une erreur (OSError) : on n'utilise jamais
en silence une configuration locale peut-être périmée.

@author: Gautier julien loa
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from jsonSettings import JsonSettings

NB_AXES = 6
TIMEOUT = 3  # s

# connexion directe : le proxy éventuel du PC ne doit pas servir pour le réseau du labo
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class NoConfigServer(Exception):
    """Pas de serveur de configuration à cette adresse"""


class RemoteSettings(JsonSettings):
    """
    Configuration d'un rack sur son Raspberry Pi. Le serveur ne connaît que "axe0" à "axe5" :
    le nom du rack est propre à chaque PC.
    """

    def __init__(self, rack, address):
        url = urllib.parse.urlsplit(address)  # socket://IP:port, la config est sur le port suivant
        self.rack = rack
        self.host = url.hostname
        super().__init__(f"http://{url.hostname}:{url.port + 1}/config")

    def _request(self, changes=None):
        body = None if changes is None else json.dumps(changes).encode('utf-8')
        request = urllib.request.Request(self.filename, data=body, headers={'Content-Type': 'application/json'})
        try:
            with opener.open(request, timeout=TIMEOUT) as answer:
                axes = json.load(answer)
        except urllib.error.HTTPError as e:
            raise OSError(f"Raspberry Pi {self.host} : {e.read().decode('utf-8', 'replace')}") from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, ConnectionRefusedError):
                raise NoConfigServer(self.host) from e
            raise OSError(f"Raspberry Pi {self.host} injoignable : {e.reason}") from e
        except (OSError, ValueError) as e:
            raise OSError(f"Raspberry Pi {self.host} : {e}") from e
        return {f"{self.rack}_{axis}": {**values, "rack": self.rack} for axis, values in axes.items()}

    def positions(self):
        """
        Positions suivies par le serveur : {'axe0': {'position': micropas, 'moving': ..., 'uncertain': ...}, ...}
        None si le serveur est plus ancien, sans /positions. OSError s'il ne répond pas.
        uncertain : courant coupé pendant un mouvement, position approximative
        """
        try:
            with opener.open(self.filename.replace('/config', '/positions'), timeout=TIMEOUT) as answer:
                return json.load(answer)
        except urllib.error.HTTPError:
            return None
        except ValueError as e:
            raise OSError(f"Raspberry Pi {self.host} : {e}") from e

    def _read(self):
        return self._request()

    def setValue(self, key, val):
        # n'envoyer que ce qui change : une fenêtre ouverte depuis longtemps ne doit pas
        # remettre d'anciennes valeurs par-dessus celles d'un autre PC
        group, _, param = key.partition('/')
        values = self._data.get(group, {})
        if param not in values or values[param] != val:
            super().setValue(key, val)

    def sync(self):
        if not self._changes:
            return
        changes = [[group[len(self.rack)+1:], param, val] for group, param, val in self._changes if param != "rack"]
        try:
            self._data = self._request(changes)
        except NoConfigServer as e:
            raise OSError(f"le serveur du Raspberry Pi {e} est arrêté") from e
        self._changes = []  # seulement après succès : sinon renvoyé au prochain enregistrement


class MotorSettings():

    def __init__(self, filename, racks, localOnly):
        """
        racks : JsonSettings de racksTMCL.json ; localOnly() : True pour ignorer les Raspberry Pi
        """
        self.filename = filename
        self.racks = racks
        self.localOnly = localOnly
        self.reload()

    def reload(self):
        """Relit tout à la prochaine utilisation"""
        self._stores = {}  # rack -> JsonSettings ou RemoteSettings
        self._notes = {}  # rack -> d'où vient sa configuration

    def local(self):
        return JsonSettings(self.filename)

    def configAddress(self, rack):
        # configAddress : carte branchée en USB, mais configuration toujours sur le Raspberry Pi
        return str(self.racks.value(rack+'/configAddress') or self.racks.value(rack+'/address', ''))

    def remote(self, rack):
        """
        RemoteSettings du rack, None s'il n'en a pas. OSError si le Raspberry Pi ne répond pas.
        """
        address = self.configAddress(rack)
        if self.localOnly() or not address.startswith('socket://'):
            return None
        try:
            return RemoteSettings(rack, address)
        except NoConfigServer:
            return None

    def _store(self, rack):
        if rack not in self._stores:
            local, remote = self.local(), self.remote(rack)
            # Raspberry Pi encore vide alors que ce PC a déjà une config : voir rackConfigTMCL.py
            if remote is not None and (remote.childGroups() or not rackAxes(local, rack)):
                self._stores[rack], self._notes[rack] = remote, f"Raspberry Pi {remote.host}"
            else:
                self._stores[rack], self._notes[rack] = local, "ce PC"
        return self._stores[rack]

    def _storeOf(self, key):
        return self._store(key.partition('/')[0].rpartition('_axe')[0])

    def source(self, rack):
        """'ce PC' ou 'Raspberry Pi <IP>'"""
        self._store(rack)
        return self._notes[rack]

    def value(self, key, defaultValue=None):
        return self._storeOf(key).value(key, defaultValue)

    def setValue(self, key, val):
        self._storeOf(key).setValue(key, val)

    def group(self, name):
        return self._storeOf(name).group(name)

    def remove(self, group):
        self._storeOf(group).remove(group)

    def childGroups(self):
        return [key for rack in self.racks.childGroups() for key in rackAxes(self._store(rack), rack)]

    def save(self):
        """Enregistre les modifications. OSError en cas d'échec."""
        for store in self._stores.values():
            store.sync()

    def sync(self):
        """Comme save(), mais affiche l'erreur au lieu de la lever"""
        try:
            self.save()
        except OSError as e:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(None, "Configuration non enregistrée", str(e))


def rackAxes(settings, rack):
    """Les axes configurés de ce rack : ['rack1_axe0', ...]"""
    keys = [f"{rack}_axe{axis}" for axis in range(NB_AXES)]
    return [key for key in keys if settings.group(key) is not None]


def copyRack(source, destination, rack):
    """Remplace toute la configuration du rack dans destination par celle de source"""
    for axis in range(NB_AXES):
        key = f"{rack}_axe{axis}"
        destination.remove(key)
        for param, val in (source.group(key) or {}).items():
            destination.setValue(key+"/"+param, val)
    destination.sync()
