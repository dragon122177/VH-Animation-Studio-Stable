"""Allow mocked bundle tests without UnityPy. Never substitute this in production."""
import sys
from types import SimpleNamespace, ModuleType

# Allow running these tests without UnityPy; actual bundle codecs are intentionally mocked.
try:
    import UnityPy
except ImportError:
    UnityPy = ModuleType('UnityPy')
    UnityPy.load = lambda _: None
    enums = ModuleType('UnityPy.enums')
    enums.TextureFormat = SimpleNamespace(BC7=1, RGBA32=2)
    sys.modules['UnityPy'] = UnityPy
    sys.modules['UnityPy.enums'] = enums

