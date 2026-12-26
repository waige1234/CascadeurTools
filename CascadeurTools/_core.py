"""Shared runtime adapter. Importable outside Cascadeur; operations require csc."""
from __future__ import annotations

import importlib
import math
import os
from pathlib import Path
import sys


class CascadeurError(RuntimeError):
    """A Cascadeur operation could not be completed."""


class CapabilityError(CascadeurError):
    """The running build does not expose the requested capability."""


class ModifyError(CascadeurError):
    """Cascadeur rejected an edit, possibly after logging its traceback."""


class EditOccupied(RuntimeError):
    """Native manipulator denied entry before the edit callback was invoked."""


def library_root():
    """Directory to put on sys.path, independent of the editor installation."""
    return Path(__file__).resolve().parent.parent


def install_root():
    """Find native resources when running from a standalone checkout or in-place."""
    exe = Path(sys.executable)
    if exe.name.casefold() in ('cascadeur.exe', 'cascadeur'):
        return exe.resolve().parent
    if home := os.environ.get('CASCADEUR_HOME'):
        return Path(home).expanduser().resolve()
    return library_root()


def csc():
    try:
        module = importlib.import_module('csc')
    except ImportError as exc:
        raise CapabilityError('Run this operation inside Cascadeur via run_script; ordinary Python can only inspect the catalog or use Bridge.') from exc
    if not hasattr(module, 'app'):
        raise CapabilityError('csc is not the live Cascadeur module. Do not add stubs to sys.path.')
    return module


def app():
    return csc().app.get_application()


def domain_scene(scene=None):
    if scene is None:
        scene = app().current_scene()
    if scene is None:
        raise CascadeurError('No open Cascadeur scene.')
    if hasattr(scene, 'domain_scene'):
        scene = scene.domain_scene()
    if not hasattr(scene, 'model_viewer') or not hasattr(scene, 'modify'):
        raise TypeError('scene must be csc.view.Scene or csc.domain.Scene')
    return scene


def view_scene(scene=None):
    if scene is None:
        result = app().current_scene()
        if result is None:
            raise CascadeurError('No open Cascadeur scene.')
        return result
    if hasattr(scene, 'domain_scene'):
        return scene
    for candidate in app().get_scene_manager().scenes():
        if candidate.domain_scene() == scene:
            return candidate
    raise CascadeurError('Domain scene has no open application tab.')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def edit(label, callback, scene=None, update=True, session=False):
    """Run a checked host edit and return callback output.

    Callback args: (model_editor, update_editor, scene_updater) when update=True;
    third arg is domain_scene when False. session=True adds a fourth Session.
    Host rollback semantics are not guaranteed; callers must prevalidate inputs.
    """
    ds = domain_scene(scene)
    values, errors = [], []
    def guarded(*args):
        try:
            values.append(callback(*args))
        except Exception as exc:
            errors.append(exc)
            raise
    name = 'modify_update' if update else 'modify'
    if session:
        name += '_with_session'
    try:
        result = getattr(ds, name)(label, guarded)
    except RuntimeError as exc:
        if (not values and not errors and label=='IK constraints' and
                str(exc).strip()=='SessionControl::getSession; session exists; current name: Manipulator; new name: IK constraints'):
            raise EditOccupied(str(exc)) from exc
        raise
    if errors:
        raise ModifyError(f'{label}: {errors[0]}') from errors[0]
    if result is False or not values:
        raise ModifyError(f'{label}: Cascadeur edit failed; check %LOCALAPPDATA%/Nekki Limited/Cascadeur/logs/cascadeur_log.log')
    return values[-1]


def _check_relaxation():
    from . import Actions
    if Actions.ik_settings()['ExperimentalIkSolve']:
        raise CapabilityError('Experimental IK produced non-finite transforms during relaxation. Disable ExperimentalIkSolve first')


def _check_action(action_id):
    """Apply the same host safety checks to menu dispatch and generic native calls."""
    require(isinstance(action_id, str) and bool(action_id.strip()), 'action_id must be nonempty')
    if action_id=='View.Live Link (Start UE connection)':
        from . import LiveLinkMulticast
        if LiveLinkMulticast._suspended():
            raise CapabilityError('Restore discovery first with LiveLinkMulticast.set_joined(True, ...)')
    if action_id.startswith('TrajectoryTool.'):
        from . import Menu
        route = Menu._ROUTES.get(action_id, {})
        if route.get('excluded') == 'unstable_trajectory':
            raise CapabilityError('Trajectory interval/fixed-set commands quarantined after a host crash')
        if route.get('op') == 'Actions.trajectory_axis':
            raise CapabilityError('Native action may corrupt the enum. Use Menu.perform with typed settings')
    if action_id == 'Timeline.Set cycle inactive frames':
        raise CapabilityError('Inactive cycle ranges can remove keys. Host exited during cleanup')
    if action_id in ('Timeline.Iterative process','Timeline.Interval iterative process') or action_id.startswith('TweenMachine.Attract '):
        _check_relaxation()
    if action_id == 'Scripts.IK.Add Relaxation To Selected':
        raise CapabilityError('Experimental Relaxation crashed a single-frame rig and exhausted memory on animation')
    if action_id.startswith('Scripts.IK.Add '):
        from . import Actions, Skeleton
        if Actions.ik_settings()['ExperimentalIkSolve']:
            raise CapabilityError('Disable ExperimentalIkSolve before editing IK behaviour records')
        if action_id=='Scripts.IK.Add Frames To Selected':
            Actions._ik_unique_frames(domain_scene().behaviour_viewer(),Skeleton.resolve_many(None))
    if action_id == 'Scripts.Rig additional.Correct Auto Rig Pro proto rig':
        raise CapabilityError('Auto Rig Pro correction is unsafe in the installed build')
    if action_id in ('TrajectoryTool.Reset Selected Tangents','Visible.Textures','View.MotionGeneration_Run'):
        raise CapabilityError('Unregistered native command. Check the dedicated Menu.perform route')


def action(action_id):
    """Dispatch exact action ID. Dispatch is not proof of completion."""
    _check_action(action_id)
    app().get_action_manager().call_action(action_id)
    return {'status': 'dispatched', 'action': action_id}


def tool(name, scene=None, editor=False):
    result = app().get_tools_manager().get_tool(name)
    if result is None:
        raise CapabilityError(f'Cascadeur tool unavailable: {name}')
    if editor:
        if not hasattr(result, 'editor'):
            raise CapabilityError(f'{name} has no scene editor')
        result = result.editor(view_scene(scene))
        if result is None:
            raise CapabilityError(f'{name} editor unavailable for this scene')
    return result


def jsonable(value):
    """Convert returned native values without dumping entire scenes."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [jsonable(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, 'to_string'):
        return value.to_string()
    if hasattr(value, 'tolist'):
        return jsonable(value.tolist())
    if hasattr(value, 'to_quaternion'):
        return {'rotation': jsonable(value.to_quaternion())}
    if hasattr(value, 'w') and all(hasattr(value, x) for x in ('x', 'y', 'z')):
        return {axis: jsonable(getattr(value, axis)() if callable(getattr(value, axis)) else getattr(value, axis))
                for axis in ('w', 'x', 'y', 'z')}
    if hasattr(value, 'name') and isinstance(value.name, str):
        return value.name
    return {'type': type(value).__module__ + '.' + type(value).__name__, 'repr': repr(value)}
