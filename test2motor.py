from oneMotorTMCLGui import ONEMOTORGUI
import os,sys
from PyQt6.QtWidgets import QApplication
if __name__ =='__main__':
    
    appli=QApplication(sys.argv)
    
    mot3=ONEMOTORGUI( mot='axe3',rack='rack1',showRef=False,unit=1,jogValue=1)
    mot3.show()
    mot3.startThread2()
    mot5=ONEMOTORGUI( mot='axe5',rack='rack1',showRef=False,unit=1,jogValue=1)
    mot5.show()
    mot5.startThread2()
    appli.exec()