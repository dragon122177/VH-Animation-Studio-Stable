"""Duration planning for Unity Timeline objects without filesystem access."""
import math
import re
from vh_engine.errors import VHError


def animation_name(data, loader):
    """Identify a single native Spine animation without guessing among tracks."""
    env = loader(data)
    spine = []
    legacy = []
    for item in env.objects:
        if item.type.name != 'MonoBehaviour':
            continue
        try:
            tree = item.read_typetree()
        except Exception:
            continue
        clips = [c for c in tree.get('m_Clips') or () if isinstance(c, dict)]
        if tree.get('m_Name') == 'Spine Animation State Track':
            spine.extend(c.get('m_DisplayName') for c in clips)
        legacy.extend(c for c in clips if c.get('m_DisplayName') == 'animation')
    if spine:
        if len(spine) == 1 and isinstance(spine[0], str) and re.fullmatch(r'animation[0-9]*', spine[0]):
            return spine[0]
        raise VHError(f'Ambiguous or unsupported Spine animation track: {spine!r}')
    if legacy:
        return 'animation'
    raise VHError("the cut-in Timeline has no supported animation clip")


def extend(data, seconds, loader, name='animation'):
    seconds = float(seconds)
    if not math.isfinite(seconds) or seconds < 0:
        raise VHError('Invalid timeline duration')
    env = loader(data)
    changes = []
    found = False
    for item in env.objects:
        if item.type.name != 'MonoBehaviour':
            continue
        try:
            tree = item.read_typetree()
        except Exception:
            continue
        changed = False
        for clip in tree.get('m_Clips') or ():
            if not isinstance(clip, dict) or clip.get('m_DisplayName') != name or (name != 'animation' and tree.get('m_Name') != 'Spine Animation State Track'):
                continue
            found = True
            start = float(clip.get('m_Start', 0))
            length = float(clip.get('m_Duration', 0))
            if not math.isfinite(start) or not math.isfinite(length) or length < 0:
                raise VHError('Invalid original animation interval')
            required = max(length, seconds - start)
            if required > length:
                clip['m_Duration'] = required
                changed = True
        if 'm_FixedDuration' in tree and tree['m_FixedDuration'] < seconds:
            tree['m_FixedDuration'] = seconds
            changed = True
        if changed:
            changes.append((item, tree))
    if not found:
        raise VHError(f"the cut-in Timeline has no {name!r} clip to stretch")
    if not changes:
        return data
    for item, tree in changes:
        item.save_typetree(tree)
    return env.file.save(packer='lz4')
