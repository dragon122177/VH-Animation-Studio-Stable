"""VH effect scene planner. No game filesystem writes; serialize only a validated scene."""
from copy import deepcopy
import math
from vh_engine.errors import VHError
from vh_engine.effects.curve import frame_curve


def local(ref):
    if not isinstance(ref, dict) or ref.get('m_FileID', 0) != 0:
        return None
    return ref.get('m_PathID') or None


def pairs(values):
    for item in values or ():
        if isinstance(item, dict):
            yield item.get('first'), item.get('second')
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            yield item[0], item[1]


def constant(tree, value):
    if not isinstance(tree, dict):
        raise VHError('Unsupported particle curve schema')
    return {**tree, 'minMaxState': 0, 'scalar': float(value), 'minScalar': float(value)}


def dimensions(cols, rows, count, seconds, cap, aspect, size):
    if any(type(x) is not int or x <= 0 for x in (cols, rows, count)) or count > cols * rows:
        raise VHError('Invalid effect atlas grid')
    if any(not math.isfinite(float(x)) or float(x) <= 0 for x in (seconds, cap, aspect, size)):
        raise VHError('Invalid effect duration or dimensions')


class Scene:
    def __init__(self, env):
        self.env = env
        self.objects = {}
        for obj in env.objects:
            if obj.path_id in self.objects:
                raise VHError('Ambiguous bundle object identifier')
            self.objects[obj.path_id] = obj
        self.trees = {}
        self.pending = {}

    def kind(self, kind):
        return [pid for pid, obj in self.objects.items() if obj.type.name == kind]

    def tree(self, pid):
        if pid not in self.trees:
            self.trees[pid] = deepcopy(self.objects[pid].read_typetree())
        return self.trees[pid]

    def edit(self, pid):
        tree = self.tree(pid)
        self.pending[pid] = tree
        return tree

    def matching(self, ref, kind):
        pid = local(ref)
        return pid if pid in self.objects and self.objects[pid].type.name == kind else None

    def commit(self, texture, image, writer):
        writer(self.objects[texture].read(), image)
        for pid, tree in self.pending.items():
            self.objects[pid].save_typetree(tree)
        result = self.env.file.save(packer='lz4')
        if not isinstance(result, bytes) or not result:
            raise VHError('Effect serialization returned no bytes')
        return result


def select_particle(scene):
    by_owner = {}
    for rid in scene.kind('ParticleSystemRenderer'):
        owner = local(scene.tree(rid).get('m_GameObject'))
        if owner is not None:
            by_owner.setdefault(owner, []).append(rid)
    options = []
    for pid in scene.kind('ParticleSystem'):
        particle = scene.tree(pid)
        for rid in by_owner.get(local(particle.get('m_GameObject')), ()):
            for ref in scene.tree(rid).get('m_Materials') or ():
                mid = scene.matching(ref, 'Material')
                if mid is None:
                    continue
                props = scene.tree(mid).get('m_SavedProperties', {})
                textures = dict(pairs(props.get('m_TexEnvs')))
                base = textures.get('_BaseMap') or {}
                tid = scene.matching(base.get('m_Texture'), 'Texture2D')
                if tid is not None:
                    options.append((bool(particle.get('UVModule', {}).get('enabled')), pid, rid, mid, tid))
    if not options:
        raise VHError('No compatible local particle/material/texture chain')
    best = [row for row in options if row[0] == max(x[0] for x in options)]
    if len(set(best)) != 1:
        raise VHError('Cannot uniquely identify the effect particle chain')
    return best[0][1:]


def configure_particle(tree, cols, rows, count, seconds, size, aspect):
    try:
        initial, emission, uv = (tree[name] for name in ('InitialModule', 'EmissionModule', 'UVModule'))
        for name, value in [('startLifetime', seconds), ('startSize', size), ('startSpeed', 0)]:
            initial[name] = constant(initial[name], value)
        for name in ('gravityModifier',):
            if name in initial:
                initial[name] = constant(initial[name], 0)
        if abs(aspect-1) > .001 and 'size3D' in initial:
            initial['size3D'] = True
            for axis, value in [('startSizeY', size/aspect), ('startSizeZ', size)]:
                if axis in initial:
                    initial[axis] = constant(initial[axis], value)
        initial['maxNumParticles'] = 1
        emission.update(rateOverTime=constant(emission['rateOverTime'], 50), m_Bursts=[], enabled=True)
        uv.update(enabled=True, mode=0, tilesX=cols, tilesY=rows, animationType=0, timeMode=0, cycles=1,
                  frameOverTime=frame_curve(count, cols, rows))
        if isinstance(uv.get('startFrame'), dict):
            uv['startFrame'] = constant(uv['startFrame'], 0)
    except (KeyError, TypeError) as exc:
        raise VHError('Unsupported particle module schema') from exc
    tree.update(looping=0, lengthInSec=.2, playOnAwake=1)
    if isinstance(tree.get('startDelay'), dict):
        tree['startDelay'] = constant(tree['startDelay'], 0)
    disabled = {'Shape','Size','Color','Rotation','Velocity','Noise','Force','ClampVelocity','InheritVelocity',
                'SizeBySpeed','ColorBySpeed','RotationBySpeed'}
    for name in disabled:
        module = tree.get(name+'Module')
        if isinstance(module, dict) and 'enabled' in module:
            module['enabled'] = False


def configure_timeline(scene, seconds):
    # Only timelines referenced by local PlayableDirectors are eligible. Follow local
    # references through readable MonoBehaviours to their tracks, never arbitrary objects.
    todo = []
    for pid in scene.kind('PlayableDirector'):
        tree = scene.tree(pid)
        tid = scene.matching(tree.get('m_PlayableAsset'), 'MonoBehaviour')
        if tid is not None:
            todo.append(tid)
    if not todo:
        raise VHError('Effect needs a local Timeline asset')
    seen = set()
    changed = 0
    def refs(value):
        if isinstance(value, dict):
            if 'm_PathID' in value:
                pid = scene.matching(value, 'MonoBehaviour')
                if pid is not None:
                    yield pid
            else:
                for child in value.values():
                    yield from refs(child)
        elif isinstance(value, (tuple, list)):
            for child in value:
                yield from refs(child)
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        tree = scene.tree(pid)
        # Track graph fields, not arbitrary MonoBehaviour references such as scripts.
        for key in ('m_Tracks','m_Children','m_RootTracks','m_TrackAssets'):
            todo.extend(refs(tree.get(key)))
        clips = [c for c in tree.get('m_Clips') or () if isinstance(c, dict) and 'm_Start' in c and 'm_Duration' in c]
        if clips:
            scene.edit(pid)
            for clip in clips:
                clip.update(m_Start=0.0, m_Duration=float(seconds)+.5)
                changed += 1
        if 'm_FixedDuration' in tree:
            scene.edit(pid)['m_FixedDuration'] = max(float(tree['m_FixedDuration']), float(seconds)+.5)
    if not changed:
        raise VHError('No reachable Timeline clip in effect template')


def build(data, sheet, cols, rows, count, seconds, effect_id, cap, aspect, size, *, loader, writer, logical, resource_name):
    dimensions(cols, rows, count, seconds, cap, aspect, size)
    if sheet.width % cols or sheet.height % rows or min(sheet.size) <= 0:
        raise VHError('Effect atlas dimensions do not match its grid')
    scene = Scene(loader(data))
    pid, rid, mid, tid = select_particle(scene)
    containers = scene.kind('AssetBundle')
    if len(containers) != 1:
        raise VHError('Expected one effect AssetBundle container')
    bundle = scene.edit(containers[0])
    entries = list(pairs(bundle.get('m_Container')))
    roots = [(name, value) for name, value in entries if isinstance(name,str) and name.lower().endswith('.prefab')]
    if len(roots) != 1:
        raise VHError('Expected one effect prefab entry')
    root_name, root_value = roots[0]
    root = scene.matching(root_value.get('asset'), 'GameObject')
    if root is None:
        raise VHError('Effect prefab root is not local')
    bundle.update(m_Name=resource_name, m_AssetBundleName=resource_name)
    bundle['m_Container'] = [[f'assets/resourcesassetbundle/{logical.lower()}.prefab' if name == root_name else name, value] for name,value in entries]
    scene.edit(root)['m_Name'] = f'Ef{effect_id}'
    configure_particle(scene.edit(pid), cols, rows, count, seconds, size, aspect)
    scene.edit(rid).update(m_Enabled=1,m_RenderMode=0,m_MaxParticleSize=float(cap),m_MinParticleSize=0.0)
    for key,color in pairs(scene.edit(mid).get('m_SavedProperties',{}).get('m_Colors')):
        if key in ('_BaseColor','_Color'):
            color.update(r=1.,g=1.,b=1.,a=1.)
        elif key=='_EmissionColor':
            color.update(r=0.,g=0.,b=0.)
    owner = local(scene.tree(pid).get('m_GameObject'))
    transforms = [p for p in scene.kind('Transform') if local(scene.tree(p).get('m_GameObject')) == owner]
    if len(transforms) != 1:
        raise VHError('Effect particle transform is missing or ambiguous')
    current = transforms[0]
    visited = set()
    while current is not None:
        if current in visited:
            raise VHError('Cycle in effect transform hierarchy')
        visited.add(current)
        tree=scene.edit(current)
        tree.update(m_LocalPosition=dict(x=0.,y=0.,z=0.),m_LocalScale=dict(x=1.,y=1.,z=1.))
        go = scene.matching(tree.get('m_GameObject'),'GameObject')
        if go is not None:
            scene.edit(go)['m_IsActive'] = True
        current = scene.matching(tree.get('m_Father'),'Transform')
    configure_timeline(scene, seconds)
    for other in scene.kind('ParticleSystem'):
        if other == pid:
            continue
        tree=scene.edit(other)
        emission=tree['EmissionModule']
        emission.update(rateOverTime=constant(emission['rateOverTime'],0),m_Bursts=[],enabled=False)
        tree['InitialModule']['maxNumParticles']=0
    for kind in ('ParticleSystemRenderer','MeshRenderer','SkinnedMeshRenderer','SpriteRenderer'):
        for other in scene.kind(kind):
            if other != rid:
                scene.edit(other)['m_Enabled']=0
    return scene.commit(tid,sheet,writer)
