# -*- coding: utf-8 -*-
"""
Configuration d'un rack TMCL complet : on choisit (ou on crée) un rack, puis on règle
ses 6 axes sur un seul écran (nom, type de moteur, pas/µm, courant, vitesse, switchs).

Choisir un type remplit les valeurs de l'axe depuis motorPresetsTMCL.json.
Rien n'est écrit avant "Enregistrer", qui affiche d'abord la liste des modifications.
Les références et butées d'un axe déjà configuré sont conservées.

La configuration est enregistrée sur le Raspberry Pi du rack (commune à tous les PC) si
serveurTMCL.py y tourne, sinon sur ce PC : la fenêtre indique toujours laquelle est affichée.

L'enregistrement crée aussi l'appli du rack (ex : appli_rack1.py) : un bouton par moteur,
qui ouvre sa fenêtre de commande.

    python rackConfigTMCL.py
    python rackConfigTMCL.py --dummy      (config de ce PC, applis simulées)

@author: Gautier julien loa
"""

import sys
import os
import pathlib
import re
import subprocess

from PyQt6.QtWidgets import (
    QApplication, QWidget, QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QCheckBox,
    QPushButton, QMessageBox,
)
from PyQt6.QtGui import QIcon

import qdarkstyle
import jsonSettings
import moteurTMCL
from remoteSettings import copyRack, rackAxes
from addMotorTMCL import ADDRACKDIALOG, PRESET_KEYS, createMotor

NB_AXES = 6
UNUSED = None  # axe non configuré
CUSTOM = ""  # réglages de l'axe qui ne correspondent à aucun type de la bibliothèque

# noms affichés dans la liste des modifications
LABELS = {"Name": "nom", "stepmotor": "pas/µm", "Cmax": "courant max", "Cstandby": "courant standby",
          "Vmax": "vitesse max", "AccMax": "accélération", "rightSwitchEnable": "switch droit",
          "leftSwitchEnable": "switch gauche"}


class AXISROW():
    """
    Une ligne de la fenêtre : les réglages d'un axe du rack
    """
    TITLES = ("Axe", "Nom", "Type de moteur", "Pas/µm (ou pas/°)", "Courant max",
              "Vitesse max", "Accélération", "Switch droit", "Switch gauche")

    def __init__(self, axis, presets, grid, line):
        self.axis = axis
        self.presets = presets
        self.saved = None  # valeurs du fichier (None si l'axe n'est pas configuré)
        self.params = {}  # les paramètres du type, y compris ceux non affichés

        self.nameEdit = QLineEdit()
        self.nameEdit.setMinimumWidth(140)
        self.typeCombo = QComboBox()
        self.typeCombo.setMinimumWidth(220)
        self.stepmotorSpin = QDoubleSpinBox()
        self.stepmotorSpin.setDecimals(6)
        self.stepmotorSpin.setRange(0.000001, 1000000)
        self.stepmotorSpin.setToolTip("Nombre de pas pour avancer de 1 µm (ou de 1° pour une rotation)")
        self.cmaxSpin = QSpinBox()
        self.cmaxSpin.setRange(0, 255)
        self.vmaxSpin = QSpinBox()
        self.vmaxSpin.setRange(0, 2047)
        self.accSpin = QSpinBox()
        self.accSpin.setRange(0, 2047)
        self.rightCheck = QCheckBox()
        self.leftCheck = QCheckBox()

        self.spins = {"stepmotor": self.stepmotorSpin, "Cmax": self.cmaxSpin,
                      "Vmax": self.vmaxSpin, "AccMax": self.accSpin}
        self.settings = [self.nameEdit, *self.spins.values(), self.rightCheck, self.leftCheck]

        widgets = [QLabel(f"axe{axis}"), self.nameEdit, self.typeCombo, *self.spins.values(),
                   self.rightCheck, self.leftCheck]
        for column, widget in enumerate(widgets):
            grid.addWidget(widget, line, column)

        self.typeCombo.currentIndexChanged.connect(self.typeChanged)

    def findType(self, values):
        """
        Type de la bibliothèque correspondant aux valeurs. stepmotor est ignoré :
        c'est une calibration, elle peut être propre à chaque axe.
        """
        for name in sorted(self.presets.childGroups()):
            if all(values.get(k) == self.presets.value(name+"/"+k) for k in PRESET_KEYS if k != "stepmotor"):
                return name
        return CUSTOM

    def load(self, saved):
        """
        Affiche les valeurs du fichier (saved=None : axe non configuré)
        """
        self.saved = saved
        current = UNUSED if saved is None else self.findType(saved)
        self.typeCombo.blockSignals(True)
        self.typeCombo.clear()
        self.typeCombo.addItem("-- non utilisé --", UNUSED)
        if current == CUSTOM:
            self.typeCombo.addItem("(réglages personnalisés)", CUSTOM)
        for name in sorted(self.presets.childGroups()):
            self.typeCombo.addItem(name, name)
        self.setType(current)
        self.typeCombo.blockSignals(False)

        self.nameEdit.setText(f"axe{self.axis}" if saved is None else str(saved.get("Name", "")))
        self.rightCheck.setChecked(bool(saved and saved.get("rightSwitchEnable")))
        self.leftCheck.setChecked(bool(saved and saved.get("leftSwitchEnable")))
        self.setParams(saved or {})
        self.updateEnabled()

    def setParams(self, values):
        self.params = {k: values[k] for k in PRESET_KEYS if k in values}
        for k, spin in self.spins.items():
            value = self.params.get(k, spin.minimum())
            spin.setValue(float(value) if k == "stepmotor" else int(value))

    def type(self):
        return self.typeCombo.currentData()

    def setType(self, name):
        # pas de findData : il ne distingue pas bien None et ""
        for i in range(self.typeCombo.count()):
            if self.typeCombo.itemData(i) == name:
                self.typeCombo.setCurrentIndex(i)
                return

    def typeChanged(self):
        name = self.type()
        if name == CUSTOM or (self.saved is not None and name == self.findType(self.saved)):
            self.setParams(self.saved)  # retour au type enregistré : on retrouve aussi sa calibration
        elif name != UNUSED:
            self.setParams({k: self.presets.value(name+"/"+k) for k in PRESET_KEYS})
        self.updateEnabled()

    def updateEnabled(self):
        for widget in self.settings:
            widget.setEnabled(self.type() != UNUSED)

    def values(self):
        values = dict(self.params)
        values.update({k: spin.value() for k, spin in self.spins.items()})
        values["Name"] = self.nameEdit.text().strip()
        values["rightSwitchEnable"] = self.rightCheck.isChecked()
        values["leftSwitchEnable"] = self.leftCheck.isChecked()
        return values

    def changes(self):
        """
        Valeurs à écrire : {} si rien n'a changé, None si l'axe est à supprimer
        """
        if self.type() == UNUSED:
            return {} if self.saved is None else None
        values = self.values()
        if self.saved is None:
            return values
        return {k: v for k, v in values.items() if v != self.saved.get(k, False)}

    def describe(self):
        """
        Résumé des modifications pour la confirmation ('' si aucune)
        """
        changes = self.changes()
        if changes is None:
            return f"axe{self.axis} : SUPPRIMÉ ('{self.saved.get('Name')}', avec ses références et butées)"
        if not changes:
            return ""
        if self.saved is None:
            return f"axe{self.axis} : nouveau, '{changes['Name']}', type {self.type()}"
        return f"axe{self.axis} : " + ", ".join(
            f"{LABELS.get(k, k)} {self.text(self.saved.get(k, False))} → {self.text(v)}" for k, v in changes.items())

    @staticmethod
    def text(value):
        return {True: "oui", False: "non"}[value] if isinstance(value, bool) else str(value)


def createLauncher(rack):
    """
    Crée le script qui lance l'appli du rack et retourne son chemin. Les noms des moteurs
    sont lus dans la config au lancement : le script ne dépend que du nom du rack.
    """
    path = pathlib.Path(__file__).parent / f"appli_{re.sub(r'[^A-Za-z0-9_-]', '_', rack)}.py"
    path.write_text(
        "# -*- coding: utf-8 -*-\n"
        "# Appli d'un rack TMCL, créée par rackConfigTMCL.py\n"
        "from rackTMCL import runRack\n\n"
        "if __name__ == '__main__':\n"
        f"    runRack({rack!r})\n", encoding='utf-8')
    return path


class RACKCONFIGWIDGET(QWidget):

    def __init__(self, parent=None):
        super(RACKCONFIGWIDGET, self).__init__(parent)
        p = pathlib.Path(__file__)
        self.configPath = str(p.parent / "fichiersConfig") + os.sep
        self.presets = jsonSettings.openConfig(self.configPath+'motorPresetsTMCL.json')
        self.racks = jsonSettings.openConfig(self.configPath+'racksTMCL.json')
        self.rack = None  # rack affiché

        self.setStyleSheet(qdarkstyle.load_stylesheet(qt_api='pyqt6'))
        self.setWindowTitle("Configuration d'un rack TMCL")
        self.setWindowIcon(QIcon(str(p.parent / "icons" / "LOA.png")))
        self.setup()
        self.refreshRacks()

    def setup(self):
        mainLayout = QVBoxLayout()
        mainLayout.setSpacing(12)
        mainLayout.setContentsMargins(15, 15, 15, 15)

        title = QLabel("🗄️ Configuration d'un rack TMCL")
        title.setStyleSheet("font: bold 14pt; color: #4a9eff;")
        mainLayout.addWidget(title)

        rackLayout = QHBoxLayout()
        rackLayout.addWidget(QLabel("Rack :"))
        self.rackCombo = QComboBox()
        self.rackCombo.setMinimumWidth(260)
        self.rackCombo.currentIndexChanged.connect(self.rackChanged)
        rackLayout.addWidget(self.rackCombo)
        self.newRackButton = QPushButton("➕ Nouveau rack")
        self.newRackButton.clicked.connect(self.newRack)
        rackLayout.addWidget(self.newRackButton)
        self.editRackButton = QPushButton("✏️ Adresse")
        self.editRackButton.setToolTip("Réseau (Raspberry Pi) ou port USB de ce PC")
        self.editRackButton.clicked.connect(self.editRack)
        rackLayout.addWidget(self.editRackButton)
        rackLayout.addStretch()
        rackLayout.addWidget(QLabel("Même type pour les 6 axes :"))
        self.allTypesCombo = QComboBox()
        self.allTypesCombo.addItems(sorted(self.presets.childGroups()))
        rackLayout.addWidget(self.allTypesCombo)
        self.allTypesButton = QPushButton("Appliquer")
        self.allTypesButton.clicked.connect(self.applyTypeToAll)
        rackLayout.addWidget(self.allTypesButton)
        mainLayout.addLayout(rackLayout)

        sourceLayout = QHBoxLayout()
        self.sourceLabel = QLabel("")
        sourceLayout.addWidget(self.sourceLabel)
        sourceLayout.addStretch()
        self.sendButton = QPushButton("⬆ Copier la config de ce PC vers le Raspberry Pi")
        self.sendButton.clicked.connect(self.sendConfig)
        sourceLayout.addWidget(self.sendButton)
        self.fetchButton = QPushButton("⬇ Copier la config du Raspberry Pi sur ce PC")
        self.fetchButton.clicked.connect(self.fetchConfig)
        sourceLayout.addWidget(self.fetchButton)
        mainLayout.addLayout(sourceLayout)

        grid = QGridLayout()
        grid.setSpacing(8)
        for column, text in enumerate(AXISROW.TITLES):
            label = QLabel(text)
            label.setStyleSheet("font: bold; color: #aaaaaa;")
            grid.addWidget(label, 0, column)
        self.rows = [AXISROW(axis, self.presets, grid, axis+1) for axis in range(NB_AXES)]
        mainLayout.addLayout(grid)
        mainLayout.addStretch()

        buttonLayout = QHBoxLayout()
        self.reloadButton = QPushButton("🔄 Annuler les modifications")
        self.reloadButton.clicked.connect(self.loadRack)
        self.saveButton = QPushButton("💾 Enregistrer")
        self.saveButton.clicked.connect(self.save)
        self.openButton = QPushButton("▶ Ouvrir l'appli du rack")
        self.openButton.clicked.connect(self.openRack)
        for button in (self.reloadButton, self.saveButton, self.openButton):
            button.setMinimumHeight(35)
            buttonLayout.addWidget(button)
        mainLayout.addLayout(buttonLayout)
        self.setLayout(mainLayout)

    def refreshRacks(self, select=None):
        self.rackCombo.blockSignals(True)
        self.rackCombo.clear()
        for name in sorted(self.racks.childGroups()):
            self.rackCombo.addItem(f"{name} ({self.racks.value(name+'/address', '')})", name)
        if select is not None:
            self.rackCombo.setCurrentIndex(self.rackCombo.findData(select))
        self.rackCombo.blockSignals(False)
        self.loadRack()

    def loadRack(self):
        """
        Relit la configuration et affiche les 6 axes du rack sélectionné
        """
        self.rack = self.rackCombo.currentData()
        self.openConfig()
        for row in self.rows:
            row.load(self.confMotors.group(f"{self.rack}_axe{row.axis}"))
            row.typeCombo.setEnabled(self.rack is not None)
        for button in (self.editRackButton, self.allTypesButton, self.reloadButton, self.saveButton):
            button.setEnabled(self.rack is not None)
        self.openButton.setEnabled(any(row.saved is not None for row in self.rows))

    def openConfig(self):
        """
        Ouvre la configuration du rack et affiche d'où elle vient
        """
        self.confMotors = moteurTMCL.openMotorConfig(self.racks)
        self.remote = None  # configuration du Raspberry Pi, si elle est accessible
        problem = ""
        if self.rack is not None:
            try:
                self.remote = self.confMotors.remote(self.rack)
                self.confMotors.source(self.rack)
            except OSError as e:
                self.remote = None
                problem = f" - {e}"
                self.confMotors = moteurTMCL.openMotorConfig(self.racks, localOnly=True)
            networked = str(self.racks.value(self.rack+'/address', '')).startswith('socket://')
            if self.confMotors.source(self.rack) == "ce PC" and networked and not problem and not moteurTMCL.DUMMY:
                problem = (" - serveurTMCL.py ne tourne pas sur le Raspberry Pi" if self.remote is None
                           else " - le Raspberry Pi n'a pas encore de configuration")
            self.sourceLabel.setText(f"Config affichée : {self.confMotors.source(self.rack)}{problem}")
        else:
            self.sourceLabel.setText("")
        self.sourceLabel.setStyleSheet("font: bold; color: " + ("orange" if problem else "#4a9eff"))
        self.sendButton.setEnabled(self.remote is not None and bool(rackAxes(self.confMotors.local(), self.rack)))
        self.fetchButton.setEnabled(self.remote is not None and bool(self.remote.childGroups()))

    def copyConfig(self, source, destination, question):
        if not self.confirmDiscard():
            return
        reply = QMessageBox.question(
            self, "Copier la configuration ?", question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            copyRack(source, destination, self.rack)
        except OSError as e:
            QMessageBox.critical(self, "Erreur", f"Copie impossible :\n{e}")
        self.loadRack()

    def sendConfig(self):
        self.copyConfig(self.confMotors.local(), self.remote,
                        f"Remplacer la configuration du Raspberry Pi {self.remote.host}, commune à tous les PC, "
                        f"par celle de ce PC pour les 6 axes du rack '{self.rack}' "
                        "(noms, réglages, butées et références) ?")

    def fetchConfig(self):
        self.copyConfig(self.remote, self.confMotors.local(),
                        f"Remplacer sur ce PC la configuration des 6 axes du rack '{self.rack}' par celle du "
                        f"Raspberry Pi {self.remote.host} ?\n\nElle sert de sauvegarde, et pour la simulation.")

    def confirmDiscard(self):
        """
        True si on peut abandonner l'affichage actuel (aucune modification, ou accord donné)
        """
        if not any(row.describe() for row in self.rows):
            return True
        reply = QMessageBox.question(
            self, "Modifications non enregistrées",
            f"Les modifications du rack '{self.rack}' ne sont pas enregistrées. Les abandonner ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return reply == QMessageBox.StandardButton.Yes

    def rackChanged(self):
        if self.confirmDiscard():
            self.loadRack()
        else:
            self.rackCombo.blockSignals(True)
            self.rackCombo.setCurrentIndex(self.rackCombo.findData(self.rack))
            self.rackCombo.blockSignals(False)

    def newRack(self):
        if not self.confirmDiscard():
            return
        dlg = ADDRACKDIALOG(self.racks, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.refreshRacks(select=dlg.newRackName)

    def editRack(self):
        if not self.confirmDiscard():
            return
        if ADDRACKDIALOG(self.racks, self, rack=self.rack).exec() == QDialog.DialogCode.Accepted:
            self.refreshRacks(select=self.rack)

    def applyTypeToAll(self):
        for row in self.rows:
            row.setType(self.allTypesCombo.currentText())

    def save(self):
        for row in self.rows:
            if row.type() != UNUSED and not row.nameEdit.text().strip():
                QMessageBox.warning(self, "Erreur", f"Le nom de l'axe {row.axis} est vide.")
                return
        summary = [row.describe() for row in self.rows if row.describe()]
        if not summary:
            QMessageBox.information(self, "Enregistrer", "Aucune modification à enregistrer.")
            return
        reply = QMessageBox.question(
            self, "Enregistrer ?",
            f"Modifications du rack '{self.rack}' :\n\n" + "\n".join(summary)
            + f"\n\nEnregistrer sur : {self.confMotors.source(self.rack)} ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return

        for row in self.rows:
            key = f"{self.rack}_axe{row.axis}"
            changes = row.changes()
            if changes is None:
                self.confMotors.remove(key)
                continue
            if changes and row.saved is None:
                createMotor(self.confMotors, self.presets, self.rack, row.axis, row.type(), changes["Name"])
            for k, v in changes.items():
                self.confMotors.setValue(key+"/"+k, v)
        try:
            self.confMotors.save()
            launcher = createLauncher(self.rack)
        except OSError as e:
            QMessageBox.critical(self, "Erreur", f"Enregistrement impossible :\n{e}")
            return
        self.loadRack()
        QMessageBox.information(
            self, "Succès", f"✅ Rack '{self.rack}' enregistré.\n\n"
            f"Son appli : {launcher.name} (ou le bouton Ouvrir l'appli du rack).\n"
            "Si elle est déjà ouverte, relancez-la pour appliquer ces valeurs.")

    def openRack(self):
        if any(row.describe() for row in self.rows):
            QMessageBox.warning(self, "Modifications non enregistrées",
                                "Enregistrez (ou annulez) les modifications avant d'ouvrir l'appli.")
            return
        # programme séparé : il relit la config, et reste ouvert si on ferme cette fenêtre
        options = ['--dummy'] if '--dummy' in sys.argv else []
        try:
            subprocess.Popen([sys.executable, str(createLauncher(self.rack))] + options)
        except OSError as e:
            QMessageBox.critical(self, "Erreur", f"Impossible d'ouvrir l'appli :\n{e}")

    def closeEvent(self, event):
        if self.confirmDiscard():
            event.accept()
        else:
            event.ignore()


if __name__ == '__main__':
    appli = QApplication(sys.argv)
    appli.setWindowIcon(QIcon(str(pathlib.Path(__file__).parent / 'icons' / 'LOA.png'))) # pour les messages
    w = RACKCONFIGWIDGET()
    w.show()
    appli.exec()
