"""No editor, socket or live setting changes. Simulated receiver and lifecycle checks."""
import struct
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from CascadeurTools import LiveLinkPlayback as play, LiveLinkMulticast as group, _core


class Playback(TestCase):
    def setUp(self):
        saved = getattr(sys,play._SLOT,None)
        self.addCleanup(setattr,sys,play._SLOT,saved)
        setattr(sys,play._SLOT,None)

    def test_bad_params(self):
        for args in [(0,1,True,5),(-1,3,30,5),(1,1,30,5),(0,61,30,2),(1,10,30,float('nan'))]:
            with self.assertRaises(ValueError):
                play._params(*args)
        with self.assertRaises(ValueError):
            play._mapping('arbitrary')
        with self.assertRaises(ValueError):
            play._arc([0]*4,[0]*4)
        self.assertEqual(play._arc([1,0,0,0],[-1,0,0,0]),0)

    def test_stop_reentry(self):
        records = []
        play._session_start('cascadeur',3,records.append)
        play.status()['active']=False
        self.assertTrue(play.status()['active'])
        with self.assertRaises(RuntimeError):
            play._session_start('ue',2,None)
        play.stop()
        play.stop()
        self.assertEqual(len(records),1)
        self.assertFalse(play.status()['active'])

    def test_timeout(self):
        s=play._session_start('ue',3,None)
        s['deadline']=0
        play._tick(s,lambda t:self.fail('Must not tick'))()
        self.assertEqual(play.status()['reason'],'timeout')

    def test_error_path_restores_boost(self):
        for old in (False,True):
            setting = {play._SETTING:old}
            actor = SimpleNamespace(get_editor_property=setting.get,
                                    set_editor_property=lambda k,v,_:setting.update({k:v}))
            u=SimpleNamespace(find_object=lambda *_:actor,
                              PropertyAccessChangeNotifyMode=SimpleNamespace(NEVER=0))
            s=play._session_start('ue',3,None)
            play._boost(u,s)
            self.assertFalse(setting[play._SETTING])
            s['unregister']=lambda:1/0
            play._tick(s,lambda t:1/0)()
            self.assertEqual(setting[play._SETTING],old)
            self.assertEqual(play.status()['reason'],'error')
            self.assertEqual(len(play.status()['cleanup_errors']),1)

    def test_peer_error(self):
        class Buffer(bytearray):
            def close(self):
                self.finished=True
        buf=Buffer(64)
        s=play._session_start('ue',3,None)
        s.update(buf=buf,attached=True)
        play.stop()
        self.assertEqual(play._read(buf,play._ACK),play._STOP)
        self.assertTrue(buf.finished)


class _Buffer(bytearray):
    closed = False

    def close(self):
        self.closed = True


class _Clock:
    now = 1_000_000_000

    def sleep(self, seconds):
        if seconds <= 0 or self.now > 7_000_000_000:
            raise AssertionError('Invalid or unbounded simulated sleep')
        self.now += round(seconds * 1_000_000_000)


class LocalEdits(TestCase):
    pose = (1., 2., 3., 0., 0., 0., 1., 1., 1., 1.)

    def setUp(self):
        self.clock = _Clock()
        self.enterContext(patch.object(sys, play._SLOT, None, create=True))
        self.enterContext(patch.object(play, '_clock', lambda: self.clock.now))
        self.enterContext(patch.object(play, 'time', SimpleNamespace(sleep=self.clock.sleep)))
        self.addCleanup(play.stop)

    def test_ordered_edit_schema(self):
        names = ['arm', 'other:arm']
        schema = play._schema(names, 30)
        self.assertEqual(schema, play._schema(tuple(names), 30))
        self.assertNotEqual(schema, play._schema(names[::-1], 30))
        self.assertNotEqual(schema, play._schema(names, 31))
        self.assertEqual(play._EDIT_HEADER.unpack(play._EDIT_HEADER.pack(*schema)), schema)
        self.assertEqual(play._schema([str(i) for i in range(256)], 0)[2], 256)
        for bad in [[], 'arm', [' '], [None], ['arm', 'arm'], list(map(str, range(257)))]:
            with self.subTest(sources=bad), self.assertRaises(RuntimeError):
                play._schema(bad, 0)
        for bad in [True, 0., -1, 10_000_001]:
            with self.subTest(frame=bad), self.assertRaises(RuntimeError):
                play._schema(names, bad)
        for bad in [None, 'x'*32, '0'*31, '0'*33]:
            with self.assertRaises(ValueError):
                play._edit_map(bad)

    def test_edit_validation_before_access(self):
        with patch.object(_core, 'domain_scene') as scene:
            for args in [{}, {'confirm':1}, {'confirm':True, 'steps':[]},
                         {'confirm':True, 'steps':[[]]}, {'confirm':True, 'steps':[[{}]]*33}]:
                with self.assertRaises(RuntimeError):
                    play.send_edits('0'*32, ['arm'], 0, **args)
            scene.assert_not_called()
        with patch.dict(sys.modules, unreal=SimpleNamespace()):
            for args in [{}, {'confirm':True,'timeout':121}, {'confirm':True,'boost':1}]:
                with self.assertRaises(RuntimeError):
                    play.listen_edits(object(), [object()], 0, **args)
        self.assertFalse(play.status()['active'])

    def test_sender_does_not_signal_a_mismatched_mapping(self):
        from CascadeurTools import IKConstraints, Timeline, _host
        buf = _Buffer(play._EDIT_SIZE)
        play._EDIT_HEADER.pack_into(buf, 0, *play._schema(['arm'], 30))
        original = bytes(buf)
        with patch.object(_core, 'domain_scene', return_value=SimpleNamespace(get_current_frame=lambda:30)), \
                patch.object(Timeline, 'playback', return_value={'playing':False}), \
                patch.object(IKConstraints, 'status', return_value={'active':False}), \
                patch.object(_host, 'dialog', return_value=None), \
                patch.object(play, '_channels', return_value=[]), \
                patch.object(play, '_edit_map', return_value=buf), \
                patch.object(_core, 'edit') as edit:
            with self.assertRaises(RuntimeError):
                play.send_edits('0'*32, ['other:arm'], 30, confirm=True)
            edit.assert_not_called()
        self.assertEqual(bytes(buf), original)
        self.assertTrue(buf.closed)
        self.assertFalse(play.status()['active'])
        self.assertFalse(play.status()['partial'])

    def test_checked_samples_and_axis_mapping(self):
        self.assertEqual(play._checked(list(self.pose)), self.pose)
        self.assertEqual(play._ue_sample((1, 2, -3), (.5, -.5, .5, .5), (1, 2, 3)),
                         (1, -2, -3, .5, .5, -.5, .5, 1, 2, 3))
        for bad in [self.pose[:-1], self.pose+(0,), (float('nan'),)+self.pose[1:],
                    self.pose[:-1]+(float('inf'),), (1e9,)+self.pose[1:],
                    self.pose[:3]+(0, 0, 0, 0)+self.pose[7:],
                    self.pose[:3]+(1, 2, 3, 4)+self.pose[7:]]:
            with self.subTest(sample=bad), self.assertRaises(RuntimeError):
                play._checked(bad)

    def test_pose_comparison_and_write_threshold(self):
        p = self.pose
        for equiv in [p, p[:6]+(-1,)+p[7:], (1.000001,)+p[1:]]:
            self.assertTrue(play._same_pose(p, equiv))
            self.assertFalse(play._different(p, equiv))
        for other in [(1.1,)+p[1:], p[:3]+(0, 0, 1, 0)+p[7:], p[:-1]+(1.1,)]:
            self.assertFalse(play._same_pose(p, other))
            self.assertTrue(play._different(p, other))
        # More than the change threshold, still within the readback tolerance.
        self.assertTrue(play._same_pose(p, (1.0001,)+p[1:]))
        self.assertTrue(play._different(p, (1.0001,)+p[1:]))

    def test_exchange_waits_for_each_ack_and_publishes_samples(self):
        buf = _Buffer(play._EDIT_SIZE)
        s = play._session_start('cascadeur', 3, None)
        s.update(edit_buf=buf, attached=True)
        received = []
        def receive(delay):
            self.clock.sleep(delay)
            req = play._read(buf, play._SENT)
            received.append((req, struct.unpack_from('<Q', buf, play._TIME)[0],
                             play._SAMPLE.unpack_from(buf, play._DATA),
                             play._SAMPLE.unpack_from(buf, play._DATA + play._SAMPLE.size)))
            play._put(buf, play._SEEN, req)
        play.time.sleep = receive
        for step in (1, 2):
            started = self.clock.now
            second = (step+3,)+self.pose[1:]
            play._exchange(s, [self.pose, second], started)
            self.assertEqual(received[-1], (step, started, self.pose, second))
            event = s['report']['events'][-1]
            self.assertEqual(event['step'], step)
            self.assertLessEqual(started, event['published'])
            self.assertLess(event['published'], event['confirmed'])
        self.assertEqual(len(received), 2)
        s['close']('complete')
        self.assertTrue(buf.closed)
        self.assertEqual(play._read(buf, play._SENT), 2)

    def test_exchange_rejects_expired_receiver_and_out_of_order_ack(self):
        for before, after in [(play._STOP, None), (1, None), (0, play._STOP), (0, 2), (0, 0)]:
            with self.subTest(before=before, after=after):
                buf = _Buffer(play._EDIT_SIZE)
                s = play._session_start('cascadeur', 1, None)
                s.update(edit_buf=buf, attached=True)
                play._put(buf, play._SEEN, before)
                def receive(delay):
                    self.clock.sleep(.1)
                    play._put(buf, play._SEEN, after)
                play.time.sleep = receive
                with self.assertRaises(RuntimeError):
                    play._exchange(s, [self.pose], self.clock.now)
                self.assertEqual(play._read(buf, play._SENT), int(not before))
                self.assertFalse(any('confirmed' in e for e in s['report']['events']))
                play.stop()
                self.assertEqual(play._read(buf, play._SENT), play._STOP)
                self.assertTrue(buf.closed)

    def test_edit_cleanup_both_hosts(self):
        for role, own, peer in [('ue',play._SEEN,play._SENT), ('cascadeur',play._SENT,play._SEEN)]:
            for reason in ('cancelled', 'peer_stopped'):
                with self.subTest(role=role, reason=reason):
                    buf = _Buffer(play._EDIT_SIZE)
                    calls = []
                    s = play._session_start(role, 3, lambda r:calls.append(r['reason']))
                    s.update(edit_buf=buf, attached=True,
                             unregister=lambda:calls.append('unregister'),
                             restore=lambda:calls.append('restore'))
                    other = play._STOP if reason=='peer_stopped' else 1
                    play._put(buf,peer,other)
                    if reason=='peer_stopped':
                        s['close'](reason)
                    play.stop()
                    play.stop()
                    self.assertEqual(calls, ['unregister','restore',reason])
                    self.assertTrue(buf.closed)
                    self.assertNotIn('edit_buf', s)
                    self.assertEqual(play._read(buf,own), play._STOP)
                    self.assertEqual(play._read(buf,peer), other)
                    self.assertFalse(play.status()['active'])

    def test_late_confirmation_after_blocking_wait_is_rejected(self):
        buf = _Buffer(play._EDIT_SIZE)
        s = play._session_start('cascadeur',4,None)
        s.update(edit_buf=buf,attached=True)
        def delayed_ack(delay):
            self.clock.sleep(.8)
            play._put(buf,play._SEEN,1)
        play.time.sleep = delayed_ack
        with self.assertRaisesRegex(RuntimeError,'in time'):
            play._exchange(s,[self.pose],self.clock.now)
        self.assertNotIn('confirmed',s['report']['events'][0])

    def test_control_words_release_buffer_and_only_touch_one_word(self):
        with play.mmap.mmap(-1,64) as buf:
            buf[:] = b'X'*64
            for offset in (play._SENT,play._SEEN,play._ACK,play._REQUEST):
                for v in (1,256,65536,play._STOP,play._DONE):
                    before = buf[:]
                    play._put(buf,offset,v)
                    self.assertEqual(play._read(buf,offset),v)
                    self.assertEqual(buf[:],before[:offset]+struct.pack('<I',v)+before[offset+4:])

    def test_ue_write_cancellation_between_tracks_closes_bracket(self):
        calls = []
        def guard():
            if 'one' in calls:
                raise RuntimeError('cancelled')
        ctrl = SimpleNamespace(open_bracket=lambda *a:calls.append('start'),
                               close_bracket=lambda undo:calls.append(('end',undo)),
                               set_bone_track_keys=lambda b,*a:not calls.append(b))
        u = SimpleNamespace(Vector=lambda *a:a,Quat=lambda *a:a)
        cache = {name:([0]*3,[1]*3,[2]*3) for name in ['one','two']}
        with self.assertRaisesRegex(RuntimeError,'cancelled'):
            play._ue_write(u,SimpleNamespace(controller=ctrl),1,
                           {name:self.pose for name in cache},cache,guard)
        self.assertEqual(calls,['start','one',('end',False)])
        self.assertEqual(cache['one'][0],[0,self.pose[:3],0])
        self.assertEqual(cache['two'][0],[0,0,0])

    def test_paced_ticks_and_lost_ack(self):
        for ack in (True, False):
            with self.subTest(ack=ack):
                buf = _Buffer(64)
                s = play._session_start('cascadeur', 2, None)
                s.update(buf=buf, attached=True, index=0, origin=self.clock.now)
                def advance(now):
                    idx = s['index']
                    if play._read(buf,play._ACK) != idx:
                        return
                    if idx==4:
                        s['close']('complete')
                    elif now >= s['origin'] + idx*1_000_000_000//30:
                        s['report']['events'].append([now,idx,now])
                        s['index'] += 1
                        if ack:
                            play._put(buf,play._ACK,idx+1)
                play._pace(s, advance, 30)
                report = play.status()
                self.assertTrue(buf.closed)
                self.assertNotIn('error',report)
                self.assertEqual(report['reason'], 'complete' if ack else 'ack_timeout')
                self.assertEqual([e[1] for e in report['events']], [0,1,2,3] if ack else [0])
                if ack:
                    for start, idx, _ in report['events']:
                        self.assertAlmostEqual((start-s['origin'])/1e9, idx/30, delta=.002)
                else:
                    self.assertEqual(play._read(buf,play._REQUEST),play._STOP)
                    self.assertLess(report['end']-s['origin'], 1_000_000_000)


class Membership(TestCase):
    def test_reject_other_endpoints(self):
        self.assertEqual(group._pair([(6666,10),(5454,11)]),(11,10))
        for rows in [[],[(6666,2)],[(6666,4),(5454,5),(6666,3)],[(6666,1),(5455,2)]]:
            with self.assertRaises(RuntimeError):
                group._pair(rows)

    def test_reject_wrong_session(self):
        row=dict(pid=22,joined=True,checked=False)
        pair=(11,10)
        def guard(r=row,enable=False,previous=None,removed=True,confirm=True):
            group._guard(r,pair,enable,previous,22,removed,confirm)
        guard()
        guard(dict(row,joined=False),True,pair)
        for changes in (dict(pid=12),dict(checked=True),dict(joined=False),dict(joined=None)):
            with self.assertRaises(RuntimeError):
                guard(dict(row,**changes))
        for changes in (dict(removed=1),dict(confirm=False),dict(enable=1),dict(enable=True),
                        dict(r=dict(row,joined=False),enable=True,previous=(2,3))):
            with self.assertRaises(RuntimeError):
                guard(**changes)

    def test_no_native_start_while_suspended(self):
        with patch.object(sys,group._TOKEN,(11,10),create=True):
            with self.assertRaises(_core.CapabilityError):
                _core._check_action('View.Live Link (Start UE connection)')

    def test_reject_unconfirmed_before_probe(self):
        with patch.object(group,'_probe') as probe:
            with self.assertRaises(RuntimeError):
                group.set_joined(False,expected_pid=12)
            probe.assert_not_called()



class SimulatedUE(TestCase):
    """Exercise the live callback contract without loading either editor."""
    def test_edit_receiver_rechecks_binding_timing_and_observers(self):
        NS = SimpleNamespace
        for case in ('success','detached','rate','external','additive','overlap'):
            with self.subTest(case=case), patch.object(sys,play._SLOT,None,create=True):
                watchers,events,sections,keys = [],{},[],[]
                observer = NS(add_callable=watchers.append,remove_callable=watchers.remove,
                              contains_callable=watchers.__contains__)
                v = lambda x,y,z:NS(x=x,y=y,z=z)
                q = lambda x,y,z,w:NS(x=x,y=y,z=z,w=w)
                bone = NS(translation=v(1,2,3),rotation=q(0,0,0,1),scale3d=v(1,1,1))
                def set_keys(name,p,r,s,undo):
                    keys.append((name,[k.x for k in p],undo))
                    bone.translation = p[0]
                    watchers[0](None,None,None)
                    return True
                ctrl = NS(open_bracket=lambda *a:None,close_bracket=lambda *a:None,
                          set_bone_track_keys=set_keys)
                clip = NS(controller=ctrl,get_path_name=lambda:'clip',
                          data_model_interface=NS(get_editor_property=lambda _:observer))
                zero = NS(value=0)
                params = NS(animation=clip,reverse=False,play_rate=NS(to_fixed_play_rate=lambda:1),
                            start_frame_offset=zero,first_loop_start_frame_offset=zero,end_frame_offset=zero)
                section = NS(get_start_frame=lambda:0,get_end_frame=lambda:2,
                             is_active=lambda:True,get_editor_property=lambda _:params)
                sections.append(section)
                class Track:
                    def get_sections(self):
                        return list(sections)
                binding = NS(get_tracks=lambda:[Track()])
                rate = 30
                seq = NS(get_display_rate=lambda:NS(numerator=rate,denominator=1),
                         get_playback_start=lambda:0,get_playback_end=lambda:2,get_binding_id=lambda b:b)
                comp = NS(get_bone_index=lambda b:1,get_socket_transform=lambda *a:bone)
                obj = NS(get_path_name=lambda:'actor',get_component_by_class=lambda c:comp)
                ed = NS(get_current_level_sequence=lambda:seq,get_focused_level_sequence=lambda:seq,
                        is_playing=lambda:False,get_bound_objects=lambda b:[obj],
                        get_global_position=lambda:NS(frame=NS(frame_number=zero,sub_frame=0)),
                        set_global_position=lambda pos:None)
                lib = NS(get_animation_track_names=lambda c:['arm'],get_num_keys=lambda c:2,
                         get_sequence_length=lambda c:1/30,get_additive_animation_type=lambda c:int(case=='additive'))
                def pose_at_frame(c,f,opts):
                    self.assertFalse(opts.should_retarget)
                    self.assertFalse(opts.retrieve_additive_as_full_pose)
                    self.assertEqual(opts.evaluation_type,2)
                    return NS(is_valid=lambda:True)
                ue = NS(AnimationLibrary=lib,LevelSequenceEditorBlueprintLibrary=ed,
                        AnimPoseEvaluationOptions=NS,AnimDataEvalType=NS(SOURCE=2),
                        AdditiveAnimationType=NS(AAT_NONE=0),Vector=v,Quat=q,
                        AnimPoseExtensions=NS(get_anim_pose_at_frame=pose_at_frame,get_bone_pose=lambda p,b:bone),
                        UnrealEditorSubsystem=object,get_editor_subsystem=lambda c:NS(get_game_world=lambda:None),
                        LiveLinkBlueprintLibrary=NS(get_live_link_subjects=lambda *a:[]),
                        SkeletalMeshComponent=object,MovieSceneSkeletalAnimationTrack=Track,
                        RelativeTransformSpace=NS(RTS_PARENT_BONE_SPACE=1),
                        register_slate_post_tick_callback=lambda cb:events.update(tick=cb) or 'tick',
                        unregister_slate_post_tick_callback=events.pop)
                buf = _Buffer(play._EDIT_SIZE)
                with patch.dict(sys.modules,unreal=ue),patch.object(play,'_edit_map',return_value=buf):
                    args = seq,[(binding,clip,{'arm':'src'})],0
                    if case=='additive':
                        with self.assertRaisesRegex(RuntimeError,'Additive'):
                            play.listen_edits(*args,confirm=True)
                        self.assertFalse(watchers or events or keys)
                        continue
                    result = play.listen_edits(*args,confirm=True)
                    self.assertEqual(result['sources'],['src'])
                    if case=='detached':
                        sections.clear()
                    if case=='overlap':
                        sections.append(section)
                    if case=='rate':
                        rate = 25
                    if case=='external':
                        watchers[0](None,None,None)
                    play._SAMPLE.pack_into(buf,play._DATA,9,*LocalEdits.pose[1:])
                    play._put(buf,play._SENT,1)
                    events['tick']()
                    if case=='success':
                        self.assertEqual(play._read(buf,play._SEEN),1)
                        self.assertEqual(keys,[('arm',[9,1],False)])
                        play._put(buf,play._SENT,play._DONE)
                        events['tick']()
                        self.assertEqual(play.status()['reason'],'complete')
                    else:
                        self.assertEqual(play.status()['reason'],'error')
                        self.assertEqual(play._read(buf,play._SEEN),play._STOP)
                        self.assertFalse(keys)
                    self.assertTrue(buf.closed)
                    self.assertFalse(events or watchers)

    def test_force_recheck_then_disconnect(self):
        NS=SimpleNamespace
        sequence=NS(get_display_rate=lambda:NS(numerator=30,denominator=1),
                    get_playback_start=lambda:0,get_playback_end=lambda:2,get_binding_id=lambda b:b)
        clip=object()
        class Track:
            def get_sections(self):
                return [NS(is_active=lambda:True,get_editor_property=lambda name:NS(animation=clip))]
        binding=NS(get_tracks=lambda:[Track()])
        good=NS(x=0,y=0,z=0,w=1)
        bad=NS(x=1,y=0,z=0,w=0)
        poses=iter([bad,good])
        comp=NS(get_bone_index=lambda b:1,get_socket_transform=lambda *args:NS(rotation=next(poses)))
        obj=NS(get_path_name=lambda:'test',get_component_by_class=lambda c:comp)
        clip=NS(get_path_name=lambda:'clip')
        seek=[]
        callbacks={}
        ed=NS(get_current_level_sequence=lambda:sequence,get_focused_level_sequence=lambda:sequence,
              is_playing=lambda:False,get_bound_objects=lambda b:[obj],
              get_global_position=lambda:NS(frame=NS(frame_number=NS(value=0),sub_frame=0)),
              set_global_position=seek.append)
        subject=[NS(subject_name=NS(name='root'))]
        ue=NS(LevelSequenceEditorBlueprintLibrary=ed,UnrealEditorSubsystem=object,
              get_editor_subsystem=lambda c:NS(get_game_world=lambda:None),
              LiveLinkBlueprintLibrary=NS(get_live_link_subjects=lambda *args:subject),
              SkeletalMeshComponent=object,MovieSceneSkeletalAnimationTrack=Track,
              AnimationLibrary=NS(get_num_keys=lambda c:2,get_animation_track_names=lambda c:['arm'],
                                  get_bone_pose_for_frame=lambda *args:NS(rotation=good)),
              RelativeTransformSpace=NS(RTS_PARENT_BONE_SPACE=1),
              register_slate_post_tick_callback=lambda cb:callbacks.update(tick=cb) or 'tick',
              unregister_slate_post_tick_callback=callbacks.pop)
        with patch.dict(sys.modules,unreal=ue), patch.object(sys,play._SLOT,None,create=True), \
                patch.object(play,'_mapping',lambda _:play.mmap.mmap(-1,64)):
            play.listen(sequence,[(binding,clip,['arm'])],0,1)
            buf=play._session()['buf']
            play._put(buf,play._REQUEST,1)
            callbacks['tick']()
            self.assertEqual(len(seek),1)
            self.assertEqual(play._read(buf,play._ACK),1)
            self.assertEqual(play.status()['forced'],1)
            subject.clear()
            play._put(buf,play._REQUEST,2)
            callbacks['tick']()
            self.assertFalse(callbacks)
            self.assertTrue(buf.closed)
            self.assertIn('subjects changed',play.status()['error'])
