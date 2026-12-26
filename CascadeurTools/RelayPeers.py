"""Opt-in transient reference receivers, imported inside a disposable peer process only."""
import math
import time

from . import MotionRelay as M


def _order(packet):
    schema = packet['schema']
    by_id = {v[0]:k for k,v in schema.items()}
    if len(by_id) != len(schema) or set(schema) != set(packet['values']):
        raise ValueError('Ambiguous source hierarchy')
    rows = []
    done = set()
    while len(rows)<len(schema):
        n = len(rows)
        for name,(_,parent) in schema.items():
            if name in done:
                continue
            if parent not in by_id or by_id[parent] in done:
                rows.append((name,by_id.get(parent)))
                done.add(name)
        if len(rows)==n:
            raise ValueError('Cyclic pose')
    return rows


class UnrealRig:
    """In-memory Control Rig hierarchy only, without asset, package or level writes."""
    def __init__(self):
        import unreal
        self.u = unreal
        self.rig = unreal.RigHierarchy()
        self.controller = self.rig.get_controller()
        self.keys = {}
        self.contract = None

    def target(self, point):
        u = self.u
        if not hasattr(self,'goal'):
            self.goal = self.controller.add_bone('CT_IK_Target',u.RigElementKey(),u.Transform())
        self.rig.set_global_transform(self.goal,u.Transform(location=u.Vector(*point)))
        p = self.rig.get_global_transform(self.goal).translation
        return [p.x,p.y,p.z]

    def apply(self, packet):
        u = self.u
        rows = _order(packet)
        if self.contract is None:
            self.contract = packet['contract']
            for name,parent in rows:
                key = self.controller.add_bone(name,self.keys.get(parent,u.RigElementKey()),u.Transform())
                if str(key.name) != name:
                    raise ValueError('Unexpected bone rename: '+name)
                self.keys[name] = key
        if packet['contract'] != self.contract or set(self.keys)!=set(packet['values']):
            raise ValueError('Different session or rig')
        for name,_ in rows:
            row = packet['values'][name]
            w,x,y,z = row['rotation']
            transform = u.Transform(location=u.Vector(*row['position']))
            transform.rotation = u.Quat(x,y,z,w)
            self.rig.set_global_transform(self.keys[name],transform)
        observed = {}
        for name,key in self.keys.items():
            t = self.rig.get_global_transform(key)
            p,q = t.translation,t.rotation
            observed[name] = dict(position=[p.x,p.y,p.z],rotation=[q.w,q.x,q.y,q.z])
        return observed


class BlenderRig:
    """Create a new preview armature in an unsaved background Blender fixture."""
    def __init__(self):
        import bpy
        if not bpy.app.background or bpy.data.filepath or bpy.context.mode != 'OBJECT':
            raise ValueError('Use an unsaved factory background process')
        self.b = bpy
        self.scene = bpy.context.scene
        self.goal = bpy.data.objects.new('CT_IK_Target',None)
        self.scene.collection.objects.link(self.goal)
        self.contract = None

    def target(self, point):
        self.goal.location = point
        self.b.context.view_layer.update()
        graph = self.b.context.evaluated_depsgraph_get()
        return list(self.goal.evaluated_get(graph).matrix_world.translation)

    def _build(self, rows, packet):
        b = self.b
        arm = b.data.armatures.new('CT_Preview')
        obj = b.data.objects.new('CT_Preview',arm)
        self.scene.collection.objects.link(obj)
        b.context.view_layer.objects.active = obj
        obj.select_set(True)
        if not b.ops.object.mode_set.poll():
            raise RuntimeError('Edit mode unavailable')
        b.ops.object.mode_set(mode='EDIT')
        try:
            for name,parent in rows:
                bone = arm.edit_bones.new(name)
                if bone.name != name:
                    raise ValueError('Unexpected bone rename')
                bone.head = packet['values'][name]['position']
                bone.tail = bone.head.copy()
                bone.tail.y += .05
                if parent:
                    bone.parent = arm.edit_bones[parent]
        finally:
            b.ops.object.mode_set(mode='OBJECT')
        self.obj = obj
        self.contract = packet['contract']

    def apply(self, packet):
        from mathutils import Matrix, Quaternion, Vector
        rows = _order(packet)
        if self.contract is None:
            self._build(rows,packet)
        if self.b.context.scene != self.scene or self.contract != packet['contract']:
            raise ValueError('Different scene or session')
        matrices = {}
        for name,parent in rows:
            v = packet['values'][name]
            matrices[name] = Matrix.LocRotScale(Vector(v['position']),Quaternion(v['rotation']),None)
            pb = self.obj.pose.bones[name]
            bone = pb.bone
            kw = {} if not parent else dict(parent_matrix=matrices[parent],
                                              parent_matrix_local=bone.parent.matrix_local)
            pb.matrix_basis = bone.convert_local_to_pose(matrices[name],bone.matrix_local,
                                                         invert=True,**kw)
        self.b.context.view_layer.update()
        evaluated = self.obj.evaluated_get(self.b.context.evaluated_depsgraph_get())
        observed = {}
        for name,_ in rows:
            m = evaluated.matrix_world @ evaluated.pose.bones[name].matrix
            observed[name] = dict(position=list(m.translation),rotation=list(m.to_quaternion()))
        return observed


def run(path, session, *, targets=None, timeout=60, confirm=False):
    """Drive one complete session from a disposable peer. Waits synchronously, no retries."""
    data = M.info(path)
    if (confirm is not True or data['session'] != session or data['peer'] not in ('unreal','blender')
            or type(timeout) not in (float,int) or not 1<=timeout<=600):
        raise ValueError('Confirm the local test session and provide a bounded timeout')
    count = data['last']-data['first']+1
    if data['targets']:
        if (len(data['targets'])!=1 or not isinstance(targets,list) or len(targets)!=count):
            raise ValueError('Reference peer accepts one world target per frame')
        targets = [M._vec(v) for v in targets]
    elif targets is not None:
        raise ValueError('Unexpected targets')
    rig = BlenderRig() if data['peer']=='blender' else UnrealRig()
    deadline = time.perf_counter()+timeout
    previous = None
    motion = 0.
    for i in range(count):
        frame = data['first']+i
        if targets is not None:
            point = rig.target(targets[i])
            if math.dist(point,targets[i]) > .00001:
                raise ValueError('Peer target drift')
            M.submit(path,session,frame,{data['targets'][0]:point})
        while True:
            if time.perf_counter() >= deadline:
                raise TimeoutError('No pose at frame '+str(frame))
            packet = M.receive(path,session,frame)
            if packet['status']=='received':
                break
            time.sleep(.01)
        observed = rig.apply(packet)
        if previous:
            motion = max(motion, M._compare(previous,observed,data['peer'])['rotation'])
        previous = observed
        M.acknowledge(path,session,frame,packet['digest'],observed)
    return dict(M.report(path,session),joints=len(previous),peak_step_deg=motion)
