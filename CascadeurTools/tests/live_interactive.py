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


def free_drag(*,confirm=False,depth=False,spatial=False):
    """Trace a two-axis gesture in a disposable visible Quinn copy."""
    from PySide6.QtCore import Qt,QPoint,QTimer
    from PySide6.QtTest import QTest
    h.guard()
    s,w = h._state,_host._window()
    if (confirm is not True or s['kind']!='ue5' or not w.isExposed() or
            w.width()<980 or w.height()<600 or 'scrub_timer' in s):
        raise ValueError('Check visible Quinn window')
    result = InteractiveIK.drag(s['hand']['args']['points'],scale=.012,
        vertical=(0,0,1) if depth else (0,1,0),timeout=60,apply=True,depth_step=.35 if spatial else 0)
    timer = QTimer(w)
    timer.setTimerType(Qt.PreciseTimer)
    s['scrub_timer'] = timer
    step = 0
    held = False
    def tick():
        nonlocal step,held
        p = QPoint(500+round(105*math.sin(.22*step)),350+round(82*math.sin(.31*step)))
        try:
            h.guard()
            if not w.isExposed() or not InteractiveIK.status()['active']:
                step = 46
                return
            if not step:
                held = True
                QTest.mousePress(w,Qt.LeftButton,Qt.AltModifier,p,1)
            elif step<45:
                QTest.mouseMove(w,p,1)
                if spatial and step in (5,15,25,35,42):
                    from PySide6.QtGui import QWheelEvent,QGuiApplication
                    delta = QPoint(0,-120 if step in (15,35) else 120)
                    event = QWheelEvent(p,w.mapToGlobal(p),QPoint(),delta,Qt.LeftButton,
                                        Qt.AltModifier,Qt.NoScrollPhase,False)
                    QGuiApplication.sendEvent(w,event)
            else:
                held = False
                QTest.mouseRelease(w,Qt.LeftButton,Qt.AltModifier,p,1)
            step += 1
        except Exception:
            step = 46
            raise
        finally:
            if step>=46:
                timer.stop()
                timer.deleteLater()
                s.pop('scrub_timer',None)
                if held:
                    QTest.mouseRelease(w,Qt.LeftButton,Qt.AltModifier,p,1)
    timer.timeout.connect(tick)
    timer.start(24)
    return result


def proxy_drag(token,*,confirm=False,seconds=7,oblique=False):
    """Drive a sustained Qt XYZ gesture on a disposable Quinn proxy only."""
    from .. import _core
    s,w = h._state,_host._window()
    info = InteractiveIK.proxy_status()
    link = InteractiveIK._link_state()
    if (confirm is not True or not s or s['kind']!='ue5' or link['source']!=s['test']
            or token!=info['token'] or _core.view_scene()!=link['proxy']
            or not w.isExposed() or w.width()<980 or w.height()<600
            or 'scrub_timer' in s or not 2<=seconds<=30):
        raise ValueError('Confirm the visible Quinn proxy')
    axes = dict(horizontal=(1,1,0),vertical=(-1,1,2)) if oblique else {}
    s.pop('probe_error',None)
    report = InteractiveIK.drag(info['points'],scale=.01,depth_step=.35,
                                plain_proxy=True,timeout=seconds+10,apply=True,**axes)
    _gesture(s,w,link['proxy'],seconds,link)
    return report


def joint_drag(*,confirm=False,seconds=8,oblique=True):
    '''Inject a three-axis gesture on a verified, test-owned FK Quinn copy.'''
    h.guard()
    s,w = h._state,_host._window()
    if (confirm is not True or s['kind']!='ue5' or not w.isExposed() or w.width()<980
            or w.height()<600 or 'scrub_timer' in s or not 2<=seconds<=30
            or not s.get('full',{}).get('audit',{}).get('matched')):
        raise ValueError('Prepare a test-owned Quinn FK copy')
    axes = dict(horizontal=(1,1,0),vertical=(-1,1,2)) if oblique else {}
    s.pop('probe_error',None)
    report = InteractiveIK.joint_ik(['upperarm_l','lowerarm_l','hand_l'],apply=True,
                                    timeout=seconds+10,**axes)
    _gesture(s,w,s['test'],seconds,None)
    return report


def rig_drag(*,confirm=False,seconds=12):
    """Exercise the original controller chain directly in a prepared Quinn fixture."""
    from .. import Rigging
    h.guard()
    s,w = h._state,_host._window()
    if (confirm is not True or s['kind']!='ue5' or not w.isExposed() or w.width()<980
            or w.height()<600 or 'scrub_timer' in s or not 2<=seconds<=30
            or InteractiveIK._proxy is not None or not Rigging.removal_plan()['members']):
        raise ValueError('Prepare the visible test-owned rigged Quinn copy')
    s.pop('probe_error',None)
    report = InteractiveIK.drag(s['hand']['args']['points'],horizontal=(1,1,0),
               vertical=(-1,1,2),scale=.005,depth_step=.18,timeout=seconds+15,apply=True)
    _gesture(s,w,s['test'],seconds,None)
    return report


def _gesture(s,w,page,seconds,link):
    from time import perf_counter
    from PySide6.QtCore import Qt,QPoint,QTimer,QEvent
    from PySide6.QtGui import QGuiApplication,QMouseEvent,QWheelEvent
    from .. import _core, IKConstraints as L
    owner = L._active
    timer = QTimer(w)
    timer.setTimerType(Qt.PreciseTimer)
    s['scrub_timer'] = timer
    start = None
    wheels = iter((.25,.55,.80,2))
    due = next(wheels)
    def tick():
        nonlocal start,due
        done = True
        try:
            if (not w.isExposed() or _core.view_scene()!=page
                    or L._active is not owner or InteractiveIK._proxy is not link):
                return
            t = perf_counter()
            press = start is None
            if press:
                start = t
            u = min(1.,(t-start)/seconds)
            p = QPoint(500+round(76*math.sin(15*u)),360-round(63*math.sin(21*u)))
            kind = (QEvent.MouseButtonPress if press else
                    QEvent.MouseButtonRelease if u==1. else QEvent.MouseMove)
            mod = Qt.ShiftModifier if .31<u<.47 else Qt.NoModifier
            if link is None:
                mod |= Qt.AltModifier
            event = QMouseEvent(kind,p,w.mapToGlobal(p),
                    Qt.NoButton if kind==QEvent.MouseMove else Qt.LeftButton,
                    Qt.NoButton if u==1. else Qt.LeftButton,mod)
            QGuiApplication.sendEvent(w,event)
            if u>=due and u<1.:
                delta = QPoint(0,-120 if due==.55 else 120)
                due = next(wheels)
                QGuiApplication.sendEvent(w,QWheelEvent(p,w.mapToGlobal(p),QPoint(),delta,
                    Qt.LeftButton,mod,Qt.NoScrollPhase,False))
            done = u==1.
        except Exception as exc:
            s['probe_error'] = str(exc)
        finally:
            if done:
                timer.stop()
                timer.deleteLater()
                s.pop('scrub_timer',None)
                if ('probe_error' in s or _core.view_scene()!=page) and L._active is owner:
                    InteractiveIK.stop()
    timer.timeout.connect(tick)
    timer.start(13)
