#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Serveur réseau pour un rack TMCL, à lancer sur le Raspberry Pi à la place de ser2net.

Plusieurs PC peuvent piloter le même rack : le serveur est le seul à parler à la carte
USB, il traite les commandes une par une et renvoie chaque réponse au PC qui l'a demandée.
L'adresse du rack reste 'socket://IP:4000' dans racksTMCL.json.

Il garde aussi la configuration des axes (noms, pas/µm, butées, références...), commune à
tous les PC, dans configRack.json. Elle est servie sur le port suivant (4001) et se règle
avec rackConfigTMCL.py. Pour la voir : http://IP:4001/config dans un navigateur.

Enfin, il enregistre la position des axes (positionsRack.json, http://IP:4001/positions) et la
redonne à la carte quand elle a été éteinte : voir Positions et Card.restore.

    python3 serveurTMCL.py                          (carte USB trouvée automatiquement)
    python3 serveurTMCL.py --port /dev/ttyACM0 --tcp 4000
    python3 serveurTMCL.py --dummy                  (rack simulé, sans carte)

Installation sur le Raspberry Pi : voir PROCEDURE_RASPBERRY.md

Comme ser2net, le serveur n'a pas de mot de passe : à réserver au réseau du labo.

@author: Gautier julien loa
"""

import argparse
import glob
import http.server
import json
import os
import pathlib
import random
import re
import socket
import socketserver
import termios
import threading
import time

import serial

from jsonSettings import JsonSettings

FRAME = 9  # taille des commandes et des réponses TMCL
CARD_TIMEOUT = 0.3  # attente maximale de la réponse de la carte (s)
CLIENT_TIMEOUT = 0.8  # au-delà, le PC (qui attend 1 s) n'attend bientôt plus : on abandonne
GET_VERSION = 136  # seule commande dont la réponse peut être du texte, sans checksum

NB_AXES = 6
ROR, ROL, MST, MVP, SAP, GAP, SGP, GGP, RFS, GIO = 1, 2, 3, 4, 5, 6, 9, 10, 13, 15  # commandes TMCL
TARGET, POSITION, TARGET_SPEED, SPEED, MAX_SPEED, RAMP_MODE = 0, 1, 2, 3, 4, 138  # paramètres d'axe (SAP/GAP)
REFUSED = 6  # état TMCL 'commande non disponible'
MARKER = (200, 2)  # variable libre de la carte, remise à zéro quand elle est éteinte ou perd le 24 V
SUPPLY = (8, 1)  # entrée : tension d'alimentation des moteurs (dixièmes de volt)
SUPPLY_OFF = 100  # en dessous, les moteurs ne sont plus alimentés
SUPPLY_DELAY = 1  # s, le temps que la carte se réinitialise au retour du 24 V
PERIOD = 1  # s, entre deux lectures des positions


def log(*args):
    print(*args, flush=True)  # flush : visible tout de suite dans journalctl


def checksumOk(frame):
    return len(frame) == FRAME and frame[8] == sum(frame[0:8]) & 0xff


class Positions():
    """
    Dernière position connue de chaque axe, gardée sur la carte SD.
        position : en micropas
        moving : l'axe bougeait (ou allait bouger) au dernier enregistrement
        uncertain : courant coupé pendant un mouvement. La position est approximative,
            jusqu'à ce qu'un PC en impose une (bouton Zero ou référence)
    """

    def __init__(self, filename):
        self.filename = filename
        self.lock = threading.Lock()
        self.fileLock = threading.Lock()
        self.wake = threading.Event()  # à enregistrer sans attendre
        self.commandTime = [-PERIOD] * NB_AXES  # dernière commande de mouvement
        self.lastError = None
        self.axes = [{'position': 0, 'moving': False, 'uncertain': False} for _ in range(NB_AXES)]
        self.marker = random.randrange(1, 2**31)  # reconnaît la carte tant qu'elle n'a pas été éteinte
        try:
            with open(filename, encoding='utf-8') as f:
                data = json.load(f)
            axes = [{'position': int(data[f'axe{i}']['position']), 'moving': bool(data[f'axe{i}']['moving']),
                     'uncertain': bool(data[f'axe{i}']['uncertain'])} for i in range(NB_AXES)]
            self.marker, self.axes = int(data['marker']), axes
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            log(f'Positions enregistrées illisibles, ignorées : {filename} : {e}')
        self.written = None

    def data(self):
        with self.lock:
            return {f'axe{i}': dict(axis) for i, axis in enumerate(self.axes)}

    def save(self):
        with self.fileLock:
            data = {'marker': self.marker, **self.data()}
            if data == self.written:
                return
            try:
                # jamais de fichier à moitié écrit, même si le courant est coupé
                with open(self.filename + '.tmp', 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=4)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(self.filename + '.tmp', self.filename)
                self.written = data
                self.lastError = None
            except OSError as e:
                if str(e) != self.lastError:
                    log('Positions non enregistrées :', e)
                    self.lastError = str(e)

    def command(self, axis):
        """Un PC demande un mouvement"""
        with self.lock:
            self.axes[axis]['moving'] = True
            self.commandTime[axis] = time.monotonic()
        self.wake.set()

    def impose(self, axis, position):
        """Un PC a changé la position (bouton Zero, référence)"""
        with self.lock:
            self.axes[axis].update(position=position, uncertain=False)
        self.wake.set()

    def update(self, positions, speeds):
        """Ce que la carte vient de répondre"""
        with self.lock:
            for i, axis in enumerate(self.axes):
                axis['position'] = positions[i]
                # juste après une commande, le moteur n'a peut-être pas encore démarré
                axis['moving'] = speeds[i] != 0 or time.monotonic() - self.commandTime[i] < PERIOD / 2

    def interrupt(self):
        """Courant coupé : les axes qui bougeaient se sont arrêtés on ne sait où"""
        with self.lock:
            for axis in self.axes:
                if axis['moving']:
                    axis.update(moving=False, uncertain=True)
        self.wake.set()


def isMove(cmd):
    """True pour une commande qui peut faire bouger un moteur"""
    instruction, kind, value = cmd[1], cmd[2], any(cmd[4:8])
    return cmd[3] < NB_AXES and (
        instruction in (MVP, RFS) or instruction in (ROR, ROL) and value or
        instruction == SAP and (kind in (TARGET, RAMP_MODE) or kind == TARGET_SPEED and value))


class Card():
    """
    La carte TMCL, partagée par tous les PC connectés
    """

    def __init__(self, port=None, dummy=False, positions=None):
        self.port = port
        self.dummy = dummy
        self.positions = positions
        self.ready = False  # carte alimentée, positions vérifiées
        self.lostSupply = False  # 24 V coupé depuis la dernière reprise
        self.offTime = -SUPPLY_DELAY  # dernière fois où le 24 V était coupé
        self.settings = {}  # (axe, paramètre) -> valeur : réglages envoyés par les PC
        self.connection = None
        self.lock = threading.Lock()
        self.lastError = None

    def open(self):
        if self.dummy:
            import dummyRackTMCL
            connection = dummyRackTMCL.DummyRack('serveur')
            connection.open()
            return connection
        port = self.port
        if port is None:
            ports = glob.glob('/dev/ttyACM*')
            if len(ports) != 1:
                raise serial.SerialException(f"une carte USB attendue, trouvé {ports or 'aucune'} (voir --port)")
            port = ports[0]
        connection = serial.Serial(port, 9600, timeout=CARD_TIMEOUT, write_timeout=CARD_TIMEOUT, exclusive=True)
        log('Carte TMCL connectée sur', port)
        return connection

    def exchange(self, cmd, deadline):
        """
        Envoie une commande et retourne la réponse, ou None si la carte n'a pas répondu
        correctement. La carte est rouverte à la commande suivante en cas d'erreur USB.
        """
        with self.lock:
            if time.monotonic() > deadline:
                return None  # trop attendu : ne pas exécuter un mouvement que le PC croit perdu
            try:
                self.prepare()
                if self.ready and isMove(cmd):
                    self.check()  # coupure très récente, pas encore vue : la reprise passe avant le mouvement
                    self.prepare()
                if time.monotonic() > deadline:
                    return None
                reply = self.offReply(cmd) if not self.ready else None
                if reply is None:
                    if isMove(cmd):
                        self.positions.command(cmd[3])
                    reply = self.transfer(cmd)
            except (OSError, serial.SerialException, termios.error) as e:  # ex : USB débranché
                self.close(e)
                return None
            if reply is not None:
                self.lastError = None
                if reply[2] == 100 and cmd[1] == SAP and cmd[3] < NB_AXES:
                    value = int.from_bytes(cmd[4:8], 'big', signed=True)
                    if cmd[2] == POSITION:
                        self.positions.impose(cmd[3], value)
                    elif cmd[2] not in (TARGET, TARGET_SPEED, RAMP_MODE):
                        self.settings[cmd[3], cmd[2]] = value
            return reply

    def offReply(self, cmd):
        """
        24 V coupé : le circuit qui compte les pas est éteint, la carte répond -1 partout. Le serveur
        répond à sa place pour les positions (dernière connue) et refuse les mouvements. None sinon.
        """
        status, value = 100, 0
        if cmd[1] == GAP and cmd[2] == POSITION and cmd[3] < NB_AXES:
            value = self.positions.data()[f'axe{cmd[3]}']['position']
        elif isMove(cmd) or cmd[1] == SAP and cmd[2] == POSITION:
            status = REFUSED
            log(f'Alimentation 24 V coupée : commande refusée pour axe{cmd[3]}')
        else:
            return None
        reply = bytes([2, 1, status, cmd[1]]) + value.to_bytes(4, 'big', signed=True)
        return reply + bytes([sum(reply) & 0xff])

    def transfer(self, cmd):
        """Réponse de la carte, ou None si elle est absente ou incorrecte"""
        self.connection.reset_input_buffer()  # reste éventuel d'une réponse en retard
        self.connection.write(cmd)
        reply = self.connection.read(FRAME)
        if len(reply) != FRAME or (cmd[1] != GET_VERSION and not (checksumOk(reply) and reply[3] == cmd[1])):
            self.error(f'Réponse incorrecte de la carte : {reply.hex() or "aucune"}')
            return None
        return reply

    def ask(self, instruction, kind, motor, value=0):
        """Commande du serveur lui-même : retourne la valeur, OSError si elle est refusée"""
        cmd = bytes([1, instruction, kind, motor]) + value.to_bytes(4, 'big', signed=True)
        reply = self.transfer(cmd + bytes([sum(cmd) & 0xff]))
        if reply is None:
            raise OSError('pas de réponse correcte')
        if reply[2] != 100:
            raise OSError(f'commande {instruction} {kind} {motor} refusée ({reply[2]})')
        return int.from_bytes(reply[4:8], 'big', signed=True)

    def close(self, reason):
        self.error(f'Carte TMCL inaccessible : {reason}')
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def prepare(self):
        """
        Ouvre la carte si besoin. Les positions sont remises avant toute commande d'un PC :
        un déplacement absolu à partir d'une position fausse irait au mauvais endroit.
        """
        if self.connection is None:
            self.connection = self.open()
            self.ready = False
        if not self.ready and self.supplied() and time.monotonic() - self.offTime >= SUPPLY_DELAY:
            self.restore()
            self.ready = True

    def supplied(self):
        """
        True si les moteurs sont alimentés en 24 V, et les deux circuits qui comptent les pas
        (axes 0-2 et 3-5) aussi : éteints, ils répondent -1, même pour la vitesse maximale
        """
        if self.ask(GAP, MAX_SPEED, 0) >= 0 and self.ask(GAP, MAX_SPEED, 3) >= 0 and self.ask(GIO, *SUPPLY) > SUPPLY_OFF:
            return True
        self.offTime = time.monotonic()
        if not self.lostSupply:
            log('Alimentation 24 V coupée : positions gardées par le serveur')
            self.lostSupply = True
        return False

    def check(self):
        """
        Retourne False si la carte a perdu ses positions, qui seront alors remises par prepare()
        """
        if self.supplied() and self.ask(GGP, *MARKER) == self.positions.marker:
            return True
        self.ready = False
        self.positions.interrupt()
        return False

    def restore(self):
        """
        Si la carte a perdu ses positions (repère disparu, ou 24 V coupé), lui redonne les dernières
        connues et les réglages des PC. Aucun moteur ne bouge : seuls ses compteurs changent.
        """
        if self.ask(GGP, *MARKER) == self.positions.marker and not self.lostSupply:
            return
        self.positions.interrupt()
        saved = self.positions.data()
        # carte qui vient de démarrer : tout à 0, ou déjà en partie repris si la reprise a été interrompue
        if any(self.ask(GAP, POSITION, number) not in (0, axis['position']) or self.ask(GAP, SPEED, number)
               for number, axis in enumerate(saved.values())):
            # première utilisation, ou carte utilisée entre-temps sur un PC : ses positions sont plus récentes
            log('Positions de la carte conservées')
        else:
            for name, axis in saved.items():
                number, position = int(name[3:]), axis['position']
                if position != 0:
                    # vitesse nulle d'abord : sinon la carte rejoindrait son ancienne cible (comme setzero)
                    self.ask(ROR, 0, number, 0)
                    self.ask(SAP, POSITION, number, position)
                    if self.ask(GAP, POSITION, number) != position:
                        raise OSError(f'position de {name} non reprise')
                    log(f'Position de {name} reprise après coupure : {position}' +
                        (' (approximative : coupure pendant un mouvement)' if axis['uncertain'] else ''))
        for (axis, param), value in self.settings.items():  # la carte en a perdu une partie (vitesse, rampes...)
            self.ask(SAP, param, axis, value)
        self.positions.save()  # avant le repère : sinon une coupure maintenant ferait oublier 'uncertain'
        self.ask(SGP, *MARKER, self.positions.marker)
        self.lostSupply = False

    def readPositions(self):
        """
        Lit toutes les positions d'un coup (environ 20 ms)
        """
        with self.lock:
            try:
                self.prepare()
                if self.ready:
                    positions = [self.ask(GAP, POSITION, axis) for axis in range(NB_AXES)]
                    speeds = [self.ask(GAP, SPEED, axis) for axis in range(NB_AXES)]
                    if self.check():  # après la lecture : sinon elle pourrait dater de la coupure
                        self.positions.update(positions, speeds)
                else:
                    self.positions.interrupt()
                self.lastError = None
            except (OSError, serial.SerialException, termios.error) as e:
                self.close(e)

    def watch(self):
        """
        Suit les positions en permanence (thread). L'écriture sur la carte SD se fait en dehors
        du verrou : elle ne retarde jamais une commande.
        """
        nextRead = 0
        while True:
            if self.positions.wake.wait(max(0, nextRead - time.monotonic())):
                self.positions.wake.clear()
            if time.monotonic() >= nextRead:
                self.readPositions()
                nextRead = time.monotonic() + PERIOD
            self.positions.save()

    def error(self, message):
        if message != self.lastError:  # une seule fois : les PC interrogent la carte en continu
            log(message)
            self.lastError = message


class ClientHandler(socketserver.BaseRequestHandler):
    """
    Un PC connecté (un thread par connexion)
    """

    def receive(self):
        """
        Une commande complète, ou None si le PC s'est déconnecté
        """
        data = b''
        while len(data) < FRAME:
            part = self.request.recv(FRAME - len(data))
            if not part:
                return None
            data += part
        return data

    def handle(self):
        name = '%s:%s' % self.client_address
        log('PC connecté :', name)
        self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.request.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)  # PC éteint brutalement
        try:
            while True:
                cmd = self.receive()
                if cmd is None:
                    break
                if not checksumOk(cmd):
                    log('Commande invalide, connexion fermée :', name, cmd.hex())
                    break
                deadline = time.monotonic() + CLIENT_TIMEOUT
                reply = self.server.card.exchange(cmd, deadline)
                # une réponse trop tardive serait prise pour celle de la commande suivante
                if reply is not None and time.monotonic() < deadline:
                    self.request.sendall(reply)
        except OSError as e:
            log('Connexion perdue :', name, e)
        log('PC déconnecté :', name)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, tcpPort, card):
        super().__init__(('', tcpPort), ClientHandler)
        self.card = card


class ConfigHandler(http.server.BaseHTTPRequestHandler):
    """
    GET /config : la configuration des axes, {"axe0": {"Name": ..., ...}, ...}
    GET /positions : {"axe0": {"position": micropas, "moving": ..., "uncertain": ...}, ...}
    POST /config : liste de modifications [axe, paramètre, valeur] (paramètre null = supprimer
    l'axe), appliquées ensemble ; retourne la nouvelle configuration
    """
    timeout = 10  # PC qui ne termine pas sa demande

    def do_GET(self):
        if self.path == '/positions':
            self.send(200, json.dumps(self.server.positions.data(), indent=4), 'application/json')
        else:
            self.answer([])

    def do_POST(self):
        try:
            # ce type interdit à une page web quelconque d'envoyer des modifications
            if self.headers.get_content_type() != 'application/json':
                raise ValueError('type de données incorrect')
            changes = json.loads(self.rfile.read(min(int(self.headers['Content-Length']), 1000000)))
            for axis, param, value in changes:
                if not re.fullmatch('axe[0-5]', axis) or not (param is None or isinstance(param, str) and param):
                    raise ValueError(f'modification incorrecte : {axis} {param}')
                if not (value is None or isinstance(value, (str, int, float))):
                    raise ValueError(f'valeur incorrecte pour {axis} {param}')
        except (TypeError, ValueError) as e:
            self.send(400, f'demande refusée : {e}')
            return
        self.answer(changes)

    def answer(self, changes):
        if self.path != '/config':
            self.send(404, 'adresse inconnue, voir /config')
            return
        try:
            with self.server.lock:
                settings = JsonSettings(self.server.filename)  # relu à chaque fois : modifiable à la main
                for axis, param, value in changes:
                    if param is None:
                        settings.remove(axis)
                    else:
                        settings.setValue(f'{axis}/{param}', value)
                if changes:
                    settings.sync()
                    log('Config modifiée par', self.client_address[0], ':',
                        ', '.join(sorted({axis for axis, _, _ in changes})))
                axes = {axis: settings.group(axis) for axis in settings.childGroups()}
        except (OSError, ValueError) as e:
            log('Erreur de configuration :', e)
            self.send(500, f'{self.server.filename} : {e}')
            return
        self.send(200, json.dumps(axes, ensure_ascii=False, indent=4), 'application/json')

    def send(self, status, text, contentType='text/plain'):
        body = text.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', contentType + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # pas une ligne par lecture


class ConfigServer(http.server.ThreadingHTTPServer):

    def __init__(self, tcpPort, filename, positions):
        super().__init__(('', tcpPort), ConfigHandler)
        self.filename = filename
        self.positions = positions
        self.lock = threading.Lock()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Serveur réseau pour un rack TMCL')
    parser.add_argument('--port', help='port USB de la carte (automatique par défaut)')
    parser.add_argument('--tcp', type=int, default=4000, help='port réseau (4000 par défaut)')
    parser.add_argument('--config', default=str(pathlib.Path(__file__).resolve().parent / 'configRack.json'),
                        help='fichier de configuration des axes (configRack.json par défaut)')
    parser.add_argument('--dummy', action='store_true', help='rack simulé, sans carte')
    args = parser.parse_args()

    positions = Positions(str(pathlib.Path(args.config).resolve().parent / 'positionsRack.json'))
    card = Card(args.port, args.dummy, positions)
    with Server(args.tcp, card) as server, ConfigServer(args.tcp + 1, args.config, positions) as configServer:
        threading.Thread(target=configServer.serve_forever, daemon=True).start()
        threading.Thread(target=card.watch, daemon=True).start()
        log(f'Serveur TMCL prêt sur le port réseau {args.tcp}, config sur le port {args.tcp + 1}' + (' (DUMMY)' if args.dummy else ''))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            log('Arrêt du serveur')
