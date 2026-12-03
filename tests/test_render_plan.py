from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
from PIL import Image
import pytest
from vh_engine.imaging.render_plan import scaled_atlas, stage_resources, save_preview
from vh_engine.core.crc import get_crc
from vh_engine.errors import VHError


def test_actual_atlas_dimensions():
    with Image.new('RGBA', (19, 23)) as image:
        with scaled_atlas(image, [('f', 10, 12, 9, 11)], .5) as (out, regions):
            assert out.size == (8, 8)
            _, x, y, w, h = regions[0]
            assert (x+w, y+h) == out.size
        with scaled_atlas(image, [], 1) as (out, _):
            assert out is image
        assert image.size == (19, 23)

@pytest.mark.parametrize('factor',[0,-1,1.2,float('nan')])
def test_invalid_scale(factor):
    with Image.new('RGBA',(8,8)) as image:
        with pytest.raises(VHError):
            with scaled_atlas(image,[],factor): pass


def test_stage_preflight(tmp_path):
    first=tmp_path/'one'; first.write_bytes(b'one')
    tx=NS(game=NS(find=lambda h:first if h==get_crc('one') else None),put_existing=Mock(),_observe=Mock())
    convert=Mock(return_value=b'new')
    with pytest.raises(VHError,match='Missing resource'):
        stage_resources(tx,[('one',convert),('two',convert)],checksum=lambda d:d)
    convert.assert_not_called(); tx.put_existing.assert_not_called()
    with pytest.raises(VHError,match='changed'):
        stage_resources(tx,[('one',convert)],expected={'one':b'old'},checksum=lambda d:d)
    tx.put_existing.assert_not_called()
    stage_resources(tx,[('one',convert)],expected={'one':b'one'},checksum=lambda d:d)
    tx.put_existing.assert_called_once_with(first,b'new')


def test_preview(tmp_path):
    with Image.new('RGBA',(8,8)) as sheet:
        save_preview(sheet,tmp_path/'preview',premultiplied=True,composite=lambda s,p:s.convert('RGB'))
        assert (tmp_path/'preview/sheet.png').is_file()
        assert (tmp_path/'preview/preview_dark.png').is_file()


def test_sound_selection():
    from vh_engine.studio.studio_actions import sound_selection
    kw=dict(available=lambda name:name=='B', why_missing=lambda name:f'{name} unavailable')
    assert sound_selection(['A','B','B'], custom=True,has_effect=True,**kw)[:2]==('B','ok')
    assert sound_selection([],custom=False,has_effect=False,**kw)[:2]==('','neutral')
    assert 'assign' in sound_selection(['A'],custom=True,has_effect=True,**kw)[2]
