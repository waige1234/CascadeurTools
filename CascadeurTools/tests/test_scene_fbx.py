"""Contract tests for scene identity, save reporting, FBX dispatch and file safety.

These use explicit native-interface fakes; they do not start or mutate Cascadeur.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from CascadeurTools import Scene, FBX, _core


class ObjectId:
    def __init__(self, value):
        self.value = value

    def __str__(self):
        return self.value


class SceneContracts(unittest.TestCase):
    def test_nested_tab_changes_and_collection_stop_before_native_access(self):
        for busy,pending in ((True,[]),(False,[(object(),object())])):
            with patch.object(Scene,'_loading',busy),patch.object(Scene,'_pending_imports',pending), \
                    patch.object(_core,'app') as app,patch.object(Scene,'_tab') as tab:
                for operation in (Scene.new,lambda:Scene.activate(0),Scene.close,
                                  lambda:Scene.memory_guard(apply=True)):
                    with self.assertRaisesRegex(_core.CascadeurError,'idle'):
                        operation()
                app.assert_not_called()
                tab.assert_not_called()

    def test_reuse_requires_one_tab_and_never_discards_unsaved_edits(self):
        with TemporaryDirectory() as folder, patch.object(Scene,'_memory_idle'), \
                patch.object(Scene,'memory_guard',return_value=dict(ready=True)), \
                patch.object(Scene,'current',return_value={'name':'motion'}),patch.object(_core,'app') as app:
            path = Path(folder)/'motion.casc'
            path.touch()
            manager = app.return_value.get_scene_manager.return_value
            tab = NS(get_path_name=lambda:str(path))
            manager.scenes.return_value = [tab,tab]
            with self.assertRaisesRegex(ValueError,'Multiple'):
                Scene.open_file(path,reuse_open=True)
            with self.assertRaisesRegex(ValueError,'boolean'):
                Scene.open_file(path,reuse_open=1)
            manager.scenes.return_value = [tab]
            manager.current_scene.return_value = tab
            self.assertEqual(Scene.open_file(path,reuse_open=True)['status'],'reused')
            manager.set_current_scene.assert_not_called()
            app.return_value.get_data_source_manager.assert_not_called()

    def test_file_load_waits_for_return_and_following_idle(self):
        callbacks = []
        fake = NS(scene_idle_manager=NS(execute_when_idle=callbacks.append))
        with patch.dict('sys.modules', {'events':fake}), patch.object(Scene,'_pending_imports',[]), \
                patch.object(Scene,'_loading',True):
            with self.assertRaisesRegex(_core.CascadeurError,'idle'):
                Scene._before_load()
            Scene._loading = False
            Scene._protect_import(object(),settle=True)
            callbacks.pop()()
            with self.assertRaisesRegex(_core.CascadeurError,'idle'):
                Scene._before_load()
            callbacks.pop()()
            self.assertFalse(Scene._pending_imports)

    def test_sampling_file_never_uses_an_active_tab_or_leaves_loading_set(self):
        from CascadeurTools import Sampling
        with TemporaryDirectory() as folder, patch.object(Scene,'_memory_idle'), \
                patch.object(Scene,'memory_guard',return_value=dict(ready=True)), \
                patch.object(_core,'csc') as csc,patch.object(_core,'app') as app, \
                patch.object(Sampling,'_capture') as capture:
            path = Path(folder)/'motion.casc'
            path.touch()
            loader = csc.return_value.app.ProjectLoader.load_from
            loader.side_effect = RuntimeError('bad input')
            with self.assertRaisesRegex(RuntimeError,'bad input'):
                Sampling.capture_file(path)
            self.assertFalse(Scene._loading)
            loader.side_effect = None
            Sampling.capture_file(path,frames=[4,7])
            ds = csc.return_value.domain.Scene.return_value
            loader.assert_called_with(path.as_posix(),ds)
            self.assertIs(capture.call_args.args[0],ds)
            self.assertTrue(capture.call_args.args[-1](ds).startswith('file:'))
            self.assertFalse(Scene._loading)
            app.assert_not_called()

    def test_imported_tab_cannot_close_before_idle(self):
        callbacks = []
        events = NS(scene_idle_manager=NS(execute_when_idle=callbacks.append))
        view, manager = Mock(), Mock()
        manager.scenes.return_value = []
        with patch.dict('sys.modules', {'events': events}), \
                patch.object(Scene, '_closed_since_load', False), \
                patch.object(Scene, '_pending_imports', []), \
                patch.object(Scene, '_tab', return_value=view), \
                patch.object(_core, 'app', return_value=NS(get_scene_manager=lambda: manager)):
            Scene._protect_import(view.domain_scene())
            with self.assertRaisesRegex(_core.CascadeurError, 'separate run_script'):
                Scene.close(discard=True)
            manager.remove_application_scene.assert_not_called()
            callbacks.pop()()
            self.assertEqual(Scene.close(discard=True)['status'], 'closed')
            manager.remove_application_scene.assert_called_once_with(view)
            self.assertFalse(Scene._closed_since_load)
            callbacks.pop()()
            self.assertTrue(Scene._closed_since_load)

    def setUp(self):
        self.ids = [ObjectId("id-a"), ObjectId("id-b"), ObjectId("id-c")]
        self.names = {self.ids[0]: "Root", self.ids[1]: "Hand", self.ids[2]: "Hand"}
        self.viewer = NS(get_objects=lambda: self.ids,
                         get_object_name=self.names.__getitem__,
                         get_object_type_name=lambda oid: "Joint")
        self.selection = NS(ids={self.ids[1]}, ordered_ids=[self.ids[1]])
        self.domain = NS(model_viewer=lambda: self.viewer,
                         selector=lambda: NS(selected=lambda: self.selection),
                         get_current_frame=lambda: 12)

    def test_object_identity_precedes_name_and_duplicates_are_rejected(self):
        with patch.object(_core, "domain_scene", return_value=self.domain):
            self.assertIs(Scene.resolve_object("id-b"), self.ids[1])
            self.assertIs(Scene.resolve_object("Root"), self.ids[0])
            self.assertIs(Scene.resolve_object(self.ids[0]), self.ids[0])
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                Scene.resolve_object("Hand")
            with self.assertRaisesRegex(ValueError, "not found"):
                Scene.resolve_object("Missing")
            with self.assertRaisesRegex(ValueError, "belong"):
                Scene.resolve_object(ObjectId("foreign"))

    def test_object_filtering_pagination_and_selection(self):
        with patch.object(_core, "domain_scene", return_value=self.domain):
            result = Scene.objects(name="Ha*", limit=1, offset=1)
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["items"][0]["id"], "id-c")
            self.assertEqual(Scene.objects(selected=True)["items"][0]["id"], "id-b")
            self.assertEqual(Scene.objects(type_name="Mesh")["total"], 0)
            self.assertEqual(Scene.objects(limit=0)["items"], [])

    def test_selection_uses_checked_session_and_resolves_before_edit(self):
        changer = Mock()
        fake_csc = NS(model=NS(ObjectId=NS(null=lambda: "null")), domain=NS(
            SelectorFilter=NS(Free="free"), SelectorMode=NS(NewSelection="replace", AdditionSelection="add")))
        def edit(label, callback, **kwargs):
            self.assertFalse(kwargs["update"])
            self.assertTrue(kwargs["session"])
            callback(None, None, self.domain, NS(take_selector=lambda: changer))
        with patch.object(_core, "domain_scene", return_value=self.domain), \
             patch.object(_core, "csc", return_value=fake_csc), \
             patch.object(_core, "edit", side_effect=edit) as transaction:
            Scene.select(["Root", "id-b"], mode="add")
            changer.select.assert_called_once_with(set(self.ids[:2]), self.ids[0], "free", "add")
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                Scene.select(["Root", "Hand"])
            self.assertEqual(transaction.call_count, 1)

    def test_delete_regenerates_and_updates_after_native_deletion(self):
        model, updater = Mock(), Mock()
        def edit(label, callback, **kwargs):
            callback(model, None, updater)
        with patch.object(_core, "domain_scene", return_value=self.domain), \
             patch.object(_core, "edit", side_effect=edit):
            self.assertEqual(Scene.delete("Root"), {"deleted": ["id-a"]})
        model.delete_objects.assert_called_once_with({self.ids[0]}, True)
        updater.generate_update.assert_called_once_with()
        updater.run_update.assert_called_once_with(set(), 12)

    def test_save_distinguishes_pending_failed_and_completed(self):
        view = NS(get_path_name=lambda: "scene.casc")
        for callback_value, expected in ((None, "pending"), (True, "saved"), (False, "error")):
            manager = NS(save_scene=lambda view, callback: callback(callback_value) if callback_value is not None else None)
            with patch.object(_core, "view_scene", return_value=view), \
                 patch.object(_core, "app", return_value=NS(get_data_source_manager=lambda: manager)):
                if expected == "error":
                    with self.assertRaises(RuntimeError):
                        Scene.save()
                else:
                    self.assertEqual(Scene.save()["status"], expected)

    def test_managed_save_as_does_not_claim_success_for_empty_output(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.casc"
            calls = []
            def write_empty(view, filename):
                calls.append(filename)
                Path(filename).write_bytes(b"")
            manager = NS(save_scene_as=write_empty)
            with patch.object(_core, "view_scene", return_value=object()), \
                 patch.object(_core, "app", return_value=NS(get_data_source_manager=lambda: manager)):
                self.assertEqual(Scene.save_as(path, backend="managed")["status"], "pending")
                self.assertEqual(calls[0], path.resolve().as_posix())
                with self.assertRaises(FileExistsError):
                    Scene.save_as(path)
                manager.save_scene_as = lambda view, filename: Path(filename).write_bytes(b"casc-data")
                self.assertEqual(Scene.save_as(path, overwrite=True, backend="managed")["status"], "saved")

    def test_save_as_defaults_to_verified_view_save_without_managed_fallback(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.casc"
            view = NS(save=Mock(side_effect=lambda filename: Path(filename).write_bytes(b"casc-data")))
            with patch.object(_core, "view_scene", return_value=view), \
                 patch.object(_core, "app", side_effect=AssertionError("managed backend called")):
                result = Scene.save_as(path)
            view.save.assert_called_once_with(path.resolve().as_posix())
            self.assertEqual(result["status"], "saved")
            self.assertEqual(result["backend"], "direct")
            self.assertEqual(result["bytes"], 9)

    def test_direct_save_as_surfaces_missing_empty_and_unchanged_output(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.casc"
            with patch.object(_core, "view_scene", return_value=NS(save=lambda filename: None)), \
                 patch.object(_core, "app", side_effect=AssertionError("managed fallback called")):
                with self.assertRaisesRegex(RuntimeError, "changed nonempty"):
                    Scene.save_as(path)
                path.write_bytes(b"")
                with self.assertRaisesRegex(RuntimeError, "changed nonempty"):
                    Scene.save_as(path, overwrite=True)
                path.write_bytes(b"previous-version")
                with self.assertRaisesRegex(RuntimeError, "changed nonempty"):
                    Scene.save_as(path, overwrite=True)

    def test_invalid_save_backend_never_calls_host(self):
        with patch.object(_core, "view_scene", side_effect=AssertionError("host accessed")):
            with self.assertRaisesRegex(ValueError, "backend"):
                Scene.save_as("unused.casc", backend="auto")

    def test_invalid_selection_and_pagination_do_not_touch_host(self):
        with patch.object(_core, "domain_scene", side_effect=AssertionError("host accessed")):
            with self.assertRaises(ValueError):
                Scene.select([], mode="unsupported")
            for kwargs in ({"limit": -1}, {"offset": -1}, {"limit": True}, {"offset": 0.5}):
                with self.assertRaises(ValueError):
                    Scene.objects(**kwargs)


class NativePath:
    def __init__(self, value):
        self.value = value


class FbxContracts(unittest.TestCase):
    def test_all_native_export_routes_and_path_overloads(self):
        with TemporaryDirectory() as directory:
            calls = []
            class Loader:
                def __getattr__(self, name):
                    def write(argument):
                        calls.append((name, argument))
                        Path(argument.value if isinstance(argument, NativePath) else argument).write_bytes(b"FBX-data")
                    return write
            with patch.object(FBX, "_loader", return_value=Loader()), \
                 patch.object(_core, "csc", return_value=NS(Path=NativePath)), \
                 patch.object(_core, "app", return_value=NS(is_export_available=lambda: True)):
                for kind, (method, native_path) in FBX._EXPORT_METHODS.items():
                    result = FBX.export(Path(directory) / (kind + ".fbx"), kind=kind)
                    self.assertEqual(result["status"], "exported")
                    self.assertEqual(calls[-1][0], method)
                    self.assertEqual(isinstance(calls[-1][1], NativePath), native_path)

    def test_overwrite_guard_precedes_native_calls(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "existing.fbx"
            path.write_bytes(b"original")
            with patch.object(_core, "app", side_effect=AssertionError("host accessed")):
                with self.assertRaises(FileExistsError):
                    FBX.export(path)
            self.assertEqual(path.read_bytes(), b"original")

    def test_export_failure_does_not_return_success(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "output.fbx"
            with patch.object(FBX, "_loader", return_value=NS(export_all_objects=lambda path: None)), \
                 patch.object(_core, "csc", return_value=NS(Path=NativePath)), \
                 patch.object(_core, "app", return_value=NS(is_export_available=lambda: True)):
                with self.assertRaisesRegex(RuntimeError, "nonempty"):
                    FBX.export(path)
                path.write_bytes(b"unchanged")
                with self.assertRaisesRegex(RuntimeError, "did not change"):
                    FBX.export(path, overwrite=True)

    def test_import_animation_route_take_and_native_path(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "clip.fbx"
            path.write_bytes(b"source")
            loader = Mock()
            with patch.object(FBX, "_loader", return_value=loader), \
                 patch.object(_core, "csc", return_value=NS(Path=NativePath)):
                result = FBX.import_animation(path, take=2, target="selected_frames")
            self.assertEqual(result["status"], "returned")
            args = loader.import_animation_to_selected_frames.call_args.args
            self.assertIsInstance(args[0], NativePath)
            self.assertEqual(args[0].value, str(path.resolve()))
            self.assertEqual(args[1], 2)

    def test_invalid_options_fail_before_native_settings_creation(self):
        with patch.object(_core, "csc", side_effect=AssertionError("host accessed")):
            for kwargs in ({"mode": "binary"}, {"up_axis": "W"}, {"bake_animation": "false"}):
                with self.assertRaises(ValueError):
                    FBX.make_settings(**kwargs)
            for options in ({"invented": True}, {"fps": 0}, {"fps": float("nan")},
                            {"include_animation": 1}, {"weights_per_vertex_limit": -1}):
                with self.assertRaises(ValueError):
                    FBX._glb_options(options, True)

    def test_glb_defaults_to_exception_propagation_and_keeps_native_defaults(self):
        class Options:
            fps = 30
            include_animation = False
        with patch.object(_core, "csc", return_value=NS(glb=NS(ExportOptions=Options))):
            options = FBX._glb_options({"include_animation": True}, True)
        self.assertEqual(options.fps, 30)
        self.assertTrue(options.include_animation)
        self.assertTrue(options.throw_exception)


if __name__ == "__main__":
    unittest.main()
