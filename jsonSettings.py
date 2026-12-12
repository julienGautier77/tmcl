# -*- coding: utf-8 -*-
"""
JSON-backed config store exposing the same "group/key" API as QSettings,
so motor config files can use a .json file instead of a .ini file without
changing the code that reads/writes them (moteurTMCL.py, oneMotorTMCLGui.py,
scanMotor.py, ...).

@author: Gautier julien loa
"""

import json
import os


class JsonSettings():
    """
    Minimal QSettings-like wrapper backed by a JSON file.
    Keys use the same "group/param" convention as the .ini config files :
    conf.value('axe05/stepmotor'), conf.setValue('axe05/stepmotor', 1000).
    """

    def __init__(self, filename):
        self.filename = filename
        self._data = self._read()
        self._changes = []  # changes not written yet : (group, param, value) ; param None = group removed

    def _read(self):
        if os.path.exists(self.filename):
            with open(self.filename, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}

    @staticmethod
    def _apply(data, change):
        group, param, val = change
        if param is None:
            data.pop(group, None)
        else:
            data.setdefault(group, {})[param] = val

    def _change(self, *change):
        self._apply(self._data, change)
        self._changes.append(change)

    def value(self, key, defaultValue=None):
        group, _, param = key.partition('/')
        return self._data.get(group, {}).get(param, defaultValue)

    def setValue(self, key, val):
        group, _, param = key.partition('/')
        self._change(group, param, val)

    def remove(self, group):
        self._change(group, None, None)

    def sync(self):
        """
        Write only our own changes : the file is read again first, because another
        window may have saved other values since we opened it.
        """
        data = self._read()
        for change in self._changes:
            self._apply(data, change)
        self._data = data
        self._changes = []
        # written beside then renamed : another program never reads a half-written file
        temporary = f'{self.filename}.{os.getpid()}.tmp'
        with open(temporary, 'w', encoding='utf-8') as f:
            json.dump(self._data, f, indent=4, ensure_ascii=False, sort_keys=True)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())  # really on disk before replacing the old file (power cut)
        os.replace(temporary, self.filename)

    def childGroups(self):
        return list(self._data.keys())

    def group(self, name):
        """
        Copy of all the values of a group, None if it does not exist
        """
        return dict(self._data[name]) if name in self._data else None


def openConfig(filename):
    """
    Return a QSettings-like config store for filename.
    .json files are read/written as plain JSON ; any other extension
    keeps using Qt's QSettings ini format (existing motor config files).
    """
    if str(filename).lower().endswith('.json'):
        return JsonSettings(filename)
    from PyQt6 import QtCore
    return QtCore.QSettings(filename, QtCore.QSettings.Format.IniFormat)
