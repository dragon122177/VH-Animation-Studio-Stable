"""Execute the actual GUI callbacks with fake controls; no Qt runtime/game needed."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from vh_engine.errors import VHError

@pytest.fixture
def handlers():
    path = Path(__file__).resolve().parents[1] / 'src/vh_engine/gui/app.py'
    from gui_source import gui_methods
    names = {'on_cut_video', '_sync_cut_native_mode'}
    nodes = [gui_methods()[name] for name in names]
    env = {'QMessageBox': Mock()}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), env)
    return env

def controls(native=True, donor=None, confirm=True, source='whisker.mp4'):
    def val(v): return SimpleNamespace(value=Mock(return_value=v))
    def check(v): return SimpleNamespace(isChecked=Mock(return_value=v))
    picker = val(donor)
    if donor is None: picker.value.side_effect = VHError('pick a donor first')
    picker.setEnabled = Mock()
    return SimpleNamespace(cv_src=SimpleNamespace(text=lambda: source), cv_native=check(native),
        cut_card=val(12345), cut_donor=picker, cv_frames=val(48), cv_cell=val(720),
        cv_dur=val(8), cv_size=val(4800), cv_scale=val(100), cv_offset_y=val(0), cv_mode=SimpleNamespace(currentData=lambda:'full'),
        cv_sharp=SimpleNamespace(currentData=lambda:False), cv_pop=check(False), cv_full_sd=check(True), cv_hd_format=SimpleNamespace(currentData=lambda:True), cv_sd_format=SimpleNamespace(currentData=lambda:True), cv_exact_reuse=check(True), cv_region_reuse=check(True), cv_reuse_preview=check(False), _matte_options=lambda:None, _sharp_options=lambda:False, _key_options=lambda:None, _motion_options=lambda:None, _confirm=Mock(return_value=confirm), run=Mock(),
        cut_force=Mock(), cut_borrow_btn=Mock(), cut_clone_btn=Mock())

@pytest.mark.parametrize('donor', [None, 12345, 99999])
def test_native_never_reads_donor(handlers, donor):
    s=controls(donor=donor)
    handlers['on_cut_video'](s)
    s.cut_donor.value.assert_not_called()
    s.run.assert_called_once()
    args, kw = s.run.call_args
    assert args[1:] == (12345, 'whisker.mp4')
    assert kw['donor'] is None and kw['replace_existing'] is True
    assert kw['lossless'] is True and kw['sd_lossless'] is True and kw['sd_scale'] == 1.0
    assert kw['size'] == 4800

def test_native_cancel(handlers):
    s=controls(confirm=False)
    handlers['on_cut_video'](s)
    s.run.assert_not_called(); s.cut_donor.value.assert_not_called()

def test_clone_mode_keeps_donor_validation(handlers):
    s=controls(native=False)
    with pytest.raises(VHError, match='pick a donor first'):
        handlers['on_cut_video'](s)
    s.run.assert_not_called()

def test_clone_mode_passes_donor(handlers):
    s=controls(native=False, donor=99999)
    handlers['on_cut_video'](s)
    _, kw=s.run.call_args
    assert kw['donor']==99999 and kw['replace_existing'] is False

def test_empty_source_does_not_run(handlers):
    s=controls(source='')
    handlers['on_cut_video'](s)
    handlers['QMessageBox'].information.assert_called_once()
    s.run.assert_not_called(); s.cut_donor.value.assert_not_called()

def test_donor_controls_toggle(handlers):
    s=controls()
    for native in (True,False):
        handlers['_sync_cut_native_mode'](s,native)
        for widget in (s.cut_donor,s.cut_force,s.cut_borrow_btn,s.cut_clone_btn):
            widget.setEnabled.assert_called_with(not native)

def test_native_keeps_custom_transition_and_esrgan_with_game_zoom(handlers):
    s=controls()
    s.cv_sharp.currentData=lambda:'esrgan'
    s._sharp_options=lambda:'esrgan'
    s.cv_pop.isChecked.return_value=True
    opts={'entrance':'slide_left','seconds':.8}
    s._motion_options=lambda:opts
    handlers['on_cut_video'](s)
    _,kw=s.run.call_args
    assert kw['sharp']=='esrgan' and kw['pop'] is True and kw['motion_options']==opts


def test_percentage_changes_only_game_size(handlers):
    s=controls()
    s.cv_scale.value.return_value=80
    handlers['on_cut_video'](s)
    _,kw=s.run.call_args
    assert kw['size']==3840 and kw['cell']==720 and kw['n']==48


def test_independent_format_dispatch(handlers):
    s=controls()
    s.cv_sd_format.currentData=lambda:False
    handlers['on_cut_video'](s)
    _,kw=s.run.call_args
    assert kw['lossless'] is True and kw['sd_lossless'] is False
    assert kw['sd_scale']==1.0


def test_vertical_framing_dispatch(handlers):
    s=controls()
    s.cv_offset_y.value.return_value=-19
    s.cv_scale.value.return_value=75
    s.cv_pop.isChecked.return_value=True
    handlers['on_cut_video'](s)
    _,kw=s.run.call_args
    assert kw['offset_y']==-19 and kw['size']==3600 and kw['pop'] is True
    assert kw['n']==48 and kw['cell']==720 and kw['duration']==8
