"""Collection export regression tests with synthetic installed resources."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from vh_engine.core.crc import get_crc
from vh_engine.core.context import Ctx
from vh_engine.core.journal import Journal, Record
from vh_engine.errors import VHError
from vh_engine.ops import mod_export as E


def digest(data):
    return hashlib.sha1(data).hexdigest()[:16]


@pytest.fixture
def local(tmp_path, monkeypatch):
    root = tmp_path/'LocalData'/'private-profile'/'0000'
    root.mkdir(parents=True)
    game = SimpleNamespace(root=root, group='private-profile', abs=lambda rel: root/rel)
    journal = Journal(tmp_path/'private-journal')
    ctx = Ctx(game, journal=journal, check_running=False)
    out = tmp_path/'exports';out.mkdir()
    live = {22959, 12345}
    monkeypatch.setattr(E,'_registered',lambda _:live)
    records=[]
    for card in sorted(live):
        rec=Record('cutin.video',card,meta={'native_video':True,'group':game.group,
            'original_hashes':{},'sha':{},'recipe':{'source':'private-source.mp4'}})
        for suffix in ('HighEnd_HD/P%dJS'%card,'P%dTimeline'%card):
            lp=f'Duel/Timeline/Duel/MonsterCutIn/tcg/P{card}/{suffix}'
            h=get_crc(lp);rel=f'{h[:2]}/{h}';p=root/rel;p.parent.mkdir(exist_ok=True)
            data=f'new {lp}'.encode();p.write_bytes(data)
            rec.modified[rel]='private-backup';rec.meta['original_hashes'][lp]=digest(b'old '+lp.encode());rec.meta['sha'][rel]=digest(data)
        journal.commit(rec);records.append(rec)
    return ctx,out,records,live


def test_export_two_cards_copy_ready(local):
    ctx,out,recs,_=local
    before=ctx.journal.file.read_bytes()
    dst=E.export_mod(ctx,[r.id for r in recs],out,'Blitzclique Collection', {22959:'Whisker'})
    with ZipFile(dst) as z:
        paths={f'0000/{rel}' for r in recs for rel in r.modified}
        assert set(z.namelist())==paths|{'manifest.json','Installation.txt'}
        m=json.loads(z.read('manifest.json'))
        assert len(m['animations'])==2
        for f in m['files']:
            data=z.read(f['path']);assert hashlib.sha256(data).hexdigest()==f['sha256']
            assert data==(ctx.game.root/f['path'].removeprefix('0000/')).read_bytes()
        assert 'private-profile' not in z.read('manifest.json').decode()
        assert 'private-source' not in z.read('manifest.json').decode()
        assert z.testzip() is None
    assert ctx.journal.file.read_bytes()==before


def test_subset(local):
    ctx,out,recs,_=local
    dst=E.export_mod(ctx,[recs[1].id],out,'Whisker')
    with ZipFile(dst) as z:
        assert len(json.loads(z.read('manifest.json'))['animations'])==1
        assert {n for n in z.namelist() if n.startswith('0000/')}=={'0000/'+r for r in recs[1].modified}


def test_stale_cleans_partial_zip(local):
    ctx,out,recs,_=local
    (ctx.game.root/next(iter(recs[1].modified))).write_bytes(b'updated')
    with pytest.raises(VHError,match='changed since'):
        E.export_mod(ctx,[r.id for r in recs],out,'Pack')
    assert list(out.iterdir())==[]


def test_missing_registration(local):
    ctx,out,recs,live=local;live.clear()
    with pytest.raises(VHError,match='registration missing'):
        E.export_mod(ctx,[recs[0].id],out,'Pack')


def test_no_selection(local):
    ctx,out,*_=local
    with pytest.raises(VHError,match='at least one'):
        E.export_mod(ctx,[],out,'Pack')


def test_preserves_existing_zip(local):
    ctx,out,recs,_=local
    p=out/'Pack.zip';p.write_bytes(b'existing')
    with pytest.raises(VHError,match='already exists'):
        E.export_mod(ctx,[recs[0].id],out,'Pack')
    assert p.read_bytes()==b'existing'


def test_shared_resource_blocked(local):
    ctx,out,recs,_=local
    ctx.journal.commit(Record('other',999,modified={next(iter(recs[0].modified)):'backup'}))
    with pytest.raises(VHError,match='shared'):
        E.export_mod(ctx,[recs[0].id],out,'Pack')


def test_traversal_blocked(local):
    ctx,out,recs,_=local
    recs[0].modified['../secret']='backup';ctx.journal.update(recs)
    with pytest.raises(VHError,match='incomplete'):
        E.export_mod(ctx,[recs[0].id],out,'Pack')


def test_dry_run_no_zip(local):
    ctx,out,recs,_=local;ctx.dry_run=True
    assert E.export_mod(ctx,[recs[0].id],out,'Pack') is None
    assert not list(out.iterdir())


def test_excludes_legacy_from_list(local):
    ctx,out,recs,_=local;ctx.journal.commit(Record('cutin.clone',444))
    assert [r.id for r in E.candidates(ctx.journal)]==[r.id for r in recs]


@pytest.mark.parametrize('name',['../escape','CON','', 'bad:name','NUL.zip'])
def test_invalid_name(name):
    with pytest.raises(VHError): E._name(name)


def test_public_export_without_manifest(local):
    ctx,out,recs,_=local
    ids=[r.id for r in recs]
    before=ctx.journal.file.read_bytes()
    dst=E.export_mod(ctx,ids,out,'VCVH Crusadia',{recs[0].card:'Avramax',recs[1].card:'Arboria'},
                     message='Thank you! ありがとう',include_manifest=False)
    assert dst.name=='VCVH Crusadia.zip'
    with ZipFile(dst) as z:
        assert set(z.namelist())=={'0000/'+p for r in recs for p in r.modified}|{'Installation.txt'}
        body=z.read('Installation.txt').decode('utf-8')
        assert body.startswith('VCVH Mods\nVCVH Crusadia\n')
        assert 'ANIMATIONS INCLUDED' in body and 'Avramax' in body and 'Arboria' in body
        assert 'Thank you! ありがとう' in body and E.DEFAULT_MESSAGE not in body
        assert E.PIXIV in body and 'manifest.json' not in body
        assert 'private-profile' not in body and 'private-source' not in body
        assert z.testzip() is None
    assert ctx.journal.file.read_bytes()==before


def test_public_export_default_message_selected_only(local):
    ctx,out,recs,_=local
    dst=E.export_mod(ctx,[recs[0].id],out,'Single',
                     {recs[0].card:'Selected',recs[1].card:'Not selected'},
                     include_manifest=False)
    with ZipFile(dst) as z:
        body=z.read('Installation.txt').decode('utf-8')
        assert 'Selected (ID:' in body and 'Not selected' not in body
        assert E.DEFAULT_MESSAGE in body and E.PIXIV in body


def test_manifest_disabled_still_verifies_resources(local):
    ctx,out,recs,_=local
    (ctx.game.root/next(iter(recs[0].modified))).write_bytes(b'stale')
    with pytest.raises(VHError,match='changed since'):
        E.export_mod(ctx,[recs[0].id],out,'Pack',include_manifest=False)
    assert not list(out.iterdir())


def test_custom_message_validation(local):
    ctx,out,recs,_=local
    with pytest.raises(VHError,match='10,000'):
        E.export_mod(ctx,[recs[0].id],out,'Pack',message='x'*10001)
    assert not list(out.iterdir())
