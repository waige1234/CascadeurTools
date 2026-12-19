"""Offline route and host protection tests. Never start Cascadeur here."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, MagicMock
import CascadeurTools as c
from CascadeurTools import Actions as A, FBX, Menu, Regression, _core


class RouteTests(unittest.TestCase):
    def test_partition(self):
        result=Regression.menu_report([])
        self.assertEqual((result['catalog'],result['total']),(597,374))
        self.assertEqual(result['counts'],dict(destructive=31,license=2,unstable_trajectory=6,
                                                unverified=260,interactive=75))
        self.assertEqual(set(Menu._ROUTES),{i['id'] for i in Menu.routes(limit=999)['items']})

    def test_unique_manifest_keys(self):
        def pairs(items):
            self.assertEqual(len(items),len(dict(items)))
            return dict(items)
        path=Path(A.__file__).parent/'data/menu_routes.json'
        self.assertEqual(json.loads(path.read_text(encoding='utf8'),object_pairs_hook=pairs),Menu._ROUTES)

    def test_fixed_values(self):
        with patch.object(A,'_menu',return_value={}) as handler,patch.object(A,'_ready'),\
                patch.object(_core,'domain_scene'),patch.object(_core,'csc'),\
                patch.object(A,'_selection',return_value=['hand']),patch.object(A,'_select'):
            key='View.Hide selected'
            self.assertEqual(Menu.perform(key,references=['hand'])['hidden'],0)
            handler.assert_called_once_with(key)
            with self.assertRaises(ValueError):
                Menu.perform(key,operation='show_all')
            with self.assertRaises(ValueError):
                Menu.perform(key)
            with self.assertRaises(ValueError):
                Menu.perform(key,scene=1)
            with self.assertRaises(ValueError):
                Menu.perform(key,overwrite=True)
            self.assertEqual(c.call(operation='Menu.routes',query='fake.id')['total'],0)

    def test_call_operation(self):
        key='View.Hide not selected'
        with patch.object(A,'_menu',return_value={}) as handler,patch.object(A,'_ready'),\
                patch.object(_core,'domain_scene'),patch.object(_core,'csc'),\
                patch.object(A,'_selection',return_value=['a']),patch.object(A,'_select'):
            self.assertEqual(c.execute(dict(op='Menu.perform',args=dict(action_id=key,references=['a'])))['hidden'],0)
            handler.assert_called_once_with(key)

    def test_exclusions(self):
        with patch.object(_core,'app') as app:
            for key,row in Menu._ROUTES.items():
                if 'excluded' in row:
                    self.assertEqual(Menu.perform(key)['reason'],row['excluded'])
                    with self.assertRaises(ValueError):
                        Menu.dispatch(key,True,True)
                if row.get('excluded')=='unstable_trajectory' or row['op']=='Actions.trajectory_axis':
                    with self.assertRaises(_core.CapabilityError):
                        _core.action(key)
            app.assert_not_called()

    def test_animated_relaxation(self):
        with patch.object(_core,'domain_scene') as ds,patch.object(_core,'app') as app:
            ds.return_value.data_viewer.return_value.get_animation_size.return_value=124
            with self.assertRaises(_core.CapabilityError):
                _core.action('Scripts.IK.Add Relaxation To Selected')
            app.assert_not_called()

    def test_dialog_opt_in(self):
        with patch.object(A,'_menu') as send:
            for key,row in Menu._ROUTES.items():
                if row.get('interactive'):
                    self.assertIn('confirm',row['required'])
                    with self.assertRaises(ValueError):
                        Menu.perform(key)
            with self.assertRaises(ValueError):
                A.help_page('about',confirm=1)
            send.assert_not_called()

    def test_copies(self):
        route=Menu.routes(operation='Actions.trajectory_axis')['items'][0]
        route['args']['mode']='bad'
        self.assertNotEqual(Menu._ROUTES[route['id']]['args']['mode'],'bad')
        with self.assertRaises(ValueError):
            Menu.perform('Unknown.ID')

    def test_settings_bounds(self):
        with patch.object(A._host,'_eval',return_value='[{"k":0}]'),patch.object(A._state,'_unit',return_value=False) as unit:
            with self.assertRaises(ValueError):
                A._setting('k',-1)
            unit.assert_called_once_with('k',-1,False)

    def test_rig_export_no_overwrite(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'scene.rigcasc'
            A._write_json(p,'.rigcasc',dict(original=True))
            with self.assertRaises(FileExistsError):
                A._write_json(p,'.rigcasc',{})
            self.assertEqual(json.loads(p.read_text()),dict(original=True))

    def test_fbx_export_parents(self):
        ds=MagicMock()
        ds.model_viewer.return_value.get_objects.return_value=['a','b','c']
        def row(i,scene):
            return dict(id=i,name=i,parent={'a':'b','b':'c','c':None}[i],behaviours=['FbxExport','Transform'])
        with patch.object(_core,'domain_scene',return_value=ds),patch.object(c.Skeleton,'_record',side_effect=row),\
                patch.object(c.Skeleton,'resolve_many',return_value=['a']),patch.object(FBX,'export') as write:
            self.assertEqual([r['name'] for r in FBX.selection_parents()],['b','c'])
            with self.assertRaisesRegex(ValueError,'parents'):
                FBX.export_scene('missing.fbx','selected_objects')
            write.assert_not_called()

    def test_receipt_not_evidence(self):
        with TemporaryDirectory() as tmp:
            fixture=dict(artifact_dir=tmp,restored=True)
            case=dict(case='menus',status='passed',fixtures=[fixture])
            report=dict(results=[case])
            data=dict(events=[dict(operation='actions_in_passing_stage',result=dict(dispatched=['Scene.Undo'])),
                              dict(operation='route',result=dict(id='Scene.Redo',passed=True)),
                              dict(operation='finish',result=dict(restored=True))])
            (Path(tmp)/'report.json').write_text(json.dumps(data))
            self.assertEqual(Regression.menu_report([report])['counts']['verified'],1)
            fixture['restored']=False
            self.assertNotIn('verified',Regression.menu_report([report])['counts'])
            fixture['restored']=True
            case['status']='failed'
            self.assertNotIn('verified',Regression.menu_report([report])['counts'])

    def test_wait_after_load(self):
        domain=object()
        with patch.object(A,'_ready'),patch.object(c.Scene,'list_scenes',return_value=[]),\
                patch.object(c.Scene,'_pending_imports',[(object(),domain)]),\
                patch.object(_core,'domain_scene',return_value=domain):
            with self.assertRaisesRegex(RuntimeError,'idle'):
                A.tab('next')

    def test_no_model_added(self):
        with TemporaryDirectory() as tmp:
            source=Path(tmp)/'same.fbx'
            source.write_bytes(b'fbx')
            with patch.object(FBX,'_loader'),patch.object(_core,'csc'),patch.object(_core,'domain_scene') as get:
                get.return_value.model_viewer.return_value.get_objects.return_value=['old']
                with self.assertRaisesRegex(_core.CascadeurError,'name conflicts'):
                    FBX.add_model(source)
