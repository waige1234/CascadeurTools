"""官方动画反烘焙工具。

The bundled native editor exposes a read-only error threshold. Execution uses
documented UI actions; these can open a dialog or schedule work. A dispatched
action is deliberately not reported as completed animation processing.
"""
import math
from . import _core, _host


def settings(scene=None):
    """读取反烘焙误差、手指误差、IK 偏好和插值偏好。"""
    editor = _core.tool("AnimationUnbakingTool", scene=scene, editor=True)
    manager = _core.app().get_setting_manager()
    return {"interpolation_difference": editor.get_interpolation_difference(),
            "fingers_difference": manager.get_float_value("AnimationUnbakingTool/InterpolationFingersDifference"),
            "ik_preference": manager.get_float_value("AnimationUnbakingTool/IkPreference"),
            "clamp_preference": manager.get_float_value("AnimationUnbakingTool/ClampPreference")}


def configure(interpolation_difference=None, fingers_difference=None, ik_preference=None, clamp_preference=None):
    """Write the current scene threshold and/or global preferences; return old and observed values."""
    changes = {k:v for k,v in locals().items() if v is not None}
    for k,v in changes.items():
        lo, hi = (.1,100) if k == 'interpolation_difference' else (0,1 if k.endswith('preference') else 100)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError(f'{k} must be in [{lo}, {hi}]')
    before = settings()
    opened = False
    written = []
    try:
        if changes.keys() - {'interpolation_difference'} and not _host.preferences_open():
            _core.action('Window.Settings window')
            opened = _host.preferences_open()
            if not opened:
                raise _core.CapabilityError('Open Window > Settings window first')
        for key, value in changes.items():
            written.append(key)
            _host.set_parameter(key, value)
        observed = settings()
        if any(not math.isclose(observed[k], v, abs_tol=1e-5) for k,v in changes.items()):
            raise RuntimeError(f'Unbaking settings readback mismatch: {observed}')
        return {'before':before, 'observed':observed}
    except Exception as exc:
        failed = []
        for key in reversed(written):
            try:
                _host.set_parameter(key, before[key])
            except Exception:
                failed.append(key)
        if failed:
            raise RuntimeError(f'Check restoration of {failed}; original settings: {before}') from exc
        raise
    finally:
        if opened and _host.preferences_open():
            _core.action('Window.Settings window')


def reduce(layer_ids, first, last, *, mode='preserve', position=None, rotation=None,
           scale=0.0001, scalar=0.001, protected=None, max_gap=None, apply=False, bezier_fk=False,
           repair_passes=0):
    """Preserve baked samples or fit editable LINEAR spans with optional mixed Bezier spans.

    Optional repair_passes uses more of the fit budget and restores failing intervals
    in additional edits (1..4). Inspect repairs and the net removed_sections.
    Check the whole clip after each edit. Position uses scene units, rotation degrees.
    With bezier_fk a complete rig can also use Bezier on coupled controls.
    Preserve keeps LimbDirection tracks baked. Editable can keep many keys.
    Partial means inspect the copy before any other edit.
    """
    from . import CurveOptimization as curves, Jobs
    if mode not in ('preserve', 'editable'):
        raise ValueError('Use preserve or editable')
    if type(bezier_fk) is not bool or bezier_fk and mode!='editable':
        raise ValueError('bezier_fk must be boolean and requires editable mode when enabled')
    if type(repair_passes)!=int or not 0<=repair_passes<=4 or repair_passes and not bezier_fk:
        raise ValueError('Use repair_passes=0..4, nonzero only with bezier_fk=True')
    if Jobs.active() or _host.dialog():
        raise RuntimeError('Finish the current job or resolve the dialog first')
    if position is None:
        position = .001 if mode == 'preserve' else .05
    if rotation is None:
        rotation = .001 if mode == 'preserve' else .1
    return curves._reduce(layer_ids, first, last, position, rotation, scale, protected,
                          max_gap, scalar, apply, mode, bezier_fk=bezier_fk,repair_passes=repair_passes)


def run(mode="full"):
    """运行完整反烘焙、仅提取 keys，或通过本机工具栏模型单独调整 interpolation。"""
    actions = {"full": "View.Animation unbaking", "keys": "View.AutoInterpolation_Keys"}
    if mode not in (*actions, 'interpolation'):
        raise ValueError("mode must be full, keys or interpolation")
    domain = _core.domain_scene()
    selector = domain.get_layers_selector()
    from itertools import islice
    if not selector.all_included_layer_ids() or len(list(islice(selector.selection().all_frame_indices(), 2))) < 2:
        raise ValueError("Select character animation layers and frames before unbaking")
    if mode == 'interpolation':
        _host.interpolate()
        return {'status':'dispatched','operation':'editableAnimation','backend':'qml'}
    return _core.action(actions[mode])


def capabilities():
    """说明此版本公开接口的边界；不伪造阈值写入或同步完成状态。"""
    return {"settings_read": True, "settings_write_native": False,
            "execution": "actions_and_qml", "completion_receipt": False, "settings_write_qml": True,
            "modes": ["full", "keys", "interpolation"], "requires_qml": ["interpolation", "configure"],
            "source": "https://cascadeur.com/help/category/301"}
