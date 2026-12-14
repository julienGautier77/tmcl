# -*- coding: utf-8 -*-
"""
Appli d'un rack TMCL : une carte par axe, avec le nom du moteur. Un clic ouvre la
fenêtre de commande du moteur (ONEMOTORGUI) ; la carte reste verte tant qu'elle est ouverte,
et affiche comme elle le nom de la référence où se trouve le moteur.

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
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QMessageBox,
    QInputDialog, QSizePolicy,
)
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtCore import Qt, QEvent

import qdarkstyle
import moteurTMCL
from oneMotorTMCLGui import ONEMOTORGUI

NB_AXES = 6
LOGO = str(pathlib.Path(__file__).parent / 'icons' / 'LOA.png')

# ajouté à qdarkstyle ; #a3c62c = vert du logo LOA
STYLE = """
#rack { background-color: #14181d; }
#rack QLabel { background: transparent; border: none; padding: 0px; }
#rack #logo { background-color: white; border-radius: 10px; padding: 4px; }
#title { color: #f2f5f7; font-size: 20pt; font-weight: bold; }
#info { color: #8f9ba7; font-size: 10pt; }
#mode { color: #a3c62c; font-size: 10pt; font-weight: bold; }
#mode[dummy="true"] { color: #ffb347; }

#card { background-color: #1f262e; border: 1px solid #303a45; border-radius: 12px; padding: 0px; }
#card:focus { border-color: #66747f; }
#card:hover { background-color: #28313b; border-color: #a3c62c; }
#card:pressed { background-color: #171c22; }
#card[open="true"] { background-color: #26301f; border: 1px solid #a3c62c; }
#card:disabled { background-color: transparent; border: 1px dashed #303a45; }

#cardAxis { color: #8f9ba7; font-size: 9pt; font-weight: bold; }
#cardName { color: #f2f5f7; font-size: 16pt; font-weight: bold; }
#cardName:disabled { color: #6b7681; font-size: 12pt; font-weight: normal; }
#cardRef { color: #ffd75e; font-size: 11pt; font-weight: bold; }
#cardRef[warning="true"] { color: #ff6b5e; }
#cardState { color: #8f9ba7; font-size: 10pt; }
#cardState[open="true"] { color: #a3c62c; }
"""


def setFlag(widget, name, value):
    """Change une propriété utilisée par STYLE et redessine le widget"""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class MOTORCARD(QPushButton):
    """Bouton d'un axe : numéro, nom du moteur, référence et état de sa fenêtre. name = None si non configuré"""

    def __init__(self, axis, name, parent=None):
        super(MOTORCARD, self).__init__(parent)
        self.setObjectName("card")
        self.setMinimumSize(190, 140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        self.axisLabel, self.nameLabel, self.refLabel, self.stateLabel = QLabel(f"AXE {axis}"), QLabel(), QLabel(), QLabel()
        for label, objectName in ((self.axisLabel, "cardAxis"), (self.nameLabel, "cardName"),
                                  (self.refLabel, "cardRef"), (self.stateLabel, "cardState")):
            label.setObjectName(objectName)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.axisLabel)
        layout.addStretch()
        layout.addWidget(self.nameLabel)
        layout.addWidget(self.refLabel)
        layout.addStretch()
        layout.addWidget(self.stateLabel)
        for label in (self.nameLabel, self.refLabel):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # voir showName
        self.ref = ''

        self.setEnabled(name is not None)
        self.setCursor(Qt.CursorShape.PointingHandCursor if name is not None else Qt.CursorShape.ArrowCursor)
        self.setName("Non configuré" if name is None else str(name))
        if name is not None:
            self.setOpen(False)

    def setName(self, name):
        self.name = name
        self.showName()

    def setRef(self, ref, warning=False):
        self.ref = ref
        setFlag(self.refLabel, "warning", warning)
        self.showName()

    def showName(self):
        """Coupe les noms trop longs pour la carte (noms complets dans l'info-bulle)"""
        for label, text in ((self.nameLabel, self.name), (self.refLabel, self.ref)):
            label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, label.width()))
        self.setToolTip(f"{self.name}\n{self.ref}".strip())
        self.setAccessibleName(f"{self.axisLabel.text()} {self.name} {self.ref}".strip())

    def setOpen(self, isOpen):
        self.stateLabel.setText("● Ouvert" if isOpen else "Ouvrir")
        setFlag(self, "open", isOpen)
        setFlag(self.stateLabel, "open", isOpen)

    def resizeEvent(self, event):
        super(MOTORCARD, self).resizeEvent(event)
        self.layout().activate()
        self.showName()


class RACKGUI(QWidget):
    """
    RACKGUI(rack='rack1') : rack = identifiant du rack dans racksTMCL.json
    """

    def __init__(self, rack, parent=None):
        super(RACKGUI, self).__init__(parent)
        self.rack = rack
        self.motorWindows = {}  # axe -> ONEMOTORGUI

        self.setObjectName("rack")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(qdarkstyle.load_stylesheet(qt_api='pyqt6') + STYLE)
        self.setWindowIcon(QIcon(LOGO))
        self.setWindowTitle(rack + (' (DUMMY)' if moteurTMCL.DUMMY else ''))
        self.setup()

    def setup(self):
        mainLayout = QVBoxLayout()
        mainLayout.setContentsMargins(24, 20, 24, 24)
        mainLayout.setSpacing(20)

        address = str(moteurTMCL.getRackAddress(self.rack))
        if moteurTMCL.DUMMY:
            mode, info = "SIMULATION", "aucun vrai moteur ne bouge"
        elif address.startswith('socket://'):
            mode, info = "RÉSEAU", address.removeprefix('socket://')
        else:
            mode, info = "USB", address
        header = QHBoxLayout()
        header.setSpacing(16)
        logo = QLabel()
        logo.setObjectName("logo")
        logo.setPixmap(QPixmap(LOGO).scaledToHeight(56, Qt.TransformationMode.SmoothTransformation))
        header.addWidget(logo)
        titleLayout = QVBoxLayout()
        titleLayout.setSpacing(2)
        title = QLabel(self.rack)
        title.setObjectName("title")
        titleLayout.addWidget(title)
        infoLayout = QHBoxLayout()
        infoLayout.setSpacing(10)
        modeLabel = QLabel(mode)
        modeLabel.setObjectName("mode")
        modeLabel.setProperty("dummy", moteurTMCL.DUMMY)
        infoLayout.addWidget(modeLabel)
        infoLabel = QLabel(f"{info}   ·   configuration : {moteurTMCL.confTMCL.source(self.rack)}")
        infoLabel.setObjectName("info")
        infoLayout.addWidget(infoLabel)
        infoLayout.addStretch()
        titleLayout.addLayout(infoLayout)
        header.addLayout(titleLayout, 1)
        mainLayout.addLayout(header)

        grid = QGridLayout()
        grid.setSpacing(14)
        self.buttons = []
        for axis in range(NB_AXES):
            card = MOTORCARD(axis, moteurTMCL.confTMCL.value(f"{self.rack}_axe{axis}/Name"))
            card.clicked.connect(lambda checked, axis=axis: self.openMotor(axis))
            grid.addWidget(card, axis // 3, axis % 3)
            self.buttons.append(card)
        mainLayout.addLayout(grid, 1)
        if not any(button.isEnabled() for button in self.buttons):
            empty = QLabel("Aucun axe configuré : voir rackConfigTMCL.py")
            empty.setObjectName("info")
            mainLayout.addWidget(empty)
        self.setLayout(mainLayout)

    def eventFilter(self, watched, event):
        """Fenêtre d'un moteur fermée : met à jour sa carte"""
        if event.type() == QEvent.Type.Hide:
            for axis, window in self.motorWindows.items():
                if window is watched:
                    self.buttons[axis].setName(window.name[0])  # a pu être renommé
                    self.buttons[axis].setOpen(window.isWinOpen)
                    if not window.isWinOpen:
                        self.buttons[axis].setRef('')  # plus suivi : un autre PC peut le déplacer
        return super(RACKGUI, self).eventFilter(watched, event)

    def showRef(self, axis, window, text):
        """Recopie sur la carte ce qu'affiche la fenêtre du moteur : référence, ALIM OFF, CONNEXION PERDUE"""
        if window is self.motorWindows.get(axis) and window.isWinOpen:
            self.buttons[axis].setRef('' if text == '?' else text, window.alimOff or window.connectionLost)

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
            self.buttons[axis].setName(window.name[0])
            window.installEventFilter(self)
            window.enPosition.textChanged.connect(lambda text: self.showRef(axis, window, text))
            window.show()
            window.startThread2()
            window.isWinOpen = True
            self.buttons[axis].setOpen(True)
            self.showRef(axis, window, window.enPosition.text())
            self.checkPosition(axis)
        except Exception as e:
            QMessageBox.critical(self, "Erreur", f"Impossible d'ouvrir axe{axis} du {self.rack} :\n{e}")

    def checkPosition(self, axis):
        """
        Prévient si la position gardée par le Raspberry Pi est approximative
        """
        if not str(moteurTMCL.getRackAddress(self.rack)).startswith('socket://'):
            return  # carte en USB sur ce PC : le Raspberry Pi ne la suit pas
        remote = moteurTMCL.confTMCL.remote(self.rack)
        if remote is not None and remote.uncertainPosition(f"axe{axis}"):
            QMessageBox.warning(self.motorWindows[axis], self.buttons[axis].name,
                                "Le courant a été coupé pendant un mouvement de ce moteur.\n\n"
                                "La position affichée est approximative : vérifiez-la avant tout déplacement absolu.\n"
                                "Cet avertissement disparaît après une remise à zéro (bouton Zero).")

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
    appli.setWindowIcon(QIcon(LOGO)) # pour les messages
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
