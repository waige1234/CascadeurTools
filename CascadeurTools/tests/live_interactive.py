"""Optional probe on a visible, prepared Quinn fixture with a keyed hand path."""
import math
from .. import _host, InteractiveIK
from . import live_character as h


def probe(*,record=False,confirm=False):
    from PySide6.QtCore import Qt,QPoint,QTimer
    from PySide6.QtTest import QTest
    h.guard()
    w = _host._window()
    if (confirm is not True or h._state['kind']!='ue5' or not w.isExposed() or w.width()<980
            or 'scrub_timer' in h._state):
        raise ValueError('Confirm the visible Quinn test page')
    result = (InteractiveIK.record(h._state['hand']['args']['points'],1,32,limit=200,timeout=60)
              if record else InteractiveIK.start(1,32,scrub=True,timeout=15))
    timer = QTimer(w)
    timer.setTimerType(Qt.PreciseTimer)
    h._state['scrub_timer'] = timer
    step = 0
    held = False

    def tick():
        nonlocal step,held
        p = QPoint(int(w.width()*(.44+.35*math.sin(.05*step))),360)
        try:
            h.guard()
            if step>=166 or not w.isExposed() or not InteractiveIK.status()['active']:
                step = 166
                return
            if step==0:
                held = True
                QTest.mousePress(w,Qt.LeftButton,Qt.AltModifier,p,1)
            elif step<160:
                QTest.mouseMove(w,p,1)
            elif step==160:
                held = False
                QTest.mouseRelease(w,Qt.LeftButton,Qt.AltModifier,p,1)
            step += 1
        except Exception:
            step = 166
            raise
        finally:
            if step>=166:
                timer.stop()
                timer.deleteLater()
                h._state.pop('scrub_timer',None)
                if held:
                    QTest.mouseRelease(w,Qt.LeftButton,Qt.AltModifier,p,1)
                if InteractiveIK.status().get('mode') in ('record','scrub'):
                    InteractiveIK.stop()
    timer.timeout.connect(tick)
    timer.start(27)
    return result
