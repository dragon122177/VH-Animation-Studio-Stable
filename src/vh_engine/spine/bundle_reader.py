"""Read and inspect Spine data from Unity objects without modifying the source."""
import json
from collections import defaultdict
from vh_engine.errors import VHError
from vh_engine.spine.atlas import page_names, region_names, parse_atlas


def text_asset(asset):
    payload = asset.m_Script
    return payload if isinstance(payload, str) else bytes(payload).decode('utf-8', errors='surrogateescape')


def read_tree(obj):
    try:
        tree = obj.read_typetree()
    except Exception:
        return None
    return tree if isinstance(tree, dict) else None


def classify_text(value):
    candidate = value.lstrip('\ufeff \t\r\n')
    if candidate.startswith('{'):
        try:
            doc = json.loads(candidate)
        except ValueError:
            return None, None
        if isinstance(doc, dict) and isinstance(doc.get('animations'), dict) and isinstance(doc.get('skeleton'), dict):
            return 'skeleton', doc
    elif '.png' in candidate.lower():
        try:
            pages = parse_atlas(candidate)
            if pages and all(page.filename.lower().endswith('.png') for page in pages):
                return 'atlas', candidate
        except (VHError, ValueError):
            pass
    return None, None


def transform_for(objects, object_id):
    if object_id is None:
        return None, None
    owner = next((obj for obj in objects if obj.path_id == object_id and obj.type.name == 'GameObject'), None)
    if owner is None:
        return None, None
    tree = read_tree(owner) or {}
    component_ids=set()
    for entry in tree.get('m_Component', []):
        ref = entry.get('component', entry) if isinstance(entry, dict) else entry[1]
        component_ids.add(ref.get('m_PathID') if isinstance(ref, dict) else ref)
    for obj in objects:
        if obj.path_id in component_ids and obj.type.name == 'Transform':
            data = read_tree(obj) or {}
            return data.get('m_LocalScale'), data.get('m_LocalPosition')
    return None,None


def extract(env, label=''):
    objects=list(env.objects)
    skeletons=[]
    atlases=[]
    images=defaultdict(list)
    controls=[]
    for obj in objects:
        kind=obj.type.name
        if kind=='TextAsset':
            value=text_asset(obj.read())
            role,parsed=classify_text(value)
            if role=='skeleton':
                skeletons.append(value)
            if role=='atlas':
                atlases.append(parsed)
        elif kind=='Texture2D':
            image=obj.read()
            images[image.m_Name].append(image)
        elif kind=='MonoBehaviour':
            tree=read_tree(obj) or {}
            if 'skeletonDataAsset' in tree and '_animationName' in tree:
                controls.append(tree)
    if len(skeletons)!=1 or len(atlases)!=1:
        raise VHError(f'{label or "Bundle"}: expected exactly one Spine skeleton and atlas')
    atlas=atlases[0]
    textures=[]
    for page in page_names(atlas):
        matches=images[page]
        if len(matches)!=1:
            raise VHError(f'Atlas texture {page!r}: expected one match, found {len(matches)}')
        texture=matches[0]
        textures.append(dict(raw=texture.get_image_data(),w=int(texture.m_Width),h=int(texture.m_Height),fmt=int(texture.m_TextureFormat)))
    control=controls[-1] if controls else {}
    scale,pos=transform_for(objects,(control.get('m_GameObject') or {}).get('m_PathID'))
    return skeletons[0].encode('utf-8','surrogateescape'),atlas,textures,dict(anim=control.get('_animationName') or None,loop=control.get('loop'),scale=scale,pos=pos,label=label)


def attachments(doc):
    result=set()
    skins=doc.get('skins') or []
    slots=skins.values() if isinstance(skins,dict) else (item.get('attachments') or {} for item in skins)
    for group in slots:
        for entries in group.values():
            for name, detail in entries.items():
                if detail.get('type','region') in {'region','mesh','linkedmesh'} and 'sequence' not in detail:
                    result.add(detail.get('path') or detail.get('name') or name)
    return result


def inspect_assets(resources, load, card, shader_name):
    """Validate atlas/texture relationships and animation references by quality group."""
    skeletons={}
    atlases=[]
    textures=set()
    shaders={}
    refs=defaultdict(set)
    problems=[]
    for quality,logical,path in resources:
        try:
            objects=list(load(path.read_bytes()).objects)
        except Exception as exc:
            problems.append(f'{logical}: cannot read bundle: {exc}')
            continue
        local_shaders={}
        for obj in objects:
            if obj.type.name=='Shader':
                local_shaders[obj.path_id]=(read_tree(obj) or {}).get('m_ParsedForm',{}).get('m_Name')
        for obj in objects:
            role=obj.type.name
            if role=='TextAsset':
                kind,parsed=classify_text(text_asset(obj.read()))
                if kind=='skeleton':
                    skeletons[quality]=parsed
                elif kind=='atlas':
                    atlases.append((quality,logical,parsed))
            elif role=='Texture2D':
                textures.add((quality,obj.read().m_Name))
            elif role=='Material':
                data=read_tree(obj) or {}
                name=data.get('m_Name')
                if name:
                    shaders[(quality,name)]=local_shaders.get((data.get('m_Shader') or {}).get('m_PathID'))
            elif role=='MonoBehaviour':
                data=read_tree(obj) or {}
                if 'skeletonDataAsset' in data:
                    refs[quality].update(data[k] for k in ('_animationName','animationName') if data.get(k))
    for quality,logical,atlas in atlases:
        for page in page_names(atlas):
            if (quality,page) not in textures:
                problems.append(f'{logical}: missing texture {page}.png')
            shader=shaders.get((quality,f'P{card}_{page}'))
            if shader and shader!=shader_name:
                problems.append(f'{logical}: texture {page} uses {shader}')
        if quality in skeletons:
            absent=attachments(skeletons[quality])-region_names(atlas)
            if absent:
                problems.append(f'{logical}: missing atlas regions: {", ".join(sorted(absent))}')
    for quality,doc in skeletons.items():
        absent=(refs[quality] | refs[''])-set(doc.get('animations') or {})
        if absent:
            problems.append(f'{quality}: animation references not found: {", ".join(sorted(absent))}')
    return problems


def find_installed_skeleton(game, logical_paths, card, loader):
    """Locate a unique skeleton across the card's quality groups, never arbitrary text."""
    matches = {}
    for logical in logical_paths:
        if logical.rsplit('/', 1)[-1] != f'P{card}JS':
            continue
        path = game.find_logical(logical)
        if path is None:
            continue
        for obj in loader(path.read_bytes()).objects:
            if obj.type.name != 'TextAsset':
                continue
            value = text_asset(obj.read())
            role, doc = classify_text(value)
            if role == 'skeleton':
                fingerprint = json.dumps(doc, sort_keys=True, ensure_ascii=True, separators=(',', ':'))
                matches[fingerprint] = value.encode('utf-8', 'surrogateescape')
    return next(iter(matches.values())) if len(matches) == 1 else None


def skeleton_matches(current, *candidates):
    """Compare JSON content, independent of whitespace or object key order."""
    try:
        doc = json.loads(current)
        return any(doc == json.loads(candidate) for candidate in candidates)
    except (ValueError, TypeError):
        return False
