"""Offline behavior tests; no csc import and no running user scene required."""
import ast
from contextlib import ExitStack
from enum import Enum
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from CascadeurTools import Animation, AutoPhysics, Keyframe, Timeline, Unbaking, _core


class Mode(Enum):
    Static = 0
    Animation = 1


class Common:
    def __init__(self):
        self.ik_fk, self.fixation = "IK", "Free"


class Key:
    def __init__(self):
        self.common = Common()
        self.label = None
        self.tangents = "Continuous"
        self.left_weight_velocity = self.right_weight_velocity = 1.0


class Interval:
    def __init__(self):
        self.common = Common()
        self.interpolation = "BEZIER"
        self.description_for_ai_interpolation = ""


class Section:
    def __init__(self):
        self.key, self.interval = Key(), Interval()


class Layer:
    def __init__(self, name, frames, locked=False):
        self.header = NS(name=name, parent="root")
        self.sections = {f: Section() for f in frames}
        self.obj_ids = {"object"}
        self.is_locked, self.is_visible = locked, True

    def find_section(self, frame):
        return self.sections.get(frame)

    def is_key(self, frame):
        return frame in self.sections

    def key_frame_indices(self):
        return sorted(self.sections)

    def section(self, frame):
        return self.sections[frame]


class FakeHost:
    def __init__(self, frames=(0, 1, 2, 3, 5)):
        self.layer = Layer("Body", frames)
        self.layer_map = {"layer": self.layer}
        self.values = {i: i * 10.0 for i in range(6)}
        self.size, self.edits, self.current = 6, 0, 0
        self.writes, self.reads = [], []
        self.selected = ["layer"]
        self.mode = Mode.Animation
        self.lv = NS(all_layer_ids=lambda: list(self.layer_map), layer=self.layer_map.__getitem__)
        self.dv = NS(get_animation_size=lambda: self.size,
                     get_all_data_id=lambda obj: ["data"],
                     get_data=lambda item: NS(mode=self.mode),
                     get_data_value=self.get_value, has_data=lambda i: i == "data")
        self.le = NS(set_section=self.set_section, unset_section=self.unset_section,
                     normalize_sections=lambda scene: None,
                     set_fixed_interpolation_or_key_if_need=self.set_key)
        self.de = NS(set_data_value=self.set_value)
        self.model = NS(layers_editor=lambda: self.le, data_editor=lambda: self.de,
                        fit_animation_size_by_layers=self.fit,
                        set_fixed_interpolation_if_need=lambda ids, f: None)
        self.domain = NS(layers_viewer=lambda: self.lv, data_viewer=lambda: self.dv,
                         get_layers_selector=lambda: NS(all_included_layer_ids=lambda: self.selected),
                         get_current_frame=lambda: self.current,
                         set_current_frame=lambda f: setattr(self, "current", f))
        self.csc = NS(model=NS(DataMode=Mode, DataId=lambda i: i),
                      layers=NS(layer=NS(Section=Section, Common=Common, Key=Key, Interval=Interval)))

    def get_value(self, item, frame=0):
        self.reads.append((frame, len(self.writes)))
        return self.values[frame]

    def set_value(self, item, *args):
        frame, value = args if len(args) == 2 else (0, args[0])
        if frame >= self.size:
            raise AssertionError("Data storage must be extended before writes")
        self.writes.append(frame)
        self.values[frame] = value

    def set_section(self, section, frame, item):
        self.layer_map[item].sections[frame] = section

    def unset_section(self, frame, item):
        self.layer_map[item].sections.pop(frame, None)

    def set_key(self, item, frame, enabled):
        self.layer_map[item].sections.setdefault(frame, Section())
        # Emulate a host that recalculates values while topology changes.
        self.values[frame] = -999.0
        return True

    def fit(self):
        self.size = max(self.size, 1 + max(self.layer.sections))

    def edit(self, label, callback, **kwargs):
        self.edits += 1
        return callback(self.model, None, NS(run_update=lambda *args: None))

    def patched(self):
        stack = ExitStack()
        stack.enter_context(patch.object(_core, "domain_scene", return_value=self.domain))
        stack.enter_context(patch.object(_core, "csc", return_value=self.csc))
        stack.enter_context(patch.object(_core, "edit", side_effect=self.edit))
        return stack


class AnimationBehaviorTests(unittest.TestCase):
    def test_overlapping_move_captures_all_source_samples_first(self):
        host = FakeHost()
        with host.patched():
            result = Animation.copy_frames(1, 3, 2, move=True)
        self.assertTrue(result["moved"])
        self.assertEqual([host.values[f] for f in (2, 3, 4)], [10.0, 20.0, 30.0])
        self.assertEqual(sorted(host.layer.sections), [0, 2, 3, 4, 5])
        self.assertTrue(all(writes == 0 for _, writes in host.reads))

    def test_unmapped_destination_key_also_counts_as_collision(self):
        host = FakeHost(frames=(0, 1, 3, 4))
        with host.patched(), self.assertRaisesRegex(ValueError, "Destination key"):
            Animation.copy_frames(1, 3, 3)
        self.assertEqual(host.edits, 0)
        self.assertEqual(host.writes, [])

    def test_overwrite_replaces_destination_key_layout_and_extends_storage(self):
        host = FakeHost(frames=(0, 1, 3, 5))
        with host.patched():
            Animation.copy_frames(1, 3, 4, overwrite=True)
        self.assertEqual(sorted(host.layer.sections), [0, 1, 3, 4, 6])
        self.assertEqual(host.size, 7)
        self.assertEqual([host.values[f] for f in (4, 5, 6)], [10.0, 20.0, 30.0])

    def test_copy_requires_keyed_source_boundaries(self):
        host = FakeHost(frames=(0, 1, 3))
        with host.patched(), self.assertRaisesRegex(ValueError, "Source endpoints"):
            Animation.copy_frames(1, 2, 4)
        self.assertEqual(host.edits, 0)

    def test_locked_or_empty_targets_fail_before_edit(self):
        host = FakeHost()
        host.layer.is_locked = True
        with host.patched(), self.assertRaisesRegex(ValueError, "locked"):
            Keyframe.insert(4)
        host.layer.is_locked = False
        host.selected = []
        with host.patched(), self.assertRaisesRegex(ValueError, "No target"):
            Keyframe.insert(4)
        self.assertEqual(host.edits, 0)

    def test_bake_preserves_samples_and_includes_last_endpoint(self):
        host = FakeHost()
        original = dict(host.values)
        with host.patched():
            result = Keyframe.bake(1, 5, step=3)
        self.assertEqual(result["frames"], [1, 4, 5])
        self.assertEqual(host.values, original)

    def test_initial_key_cannot_be_removed_or_moved(self):
        host = FakeHost()
        with host.patched():
            with self.assertRaises(ValueError):
                Keyframe.remove([0])
            with self.assertRaises(ValueError):
                Animation.copy_frames(0, 1, 4, move=True)
        self.assertEqual(host.edits, 0)

    def test_bad_frames_and_steps_are_rejected(self):
        for frame in (-1, True, 1.5, "2"):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                Timeline._frame(frame)
        for step in (0, -1, True, 1.5):
            with self.subTest(step=step), self.assertRaises(ValueError):
                Keyframe.bake(0, 5, step=step)

    def test_duplicate_layer_names_require_ids(self):
        host = FakeHost()
        host.layer_map["second"] = Layer("Body", (0, 5))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            Timeline._layer_ids(["Body"], host.domain)
        self.assertEqual(Timeline._layer_ids(["layer"], host.domain), ["layer"])

    def test_channel_mode_and_scalar_types_prevalidated(self):
        host = FakeHost()
        with host.patched():
            with self.assertRaisesRegex(ValueError, "explicit frames"):
                Animation.set_channel("data", 3.0)
            with self.assertRaisesRegex(ValueError, "finite"):
                Animation.set_channel("data", float("nan"), frames=[1])
            host.mode = Mode.Static
            with self.assertRaisesRegex(ValueError, "frames=None"):
                Animation.set_channel("data", 3.0, frames=[1])
        self.assertEqual(host.edits, 0)

    def test_sample_static_uses_no_frame_overload_and_repeats_value(self):
        host = FakeHost()
        host.mode = Mode.Static
        calls = []
        def static_value(item, *frames):
            if frames:
                raise AssertionError("Static data does not accept a frame argument")
            calls.append(item)
            return 42.0
        host.dv.get_data_value = static_value
        with host.patched():
            result = Animation.sample(["data"], 1, 5, step=2)
        self.assertEqual(result, {"data": {"1": 42.0, "3": 42.0, "5": 42.0}})
        self.assertEqual(calls, ["data"])
        self.assertEqual(host.current, 0)
        self.assertEqual(host.edits, 0)

    def test_sample_animation_still_reads_each_requested_frame(self):
        host = FakeHost()
        with host.patched():
            result = Animation.sample(["data"], 1, 5, step=2)
        self.assertEqual(result, {"data": {"1": 10.0, "3": 30.0, "5": 50.0}})
        self.assertEqual([frame for frame, _ in host.reads], [1, 3, 5])
        self.assertEqual(host.current, 0)
        self.assertEqual(host.edits, 0)

    def test_metadata_clone_detaches_nested_mutable_values(self):
        host = FakeHost()
        source = Section()
        source.key.label = "custom-label"
        source.interval.description_for_ai_interpolation = "walk forward"
        with host.patched():
            result = Keyframe._copy_section(source)
        result.key.common.ik_fk = "FK"
        self.assertEqual(source.key.common.ik_fk, "IK")
        self.assertEqual(result.key.label, "custom-label")
        self.assertEqual(result.interval.description_for_ai_interpolation, "walk forward")

    def test_expanded_selection_restores_original_indices(self):
        host = FakeHost()
        old = NS(all_frame_indices=lambda: iter([0]))
        expanded = NS(all_frame_indices=lambda: iter([1, 2]))
        current = [old]
        def select(*args):
            current[0] = args[0] if len(args) == 1 else expanded
        selector = NS(selection=lambda: current[0], set_full_selection_by_parts=select,
                      all_included_layer_ids=lambda: ['layer', 'extra'])
        host.domain.get_layers_selector = lambda: selector
        with host.patched(), self.assertRaisesRegex(_core.CascadeurError, '1 layers requested'):
            Timeline.select(1, 2, ['layer'])
        self.assertIs(current[0], old)

    def test_standalone_interpolation_never_falls_back_to_regenerating_keys(self):
        host = FakeHost()
        host.domain.get_layers_selector = lambda: NS(all_included_layer_ids=lambda: ['layer'],
            selection=lambda: NS(all_frame_indices=lambda: iter([0,1])))
        with host.patched(), patch.object(_core, 'action') as action, \
                patch.object(Unbaking._host, 'interpolate', side_effect=_core.CapabilityError('missing')):
            with self.assertRaises(_core.CapabilityError):
                Unbaking.run('interpolation')
            action.assert_not_called()

    def test_unbaking_requires_interval_and_handles_native_iterators(self):
        host = FakeHost()
        frames = [1]
        host.domain.get_layers_selector = lambda: NS(all_included_layer_ids=lambda: ['layer'],
            selection=lambda: NS(all_frame_indices=lambda: iter(frames)))
        with host.patched(), patch.object(_core, 'action') as action:
            with self.assertRaises(ValueError):
                Unbaking.run()
            action.assert_not_called()
            frames.append(2)
            Unbaking.run('keys')
            action.assert_called_once_with('View.AutoInterpolation_Keys')

    def test_actions_keep_dispatched_semantics(self):
        with patch.object(_core, "action", side_effect=lambda action: {"status": "dispatched", "action": action}):
            snap = AutoPhysics.snap()
            self.assertEqual(snap["status"], "dispatched")
            self.assertTrue(snap['may_require_ui'])
            self.assertEqual(Timeline.toggle_playback()["action"], "Timeline.Play")
            self.assertEqual(Animation.tween("inverse_inertial", True, True)["action"],
                             "TweenMachine.Attract to inverse inertial position.Selected frames (hard)")
        self.assertFalse(Unbaking.capabilities()["completion_receipt"])


class InstalledAPIContractTests(unittest.TestCase):
    def test_critical_edit_signatures_match_installed_stubs(self):
        root = _core.install_root() / "resources/scripts/stubs/csc"
        if not root.is_dir():
            self.skipTest("Requires local Cascadeur stubs. Set CASCADEUR_HOME to test them.")
        contracts = [
            ("layers/__init__.pyi", "Editor", "set_fixed_interpolation_or_key_if_need", 4),
            ("layers/__init__.pyi", "Editor", "set_section", 4),
            ("layers/__init__.pyi", "Editor", "unset_section", 3),
            ("model.pyi", "ModelEditor", "fit_animation_size_by_layers", 1),
            ("tools/__init__.pyi", "AutoPhysicTool", "turn_off", 1),
            ("tools/__init__.pyi", "AnimationUnbakingTool", "get_interpolation_difference", 1),
        ]
        for filename, class_name, method, count in contracts:
            with self.subTest(method=method):
                tree = ast.parse((root / filename).read_text(encoding="utf-8"))
                cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
                overloads = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == method]
                self.assertTrue(any(len(n.args.args) == count for n in overloads), "Installed API signature changed")


if __name__ == "__main__":
    unittest.main()
