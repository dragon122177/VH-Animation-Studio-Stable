"""Private archive round-trip contracts with synthetic native resources."""
import hashlib
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile
import pytest

from vh_engine.core.context import Ctx
from vh_engine.core.crc import get_crc
from vh_engine.core.journal import Journal,Record
from vh_engine.errors import VHError
from vh_engine.ops import private_archive as P, mod_export as E
from vh_engine.history.native_restore import restore
from vh_engine.studio.services import backup_name

def sha(data):
    return hashlib.sha1(data).hexdigest()[:16]

@pytest.fixture
def state(tmp_path,monkeypatch):
    root=tmp_path/"game"
    root.mkdir()
    folder=tmp_path/"history"
    j=Journal(folder)
    ctx=Ctx(SimpleNamespace(root=root,group="test",abs=lambda rel:root/rel,
                               rel=lambda path:Path(path).resolve().relative_to(root).as_posix()),journal=j,check_running=False)
    monkeypatch.setattr(E,"_registered",lambda ctx:{14297})
    card=14297
    logical=f"Duel/Timeline/Duel/MonsterCutIn/tcg/P{card}/P{card}Timeline"
    h=get_crc(logical)
    rel=f"{h[:2]}/{h}"
    path=root/rel
    path.parent.mkdir()
    path.write_bytes(b"modified")
    media=b"source video"
    digest=hashlib.sha256(media).hexdigest()
    src=f"library/{card}/{digest}.mp4"
    r=Record("cutin.video",card,meta={"native_video":True,"group":"test","original_hashes":{logical:sha(b"original")},
            "sha":{rel:sha(b"modified")},"recipe":{"source":src,"sha256":digest,"settings":{"n":12}}})
    r.modified[rel]=backup_name(rel)
    backup=j.backup_path(r,rel)
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"original")
    (folder/src).parent.mkdir(parents=True)
    (folder/src).write_bytes(media)
    j.commit(r)
    return ctx,r,path,src,tmp_path

def test_round_trip_and_restore(state):
    ctx,r,path,src,out=state
    other=Record("unrelated",99)
    ctx.journal.commit(other)
    archive=P.export_private(ctx,[r.id],out,"Collection")
    assert archive.name=="Collection.vhmod.zip"
    with ZipFile(archive) as z:
        assert "private.json" in z.namelist() and src in z.namelist()
        assert "Installation.txt" not in z.namelist()
    assert P.import_private(ctx,archive)["already_registered"]==1
    restore(ctx,[r])
    assert path.read_bytes()==b"original"
    (ctx.journal.folder/src).unlink()
    result=P.import_private(ctx,archive)
    assert result["imported"]==1 and path.read_bytes()==b"modified"
    assert (ctx.journal.folder/src).read_bytes()==b"source video"
    recovered=ctx.journal.load()
    assert recovered[0]==other and recovered[1].id==r.id
    restore(ctx,[recovered[1]])
    assert path.read_bytes()==b"original"

def test_conflicting_game_bytes_no_writes(state):
    ctx,r,path,src,out=state
    archive=P.export_private(ctx,[r.id],out,"Pack")
    restore(ctx,[r])
    path.write_bytes(b"updated game resource")
    old=ctx.journal.file.read_bytes()
    with pytest.raises(VHError,match="confirmation required"):
        P.import_private(ctx,archive)
    assert path.read_bytes()==b"updated game resource" and ctx.journal.file.read_bytes()==old

def test_archive_missing_backup_blocked(state):
    ctx,r,path,src,out=state
    ctx.journal.backup_path(r,next(iter(r.modified))).unlink()
    with pytest.raises(VHError,match="backup missing"):
        P.export_private(ctx,[r.id],out,"Pack")
    assert not (out/"Pack.vhmod.zip").exists()

def test_public_archive_rejected(state):
    ctx,r,path,src,out=state
    archive=E.export_mod(ctx,[r.id],out,"Public")
    with pytest.raises(VHError,match="not a VH private archive"):
        P.import_private(ctx,archive)


def test_unknown_unregistered_explicit_discard(state):
    ctx,r,path,src,out=state
    archive=P.export_private(ctx,[r.id],out,"SFW")
    restore(ctx,[r])
    path.write_bytes(b"unknown test version")
    review=P.inspect_private(ctx,archive)
    assert review["rows"][0]["action"]=="replace_unregistered"
    with pytest.raises(VHError,match="confirmation required"):
        P.import_private(ctx,archive)
    result=P.import_private(ctx,archive,approval=review["token"])
    assert path.read_bytes()==b"modified"
    assert result["recovery"] is None
    assert not (ctx.journal.folder/"import-recovery").exists()
    assert not list(ctx.journal.folder.glob("vh-crash-tx-*"))
    assert ctx.journal.load()[0].id==r.id


def test_adopt_matching_unregistered_without_overwriting(state):
    ctx,r,path,src,out=state
    archive=P.export_private(ctx,[r.id],out,"Pack")
    ctx.journal._save([])
    assert P.inspect_private(ctx,archive)["rows"][0]["action"]=="adopt"
    result=P.import_private(ctx,archive)
    assert result["imported"]==1 and ctx.journal.load()[0].id==r.id


def test_registered_swap_and_swap_back(state):
    from copy import deepcopy
    ctx,r,path,src,out=state
    sfw=P.export_private(ctx,[r.id],out,"SFW")
    restore(ctx,[r])
    other=deepcopy(r)
    other.id="123456789abc"
    other.meta["sha"][next(iter(r.modified))]=sha(b"NSFW variant")
    other.meta["private_archive_name"]="NSFW"
    rel=next(iter(r.modified))
    backup=ctx.journal.backup_path(other,rel)
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"original")
    path.write_bytes(b"NSFW variant")
    ctx.journal.commit(other)
    # User explicitly saves the second edition before switching.
    from vh_engine.ops import mod_library as L
    previous=L.save(ctx,[other.id],"Second edition")
    review=P.inspect_private(ctx,sfw)
    assert review["rows"][0]["action"]=="replace_registered"
    assert review["rows"][0]["existing"]=="NSFW"
    result=P.import_private(ctx,sfw,approval=review["token"])
    assert result["replaced"]==1 and path.read_bytes()==b"modified"
    assert [x.id for x in ctx.journal.load()]==[r.id]
    assert result["previous_archives"]==[] and result["recovery"] is None
    assert not (ctx.journal.folder/"private-versions").exists()
    assert not (ctx.journal.folder/"import-recovery").exists()
    assert not list(ctx.journal.folder.glob("vh-crash-tx-*"))
    review=P.inspect_private(ctx,previous)
    P.import_private(ctx,previous,approval=review["token"])
    assert path.read_bytes()==b"NSFW variant"
    assert [x.id for x in ctx.journal.load()]==[other.id]


def test_approval_invalidated_if_live_bytes_change(state):
    ctx,r,path,src,out=state
    archive=P.export_private(ctx,[r.id],out,"Pack")
    restore(ctx,[r])
    path.write_bytes(b"first unknown")
    review=P.inspect_private(ctx,archive)
    path.write_bytes(b"second unknown")
    with pytest.raises(VHError,match="confirmation required"):
        P.import_private(ctx,archive,approval=review["token"])
    assert path.read_bytes()==b"second unknown" and ctx.journal.load()==[]


def test_local_library_round_trip(state):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    archive = L.save(ctx, [r.id], "Edition A")
    assert archive.parent == ctx.journal.folder / "mod-library"
    rows = L.entries(ctx.journal)
    assert len(rows) == 1 and rows[0]["valid"] and "P14297" in rows[0]["display"]
    restore(ctx, [r])
    P.import_private(ctx, rows[0]["path"])
    assert path.read_bytes() == b"modified"


def test_saved_variant_public_export_without_install(state):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    archive = L.save(ctx, [r.id], "Private edition")
    restore(ctx, [r])
    before = ctx.journal.file.read_bytes()
    public = L.export_saved(ctx, archive, out, "Public edition")
    assert path.read_bytes() == b"original"
    assert ctx.journal.file.read_bytes() == before
    with ZipFile(public) as z:
        rel = next(iter(r.modified))
        assert set(z.namelist()) == {"0000/"+rel, "Installation.txt"}
        assert z.read("0000/"+rel) == b"modified"
        assert b"Private edition" not in z.read("Installation.txt")


def test_library_metadata_and_live_status(state):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    archive = L.save(ctx, [r.id], "Edition")
    before = archive.read_bytes()
    L.edit(ctx, archive, "Alternative edition", "Alternative")
    assert archive.read_bytes() == before
    assert L.entries(ctx.journal)[0]["category"] == "Alternative"
    assert L.installed_status(ctx, archive)[0]["status"] == "Installed / registered"
    restore(ctx, [r])
    assert L.installed_status(ctx, archive)[0]["status"] == "Not active or incomplete"


def test_saved_export_corruption_blocks_public_zip(state):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    archive = L.save(ctx, [r.id], "Edition")
    with ZipFile(archive) as z:
        contents = {n: z.read(n) for n in z.namelist()}
    member = "current/"+next(iter(r.modified))
    contents[member] = b"tampered"
    with ZipFile(archive, "w") as z:
        for key, value in contents.items():
            z.writestr(key, value)
    with pytest.raises(VHError, match="checksum"):
        L.export_saved(ctx, archive, out, "Public")
    assert not (out/"Public.zip").exists()
    assert path.read_bytes() == b"modified"


def test_switch_discards_unsaved_edition(state):
    from copy import deepcopy
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    saved = L.save(ctx, [r.id], "Manual")
    restore(ctx,[r])
    other = deepcopy(r)
    other.id = "abcdef123456"
    rel = next(iter(r.modified))
    other.meta["sha"][rel] = sha(b"unsaved")
    backup = ctx.journal.backup_path(other,rel)
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"original")
    path.write_bytes(b"unsaved")
    ctx.journal.commit(other)
    review = P.inspect_private(ctx,saved)
    result = P.import_private(ctx,saved,approval=review["token"])
    assert path.read_bytes() == b"modified"
    assert result["previous_archives"] == [] and result["recovery"] is None
    assert len(L.entries(ctx.journal)) == 1
    assert not (ctx.journal.folder/"private-versions").exists()
    assert not (ctx.journal.folder/"import-recovery").exists()
    assert not list(ctx.journal.folder.glob("vh-crash-tx-*"))
    assert ctx.journal.backup_path(r,rel).read_bytes() == b"original"
    legacy = ctx.journal.folder/"private-versions"
    legacy.mkdir()
    (legacy/"old.vhmod.zip").write_bytes(saved.read_bytes())
    assert len(L.entries(ctx.journal)) == 1
    assert len(L.entries(ctx.journal,include_legacy=True)) == 2


@pytest.mark.parametrize("quality", ["HighEnd_HD", "SD"])
def test_saved_preview_reads_archive_without_writes(state, monkeypatch, quality):
    from vh_engine.ops import mod_library as L
    from vh_engine.ops.video import installed_preview
    ctx, r, path, src, out = state
    archive = L.save(ctx, [r.id], "Saved")
    restore(ctx, [r])
    before = {p.relative_to(out): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    def decoder(card, q, closure, read):
        assert card == r.card and q == quality
        assert read(next(iter(closure))) == b"modified"
        return {"note": "test"}
    monkeypatch.setattr(installed_preview, "sequence_from_reader", decoder)
    # A preview only needs the selected journal, not a game object.
    result = L.preview_saved(SimpleNamespace(journal=ctx.journal), archive, r.card, quality)
    assert result["source"] == "archive"
    assert {p.relative_to(out): p.read_bytes() for p in out.rglob("*") if p.is_file()} == before
    assert path.read_bytes() == b"original"


def test_saved_preview_refuses_corruption(state, monkeypatch):
    from vh_engine.ops import mod_library as L
    from vh_engine.ops.video import installed_preview
    ctx, r, path, src, out = state
    archive = L.save(ctx, [r.id], "Saved")
    with ZipFile(archive) as z:
        contents = {n: z.read(n) for n in z.namelist()}
    contents["current/"+next(iter(r.modified))] = b"tampered"
    with ZipFile(archive, "w") as z:
        for key, value in contents.items():
            z.writestr(key, value)
    def decoder(card, quality, closure, read):
        read(next(iter(closure)))
        pytest.fail("Corrupt bytes passed the reader")
    monkeypatch.setattr(installed_preview, "sequence_from_reader", decoder)
    with pytest.raises(VHError, match="checksum"):
        L.preview_saved(ctx, archive, r.card)
    assert path.read_bytes() == b"modified"
    with pytest.raises(VHError, match="Card is not"):
        L.preview_saved(ctx, archive, 99999)


def test_collection_metadata_duplicate_hint_and_manual_delete(state):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    a = L.save(ctx, [r.id], "First")
    b = L.save(ctx, [r.id], "Second")
    before = a.read_bytes()
    L.edit(ctx, a, "First edition", "SFW", "My collection")
    L.edit(ctx, a, "First renamed", "SFW")
    rows = L.entries(ctx.journal)
    assert rows[0]["collection"] == "My collection"
    assert rows[0]["size"] == len(before)
    assert all("Possible duplicate payload" in row["display"] for row in rows)
    assert a.read_bytes() == before
    token = L.delete_token(ctx.journal, a)
    ctx.dry_run = True
    assert L.delete_saved(ctx, a, token) is False and a.is_file()
    ctx.dry_run = False
    L.edit(ctx, a, "Changed", "SFW", "Other")
    with pytest.raises(VHError, match="changed"):
        L.delete_saved(ctx, a, token)
    token = L.delete_token(ctx.journal, a)
    journal_before = ctx.journal.file.read_bytes()
    assert L.delete_saved(ctx, a, token) is True
    assert not a.exists() and not L._sidecar(a).exists() and b.is_file()
    assert path.read_bytes() == b"modified"
    assert ctx.journal.file.read_bytes() == journal_before
    assert all(ctx.journal.backup_path(r, rel).read_bytes() == b"original" for rel in r.modified)
    assert not (ctx.journal.folder/"private-versions").exists()


def test_export_multiple_distinct_cards_and_reject_conflicting_editions(state, monkeypatch):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    a = L.save(ctx, [r.id], "Private first")
    duplicate = L.save(ctx, [r.id], "Private alternate")
    with pytest.raises(VHError, match="one variant per card"):
        L.export_selection(ctx, [a, duplicate], out, "Conflicting")
    assert not (out/"Conflicting.zip").exists()
    card = 22222
    logical = f"Duel/Timeline/Duel/MonsterCutIn/tcg/P{card}/P{card}Timeline"
    h = get_crc(logical)
    rel = f"{h[:2]}/{h}"
    other_path = ctx.game.abs(rel)
    other_path.parent.mkdir(exist_ok=True)
    other_path.write_bytes(b"second mod")
    other = Record("cutin.video", card, meta={"native_video":True,"group":"test",
        "original_hashes":{logical:sha(b"second original")}, "sha":{rel:sha(b"second mod")}})
    other.modified[rel] = backup_name(rel)
    backup = ctx.journal.backup_path(other,rel)
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"second original")
    ctx.journal.commit(other)
    monkeypatch.setattr(E, "_registered", lambda ctx: {r.card, card})
    b = L.save(ctx, [other.id], "Private second")
    restore(ctx, [r, other])
    journal_before = ctx.journal.file.read_bytes()
    public = L.export_selection(ctx, [a,b], out, "Public collection")
    with ZipFile(public) as z:
        first = next(iter(r.modified))
        assert set(z.namelist()) == {"0000/"+first, "0000/"+rel, "Installation.txt"}
        assert z.read("0000/"+first) == b"modified"
        assert z.read("0000/"+rel) == b"second mod"
        assert b"Private first" not in z.read("Installation.txt")
    assert path.read_bytes() == b"original"
    assert other_path.read_bytes() == b"second original"
    assert ctx.journal.file.read_bytes() == journal_before
    assert not list(out.glob(".vh-export-*"))


def test_quick_switch_between_saved_editions(state):
    from copy import deepcopy
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    a = L.save(ctx, [r.id], "Edition A")
    restore(ctx, [r])
    other = deepcopy(r)
    other.id = "123456789abc"
    rel = next(iter(r.modified))
    other.meta["sha"][rel] = sha(b"another edition")
    backup = ctx.journal.backup_path(other,rel)
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"original")
    path.write_bytes(b"another edition")
    ctx.journal.commit(other)
    b = L.save(ctx, [other.id], "Edition B")
    assert L.activate_saved(ctx, a)["replaced"] == 1
    assert path.read_bytes() == b"modified"
    assert L.activate_saved(ctx, b)["replaced"] == 1
    assert path.read_bytes() == b"another edition"
    assert L.activate_saved(ctx, b)["already_registered"] == 1
    assert len(L.entries(ctx.journal)) == 2
    assert not (ctx.journal.folder/"private-versions").exists()
    assert not (ctx.journal.folder/"import-recovery").exists()
    assert ctx.journal.backup_path(other, rel).read_bytes() == b"original"


def test_quick_switch_blocks_unknown_mod_and_respects_dry_run(state):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    a = L.save(ctx, [r.id], "Edition A")
    restore(ctx, [r])
    ctx.dry_run = True
    assert L.activate_saved(ctx, a)["dry_run"]
    assert path.read_bytes() == b"original"
    ctx.dry_run = False
    path.write_bytes(b"unknown external mod")
    with pytest.raises(VHError, match="Quick activation blocked"):
        L.activate_saved(ctx, a)
    assert path.read_bytes() == b"unknown external mod"
    assert ctx.journal.load() == []


def test_manual_category_on_save_and_exact_card_groups(state):
    from vh_engine.ops import mod_library as L
    ctx, r, path, src, out = state
    a = L.save(ctx, [r.id], "My first title", category="SFW", collection="Personal")
    b = L.save(ctx, [r.id], "NSFW words in title only")
    c = L.save(ctx, [r.id], "My other title", category="SFW")
    assert not L._sidecar(a).exists()
    rows = L.entries(ctx.journal)
    by_path = {row["path"]:row for row in rows}
    assert by_path[a]["category"] == "SFW"
    assert by_path[a]["collection"] == "Personal"
    assert by_path[b]["category"] == "Unclassified"
    assert by_path[c]["category"] == "SFW"
    before = a.read_bytes()
    L.edit(ctx, a, "Renamed completely", "Alternative")
    groups = L.card_groups(L.entries(ctx.journal))
    assert len(groups) == 1 and groups[0]["id"] == r.card
    assert {row["title"] for row in groups[0]["editions"]} == {"Renamed completely", "NSFW words in title only", "My other title"}
    assert {row["category"] for row in groups[0]["editions"]} == {"Alternative", "SFW", "Unclassified"}
    assert next(row for row in groups[0]["editions"] if row["path"] == a)["collection"] == "Personal"
    assert a.read_bytes() == before
    with pytest.raises(VHError, match="metadata"):
        L.save(ctx, [r.id], "Invalid category", category="Guessed")
    assert not (L.destination(ctx.journal)/"Invalid category.vhmod.zip").exists()


def test_card_groups_do_not_match_titles_or_invent_editions():
    from vh_engine.ops import mod_library as L
    rows = [
        {"valid":True,"title":"Same title","category":"NSFW","cards":[{"id":1,"label":"Name"}]},
        {"valid":True,"title":"Same title","category":"SFW","cards":[{"id":2,"label":"Name"}]},
        {"valid":True,"title":"Different title","category":"SFW","cards":[{"id":1,"label":"Renamed"}]},
        {"valid":False,"title":"Unreadable"},
    ]
    groups = L.card_groups(rows)
    assert [group["id"] for group in groups] == [1,2]
    assert groups[0]["editions"] == [rows[0],rows[2]]
    assert groups[1]["editions"] == [rows[1]]
