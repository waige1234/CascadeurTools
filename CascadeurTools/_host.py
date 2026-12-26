"""Cascadeur 2026.2.3: internal Qt model adapters, GUI thread only."""
from . import _core


def _window():
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtGui import QGuiApplication
    for w in QGuiApplication.allWindows():
        if isinstance(w, QQuickWindow) and w.objectName() == 'MainWindow':
            return w
    raise _core.CapabilityError('Cascadeur main QML context unavailable')


def _items(item):
    from shiboken6 import isValid
    if not isValid(item):
        return
    children = item.childItems()
    yield item
    for child in children:
        yield from _items(child)


def _eval(code, item=None):
    from PySide6.QtQml import QQmlExpression, QQmlEngine
    item = _window() if item is None else item
    exp = QQmlExpression(QQmlEngine.contextForObject(item), item, code)
    result, undefined = exp.evaluate()
    if exp.hasError():
        raise _core.CapabilityError(exp.error().toString())
    return result


def _component(name, code, optional=False):
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtGui import QGuiApplication
    from shiboken6 import isValid
    windows = QGuiApplication.allWindows()
    matches = []
    def visible(item):
        # QQuickItem.isVisible() accounts for inherited visibility. Skip
        # entire hidden panels when polling the player and physics tools.
        if not isValid(item) or not item.isVisible():
            return
        yield item
        for child in item.childItems():
            yield from visible(child)
    for win in windows:
        if not isinstance(win, QQuickWindow) or not win.isVisible():
            continue
        for item in visible(win.contentItem()):
            if item.metaObject().className().split('_QML')[0] == name:
                matches.append(item)
    if not matches and optional:
        return None
    if len(matches) != 1:
        raise _core.CapabilityError(f'Expected one visible {name}, found {len(matches)}')
    return _eval(code, matches[0])


def physics():
    value = _component('AutoPhysics', 'toolManager.isAutoPhysicsEnabled')
    if not isinstance(value, bool):
        raise _core.CapabilityError('No AutoPhysics state binding')
    return value


def _ik_ui():
    """Check the visible dialog and physics tool in one walk per QML window."""
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtGui import QGuiApplication
    from shiboken6 import isValid
    if QGuiApplication.modalWindow() is not None:
        return True,True
    items = []
    stack = [w.contentItem() for w in QGuiApplication.allWindows()
             if isinstance(w,QQuickWindow) and w.isVisible()]
    while stack:
        item = stack.pop()
        if isValid(item) and item.isVisible():
            kind = item.metaObject().className().split('_QML')[0]
            if kind=='ButtonsDialog':
                return True,True
            if kind=='AutoPhysics':
                items.append(item)
            stack.extend(item.childItems())
    if len(items)!=1:
        raise _core.CapabilityError('Expected one visible physics tool')
    enabled = _eval('toolManager.isAutoPhysicsEnabled',items[0])
    if type(enabled)!=bool:
        raise _core.CapabilityError('Invalid AutoPhysics state')
    return False,enabled


def interpolate():
    _component('AutoInterpolation', 'toolManager.editableAnimation()')


def dialog():
    import json
    raw = _component('ButtonsDialog', """(function(){
        let a=[];
        for(let i=0;i<dialog.buttonsCount();i++) a.push(dialog.button(i).text);
        return JSON.stringify([dialog.text,a]);
    })()""", optional=True)
    return json.loads(raw) if raw else None


def respond(expected, choice):
    if not expected or choice not in expected[1] or dialog() != expected:
        raise _core.CapabilityError('Expected confirmation not present or changed')
    _component('ButtonsDialog', 'dialog.onButtonClicked(%d)' % expected[1].index(choice))


def preferences_open():
    return _component('SettingsWindow', 'true', optional=True) is True


def set_parameter(key, value):
    import json
    scene = key in ('interpolation_difference','physics_alpha')
    path = {'interpolation_difference': 'Animation unbaking/Interpolation difference',
            'physics_alpha': 'AutoPhysics/Physics Alpha',
            'fingers_difference': 'AnimationUnbakingTool/InterpolationFingersDifference',
            'ik_preference': 'AnimationUnbakingTool/IkPreference',
            'clamp_preference': 'AnimationUnbakingTool/ClampPreference'}[key]
    model = ('viewModel.currentSceneView.sceneSettingsViewManager.commonSettingsModel'
             if scene else 'viewModel.settingsModel')
    code = """(function(){
        let m=MODEL.sourceModel, found=[];
        for(let i=0;i<m.rowCount();i++){
            let x=m.data(m.index(i,0),260);
            if(!x) continue;
            let y=x.sourceModel||x;
            for(let j=0;j<y.rowCount();j++){
                if(y.data(y.index(j,0),258)===PATH)
                    found.push(y.data(y.index(j,0),261).getUnit(0));
            }
        }
        if(found.length!==1) throw Error("Setting unavailable or ambiguous");
        found[0].setFloatValue(NUMBER);
        return found[0].value;
    })()""".replace('MODEL', model).replace('PATH', json.dumps(path)).replace('NUMBER', json.dumps(float(value), allow_nan=False))
    return _eval(code) if scene else _component('SettingsWindow', code)
