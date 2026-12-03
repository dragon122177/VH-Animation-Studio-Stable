import io
import json
import zipfile
from types import SimpleNamespace as NS
from pathlib import Path
import pytest
from PIL import Image
from vh_engine.errors import VHError
from vh_engine.ops import spine as S


def assets():
    png = io.BytesIO()
    Image.new('RGBA', (2, 2), (100, 80, 60, 128)).save(png, format='PNG')
    return {'model.json': json.dumps({'skeleton': {'spine': '4.2', 'x': 0, 'y': 0, 'width': 2, 'height': 2}, 'animations': {'idle': {}, 'attack': {}}}).encode(),
            'model.atlas': b'page.png\npma: false\nregion\n', 'page.png': png.getvalue()}


def test_folder_and_nested_zip_agree(tmp_path):
    folder = tmp_path / 'export'; folder.mkdir()
    archive = tmp_path / 'export.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        for name, data in assets().items():
            (folder / name).write_bytes(data)
            z.writestr('nested/' + name, data)
    a, b = [S.Source.load(p, anim='attack', scale=1.5) for p in (folder, archive)]
    assert a.skel == b.skel and a.atlas == b.atlas and a.anim == b.anim == 'attack'
    assert a.scale == b.scale and a.pos == b.pos
    assert a.textures[0]['img'].tobytes() == b.textures[0]['img'].tobytes()


@pytest.mark.parametrize('scale',[0, -1, float('nan'), float('inf'), 'bad'])
def test_invalid_scale(tmp_path, scale):
    with pytest.raises(VHError, match='positive finite'):
        S.Source.load(tmp_path, scale=scale)


def test_oversized_folder(tmp_path, monkeypatch):
    from vh_engine.spine import input as vh_spine_input
    monkeypatch.setattr(vh_spine_input, 'MAX_FILE', 8)
    (tmp_path / 'large.png').write_bytes(b'x'*9)
    with pytest.raises(VHError, match='oversized'):
        S.Source.load(tmp_path)


def test_duplicate_zip_names(tmp_path):
    archive = tmp_path / 'bad.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('a.json', b'{}'); z.writestr('A.json', b'{}')
    with pytest.raises(VHError, match='Duplicate'):
        S.Source.load(archive)


def test_missing_source(tmp_path):
    with pytest.raises(VHError, match='Cannot read'):
        S.Source.load(tmp_path / 'not_found')


def test_ambiguous_card(monkeypatch):
    monkeypatch.setattr(S, 'scan', lambda *_: [('a', 42, 'A', Path('a')), ('b', 42, 'B', Path('b'))])
    with pytest.raises(VHError, match='found 2'):
        S.by_card('folder', 42)


def test_batch_never_overwrites_ambiguous_or_foreign(monkeypatch):
    from vh_engine.core import gate
    rows = [('a',1,'A',Path('a')),('b',1,'B',Path('b')),('c',2,'C',Path('c')),('d',3,'D',Path('d')),('e',4,'E',Path('e'))]
    monkeypatch.setattr(S,'scan',lambda *_:rows)
    monkeypatch.setattr(gate,'CutinGate',lambda _:NS(mrks=lambda:{2,3}))
    monkeypatch.setattr(S.C,'_ours',lambda _,target:[NS(op='cutin.video')] if target==2 else [])
    monkeypatch.setattr(S,'is_old_port',lambda *_:False)
    calls=[]
    def port(ctx,target,source,force=False):
        calls.append((target,force))
        if target==3: raise VHError('Native resource requires explicit replacement')
        return object()
    monkeypatch.setattr(S,'port',port)
    result=S.port_all(NS(game=object()),'folder',force=True)
    assert calls==[(3,False),(4,False)]
    assert result['ported']==[4] and [r[0] for r in result['skipped']]==[1,1,2,3]


def test_repair_requires_force_and_preserves_other_record(monkeypatch):
    ctx=NS(game=object())
    monkeypatch.setattr(S.C,'_ours',lambda *_:[NS(op=S.OP)])
    monkeypatch.setattr(S,'validate',lambda *_:['bad atlas'])
    marker=object(); monkeypatch.setattr(S,'_rebuild',lambda *_:marker)
    with pytest.raises(VHError,match='explicit force'):
        S._batch_action(ctx,7,'folder',False,{7})
    assert S._batch_action(ctx,7,'folder',True,{7}) is marker
    with pytest.raises(VHError,match='synchronize'):
        S._batch_action(ctx,7,'folder',True,set())
