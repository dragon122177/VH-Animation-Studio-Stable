import ast
import json
import logging
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from vh_engine.studio.session import TaskStatus, RequestEpoch, log_markup, filter_table, selected_card
from vh_engine.spine.bundle_reader import find_installed_skeleton, skeleton_matches


def test_task_restarts_estimate_when_progress_restarts():
    task = TaskStatus.begin('Render', 0)
    assert task.update('decode', 5, 10, 5) == (5, 10)
    assert '~0:05 left' in task.labels(10)[1]
    task.update('decode', 1, 20, 20)
    assert 'left' not in task.labels(20)[1]
    assert task.update('write', -1, 10, 21) == (0, 0)
    assert task.finished(True, 65)[2] == '1:05'


def test_epoch_discards_previous_installation():
    epoch = RequestEpoch()
    old = epoch.advance(); new = epoch.advance()
    assert not epoch.accepts(old) and epoch.accepts(new)


def test_log_escapes_html():
    output = log_markup('<image>&lt;"', logging.ERROR, '1:00')
    assert '<image>' not in output and '&amp;lt;' in output and '&quot;' in output


def test_filter_handles_missing_cells_and_casefold():
    table = Mock(); table.rowCount.return_value=2; table.columnCount.return_value=2
    table.item.side_effect=lambda row,col: NS(text=lambda:'Straße') if (row,col)==(0,0) else None
    filter_table(table,'STRASSE')
    assert [call.args for call in table.setRowHidden.call_args_list] == [(0,False),(1,True)]
    table.currentRow.return_value=-1
    assert selected_card(table,[1]) is None


def test_spine_reader_skips_unrelated_text(tmp_path):
    path=tmp_path/'x'; path.write_bytes(b'x')
    doc={'skeleton':{'spine':'4.2'},'animations':{'idle':{}}}
    def asset(payload): return NS(type=NS(name='TextAsset'),read=lambda:NS(m_Script=payload))
    game=NS(find_logical=lambda _:path)
    objs=[asset('unrelated text'),asset(json.dumps(doc))]
    loader=lambda _:NS(objects=objs)
    assert json.loads(find_installed_skeleton(game,['HD/P42JS','SD/P42JS'],42,loader))==doc
    objs.append(asset(json.dumps(dict(doc,animations={'other':{}}))))
    assert find_installed_skeleton(game,['HD/P42JS'],42,loader) is None


def test_skeleton_comparison_ignores_json_format_but_not_content():
    assert skeleton_matches(b'{"a":1,"b":2}',b'{ "b":2, "a":1 }')
    assert not skeleton_matches(b'{"a":1}',b'{"a":2}')
    assert not skeleton_matches(b'bad',b'bad')


def gui_handlers(*names, **scope):
    file=Path(__file__).resolve().parents[1]/'src/vh_engine/gui/app.py'
    tree=ast.parse(file.read_text(encoding='utf-8')); cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Main')
    nodes=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(file),'exec'),scope)
    return scope


def test_stale_name_result_does_not_update_current_window():
    env=gui_handlers('_names_ready'); epoch=RequestEpoch(); old=epoch.advance();epoch.advance()
    signal=NS(vh_job='old',name_token=old)
    window=NS(sender=lambda:signal,_jobs={'old'},_name_epoch=epoch,ctx=object(),db='current',_fill_pickers=Mock())
    env['_names_ready'](window,object())
    assert window.db=='current' and not window._jobs and signal.vh_job is None
    window._fill_pickers.assert_not_called()


def test_start_failure_removes_retained_job():
    env=gui_handlers('_start')
    window=NS(_jobs=set(),pool=NS(start=Mock(side_effect=RuntimeError('pool closed'))))
    with pytest.raises(RuntimeError):env['_start'](window,'job')
    assert not window._jobs
