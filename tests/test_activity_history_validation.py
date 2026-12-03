import ast
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from vh_engine.studio.session import connect_activity
from vh_engine.core.journal import Journal, Record
from vh_engine.errors import VHError


def activity_fixture():
    bridge = NS(sink=NS(line=Mock(), progress=Mock()), on_progress=Mock())
    return bridge, Mock(), Mock(return_value=Mock()), Mock(), Mock()


def test_activity_connect_and_disconnect_once():
    bridge, logger, subscribe, on_line, on_progress = activity_fixture()
    stop = connect_activity(bridge, logger, subscribe, on_line, on_progress)
    bridge.sink.line.connect.assert_called_once_with(on_line)
    bridge.sink.progress.connect.assert_called_once_with(on_progress)
    subscribe.assert_called_once_with(bridge.on_progress)
    logger.addHandler.assert_called_once_with(bridge)
    stop(); stop()
    subscribe.return_value.assert_called_once_with()
    logger.removeHandler.assert_called_once_with(bridge)
    bridge.sink.line.disconnect.assert_called_once_with(on_line)
    bridge.sink.progress.disconnect.assert_called_once_with(on_progress)


@pytest.mark.parametrize('failure', ['progress','subscribe','logger'])
def test_activity_startup_cleanup(failure):
    bridge, logger, subscribe, on_line, on_progress = activity_fixture()
    target = {'progress':bridge.sink.progress.connect,'subscribe':subscribe,'logger':logger.addHandler}[failure]
    target.side_effect = RuntimeError('startup failure')
    with pytest.raises(RuntimeError):
        connect_activity(bridge, logger, subscribe, on_line, on_progress)
    bridge.sink.line.disconnect.assert_called_once_with(on_line)
    if failure != 'progress':
        bridge.sink.progress.disconnect.assert_called_once_with(on_progress)
    if failure == 'logger':
        subscribe.return_value.assert_called_once_with()


@pytest.mark.parametrize('invalid', [{'created':{}},{'meta':[]},{'modified':{'a':'../escape'}}])
def test_history_rejects_bad_record_without_overwriting(tmp_path, invalid):
    journal=Journal(tmp_path)
    journal.commit(Record('custom', 10, id='original'))
    before=journal.file.read_bytes()
    with pytest.raises(VHError):
        journal.commit(Record('custom', 11, **invalid))
    assert journal.file.read_bytes()==before
    journal.file.write_text(json.dumps([{'op':'custom','card':10,**invalid}]))
    malformed=journal.file.read_bytes()
    with pytest.raises(VHError): journal.load()
    assert journal.file.read_bytes()==malformed


def test_spine_workspace_wires_all_five_actions():
    file=Path(__file__).resolve().parents[1]/'src/vh_engine/gui/app.py'
    from gui_source import gui_methods
    node=gui_methods()['_add_spine_workspace']
    scope={'FilePick':Mock(), '_form_card':Mock(side_effect=lambda title:(Mock(),Mock())), '_heading':Mock(), '_row':Mock(), '_btn':Mock()}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(file),'exec'),scope)
    w=NS(**{name:Mock() for name in ('on_spine_card','on_spine_all','on_spine_check','on_reskin_export','on_reskin_import')})
    target=Mock(); scope['_add_spine_workspace'](w,target)
    assert target.addWidget.call_count==2
    assert [call.args[1] for call in scope['_btn'].call_args_list]==[w.on_spine_card,w.on_spine_all,w.on_spine_check,w.on_reskin_export,w.on_reskin_import]
