"""Local single-producer skin relay for disposable UE and Blender processes."""
import math
import mmap
import platform
import struct
import time
import uuid
from . import MotionRelay as M, RelayPeers
from .LiveLinkPlayback import _put, _read

def _contract(path,session):
    root = M._root(path)
    data = M.info(root)
    bind = M._read(root/'bind.json')
    if (bind['session']!=session or data['session']!=session or
            data['peer'] not in ('blender','unreal') or set(M._names(data['joints']))!=set(bind['rows'])
            or not 1<=data['last']-data['first']+1<=(3600 if bind.get('level') else 120)):
        raise ValueError('Wrong session, joint list or stream length')
    if data['targets']:
        M._names(data['targets'])
    return root,data,bind


def _map(ticket,packet,slots):
    if uuid.UUID(ticket).hex!=ticket or platform.system()!='Windows' or platform.machine().lower() not in ('amd64','x86_64'):
        raise ValueError('Use Windows x64 with a fresh ticket')
    return mmap.mmap(-1,64+packet.size+24*len(slots),tagname='Local\\CTSkin_'+ticket)


def _wait(buf,index,offset,limit):
    while _read(buf,offset)!=index:
        if _read(buf,8):
            raise RuntimeError('Peer aborted the stream')
        left = limit-time.perf_counter()
        if left<=0:
            raise TimeoutError('No timely peer response')
        time.sleep(.001 if left>5 else 0)


class _Sender:
    def __init__(self,root,data,bind):
        ready = M._read(root/'ready.json')
        if ready['contract']!=M._digest([data,bind]):
            raise ValueError('Peer has a different contract')
        self.packet = struct.Struct('<%dd'%(7*len(data['joints'])))
        M._publish(root/'sender.json',ready)
        self.data = data
        self.buf = _map(ready['ticket'],self.packet,data['targets'])
        if self.buf[16:48]!=bytes.fromhex(ready['contract']) or any(self.buf[:12]):
            self.buf.close()
            raise ValueError('Stale or missing receiver')
        self.count = data['last']-data['first']+1
        self.sent = 0

    def goals(self,index):
        if index!=self.sent+1:
            raise ValueError('Unexpected target index')
        names = self.data['targets']
        if not names:
            return {}
        _wait(self.buf,index,12,time.perf_counter()+.2)
        return {k:M.convert(struct.unpack_from('<3d',self.buf,64+self.packet.size+24*i),
                            peer=self.data['peer'],inverse=True)['position'] for i,k in enumerate(names)}

    pending = None

    def post(self,index,flat):
        if self.pending or index!=self.sent+1 or index>self.count or _read(self.buf,8):
            raise ValueError('Out of order or stopped')
        started = time.perf_counter()
        self.packet.pack_into(self.buf,64,*flat)
        _put(self.buf,0,index)
        self.pending = index,started

    def poll(self):
        index,started = self.pending
        if _read(self.buf,8):
            raise RuntimeError('Peer aborted the stream')
        if time.perf_counter()-started>2:
            raise TimeoutError('No timely editor response')
        if _read(self.buf,4)!=index:
            return None
        self.pending = None
        self.sent = index
        return (time.perf_counter()-started)*1000

    def send(self,index,flat):
        self.post(index,flat)
        _,started = self.pending
        _wait(self.buf,index,4,started+.2)
        self.pending = None
        self.sent = index
        return (time.perf_counter()-started)*1000

    def close(self):
        if self.sent!=self.count:
            _put(self.buf,8,1)
        self.buf.close()


def _rows(data,bind):
    return RelayPeers._order(dict(schema=M._schema(bind['rows']),values=bind['rows']))


def _pose(flat,names,peer):
    if len(flat)!=7*len(names):
        raise ValueError('Incomplete skeleton')
    return {k:M.convert(flat[7*i:7*i+3],flat[7*i+3:7*i+7],peer=peer) for i,k in enumerate(names)}


def _validate(rows,parents):
    if dict(rows)!=parents:
        mismatch = [k for k in set(dict(rows))|set(parents)
                    if k not in dict(rows) or k not in parents or dict(rows)[k]!=parents[k]]
        raise ValueError('Skeleton mismatch: '+str(mismatch[:10]))


def _serve(root,data,bind,rig,timeout,targets):
    ticket = uuid.uuid4().hex
    contract = M._digest([data,bind])
    packet = struct.Struct('<%dd'%(7*len(data['joints'])))
    count = data['last']-data['first']+1
    samples = []
    with _map(ticket,packet,data['targets']) as buf:
        buf[16:48] = bytes.fromhex(contract)
        M._publish(root/'ready.json',dict(ticket=ticket,contract=contract))
        try:
            for i in range(1,count+1):
                if targets is not None:
                    goals = targets(data['first']+i-1)
                    if not isinstance(goals,dict) or set(goals)!=set(data['targets']):
                        raise ValueError('Expected exact target names')
                    for j,name in enumerate(data['targets']):
                        struct.pack_into('<3d',buf,64+packet.size+24*j,*M._vec(goals[name]))
                    _put(buf,12,i)
                _wait(buf,i,0,time.perf_counter()+(timeout if i==1 else 2))
                start = time.perf_counter()
                values = _pose(packet.unpack_from(buf,64),data['joints'],data['peer'])
                expected,actual,skin = rig.apply(values)
                delta = max(math.dist(a,b) for a,b in zip(rig.previous,skin))*rig.cm
                rig.previous = skin
                err = M._compare(expected,actual,data['peer'])
                if (err['position']>.01 or err['rotation']>.01 or not math.isfinite(delta)
                        or not all(math.isfinite(x) for p in skin for x in p)
                        or _read(buf,0)!=i or _read(buf,8)):
                    raise RuntimeError('Rejected pose or expired frame: '+str(err))
                rendered = rig.render() if bind.get('level') else {}
                samples.append(dict(frame=data['first']+i-1,skin_step_cm=delta,**err,**rendered,
                                    processing_ms=(time.perf_counter()-start)*1000))
                _put(buf,4,i)
        except BaseException:
            _put(buf,8,2)
            raise
    return dict(frames=count,samples=samples,vertices=rig.vertices,joints=len(data['joints']),
                maximum={key:max(v[key] for v in samples) for key in samples[0] if key!='frame'})

def _multiply(q,r):
    w,x,y,z = q
    a,b,c,d = r
    return [w*a-x*b-y*c-z*d,w*b+x*a+y*d-z*c,w*c+y*a+z*b-x*d,w*d+z*a+x*c-y*b]


class _Unreal:
    cm = 1.
    def __init__(self,mesh,rows,stride,preview=None):
        import unreal as u
        self.u = u
        self.space = u.BoneSpaces.COMPONENT_SPACE
        self.preview = p = preview if preview is not None else u.CTSkinLibrary.preview_mesh(mesh)
        if not p:
            raise ValueError('Could not prepare transient poseable mesh')
        self.names = [str(p.get_bone_name(i)) for i in range(p.get_num_bones())]
        _validate(rows,{k:str(p.get_parent_bone(k)) if p.get_bone_index(p.get_parent_bone(k))>=0
                        else None for k in self.names})
        self.stride = stride
        self.base = self.skin()
        self.vertices = len(self.base)

    def render(self):
        values = list(self.u.CTSkinLibrary.render_level_preview(self.preview))
        if len(values)!=2 or not 0<values[0]<192*192:
            raise RuntimeError('Missing isolated UE level depth pixels: '+str(values))
        return dict(pixels=values[0],depth_crc=values[1])

    def color(self):
        values = list(self.u.CTSkinLibrary.render_color_preview(self.preview))
        if len(values)!=4 or not 0<values[0]<192*192 or values[1]<=0 or values[2]<1:
            raise RuntimeError('Missing lit RGB pixels or incomplete mesh materials: '+str(values))
        return dict(pixels=values[0],colored=values[1],slots=values[2],color_crc=values[3])

    def skin(self):
        points = self.u.CTSkinLibrary.sample_skin(self.preview,self.stride)
        if not points:
            raise RuntimeError('Expected CPU-readable LOD0 data')
        return [(v.x,v.y,v.z) for v in points]

    def apply(self,values):
        # Matched mannequin axes. Reflected world XZY with local Y inverted.
        u,p = self.u,self.preview
        expected,actual = {},{}
        a = math.sqrt(.5)
        for k in self.names:
            row = values[k]
            q = _multiply(row['rotation'],[a,-a,0,0])
            expected[k] = dict(position=row['position'],rotation=q)
            t = u.Transform(location=u.Vector(*row['position']))
            t.rotation = u.Quat(*q[1:],q[0])
            p.set_bone_transform_by_name(k,t,self.space)
        skin = self.skin()
        if len(skin)!=self.vertices:
            raise RuntimeError('Mesh changed')
        for k in self.names:
            t = p.get_bone_transform_by_name(k,self.space)
            r,v = t.rotation,t.translation
            actual[k] = dict(position=[v.x,v.y,v.z],rotation=[r.w,r.x,r.y,r.z])
        return expected,actual,skin


class _Blender:
    cm = 100.
    def __init__(self,arm,mesh,rows,bind,stride):
        import bpy
        self.b = bpy
        if (not bpy.app.background or arm.type!='ARMATURE' or mesh.type!='MESH'
                or arm.mode!='OBJECT' or mesh.find_armature()!=arm or arm.constraints
                or (arm.parent and (arm.parent.type!='EMPTY' or arm.parent.parent or
                    arm.parent.constraints or arm.parent.matrix_world.determinant()<=0))
                or arm.animation_data or arm.data.pose_position!='POSE'
                or any(p.constraints for p in arm.pose.bones)
                or not any(m.type=='ARMATURE' and m.object==arm and m.show_viewport for m in mesh.modifiers)):
            raise ValueError('Use a disposable background process with a free bound armature')
        self.arm,self.mesh,self.rows = arm,mesh,rows
        self.stride = stride
        self.graph = bpy.context.evaluated_depsgraph_get()
        self.root = arm.name
        parents = {p.name:p.parent.name if p.parent else self.root for p in arm.pose.bones}
        if self.root in parents:
            raise ValueError('Expected the FBX root as armature object')
        _validate(rows,{self.root:None,**parents})
        self.saved = arm.matrix_world.copy(),{p.name:p.matrix_basis.copy() for p in arm.pose.bones}
        self.offsets = {}
        for k,m in self.matrices().items():
            src = bind['rows'][k]
            ref = M.convert(src['position'],src['rotation'],peer='blender')
            scale = m.to_scale()
            if math.dist(ref['position'],m.translation)>.001 or min(scale)<=0 or max(scale)-min(scale)>.00001:
                raise ValueError('Match the imported reference pose and uniform scale: '+k)
            q = ref['rotation']
            self.offsets[k] = (_multiply([q[0],-q[1],-q[2],-q[3]],m.to_quaternion()),scale)
        self.saved_inverse = mesh.matrix_parent_inverse.copy()
        self.original = self.skin()
        self.realigned = False
        try:
            self.align(bind.get('skin'))
            self.base = self.skin()
            self.vertices = len(self.base)
        except Exception:
            self.restore()
            raise

    def align(self,reference):
        from mathutils import Matrix
        if reference is None:
            if self.mesh.parent==self.arm and not self.saved_inverse.is_identity:
                raise ValueError('Supply the matching source mesh to verify the FBX parent transform')
            return
        def matches():
            vertices = self.skin(1)
            return len(vertices)==len(reference) and all(
                math.dist(a,b)<=.0001 for a,b in zip(vertices,reference))
        if matches():
            return
        if self.mesh.parent==self.arm and not self.mesh.constraints and not self.mesh.animation_data:
            self.mesh.matrix_parent_inverse = Matrix.Identity(4)
            self.b.context.view_layer.update()
            if matches():
                self.realigned = True
                return
        raise ValueError('FBX vertex order, pose or skin does not match the source')

    def matrices(self):
        arm = self.arm.evaluated_get(self.graph)
        return {self.root:arm.matrix_world.copy(),
                **{p.name:arm.matrix_world@p.matrix for p in arm.pose.bones}}

    def skin(self,stride=None):
        obj = self.mesh.evaluated_get(self.graph)
        verts = obj.data.vertices
        if not len(verts):
            raise ValueError('Empty mesh')
        world = obj.matrix_world
        return [tuple(world@verts[i].co) for i in range(0,len(verts),stride or self.stride)]

    def restore(self):
        self.mesh.matrix_parent_inverse = self.saved_inverse
        self.arm.matrix_world = self.saved[0]
        for name,m in self.saved[1].items():
            self.arm.pose.bones[name].matrix_basis = m
        self.b.context.view_layer.update()
        restored = self.skin()
        if len(restored)!=len(self.original) or max(map(math.dist,restored,self.original))>.0001:
            raise RuntimeError('Failed to restore imported mesh')

    def apply(self,values):
        from mathutils import Matrix,Quaternion,Vector
        expected,actual,local = {},{},{}
        for k,parent in self.rows:
            row = values[k]
            offset,scale = self.offsets[k]
            q = _multiply(row['rotation'],offset)
            expected[k] = dict(position=row['position'],rotation=q)
            world = Matrix.LocRotScale(Vector(row['position']),Quaternion(q),scale)
            if parent is None:
                self.arm.matrix_world = world
                inverse = world.inverted()
                continue
            pb = self.arm.pose.bones[k]
            bone = pb.bone
            local[k] = inverse@world
            kw = {} if not bone.parent else dict(parent_matrix=local[parent],
                                                  parent_matrix_local=bone.parent.matrix_local)
            pb.matrix_basis = bone.convert_local_to_pose(local[k],bone.matrix_local,invert=True,**kw)
        self.b.context.view_layer.update()
        for k,m in self.matrices().items():
            actual[k] = dict(position=list(m.translation),rotation=list(m.to_quaternion()))
        skin = self.skin()
        if len(skin)!=self.vertices:
            raise RuntimeError('Mesh changed')
        return expected,actual,skin


def receive(path,session,mesh,*,armature=None,targets=None,stride=128,timeout=60,confirm=False):
    """Block an isolated receiver until the last evaluated pose. Use exact matching rig axes."""
    if (confirm is not True or type(stride)!=int or not 1<=stride<=4096
            or type(timeout) not in (int,float) or not 1<=timeout<=300):
        raise ValueError('Confirm a temporary receiver, timeout 1..300 and stride 1..4096')
    root,data,bind = _contract(path,session)
    if bind.get('level'):
        raise ValueError('Use receive_level for a rendered stream')
    if (targets is not None and not callable(targets)) or bool(data['targets'])!=(targets is not None):
        raise ValueError('Provide a target callback only for bidirectional streams')
    rows = _rows(data,bind)
    if data['peer']=='blender':
        rig = _Blender(armature,mesh,rows,bind,stride)
    else:
        rig = _Unreal(mesh,rows,stride)
    try:
        rig.previous = rig.base
        result = _serve(root,data,bind,rig,timeout,targets)
        if isinstance(rig,_Blender):
            result['realigned'] = rig.realigned
    finally:
        if isinstance(rig,_Blender):
            rig.restore()
    M._publish(root/'result.json',dict(session=session,**result))
    return result

def receive_level(path,session,mesh,world,*,stride=96,timeout=60,confirm=False):
    """Render each pose in a disposable editor level. Blocks until complete or aborted."""
    if (confirm is not True or type(stride)!=int or not 1<=stride<=4096
            or type(timeout) not in (int,float) or not 1<=timeout<=300):
        raise ValueError('Confirm a disposable editor world and bounded settings')
    root,data,bind = _contract(path,session)
    if data['peer']!='unreal' or not bind.get('level') or data['targets']:
        raise ValueError('Expected a one-way rendered stream')
    import unreal as u
    lib = u.CTSkinLibrary
    if not world or world!=u.get_editor_subsystem(u.UnrealEditorSubsystem).get_editor_world():
        raise ValueError('Expected the current disposable editor level')
    preview = lib.begin_level_preview(world,mesh)
    if not preview:
        raise RuntimeError('Could not register a transient component in a rendering editor world')
    try:
        rig = _Unreal(mesh,_rows(data,bind),stride,preview)
        rig.previous = rig.base
        rig.render()
        result = _serve(root,data,bind,rig,timeout,None)
        hashes = [v['depth_crc'] for v in result['samples']]
        result.update(distinct_depth=len(set(hashes)),
                      depth_changes=sum(a!=b for a,b in zip(hashes,hashes[1:])))
    finally:
        if not lib.end_level_preview(preview):
            raise RuntimeError('Check transient UE preview cleanup')
    result['removed'] = True
    M._publish(root/'result.json',dict(session=session,**result))
    return result

def receive_color(path,session,mesh,world,*,pie=False,stride=96,timeout=60,confirm=False):
    """Arm a single-use, nonblocking UE editor or PIE receiver. Retain the returned handle."""
    if (confirm is not True or type(pie)!=bool or type(stride)!=int or not 1<=stride<=4096
            or type(timeout) not in (int,float) or not 1<=timeout<=300):
        raise ValueError('Confirm an isolated visible world, mode and bounded settings')
    root,data,bind = _contract(path,session)
    if data['peer']!='unreal' or not bind.get('level') or data['targets'] or data['first']!=0:
        raise ValueError('Expected an ordered one-way level stream')
    import unreal as u
    editor = u.get_editor_subsystem(u.UnrealEditorSubsystem)
    level = u.get_editor_subsystem(u.LevelEditorSubsystem)

    def current():
        return (world and level.is_in_play_in_editor()==pie and
                world==(editor.get_game_world() if pie else editor.get_editor_world()))

    if not current():
        raise ValueError('Wrong active world or PIE state')
    lib = u.CTSkinLibrary
    ticket = uuid.uuid4().hex
    contract = M._digest([data,bind])
    packet = struct.Struct('<%dd'%(7*len(data['joints'])))
    samples = []
    report = dict(session=session,pie=pie,state='waiting',removed=False,frames=0,samples=samples)
    buf = callback = None
    done = False
    p = lib.begin_color_preview(world,mesh)
    if not p:
        raise RuntimeError('Could not create color preview')

    def finish(state,error=None):
        nonlocal done
        if done:
            return
        done = True
        report['state'] = state
        if error:
            report['error'] = str(error)[:300]
        try:
            if buf is not None:
                if state!='completed':
                    _put(buf,8,2)
                buf.close()
            if callback is not None:
                u.unregister_slate_post_tick_callback(callback)
        finally:
            try:
                report['removed'] = bool(lib.end_level_preview(p))
            except Exception as exc:
                report['cleanup_error'] = str(exc)[:300]
            if not report['removed']:
                report['state'] = 'check_cleanup'
        if callback is not None and state!='startup_failed':
            M._publish(root/'result.json',report)

    def tick(dt):
        nonlocal deadline
        if done:
            return
        try:
            if not current() or _read(buf,8):
                return finish('interrupted')
            i = len(samples)+1
            if i>data['last']+1:
                return finish('completed')
            if time.perf_counter()>deadline:
                return finish('timeout')
            if _read(buf,0)==i-1:
                return
            if _read(buf,0)!=i:
                raise RuntimeError('Out of order')
            start = time.perf_counter()
            values = _pose(packet.unpack_from(buf,64),data['joints'],'unreal')
            expected,actual,skin = rig.apply(values)
            err = M._compare(expected,actual,'unreal')
            delta = max(math.dist(a,b) for a,b in zip(rig.previous,skin))
            if (err['position']>.01 or err['rotation']>.01 or not math.isfinite(delta)
                    or not all(math.isfinite(x) for v in skin for x in v)):
                raise RuntimeError('Bad skin or bone readback')
            rig.previous = skin
            # The first capture after binding may use the previous render state.
            if not samples:
                rig.color()
            color = rig.color()
            if _read(buf,8) or _read(buf,0)!=i:
                return finish('interrupted')
            samples.append(dict(frame=i-1,skin_step_cm=delta,**err,**color,
                                processing_ms=(time.perf_counter()-start)*1000))
            report.update(frames=i,state='receiving')
            deadline = time.perf_counter()+2
            _put(buf,4,i)
        except Exception as exc:
            finish('error',exc)

    try:
        rig = _Unreal(mesh,_rows(data,bind),stride,p)
        rig.previous = rig.base
        report.update(joints=len(rig.names),vertices=rig.vertices,warmup=rig.color())
        buf = _map(ticket,packet,[])
        buf[16:48] = bytes.fromhex(contract)
        deadline = time.perf_counter()+timeout
        callback = u.register_slate_post_tick_callback(tick)
        M._publish(root/'ready.json',dict(ticket=ticket,contract=contract))
    except BaseException:
        finish('startup_failed')
        raise
    return dict(report=report,stop=lambda:finish('stopped'))
