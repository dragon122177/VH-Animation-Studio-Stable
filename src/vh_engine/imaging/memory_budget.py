"""Conservative early guard; no automatic quality reduction."""
import os
from vh_engine.errors import VHError
from vh_engine.progress import step

GIB=1024**3


def available():
    try:
        if os.name=="nt":
            import ctypes
            class Status(ctypes.Structure):
                _fields_=[("length",ctypes.c_ulong),("load",ctypes.c_ulong)]+[(name,ctypes.c_ulonglong) for name in
                    ("total_phys","avail_phys","total_page","avail_page","total_virtual","avail_virtual","avail_extended")]
            status=Status()
            status.length=ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.avail_phys)
        elif os.path.isfile("/proc/meminfo"):
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1])*1024
    except (OSError,ValueError,AttributeError):
        pass
    return None


def check(bytes_needed,label="Animation",free=None):
    needed=int(bytes_needed)
    if free is None:
        free=available()
    # Allow room for the OS and model/codec allocations; fixed cap also applies
    # where free RAM cannot be measured. This is an estimate, not reservation.
    limit=min(24*GIB,int(free*.65)) if free is not None else 12*GIB
    if needed>limit:
        raise VHError(f"{label} estimated working memory {needed/GIB:.2f} GiB exceeds safe budget {limit/GIB:.2f} GiB. Close other apps or choose fewer frames/lower resolution. VH has not changed your quality settings.")
    return needed


def decoded_budget(total,count):
    check(total+count*1024,"Source decoding")


def render_budget(raw,cell):
    source=sum(f.nbytes for f in raw if f is not None)
    side=max(max(f.shape[:2]) for f in raw if f is not None)
    output=max(side,int(cell or 0))
    # Conservative square envelope covers shared matte crops and temporary copies.
    estimate=source+len(raw)*output*output*4*3+512*1024**2
    check(estimate,"Animation render")
    step("Estimated render working memory: %.2f GiB (not including all AI model allocations)",estimate/GIB)
    return estimate
