# -*- coding: utf-8 -*-
"""
Rack TMCL simulé, pour tester les interfaces sans matériel.

DummyRack remplace la connexion pyserial dans moteurTMCL.py : il reçoit les mêmes
trames TMCL de 9 octets qu'un vrai rack et y répond. Le reste du code est inchangé.

Activation, pour n'importe quel script :
    python test2motor.py --dummy
ou
    TMCL_DUMMY=1 python test2motor.py

@author: Gautier julien loa
"""

import struct
import time

NB_AXES = 6 # axes par rack (0-5)
SUPPLY_VOLTAGE = 240 # dixièmes de volt ; mettre 50 pour tester l'affichage "ALIM OFF"
CLOCK = 16000000 # horloge (Hz) du générateur de rampe TMC428/429

# codes de retour TMCL
OK = 100
WRONG_CHECKSUM = 1
INVALID_COMMAND = 2
WRONG_TYPE = 3


def toInt32(value):
    """
    Ramène value dans un entier signé 32 bits, comme les registres du controleur
    """
    return (value + 0x80000000) % 0x100000000 - 0x80000000


class DummyAxis():
    """
    Un axe simulé. La position est calculée à chaque lecture d'après le temps écoulé ;
    le mouvement se fait à vitesse constante (rampe d'accélération non simulée).
    """

    def __init__(self):
        # paramètres d'axe (SAP/GAP) ; ini() de moteurTMCL écrase les valeurs utiles
        self.params = {4: 1000, 5: 1000, 6: 100, 7: 0, 12: 1, 13: 1, 140: 7, 153: 2, 154: 2}
        self.pos = 0.0 # position en micropas
        self.target = 0
        self.velocity = 0 # vitesse demandée par ROR/ROL (unités internes)
        self.positionMode = True # True : va vers target ; False : tourne à velocity
        self.lastTime = time.monotonic()

    def stepsPerSecond(self, speed):
        """
        Vitesse interne (0-2047) -> micropas/s (formule TMC428/429)
        """
        return CLOCK * speed / (2 ** self.params[154] * 2048 * 32)

    def update(self):
        """
        Avance la position jusqu'à l'instant présent
        """
        now = time.monotonic()
        dt = now - self.lastTime
        self.lastTime = now
        if self.positionMode:
            step = self.stepsPerSecond(self.params[4]) * dt
            delta = self.target - self.pos
            if abs(delta) <= step:
                self.pos = float(self.target)
            else:
                self.pos += step if delta > 0 else -step
        else:
            self.pos += self.stepsPerSecond(self.velocity) * dt

    def moveTo(self, target):
        self.target = toInt32(target)
        self.positionMode = True

    def rotate(self, velocity):
        self.velocity = velocity
        self.positionMode = False

    def setParam(self, param, value):
        if param == 0: # position cible
            self.moveTo(value)
        elif param == 1: # position actuelle
            self.pos = float(value)
        elif param == 2: # vitesse cible
            self.rotate(value)
        else:
            self.params[param] = value

    def getParam(self, param):
        """
        Valeur du paramètre, ou None s'il n'est pas simulé
        """
        if param == 0:
            return self.target
        if param == 1:
            return toInt32(int(self.pos))
        if param == 3: # vitesse actuelle
            if self.positionMode:
                return 0 if self.pos == self.target else self.params[4] if self.target > self.pos else -self.params[4]
            return self.velocity
        if param == 8: # position atteinte
            return int(self.positionMode and self.pos == self.target)
        if param in (10, 11): # fins de course droit / gauche : jamais déclenchés
            return 0
        return self.params.get(param)


class DummyRack():
    """
    Remplace l'objet serial.Serial d'un rack (open, close, write, read)
    """

    def __init__(self, port):
        self.port = port
        self.baudrate = 9600
        self.timeout = 1
        self.is_open = False
        self.axes = [DummyAxis() for _ in range(NB_AXES)]
        self.variables = {} # variables libres (banque 2), perdues quand la carte est éteinte
        self.reply = b''
        print('Rack TMCL simulé (DUMMY) à la place de', port)

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False

    def reset_input_buffer(self):
        self.reply = b''

    def write(self, cmd):
        """
        Reçoit une trame : adresse, instruction, type, moteur/banque, valeur (4 octets), checksum
        """
        address, instruction, instrType, motor, value, checksum = struct.unpack('>BBBBiB', cmd)
        if checksum != sum(cmd[0:8]) & 0xff:
            status, result = WRONG_CHECKSUM, 0
        else:
            status, result = self.execute(instruction, instrType, motor, value)
        out = struct.pack('>BBBBi', 2, address, status, instruction, result)
        self.reply = out + bytes([sum(out) & 0xff])
        return len(cmd)

    def read(self, size=1):
        out, self.reply = self.reply[:size], self.reply[size:]
        return out

    def execute(self, instruction, instrType, motor, value):
        """
        Exécute une instruction TMCL et retourne (status, valeur)
        """
        if instruction == 15: # GIO : lecture d'entrée, "motor" est ici la banque
            if (instrType, motor) == (8, 1): # tension d'alimentation
                return OK, SUPPLY_VOLTAGE
            return WRONG_TYPE, 0

        if instruction in (9, 10) and motor == 2: # SGP/GGP, "motor" est ici la banque
            if instruction == 9:
                self.variables[instrType] = value
            return OK, self.variables.get(instrType, 0)

        if instruction not in (1, 2, 3, 4, 5, 6):
            return INVALID_COMMAND, 0
        if motor >= NB_AXES:
            return WRONG_TYPE, 0

        axis = self.axes[motor]
        axis.update()
        if instruction == 1: # ROR
            axis.rotate(value)
        elif instruction == 2: # ROL
            axis.rotate(-value)
        elif instruction == 3: # MST
            axis.rotate(0)
        elif instruction == 4: # MVP
            if instrType == 0: # absolu
                axis.moveTo(value)
            elif instrType == 1: # relatif à la position actuelle
                axis.moveTo(int(axis.pos) + value)
            else:
                return WRONG_TYPE, 0
        elif instruction == 5: # SAP
            axis.setParam(instrType, value)
        elif instruction == 6: # GAP
            value = axis.getParam(instrType)
            if value is None:
                return WRONG_TYPE, 0
        return OK, value
