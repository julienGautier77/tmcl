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
import pathlib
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


def log(*args):
    print(*args, flush=True)  # flush : visible tout de suite dans journalctl


def checksumOk(frame):
    return len(frame) == FRAME and frame[8] == sum(frame[0:8]) & 0xff


class Card():
    """
    La carte TMCL, partagée par tous les PC connectés
    """

    def __init__(self, port=None, dummy=False):
        self.port = port
        self.dummy = dummy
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
                if self.connection is None:
                    self.connection = self.open()
                self.connection.reset_input_buffer()  # reste éventuel d'une réponse en retard
                self.connection.write(cmd)
                reply = self.connection.read(FRAME)
            except (OSError, serial.SerialException, termios.error) as e:  # ex : USB débranché
                self.error(f'Carte TMCL inaccessible : {e}')
                if self.connection is not None:
                    self.connection.close()
                    self.connection = None
                return None
            if len(reply) != FRAME or (cmd[1] != GET_VERSION and not (checksumOk(reply) and reply[3] == cmd[1])):
                self.error(f'Réponse incorrecte de la carte : {reply.hex() or "aucune"}')
                return None
            self.lastError = None
            return reply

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
    POST /config : liste de modifications [axe, paramètre, valeur] (paramètre null = supprimer
    l'axe), appliquées ensemble ; retourne la nouvelle configuration
    """
    timeout = 10  # PC qui ne termine pas sa demande

    def do_GET(self):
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

    def __init__(self, tcpPort, filename):
        super().__init__(('', tcpPort), ConfigHandler)
        self.filename = filename
        self.lock = threading.Lock()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Serveur réseau pour un rack TMCL')
    parser.add_argument('--port', help='port USB de la carte (automatique par défaut)')
    parser.add_argument('--tcp', type=int, default=4000, help='port réseau (4000 par défaut)')
    parser.add_argument('--config', default=str(pathlib.Path(__file__).resolve().parent / 'configRack.json'),
                        help='fichier de configuration des axes (configRack.json par défaut)')
    parser.add_argument('--dummy', action='store_true', help='rack simulé, sans carte')
    args = parser.parse_args()

    with Server(args.tcp, Card(args.port, args.dummy)) as server, \
            ConfigServer(args.tcp + 1, args.config) as configServer:
        threading.Thread(target=configServer.serve_forever, daemon=True).start()
        log(f'Serveur TMCL prêt sur le port réseau {args.tcp}, config sur le port {args.tcp + 1}' + (' (DUMMY)' if args.dummy else ''))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            log('Arrêt du serveur')
