from pathlib import Path
from types import SimpleNamespace
import json
import numpy as np
from PIL import Image
import pytest
from vh_engine.errors import VHError
from vh_engine.studio.views import available_ids, picker_directory, sound_choices, sound_usage_text
from vh_engine.spine.input import skeleton_metadata, premultiply_image


def test_picker_starts_in_existing_folder(tmp_path):
    p = tmp_path / 'my frames'; p.mkdir()
    assert picker_directory(str(p)) == str(p)
    assert picker_directory('"' + str(p/'frame.png') + '"') == str(p)
    assert picker_directory(str(p/'not-there'/'frame.png')) == ''
    assert picker_directory('') == ''


def test_sound_choices_filter_and_dedupe():
    rows=[(1,'','A','',True),(2,'','A','',True),(3,'','B','',False),(4,'','','',None)]
    assert sound_choices(rows,lambda s:s=='A') == ['A']
    assert available_ids({3:'game',1:'yours',2:'wiped'}) == [1,3]


def test_sound_users_escape_names_and_limit():
    rows=[(i,'','S','',True) for i in range(1,9)]
    rows.append(rows[0])
    result=sound_usage_text(rows,'S',SimpleNamespace(name=lambda i:'<card>'))
    assert '&lt;card&gt; (1)' in result and '<card>' not in result
    assert '(7)' not in result and '+2' in result
    assert sound_usage_text(rows,'missing') == ''


def test_skeleton_metadata():
    data=json.dumps({'skeleton':{'spine':'4.2.17'},'animations':{'idle':{},'attack':{}}}).encode()
    assert skeleton_metadata(data)==((4,2),('idle','attack'))
    assert skeleton_metadata(b'{"animations":{"idle":{}}}')==(None,('idle',))


@pytest.mark.parametrize('bad',[b'bad',b'[]',b'{"skeleton":"4.2"}',b'{"animations":[1]}'])
def test_invalid_skeleton(bad):
    with pytest.raises(VHError,match='Invalid Spine skeleton'):
        skeleton_metadata(bad)


def test_premultiply_all_channel_alpha_combinations():
    alpha, channel=np.indices((256,256),dtype=np.uint16)
    rgba=np.stack([channel,255-channel,channel,alpha],axis=-1)
    expected=rgba.copy();expected[:,:,:3]=(rgba[:,:,:3]*alpha[:,:,None]+127)//255
    result=premultiply_image(Image.fromarray(rgba.astype(np.uint8),'RGBA'))
    assert result.mode=='RGBA'
    assert np.array_equal(np.asarray(result),expected.astype(np.uint8))
