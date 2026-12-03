import json
from dataclasses import asdict
import pytest
from vh_engine.core.journal import HistoryCodec, Journal, Record
from vh_engine.errors import VHError


def test_legacy_wire_roundtrip(tmp_path):
    old = dict(op='cutin.mdpro3', card=42, id='legacy', time=123.5,
               created=['ab/abcdef'], modified={'cd/cdef01':'backup.bak'},
               catalog={'item':{'new':['dependency'], 'prev':None}},
               cutin_mrks=[42], runfx_added=[{'effectPath':'test'}],
               runfx_removed=[], meta={'source':'animation.mp4'})
    j = Journal(tmp_path)
    j.file.write_text(json.dumps([old]))
    rec, = j.load()
    assert asdict(rec) == dict(old, op='cutin.spine')
    assert j.backup_path(rec, 'cd/cdef01') == j.backups/'legacy'/'backup.bak'
    j.update([rec])
    assert json.loads(j.file.read_text()) == [dict(old, op='cutin.spine')]
    assert j.load() == [rec]


@pytest.mark.parametrize('invalid', [{'time':float('nan')}, {'card':True}, {'op':''}, {'modified':{'x':'../bad'}}])
def test_invalid_update_preserves_bytes(tmp_path, invalid):
    j=Journal(tmp_path); rec=Record('custom',42,id='existing'); j.commit(rec)
    before=j.file.read_bytes()
    with pytest.raises(VHError): j.update([Record(**dict(asdict(rec), **invalid))])
    assert j.file.read_bytes()==before


@pytest.mark.parametrize('mode',['duplicate','missing-id','missing-time'])
def test_invalid_disk_identity_not_recreated(tmp_path,mode):
    j=Journal(tmp_path); row=asdict(Record('custom',1,id='stable'))
    if mode=='duplicate': rows=[row,row]
    else:
        row.pop('id' if mode=='missing-id' else 'time'); rows=[row]
    j.file.write_text(json.dumps(rows)); before=j.file.read_bytes()
    with pytest.raises(VHError): j.load()
    assert j.file.read_bytes()==before


def test_duplicate_update_rejected(tmp_path):
    j=Journal(tmp_path); rec=Record('custom',1); j.commit(rec); before=j.file.read_bytes()
    with pytest.raises(VHError): j.update([rec,rec])
    assert j.file.read_bytes()==before


def test_mutable_defaults_are_independent():
    a,b=Record('custom',1),Record('custom',1)
    a.created.append('x'); a.meta['a']=True
    assert b.created==[] and b.meta=={} and a.id!=b.id
    assert HistoryCodec.decode(HistoryCodec.encode([a,b]))==[a,b]
