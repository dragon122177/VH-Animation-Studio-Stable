"""Synthetic tests for installed flipbook preview: page order, timing and PMA."""
import json
import pytest
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.formats.serialization import atlas_text,skeleton_text
from vh_engine.ops.video.installed_preview import parse_pages,frame_track,frame_image,decode_frames


def test_multipage_track_order():
    atlas="\n".join([atlas_text("P1.png",(2,1),[("frame_0",0,0,1,1),("frame_2",1,0,1,1)]),
                     atlas_text("P1_2.png",(1,1),[("frame_1",0,0,1,1)])])
    pages=parse_pages(atlas)
    doc=json.loads(skeleton_text(10,10,["frame_0","frame_1","frame_2"],2,False))
    names,times,motion=frame_track(doc)
    def load(page):
        image=Image.new("RGBA",pages[page]["size"],(0,0,255,255))
        if page=="P1.png":
            image.putpixel((0,0),(255,0,0,255))
            image.putpixel((1,0),(0,255,0,255))
        return image
    frames,size=decode_frames(pages,names,load)
    assert times==[0,1,2] and not motion and size==(1,1)
    assert [f.getpixel((0,0)) for f in frames]==[(255,0,0,255),(0,0,255,255),(0,255,0,255)]


def test_pma_restores_edge_color():
    image=Image.new("RGBA",(1,1),(64,32,16,128))
    r,g,b,a=frame_image(image,(0,0,1,1),True).getpixel((0,0))
    assert a==128 and abs(r-128)<=1 and abs(g-64)<=1 and abs(b-32)<=1


def test_bounds_and_nonflipbook_rejected():
    with pytest.raises(VHError):
        parse_pages("P1.png\nsize:1,1\npma:true\nframe_0\nbounds:0,0,2,1")
    with pytest.raises(VHError,match="not a supported"):
        frame_track({"animations":{"animation":{"bones":{}}}})


def test_missing_frame_rejected():
    pages=parse_pages(atlas_text("P1.png",(1,1),[("frame_0",0,0,1,1)]))
    with pytest.raises(VHError,match="missing atlas region"):
        decode_frames(pages,["frame_0","frame_1"],lambda _:None)


def test_installed_native_atlas_falls_back_to_spine():
    from vh_engine.ops.video.installed_preview import decode_installed
    atlas="P1.png\nsize:4,4\npma:false\nbody\nbounds:0,0,4,4\n"
    doc={"bones":[{"name":"root"}],"slots":[{"name":"body","bone":"root","attachment":"body"}],
         "skins":[{"name":"default","attachments":{"body":{"body":{"width":4,"height":4}}}}],
         "animations":{"animation":{"bones":{"root":{"translate":[{"x":0},{"time":1,"x":2}]}}}}}
    load=lambda _:Image.new("RGBA",(4,4),(200,80,30,255))
    with pytest.raises(VHError,match="Not a supported VH frame atlas"):
        decode_installed(atlas,doc,"animation",load)
    frames,times,size,motion,mode,note,pages=decode_installed(atlas,doc,"animation",load,allow_native=True)
    assert mode=="spine" and motion and len(frames)==len(times)>2
    assert "Approximate Spine preview" in note and pages==[]
    assert times[-1]==1 and any(f.getbbox() for f in frames)


def test_installed_unsupported_animation_shows_only_actual_pages():
    from vh_engine.ops.video.installed_preview import decode_installed
    atlas="\ufeffP1.png\nsize:4,4\npma:false\nnative_region\nbounds:0,0,4,4\n"
    frames,times,size,motion,mode,note,pages=decode_installed(
        atlas,None,"unknown",lambda _:Image.new("RGBA",(4,4),(40,60,80,255)),allow_native=True)
    assert mode=="atlas" and not motion and pages==["P1.png"]
    assert len(frames)==1 and times==[0] and size==(4,4)
    assert "Texture pages only" in note


def test_exact_flipbook_remains_preferred():
    from vh_engine.ops.video.installed_preview import decode_installed
    atlas="\ufeff"+atlas_text("P1.png",(2,1),[("frame_0",0,0,1,1),("frame_1",1,0,1,1)])
    doc=json.loads(skeleton_text(10,10,["frame_0","frame_1"],1,False))
    frames,times,size,motion,mode,note,pages=decode_installed(
        atlas,doc,"animation",lambda _:Image.new("RGBA",(2,1),(100,20,10,255)),allow_native=True)
    assert mode=="flipbook" and times==[0,1] and size==(1,1)
    assert len(frames)==2 and not motion and not pages


def test_installed_gui_uses_native_fallback():
    import ast
    from pathlib import Path
    source=Path(__file__).resolve().parents[1]/"src/vh_engine/gui/animation_workspace.py"
    node=next(n for n in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
              if isinstance(n,ast.FunctionDef) and n.name=="preview_installed_card")
    calls=[n for n in ast.walk(node) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=="run"]
    assert len(calls)==1
    assert any(k.arg=="allow_native" and isinstance(k.value,ast.Constant) and k.value.value is True for k in calls[0].keywords)


def test_native_isolation_dispatches_before_local_decode():
    from vh_engine.ops.video.installed_preview import decode_installed
    atlas="P1.png\nsize:4,4\nbody\nbounds:0,0,4,4\n"
    calls=[]
    def isolated(pages,doc,clip):
        calls.append((list(pages),clip))
        return "isolated result"
    def unsafe(_):
        pytest.fail("Native fallback must not decode in the main preview worker")
    assert decode_installed(atlas,{}, "animation",unsafe,allow_native=True,native_decode=isolated)=="isolated result"
    assert calls==[(["P1.png"],"animation")]


def test_native_crash_recovers_completed_pages(tmp_path,monkeypatch):
    from vh_engine.spine import native_preview as N
    from types import SimpleNamespace
    def crash(cmd,**kwargs):
        from pathlib import Path
        root=Path(cmd[-1])
        N._save(root/"page-0.png",Image.new("RGBA",(4,4),(1,2,3,255)))
        N._save(root/"page-1.png",Image.new("RGBA",(4,4),(4,5,6,255)))
        return SimpleNamespace(returncode=3221225477)
    monkeypatch.setattr(N.subprocess,"run",crash)
    pages={name:{} for name in ("P1.png","P1_2.png","P1_3.png")}
    frames,times,size,motion,mode,note,names=N.isolated(pages,{},"animation",lambda _:b"test")
    assert mode=="atlas" and not motion and len(frames)==2
    assert names==["P1.png","P1_2.png"] and times==[0,1]
    assert "0xc0000005" in note and "2/3 pages" in note


def test_native_crash_without_checkpoint_is_clear(tmp_path):
    from vh_engine.spine.native_preview import _result
    with pytest.raises(VHError,match="No atlas pages could be safely decoded"):
        _result(tmp_path,["P1.png"],3221225477)


def test_native_recovery_skips_crashed_page_and_continues(tmp_path,monkeypatch):
    from vh_engine.spine import native_preview as N
    from types import SimpleNamespace
    from pathlib import Path
    calls=[]
    def worker(cmd,**kwargs):
        root=Path(cmd[-1])
        if "--page" not in cmd:
            calls.append("initial")
            N._save(root/"page-0.png",Image.new("RGBA",(4,4),(1,2,3,255)))
            (root/"phase.txt").write_text("page:1",encoding="utf-8")
            return SimpleNamespace(returncode=3221225477)
        index=int(cmd[cmd.index("--page")+1])
        calls.append(index)
        assert index==2
        N._save(root/"page-2.png",Image.new("RGBA",(4,4),(4,5,6,255)))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(N.subprocess,"run",worker)
    pages={name:{} for name in ("P1.png","P1_2.png","P1_3.png")}
    frames,times,size,motion,mode,note,names=N.isolated(pages,{},"animation",lambda _:b"test")
    assert calls==["initial",2]
    assert mode=="atlas" and not motion and names==["P1.png","P1_3.png"]
    assert "Skipped interrupted page P1_2.png" in note
    assert "Recovered P1_3.png" in note


def test_native_recovery_continues_after_second_worker_crash(tmp_path,monkeypatch):
    from vh_engine.spine import native_preview as N
    from types import SimpleNamespace
    from pathlib import Path
    calls=[]
    def worker(cmd,**kwargs):
        root=Path(cmd[-1])
        if "--page" not in cmd:
            (root/"phase.txt").write_text("page:0",encoding="utf-8")
            return SimpleNamespace(returncode=3221225477)
        i=int(cmd[cmd.index("--page")+1])
        calls.append(i)
        if i==1:
            return SimpleNamespace(returncode=3221225477)
        N._save(root/f"page-{i}.png",Image.new("RGBA",(4,4),(1,2,3,255)))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(N.subprocess,"run",worker)
    pages={name:{} for name in ("P1.png","P1_2.png","P1_3.png")}
    frames,times,size,motion,mode,note,names=N.isolated(pages,{},"animation",lambda _:b"test")
    assert calls==[1,2] and names==["P1_3.png"] and mode=="atlas"
    assert "P1_2.png unavailable" in note and "1/3 pages" in note


def test_native_render_crash_retains_pages_without_redecode(tmp_path,monkeypatch):
    from vh_engine.spine import native_preview as N
    from types import SimpleNamespace
    from pathlib import Path
    calls=[]
    def worker(cmd,**kwargs):
        calls.append(cmd)
        root=Path(cmd[-1])
        N._save(root/"page-0.png",Image.new("RGBA",(4,4),(1,2,3,255)))
        (root/"phase.txt").write_text("render",encoding="utf-8")
        return SimpleNamespace(returncode=3221225477)
    monkeypatch.setattr(N.subprocess,"run",worker)
    frames,times,size,motion,mode,note,names=N.isolated({"P1.png":{}},{},"animation",lambda _:b"test")
    assert len(calls)==1 and mode=="atlas"
    assert "Interrupted during Spine pose reconstruction" in note
