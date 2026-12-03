import json
import pytest
from vh_engine.installation.cardmap import public_index, resolve, read_index
from vh_engine.installation.cardmap_import import import_file
from vh_engine.ops import spine


def card(pc=12345678, cid=12345, name='Example'):
    return {'id':pc, 'name':name, 'misc_info':[{'konami_id':cid}]}


def test_index_conflicts():
    assert public_index({'data':[card(), card(cid=12346), card(42, 88)]}) == {42:(88,'Example')}


def test_import_minimal_and_fail_safe(tmp_path):
    src=tmp_path/'public.json'; dest=tmp_path/'cache.json'
    src.write_text(json.dumps({'data':[dict(card(),desc='not needed',card_images=[{}])]}))
    assert import_file(src,dest)==1
    assert read_index(dest)=={12345678:(12345,'Example')}
    before=dest.read_bytes(); src.write_text('{}')
    with pytest.raises(ValueError): import_file(src,dest)
    assert dest.read_bytes()==before


def test_resolve():
    names={12345:'Localized', 77:'Other'}; index={12345678:(12345,'Example')}
    assert resolve('P12345.zip',{},index,names)==(12345,'Localized')
    assert resolve('12345678.zip',{},index,names)==(12345,'Localized')
    assert resolve('P12345.zip',{'P12345.zip':77},index,names)==(77,'Other')
    assert resolve('12345.zip',{},index,names) is None
    assert resolve('P999.zip',{},index,names) is None


def test_scan_from_game_and_optional_db(tmp_path,monkeypatch):
    class DB:
        def __init__(self,game): self.names={12345:'Local',77:'Other'}
        def load(self): return self
    monkeypatch.setattr(spine,'CardDB',DB)
    monkeypatch.setattr(spine,'load_passcodes',lambda:{12345678:(12345,'Remote')})
    for f in ('12345678.zip','P77.bundle','P999.zip','P12345.png'):
        (tmp_path/f).write_bytes(b'fixture')
    assert [(row[1],row[2]) for row in spine.scan(tmp_path,object())]==[(77,'Other'),(12345,'Local')]


def test_no_public_database(tmp_path,monkeypatch):
    monkeypatch.setattr(spine,'load_passcodes',lambda:{})
    (tmp_path/'P77.zip').write_bytes(b'fixture')
    (tmp_path/'whatever.zip').write_bytes(b'fixture')
    (tmp_path/'cards.json').write_text('{"whatever.zip": 88}')
    assert [row[1] for row in spine.scan(tmp_path)]==[77,88]
