"""Create linear atlas playback curves for a finite number of frames."""
from copy import deepcopy
from operator import index
from vh_engine.errors import VHError


def frame_curve(n, cols, rows):
    try:
        if any(isinstance(v, bool) for v in (n, cols, rows)):
            raise TypeError
        count, width, height = map(index, (n, cols, rows))
        capacity = width * height
        if width < 1 or height < 1 or not 1 <= count <= capacity:
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise VHError('Invalid frame grid: frames must fit into positive integer dimensions') from exc
    end = 1.0 if capacity == 1 else (count - 0.5) / capacity
    keys = [dict(time=t, value=v, inSlope=end, outSlope=end, weightedMode=0,
                 inWeight=0.333, outWeight=0.333) for t, v in ((0., 0.), (1., end))]
    curve = dict(m_Curve=keys, m_PreInfinity=2, m_PostInfinity=2, m_RotationOrder=4)
    return dict(minMaxState=1, scalar=1., minScalar=1., maxCurve=curve, minCurve=deepcopy(curve))
