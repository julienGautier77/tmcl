# -*- coding: utf-8 -*-
"""
Appli d'un rack TMCL : un bouton par axe, avec le nom du moteur. Un clic ouvre la
fenêtre de commande du moteur (ONEMOTORGUI).

    python rackTMCL.py rack1
    python rackTMCL.py rack1 --dummy      (sans matériel)

rackConfigTMCL.py crée aussi un lanceur par rack (appli_rack1.py).
Si le rack ne répond pas au démarrage, l'appli propose d'utiliser la carte branchée en USB
sur ce PC, ou de continuer en simulation.

@author: Gautier julien loa
"""

import sys
import pathlib

from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QGridLayout, QLabel, QPushButton, QMessageBox, QInputDialog,
)
from PyQt6.QtGui import QIcon
from PyQt6.QtCore import Qt

import qdarkstyle
import moteurTMCL
from oneMotorTMCLGui import ONEMOTORGUI

NB_AXES = 6


class RACKGUI(QWidget):
    """
    RACKGUI(rack='rack1') : rack = identifiant du rack dans racksTMCL.json
    """

    def __init__(self, rack, parent=None):
        super(RACKGUI, self).__init__(parent)
        self.rack = rack
        self.motorWindows = {}  # axe -> ONEMOTORGUI

        self.setStyleSheet(qdarkstyle.load_stylesheet(qt_api='pyqt6'))
        self.setWindowIcon(QIcon(str(pathlib.Path(__file__).parent / 'icons' / 'LOA.png')))
        self.setWindowTitle(rack + (' (DUMMY)' if moteurTMCL.DUMMY else ''))
        self.setup()

    def setup(self):
        mainLayout = QVBoxLayout()
        title = QLabel(self.windowTitle())
        title.setStyleSheet("font: bold 20pt; color: yellow")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mainLayout.addWidget(title)
        address = QLabel(f"{moteurTMCL.getRackAddress(self.rack)}   -   config : {moteurTMCL.confTMCL.source(self.rack)}")
        address.setStyleSheet("color: #888")
        address.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mainLayout.addWidget(address)

        grid = QGridLayout()
        self.buttons = []
        for axis in range(NB_AXES):
            name = moteurTMCL.confTMCL.value(f"{self.rack}_axe{axis}/Name")
            button = QPushButton(f"axe{axis}\nnon configuré" if name is None else str(name))
            button.setToolTip(f"{self.rack} axe{axis}")
            button.setMinimumSize(150, 70)
            button.setStyleSheet("font: bold 13pt" if name is not None else "color: #777")
            button.setEnabled(name is not None)
            button.clicked.connect(lambda checked, axis=axis: self.openMotor(axis))
            grid.addWidget(button, axis // 3, axis % 3)
            self.buttons.append(button)
        mainLayout.addLayout(grid)
        if not any(button.isEnabled() for button in self.buttons):
            mainLayout.addWidget(QLabel("Aucun axe configuré : voir rackConfigTMCL.py"))
        self.setLayout(mainLayout)

    def openMotor(self, axis):
        """
        Ouvre la fenêtre du moteur, ou la remet au premier plan si elle est déjà ouverte
        """
        window = self.motorWindows.get(axis)
        if window is not None and window.isWinOpen:
            window.showNormal()
            window.raise_()
            window.activateWindow()
            return
        try:
            # recréée à chaque ouverture : la configuration a pu changer, même depuis un autre PC
            window = ONEMOTORGUI(mot=f"axe{axis}", rack=self.rack, nomWin=self.rack,
                                 showRef=False, unit=1, jogValue=1)
            self.motorWindows[axis] = window
            self.buttons[axis].setText(window.name[0])
            window.show()
            window.startThread2()
            window.isWinOpen = True
        except Exception as e:
            QMessageBox.critical(self, "Erreur", f"Impossible d'ouvrir axe{axis} du {self.rack} :\n{e}")

    def closeEvent(self, event):
        for window in self.motorWindows.values():
            if window.isWinOpen:
                window.close()
        event.accept()


def chooseUsb(rack):
    """
    Passe le rack sur la carte branchée en USB, en la faisant choisir s'il y a plusieurs ports
    """
    ports = moteurTMCL.usbPorts()
    if not ports:
        QMessageBox.warning(None, rack, "Aucun port série USB trouvé sur ce PC.\n\nLa carte n'a qu'une prise USB : "
                            "débranchez-la du Raspberry Pi pour la brancher sur ce PC.")
        return
    # toujours demandé : une commande ne doit pas partir vers un autre appareil du labo
    names = [f"{port} - {description}" for port, description in ports]
    name, ok = QInputDialog.getItem(None, rack, "Port de la carte TMCL :", names, 0, False)
    if ok:
        moteurTMCL.useUsb(rack, ports[names.index(name)][0])


def checkRack(rack):
    """
    Vérifie que le rack répond, sinon propose l'USB ou la simulation. Retourne False s'il faut quitter.
    """
    while not moteurTMCL.rackResponds(rack):
        msg = QMessageBox()
        msg.setStyleSheet(qdarkstyle.load_stylesheet(qt_api='pyqt6'))
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle(rack)
        msg.setText(f"Le {rack} ne répond pas ({moteurTMCL.getRackAddress(rack)}).")
        msg.setInformativeText("Carte en USB : carte branchée directement sur ce PC (et plus sur le Raspberry Pi).\n"
                               "Simulation : aucun vrai moteur ne bougera.")
        usb = msg.addButton("Carte en USB", QMessageBox.ButtonRole.ActionRole)
        simulation = msg.addButton("Simulation", QMessageBox.ButtonRole.AcceptRole)
        retry = msg.addButton("Réessayer", QMessageBox.ButtonRole.ActionRole)
        leave = msg.addButton("Quitter", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(retry)
        msg.setEscapeButton(leave)
        msg.exec()
        if msg.clickedButton() is simulation:
            moteurTMCL.DUMMY = True
        elif msg.clickedButton() is usb:
            chooseUsb(rack)
        elif msg.clickedButton() is not retry:
            return False
    return True


def runRack(rack):
    appli = QApplication(sys.argv)
    if not checkRack(rack):
        return
    try:
        w = RACKGUI(rack)
    except OSError as e:
        QMessageBox.critical(None, rack, f"Configuration du {rack} illisible :\n{e}")
        return
    w.show()
    appli.exec()


if __name__ == '__main__':
    names = [arg for arg in sys.argv[1:] if not arg.startswith('--')]
    runRack(names[0] if names else 'rack1')
