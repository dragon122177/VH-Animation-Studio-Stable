import json
import pytest
from PIL import Image
from vh_engine.imaging import framing as F
from vh_engine.formats.serialization import skeleton_text
from vh_engine.imaging import region_reuse as R


def test_zoom_and_offset_share_exported_keys():
    doc=json.loads(skeleton_text(2750,1948,["a","b"],4.8,True,offset_y=-10))
    bones=doc["animations"]["animation"]["bones"]
    assert [k["x"] for k in bones["root"]["scale"]]==[.7,.95,1.1]
    assert doc["bones"][1]["y"]==-194.8
    assert F.pose(2750,1948,4.8,True,-10,0)==(.7,-194.8-46.41)
    scale,y=F.pose(2750,1948,4.8,True,-10,4.8)
    assert scale==pytest.approx(1.1) and y==pytest.approx(-194.8+33.75)
    assert F.pose(2750,1948,4.8,False,0,2)==(1,0)
    with pytest.raises(ValueError):
        skeleton_text(100,100,["a","b"],1,True,offset_y=51)


def test_fit_checks_full_timeline_and_keeps_source():
    stats=[dict(width=100,height=100,bbox=(0,0,100,100))]*4
    vp=(4800,2700,0)
    assert F.clipped_frames(stats,2750,2.3,True,0,vp)
    percent=F.fit_percent(stats,2750,2.3,True,0,vp,100)
    assert percent is not None and percent<100
    assert not F.clipped_frames(stats,round(2750*percent/100),2.3,True,0,vp,.05)
    image=Image.new("RGBA",(100,100),(100,20,30,255))
    before=image.tobytes()
    out=F.render(image,stats[0],2750,2.3,True,0,2.3,vp)
    assert out.size==(460,259) and image.tobytes()==before
    assert F.clipped_frames([dict(width=100,height=100,bbox=None)]*2,2750,2.3,True,0,vp)==[]


def test_regional_offset_is_native_setup_translation():
    plan=dict(frame_size=(100,100),tracks=[[0,0]],rects=[(0,0,100,100)])
    doc=json.loads(R.skeleton(plan,2750,2.3,True,"animation",offset_y=-10))
    assert doc["bones"][1]["y"]==-275
    assert doc["animations"]["animation"]["bones"]["root"]["scale"][-1]["x"]==1.1


def test_preview_controls_keep_cleanup_when_switching_enhancement(qt_app):
    from PySide6.QtWidgets import QComboBox,QSpinBox,QDoubleSpinBox,QCheckBox
    from types import SimpleNamespace
    from vh_engine.gui.preview_controls import PreviewControls,FIELDS
    workspace=SimpleNamespace(cv_key_color=[240,241,242],cv_key_seeds=[["protect",.4,.5]])
    combos={"cv_mode":[("Chroma","white"),("AI","matte")],
            "cv_sharp":[("Original",False),("Anime","animevideo")],
            "cv_matte_model":[("ISNet","isnet-anime")],"cv_matte_edge":[("Off","off")],
            "cv_hd_format":[("RGBA",True)],"cv_sd_format":[("RGBA",True)]}
    checks={"cv_enclosed","cv_matte_temporal","cv_matte_framing","cv_pop","cv_reuse_preview",
            "cv_full_sd","cv_exact_reuse","cv_region_reuse"}
    for _,fields in FIELDS:
        for name,_ in fields:
            if name in combos:
                control=QComboBox()
                for label,data in combos[name]:
                    control.addItem(label,data)
            elif name in checks:
                control=QCheckBox()
            else:
                control=QDoubleSpinBox() if name=="cv_dur" else QSpinBox()
                control.setRange(0,4096)
                control.setValue(20)
            setattr(workspace,name,control)
    workspace.cv_sharp_strength.setValue(100)
    panel=PreviewControls(workspace,"test.mp4")
    before=panel.recipe({"source":"test.mp4"})
    panel.fields["cv_sharp"].setCurrentIndex(1)
    after=panel.recipe({"source":"test.mp4"})
    assert after["sharp"]=="animevideo"
    assert before["key_options"]==after["key_options"]
    assert workspace.cv_sharp.currentData() is False
    assert workspace.cv_key_seeds==[["protect",.4,.5]]
    panel.restore(panel.initial)
    assert panel.recipe({"source":"test.mp4"})==before
    panel.close()
    panel.deleteLater()
    for _,fields in FIELDS:
        for name,_ in fields:
            getattr(workspace,name).deleteLater()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qt_app.processEvents()


def test_preview_approval_guards_dirty_or_unrendered_settings(qt_app):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from PySide6.QtCore import QProcess
    from vh_engine.gui.video_preview import PreviewDialog
    state={"values":{"cv_sharp":0}}
    d=SimpleNamespace(frames=[1],process=SimpleNamespace(state=lambda:QProcess.NotRunning),
        approved_state=state,edit_controls=SimpleNamespace(snapshot=lambda:{"values":{"cv_sharp":1}}),
        accept=Mock(),timer=Mock(),framing_size=SimpleNamespace(value=lambda:100),
        framing_y=SimpleNamespace(value=lambda:0))
    PreviewDialog.approve(d,build=True)
    d.accept.assert_not_called()
    d.edit_controls.snapshot=lambda:state
    PreviewDialog.approve(d,build=True)
    assert d.build_requested and d.settings_result==state and d.framing_result==(100,0)
    d.accept.assert_called_once()
