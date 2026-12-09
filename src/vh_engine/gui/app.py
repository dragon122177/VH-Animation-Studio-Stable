"""Qt workspace. Controls gather inputs and dispatch validated jobs to the engine."""
import logging
import os
import sys
import time

from PySide6.QtCore import Qt, QThreadPool, QTimer, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QDialog,
                               QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QSplitter, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from vh_engine import __version__
from .animation_workspace import AnimationWorkspace
from .effects_workspace import EffectsWorkspace
from .widgets import (FilePick, VIDEO_MODES, _mode_box, _scroll, _cell, _fit_columns,
                      _autosize, _card_spin, _btn, _invoke_action, _row, _heading,
                      _form_card, _editor_panel)
from vh_engine.core.context import Ctx
from vh_engine.core.game import Game, detect_game_dir
from vh_engine.errors import VHError
from vh_engine.gui.worker import Job, LogBridge, ProcJob, picklable
from vh_engine import progress
from vh_engine.studio.session import TaskStatus, RequestEpoch, log_markup, selected_card, filter_table
from vh_engine.studio.theme import QSS, WORKSPACES, workspace_meta, game_label_text

log = logging.getLogger("vh_engine")


JOB_TITLES = {
    "cutin.borrow": "Borrowing a cut-in", "cutin.clone": "Cloning a cut-in", "cutin.remove": "Removing a cut-in",
    "cutin.reskin_export": "Exporting textures", "cutin.reskin_import": "Importing textures",
    "cutin_flip.apply": "Build animation from video", "runfx_flip.apply": "Activation effect from a video",
    "runfx_flip.set_framing": "Resizing the effect", "runfx.borrow": "Borrowing an activation effect",
    "runfx.remove": "Removing an activation effect", "sound.inject": "Replacing an effect sound",
    "sound.restore": "Restoring an effect sound", 
    "installed_preview.sequence": "Read installed animation frames",
    "private_archive.inspect_private": "Review private archive",
    "private_archive.export_private": "Export private VH archive", "private_archive.import_private": "Import private VH archive",
    "mod_library.save": "Save to local mod library",
    "mod_library.export_saved": "Export saved variant", "mod_library.installed_status": "Verify installed variant", "mod_library.edit": "Edit variant metadata", "mod_library.preview_saved": "Preview saved animation", "mod_library.export_selection": "Export selected variants", "mod_library.delete_saved": "Delete saved variant", "mod_library.activate_saved": "Activate saved variant",
    "mod_export.export_mod": "Export installable mod ZIP", "tx.resync": "Restore registrations", "autosync.rebuild": "Rebuild animation", "autosync.link_source": "Save animation source", "tx.undo_ids": "Undo",
    "spine.port_card": "Importing a Spine cut-in", "spine.port_all": "Importing every Spine cut-in",
    "spine.check_all": "Checking Spine cut-ins",
}


def default_carrier(labels):
    from vh_engine.ops.video.runfx_flip import DEFAULT_CARRIER
    choices = tuple(label for label in labels if label)
    if DEFAULT_CARRIER in choices:
        return DEFAULT_CARRIER
    return next(iter(choices), '')


def _switch_and_inject(ctx, card, label, wav):
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from vh_engine.ops import sound
    if Path(wav).suffix.casefold() == '.wav':
        return sound.replace(ctx, label, wav, card=card or 0, assign_effect=True)
    from vh_engine.core.gate import RunFxGate
    from vh_engine.ops.video import audio
    duration = None
    if card:
        finishes = [e.get('finishSecond', 0) for e in RunFxGate(ctx.game).for_card(card)]
        if finishes and max(finishes) > 1:
            duration = max(finishes) - .8
    with TemporaryDirectory(prefix='vh-sound-') as directory:
        converted = audio.extract(wav, Path(directory) / 'sound.wav', duration=duration)
        return sound.replace(ctx, label, converted, card=card or 0, assign_effect=True)


JOB_TITLES["app._switch_and_inject"] = "Replacing an effect sound"


HEAVY = {"cutin_flip.apply", "runfx_flip.apply", "runfx_flip.set_framing", "app._switch_and_inject",
         "cutin.reskin_import", "cutin.reskin_export", "sound.inject",
         "installed_preview.sequence", "spine.port_card", "spine.port_all", "spine.check_all", "autosync.rebuild", "mod_export.export_mod", "private_archive.export_private", "private_archive.import_private", "private_archive.inspect_private", "mod_library.save", "mod_library.export_saved", "mod_library.installed_status", "mod_library.preview_saved", "mod_library.export_selection", "mod_library.activate_saved"}


def _job_key(fn):
    from functools import partial
    while isinstance(fn, partial):
        fn = fn.func
    module = getattr(fn, '__module__', '') or ''
    name = getattr(fn, '__name__', type(fn).__name__)
    return '.'.join((module.split('.')[-1], name))


def _job_title(fn):
    key = _job_key(fn)
    fallback = key.rsplit('.', 1)[-1].strip('_').replace('_', ' ').capitalize()
    return JOB_TITLES.get(key, fallback or 'VH operation')


def _clock(sec):
    from vh_engine.studio.session import clock
    return clock(sec)

STATUS_COLOR = {"yours": "#3fb27f", "wiped": "#e0a030", "game": "#8a8f98"}

STATUS_TEXT = {"yours": "yours", "wiped": "WIPED", "game": "yes", None: "-"}


class Main(QMainWindow, AnimationWorkspace, EffectsWorkspace):
    def __init__(self, game_dir=None):
        super().__init__()
        self.setWindowTitle(f"VH Animation Studio v{__version__}")
        self.resize(1440, 900)
        self.setMinimumSize(1000, 680)
        self.pool = QThreadPool.globalInstance()
        self.ctx, self._busy = None, 0
        self._jobs = set()  # Keep Qt jobs alive until their queued callbacks finish.
        self._restart_requested = False
        self._task, self._job_title = None, ""
        self.bridge = LogBridge()
        self._name_epoch = RequestEpoch()
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._show_status)
        log.setLevel(logging.INFO)

        self.db = None
        self._build_workspace()
        from .appearance import restore
        restore(self)
        # Connect after the console and progress widgets exist.
        from vh_engine.studio.session import connect_activity
        self._unlisten = connect_activity(self.bridge, log, progress.listen,
                                          self._log_line, self._on_progress)

        self._scan_job = None
        self._scan_signature = None
        try:
            self._open_game(game_dir)
        except BaseException:
            self._unlisten()
            raise

    # ------------------------------------------------------------------ header
    def _build_workspace(self):
        from .appearance import Wallpaper
        root = Wallpaper()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)
        outer.addWidget(self._header())

        self.tabs = QTabWidget()
        self.tabs.setObjectName("WorkspacePages")
        self.t_cutin = self._tab_cutin()
        self.t_cards = self._tab_cards()
        self.t_runfx = self._tab_runfx()
        self.t_sync = self._tab_sync()
        self.t_mods = self._tab_mods()
        self.t_hist = self._tab_history()
        pages = (self.t_cutin, self.t_cards, self.t_runfx, self.t_sync, self.t_mods, self.t_hist)
        self.nav = QListWidget()
        self.nav.setObjectName("Navigation")
        self.nav.setAccessibleName("Workspaces")
        self.nav.setSpacing(3)
        self.nav.setUniformItemSizes(True)
        for page, (name, description) in zip(pages, WORKSPACES):
            self.tabs.addTab(page, name)
            item = QListWidgetItem(name)
            item.setToolTip(description)
            self.nav.addItem(item)
        self.tabs.tabBar().hide()
        self.nav.currentRowChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self._workspace_changed)

        body = QHBoxLayout()
        body.setSpacing(12)
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(190)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(10, 14, 10, 12)
        side.setSpacing(9)
        side.addWidget(_heading("WORKSPACES", "Eyebrow"))
        side.addWidget(self.nav, 1)
        side.addWidget(_heading("STUDIO SETTINGS", "Eyebrow"))
        side.addWidget(self.b_repository)
        side.addWidget(self.b_appearance)
        side.addWidget(self.b_storage)
        side.addWidget(self.b_recovery)
        from .help_ui import show_guide
        self.b_guide=_btn('Function guide…',lambda:show_guide(self))
        self.b_guide.setShortcut("F1")
        self.b_guide.setToolTip("Open the installed version’s searchable function guide (F1).")
        side.addWidget(self.b_guide)
        side.addWidget(_heading("LOCAL WORKSPACE", "Eyebrow"))
        side.addWidget(_heading("Local resources · Manual writes", "Muted"))
        body.addWidget(sidebar)
        main = QFrame()
        main.setObjectName("WorkspacePanel")
        content = QVBoxLayout(main)
        content.setContentsMargins(14, 12, 14, 12)
        content.setSpacing(8)
        self.page_title = _heading("", "SectionTitle")
        self.page_detail = _heading("", "Muted")
        content.addWidget(self.page_title)
        content.addWidget(self.page_detail)
        content.addWidget(self.tabs, 1)
        body.addWidget(main, 1)
        outer.addLayout(body, 1)

        self.console = QPlainTextEdit()
        self.console.setObjectName("ActivityConsole")
        self.console.setReadOnly(True)
        self.console.setFont(QFont("Consolas", 10))
        self.console.setMaximumBlockCount(5000)
        self.console.setMinimumHeight(110)
        self.console.setMaximumHeight(210)
        self.console.hide()
        footer = QFrame()
        footer.setObjectName("ActivityPanel")
        foot = QVBoxLayout(footer)
        foot.setContentsMargins(12, 9, 12, 9)
        foot.setSpacing(7)
        self.status = _heading("Ready", "Status")
        self.status_time = _heading("", "Muted")
        self.log_toggle = QPushButton("Show activity log")
        self.log_toggle.setToolTip("Show or hide processing progress and diagnostics.")
        self.log_toggle.setCheckable(True)
        self.log_toggle.toggled.connect(self._toggle_activity)
        copy_log=_btn("Copy activity log",lambda:QApplication.clipboard().setText(f"VH Animation Studio v{__version__}\n"+self.console.toPlainText()))
        foot.addWidget(_row(self.status, 1, self.status_time, copy_log, self.log_toggle))
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        foot.addWidget(self.progress)
        foot.addWidget(self.console)
        outer.addWidget(footer)
        self.setCentralWidget(root)
        self.nav.setCurrentRow(0)
        self._update_workspace_heading(0)
        from .help_ui import attach_workspace_help
        attach_workspace_help(self)

    def _toggle_activity(self, opened):
        self.console.setVisible(opened)
        self.log_toggle.setText("Hide activity log" if opened else "Show activity log")

    def _update_workspace_heading(self, index):
        title, description = workspace_meta(index)
        self.page_title.setText(title)
        self.page_detail.setText(description)

    def _workspace_changed(self, index):
        if self.nav.currentRow() != index:
            self.nav.setCurrentRow(index)
        self._update_workspace_heading(index)
        self.refresh()

    def _header(self):
        frame = QFrame()
        frame.setObjectName("TopBar")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(10)
        brand = QFrame()
        logo = QVBoxLayout(brand)
        logo.setContentsMargins(0, 0, 0, 0)
        logo.setSpacing(0)
        logo.addWidget(_heading("VH", "Brand"))
        logo.addWidget(_heading(f"ANIMATION STUDIO · v{__version__}", "Muted"))
        layout.addWidget(brand)
        layout.addStretch(1)
        self.game_label = _heading("No installation selected", "GameLocation")
        self.game_label.setTextFormat(Qt.PlainText)
        self.game_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.game_label.setMaximumWidth(320)
        layout.addWidget(self.game_label, 1)
        self.dry = QCheckBox("Dry run")
        self.dry.setToolTip("Game files are not touched: the log shows what would change. Mod ZIP validation does not create an archive in dry run.")
        self.b_game = _btn("Installation…", self._choose_game)
        self.b_resync = _btn("Check assets", lambda: self._scan_sync(True))
        self.b_update = _btn("Update from GitHub", self._check_updates)
        self.b_update.setObjectName("Primary")
        self.b_repository = _btn("Repository…", self._choose_repository)
        self.b_appearance = _btn("Appearance…", self._appearance)
        self.b_recovery = _btn("Recover interrupted operation…", self._recover_interrupted)
        self.b_recovery.setToolTip("Check and roll back interrupted game writes only when all resource and backup hashes match. Close Master Duel first.")
        self.b_storage = _btn("Storage & cache…", self._storage)
        self.b_storage.setToolTip("See local storage use and clear safe temporary previews. Automatic cleanup runs on launch; models and personal backups are protected.")
        for widget in (self.b_game, self.dry, self.b_resync, self.b_update):
            layout.addWidget(widget)
        return frame

    def _appearance(self):
        from .appearance import edit
        edit(self)

    def _recover_interrupted(self):
        from vh_engine.history.crash_recovery import pending,recover
        if not self.need_game() or self._busy:
            return
        try:
            folders=pending(self.ctx)
        except VHError as exc:
            QMessageBox.warning(self,"Recovery blocked",str(exc))
            return
        if not folders:
            QMessageBox.information(self,"Recovery","No interrupted VH transaction detected.")
            return
        if self._confirm("Restore the verified pre-operation files and history? Master Duel must be closed. Unknown external changes block recovery; no guessing."):
            def done(count):
                QMessageBox.information(self,"Recovery",f"Recovered {count} interrupted operation(s).")
            self.run(recover,done=done)

    def _storage(self):
        from vh_engine.bootstrap import storage
        if self._busy:
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("VH · Storage & cache")
        dialog.resize(650,420)
        layout=QVBoxLayout(dialog)
        note=QLabel("Automatic cleanup is enabled. Models, personal archives, source media, recovery files and mod backups are never deleted by this tool. The active preview can be cleared manually.")
        note.setWordWrap(True)
        layout.addWidget(note)
        details=QPlainTextEdit()
        details.setReadOnly(True)
        layout.addWidget(details,1)
        clean=QPushButton("Clean safe temporary files")
        close=QPushButton("Close")
        close.clicked.connect(dialog.reject)
        migrate_button = QPushButton("Copy offline migration command")
        layout.addWidget(_row(clean,migrate_button,close))
        def migration_help():
            from pathlib import Path
            from vh_engine.installation.settings import history_home, setting
            if setting("VH_HOME"):
                QMessageBox.warning(dialog, "Migration", "A custom VH_HOME is configured. Its migration requires manual review.")
                return
            if history_home().resolve() == (storage.ROOT / "data").resolve():
                QMessageBox.information(dialog, "Migration", "Your personal data is already local.")
                return
            python = Path(sys.executable)
            if python.name.lower() == "pythonw.exe":
                python = python.with_name("python.exe")
            def quote(value):
                return "'" + str(value).replace("'", "''") + "'"
            command = "Set-Location -LiteralPath " + quote(storage.ROOT) + "; $env:PYTHONPATH = " + quote(storage.ROOT / "src") + "; & " + quote(python) + " -m vh_engine.bootstrap.data_migration"
            QApplication.clipboard().setText(command)
            QMessageBox.information(dialog, "Offline migration", "Command copied. Close all VH instances and CLI jobs, then paste it into PowerShell. The old data is retained and local mode is enabled only after verification. Restart VH afterwards.")
        migrate_button.clicked.connect(migration_help)
        def refresh():
            lines=[]
            for name,size,path in storage.report():
                value="Unavailable" if size is None else f"{size/1024**2:,.1f} MiB"
                lines.append(f"{name}: {value}\n{path}")
            from vh_engine.installation.settings import history_home
            home = history_home().resolve()
            inside = home.is_relative_to(storage.ROOT.resolve())
            location = "Portable data inside VH." if inside else "Existing external data retained. Do not change the data path until a verified migration is complete."
            details.setPlainText(location+"\n\n"+"\n\n".join(lines)+"\n\nShared external model caches are not included. Unknown older update backups and legacy temporary folders are retained.")
        def cleanup():
            if not self._confirm("Discard the current preview cache and expired, unlocked VH temporary files? The next build may process the source again. Personal data is unaffected."):
                return
            self._clear_preview_cache()
            freed=storage.maintain(updates=getattr(self,"_storage_locked",False))
            refresh()
            QMessageBox.information(dialog,"Storage",f"Maintenance reclaimed {freed/1024**2:,.1f} MiB (in addition to any discarded active preview).")
        clean.clicked.connect(cleanup)
        refresh()
        dialog.exec()


    def _choose_repository(self):
        from pathlib import Path
        from PySide6.QtWidgets import QInputDialog
        from vh_engine.bootstrap.stable_update import configuration, configure, repository
        root = Path(__file__).resolve().parents[3]
        try:
            current = configuration(root)
            value, accepted = QInputDialog.getText(self, "GitHub update source", "Public GitHub repository (main branch):", text=current)
            if accepted:
                target = repository(value)
                if target != current and self._confirm("Trust this repository to provide executable VH updates?\n" + target):
                    configure(root,target)
                    self.status.setText("Update source saved")
        except Exception as error:
            QMessageBox.warning(self,"GitHub update source",str(error))

    def _check_updates(self):
        from pathlib import Path
        from vh_engine.bootstrap.stable_update import check, stage, PENDING
        from vh_engine.bootstrap.updater import safe_path
        if self._busy or self._jobs:
            QMessageBox.information(self, "VH Update", "Wait for active tasks to finish.")
            return
        root = Path(__file__).resolve().parents[3]
        try:
            pending = safe_path(root, PENDING).exists()
        except Exception as exc:
            QMessageBox.warning(self, "VH Update", str(exc))
            return
        if pending:
            if self._confirm("A verified update is already staged. Restart VH now to apply it? Uncommitted editor fields and temporary previews will close."):
                self._restart_after_update()
            return
        self._busy += 1
        self._lock_ui(True)
        self.status.setText("Checking VH update channel…")
        def failed(message):
            self._settle()
            self.status.setText("Update not applied")
            QMessageBox.warning(self, "VH Update", str(message))
        def start_job(fn, done):
            job = Job(fn)
            def success(result):
                self._jobs.discard(job)
                done(result)
            def failure(message):
                self._jobs.discard(job)
                failed(message)
            job.signals.done.connect(success)
            job.signals.failed.connect(failure)
            self._start(job)
        def checked(manifest):
            if manifest is None:
                self._settle()
                self.status.setText("Update channel is current")
                QMessageBox.information(self, "VH Update", "Your source matches the update channel.")
                return
            if not self._confirm(f"Source update from {manifest['repository']} — {manifest['count']} file(s). Download, verify and restart VH automatically? Your environment and saved library will be kept. Uncommitted editor fields and temporary previews will close."):
                self._settle()
                self.status.setText("Update cancelled")
                return
            self.status.setText("Downloading and verifying update…")
            start_job(lambda: stage(root, manifest), staged)
        def staged(_result):
            self._settle()
            self._restart_after_update()
        start_job(lambda: check(root), checked)

    def _restart_after_update(self):
        if self._busy or self._jobs:
            self.status.setText("Update staged — finish active tasks, then click Update from GitHub")
            QMessageBox.information(self, "VH Update", "Update is staged safely. Finish active tasks and click Update from GitHub again to restart.")
            return
        self.status.setText("Update verified — restarting VH…")
        self._restart_requested = True
        if not self.close():
            self._restart_requested = False
            self.status.setText("Update staged — restart pending")

    def _open_game(self, game_dir=None):
        self._name_epoch.advance()
        self.db = None
        self._inv = None
        self._card_rows = []
        self._catalog_query = None
        self._catalog_page_index = 0
        self.card_prev.setEnabled(False)
        self.card_next.setEnabled(False)
        self.card_page_label.setText("Page 1 / 1")
        self.card_tbl.setRowCount(0)
        self.card_info.clear()
        for picker in (self.cut_card, self.cut_donor, self.fx_card, self.fx_donor):
            picker.clear_names()
        try:
            self.ctx = Ctx(Game(game_dir) if game_dir else Game(detect_game_dir()))
            self.game_label.setText(game_label_text(self.ctx.game.dir, self.ctx.game.group))
            self.game_label.setToolTip(str(self.ctx.game.dir))
            self.hist_note.setText(f"Journal + backups: {self.ctx.journal.folder}")
            from vh_engine.history.crash_recovery import pending
            try:
                interrupted=pending(self.ctx)
                if interrupted:
                    QMessageBox.warning(self,"Interrupted operation","VH detected interrupted game writes. New writes are blocked. Close Master Duel and use Recover interrupted operation.")
            except VHError as exc:
                QMessageBox.warning(self,"Recovery blocked",str(exc))
            self._scan_signature = None
            self._load_names()
            self.refresh()
            QTimer.singleShot(0, lambda: self._scan_sync(True))
        except VHError as e:
            self.ctx = None
            self.game_label.setText("Game not found")
            self.game_label.setToolTip(str(e))
            log.error(str(e))

    def _choose_game(self):
        p = QFileDialog.getExistingDirectory(self, "Installation folder (contains LocalData)")
        if p:
            self._open_game(p)

    # ------------------------------------------------------------------ jobs
    def need_game(self) -> bool:
        if not self.ctx:
            QMessageBox.warning(self, "No game", "Choose the installation folder at the top.")
            return False
        return True

    def _start(self, job):
        self._jobs.add(job)
        try:
            self.pool.start(job)
        except Exception:
            self._jobs.discard(job)
            raise

    def run(self, fn, *args, done=None, **kw):
        if not self.need_game():
            return
        if self._busy:
            QMessageBox.information(self, 'Busy', f'Still working on: {self._job_title}. Wait for it to finish.')
            return
        context = Ctx(self.ctx.game, dry_run=self.dry.isChecked(), journal=self.ctx.journal,
                      check_running=self.ctx.check_running)
        title = _job_title(fn) + (' (dry run)' if context.dry_run else '')
        self._task = TaskStatus.begin(title, time.monotonic())
        self._job_title = title
        self._busy = 1
        try:
            worker_type = ProcJob if _job_key(fn) in HEAVY and picklable(fn) else Job
            job = worker_type(fn, context, *args, **kw)
            if worker_type is ProcJob:
                job.sink = self.bridge.sink
            job.signals.on_done = done
            job.signals.vh_job = job
            job.signals.done.connect(self._finish)
            job.signals.failed.connect(self._failed)
            self.progress.setRange(0, 0)
            self.progress.setTextVisible(False)
            self._lock_ui(True)
            self._tick.start(1000)
            self._show_status()
            log.info('▶ %s', title)
            self._start(job)
        except Exception as exc:
            self._end_status(False)
            self._settle()
            log.exception('Unable to start operation')
            QMessageBox.warning(self, 'Could not start', str(exc))

    def _lock_ui(self, on):
        for w in (self.tabs, self.nav, self.b_game, self.b_resync, self.dry, self.b_update, self.b_repository, self.b_appearance, self.b_storage, self.b_recovery):
            w.setEnabled(not on)

    def _on_progress(self, text, i, n):
        if not self._busy or self._task is None:
            return
        value, maximum = self._task.update(text, i, n, time.monotonic())
        self.progress.setRange(0, maximum)
        self.progress.setTextVisible(maximum > 0)
        if maximum:
            self.progress.setValue(value)
            self.progress.setFormat(f'{value}/{maximum}  (%p%)')
        self._show_status()

    def _show_status(self):
        if self._busy and self._task is not None:
            status, details = self._task.labels(time.monotonic())
            self.status.setText(status)
            self.status_time.setText(details)

    def _end_status(self, ok):
        self._tick.stop()
        status, details, duration = self._task.finished(ok, time.monotonic())
        self.progress.setRange(0, 1)
        self.progress.setValue(int(ok))
        self.progress.setTextVisible(False)
        self.status.setText(status)
        self.status_time.setText(details)
        log.log(logging.INFO if ok else logging.ERROR, '%s (%s)', status, duration)

    def _finish(self, result):
        signals = self.sender()
        callback = getattr(signals, 'on_done', None)
        self._jobs.discard(getattr(signals, 'vh_job', None))
        if signals is not None:
            signals.vh_job = None
        self._end_status(True)
        self._settle()
        try:
            if callback is not None:
                callback(result)
        except Exception as exc:
            log.exception('Operation succeeded; displaying its result failed')
            QMessageBox.warning(self, 'Display error', str(exc))
        finally:
            self._after_change()

    def _failed(self, msg):
        signals = self.sender()
        self._jobs.discard(getattr(signals, 'vh_job', None))
        if signals is not None:
            signals.vh_job = None
        self._end_status(False)
        self._settle()
        log.error('Operation failed: %s', msg)
        QMessageBox.warning(self, "Didn't work", msg)
        self._after_change()

    def _after_change(self):

        if hasattr(self, "fx_donors"):
            self.fx_donors.setRowCount(0)
        self._inv = None
        self._fill_pickers()
        self.refresh()
        self.sync_label.setText("Local operation finished. Use Verify now to refresh integrity results.")

    def _settle(self):
        self._busy = 0
        self._task = None
        self._lock_ui(False)

    def closeEvent(self, ev):
        if self._busy:
            QMessageBox.information(self, "Still working", "Finish the active operation before closing VH to protect your files.")
            ev.ignore()
            return
        self._clear_preview_cache()
        self._tick.stop()
        self._unlisten()
        super().closeEvent(ev)

    def _log_line(self, text, level):
        self.console.appendHtml(log_markup(text, level, time.strftime('%H:%M:%S')))

    def _confirm(self, text):
        return QMessageBox.question(self, "Confirm VH operation", text,
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    # ------------------------------------------------------------------ cards
    def _load_names(self):
        from vh_engine.core.cards import CardDB
        self.db = None
        self._inv = None
        self._card_rows = []
        self._catalog_query = None
        self._catalog_page_index = 0
        self.card_prev.setEnabled(False)
        self.card_next.setEnabled(False)
        self.card_page_label.setText("Page 1 / 1")
        self.card_tbl.setRowCount(0)
        self.card_info.clear()
        self.card_status.setText('loading card names…')
        game = self.ctx.game
        token = self._name_epoch.advance()
        job = Job(lambda: CardDB(game).load())
        job.signals.vh_job = job
        job.signals.name_token = token
        job.signals.done.connect(self._names_ready)
        job.signals.failed.connect(self._names_failed)
        try:
            self._start(job)
        except Exception as exc:
            self.card_status.setText(f'card names unavailable: {exc}')
            log.exception('Unable to start card database load')

    def _names_failed(self, msg):
        signals = self.sender()
        self._jobs.discard(getattr(signals, 'vh_job', None))
        if signals is not None:
            signals.vh_job = None
        if self._name_epoch.accepts(getattr(signals, 'name_token', None)):
            self.card_status.setText(f'card names unavailable: {msg}')
            log.warning('Card database unavailable; numeric IDs still work: %s', msg)

    def _names_ready(self, db):
        signals = self.sender()
        self._jobs.discard(getattr(signals, 'vh_job', None))
        if signals is not None:
            signals.vh_job = None
        if not self._name_epoch.accepts(getattr(signals, 'name_token', None)) or self.ctx is None:
            return
        self.db = db
        self._inv = None
        self.card_status.setText(f'{len(db.names)} cards')
        self._fill_pickers()
        self._card_search()
        self.refresh()

    def _fill_pickers(self):
        if self.db is None or self.ctx is None:
            return
        from PySide6.QtWidgets import QCompleter
        from vh_engine.ops import runfx as R, sound as S
        from vh_engine.studio.views import available_ids, sound_choices
        snapshot = self._inventory()
        for picker, subset in ((self.cut_card, None), (self.fx_card, None),
                               (self.cut_donor, available_ids(snapshot.cutin)),
                               (self.fx_donor, available_ids(snapshot.runfx))):
            if subset is None:
                picker.set_names(self.db)
            else:
                picker.set_names(self.db, subset)
        labels = sound_choices(R.list_effects(self.ctx.game), lambda label: S.on_disk(self.ctx.game, label))
        for box in (self.fv_sound, self.fs_label):
            current = box.currentText().strip()
            with QSignalBlocker(box):
                box.clear()
                box.addItems(['', *labels])
                if current not in labels:
                    current = default_carrier(labels) if box is self.fv_sound and not current else ''
                box.setCurrentText(current)
                completer = box.completer()
                if completer is not None:
                    completer.setFilterMode(Qt.MatchContains)
                    completer.setCompletionMode(QCompleter.PopupCompletion)
        self._auto_sound()
        self._sound_users()
        if hasattr(self, 'fv_users'):
            self._label_users(self.fv_sound, self.fv_users)

    def _tab_cards(self):
        page = QWidget()
        body = QVBoxLayout(page)
        intro, filters = _form_card('Browse the local card catalog')
        self.card_q = QLineEdit()
        self.card_q.setPlaceholderText('Name or card ID…')
        self.card_has = QComboBox()
        for title, value in [('All cards', None), ('Has a cut-in', 'cutin'), ('Has an activation effect', 'runfx'), ('Has either', 'any'), ('Has neither', 'none')]:
            self.card_has.addItem(title, value)
        filters.addRow('Search', self.card_q)
        filters.addRow('Resource filter', self.card_has)
        self.card_status = _heading('Loading local catalog…')
        filters.addRow(self.card_status)
        body.addWidget(intro)
        self.card_tbl = QTableWidget(0, 5)
        self.card_tbl.setHorizontalHeaderLabels(['ID', 'Name', 'Cut-in', 'Effect', 'Other printings'])
        _fit_columns(self.card_tbl)
        self.card_tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.card_tbl.setSelectionMode(QAbstractItemView.SingleSelection)
        self.card_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.card_tbl.setAlternatingRowColors(True)
        self.card_tbl.verticalHeader().hide()
        self.card_tbl.itemSelectionChanged.connect(self._card_detail)
        self.card_tbl.itemDoubleClicked.connect(lambda _:self.on_catalog_preview())
        body.addWidget(self.card_tbl, 1)
        self._catalog_page_index = 0
        self._catalog_query = None
        self.card_prev = _btn('Previous', lambda: self._change_catalog_page(-1))
        self.card_next = _btn('Next', lambda: self._change_catalog_page(1))
        self.card_page_label = QLabel('Page 1 / 1')
        for button in (self.card_prev, self.card_next):
            button.setEnabled(False)
        body.addWidget(_row(self.card_prev, self.card_page_label, self.card_next, 1))
        details, form = _form_card('Selected card')
        self.card_info = _heading('')
        self.card_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(self.card_info)
        self.card_preview_btn=_btn("Preview animation / other printings…",self.on_catalog_preview)
        self.card_preview_btn.setToolTip("Read the selected exact card ID or a same-name printing from live resources. Original Spine preview is approximate. No game files are modified.")
        form.addRow(self.card_preview_btn)
        form.addRow(_row(_btn('Animate this card', lambda: self._send(self.cut_card, self.t_cutin), 'Primary'),
                         _btn('Use as animation donor', lambda: self._send(self.cut_donor, self.t_cutin))))
        form.addRow(_row(_btn('Create effect', lambda: self._send(self.fx_card, self.t_runfx)),
                         _btn('Use as effect donor', lambda: self._send(self.fx_donor, self.t_runfx))))
        form.addRow(_heading('yes: existing resource · yours: VH record · WIPED: needs restoration'))
        body.addWidget(details)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._card_search)
        self.card_q.textChanged.connect(lambda _: self._search_timer.start())
        self.card_has.currentIndexChanged.connect(self._card_search)
        return page

    def _change_catalog_page(self, delta):
        self._catalog_page_index += delta
        self._card_search()

    def _inventory(self):
        from vh_engine.ops.inventory import Inventory
        game, journal, db = self.ctx.game, self.ctx.journal, self.db
        key = (id(game), id(journal), id(db))
        if self._inv is None or getattr(self, '_inventory_key', None) != key:
            self._inv = Inventory(game, journal, db)
            self._inventory_key = key
        return self._inv

    def _card_search(self, *_):
        from vh_engine.studio.views import card_row, fill_table, COLORS
        from vh_engine.studio.studio_actions import catalog_page
        if self.ctx is None or self.db is None:
            return
        criteria = (self.card_q.text().strip(), self.card_has.currentData())
        if self._catalog_query != criteria:
            self._catalog_query = criteria
            self._catalog_page_index = 0
        old = selected_card(self.card_tbl, getattr(self, '_card_rows', ()))
        snapshot = catalog_page(self._inventory(), *criteria, index=self._catalog_page_index)
        self._catalog_page_index = snapshot.index
        self._card_rows = snapshot.rows
        self.card_tbl.setSortingEnabled(False)
        with QSignalBlocker(self.card_tbl):
            self.card_tbl.clearSelection()
            self.card_tbl.setCurrentCell(-1, -1)
            def status_style(row, col, item):
                card = snapshot.rows[row]
                state = {2: card.cutin, 3: card.runfx}.get(col)
                if state in COLORS:
                    item.setForeground(QColor(COLORS[state]))
            fill_table(self.card_tbl, map(card_row, snapshot.rows), _cell, _autosize, status_style)
            if old is not None:
                match = next((i for i, card in enumerate(snapshot.rows) if card.id == old.id), None)
                if match is not None:
                    self.card_tbl.selectRow(match)
        self._card_detail()
        self.card_status.setText(f'{snapshot.total:,} matching cards · {len(snapshot.rows)} shown')
        self.card_page_label.setText(f'Page {snapshot.index + 1} / {snapshot.pages}')
        self.card_prev.setEnabled(snapshot.index > 0)
        self.card_next.setEnabled(snapshot.index + 1 < snapshot.pages)

    def _card_detail(self):
        from vh_engine.studio.views import card_detail
        index = self.card_tbl.currentRow()
        cards = getattr(self, '_card_rows', ())
        self.card_info.setText(card_detail(cards[index]) if 0 <= index < len(cards) else '')

    def on_catalog_preview(self):
        from vh_engine.ops.video.installed_preview import sequence
        from vh_engine.gui.video_preview import InstalledPreviewDialog
        card=selected_card(self.card_tbl,getattr(self,"_card_rows",()))
        if card is None or not self.need_game() or self._busy:
            return
        inv=self._inventory()
        ids=[card.id]+[i for i in self.db.same_name(card.id) if i!=card.id]
        dialog=QDialog(self)
        dialog.setWindowTitle("Catalog · choose exact printing")
        layout=QVBoxLayout(dialog)
        note=QLabel("Same-name printings have distinct IDs. Choose the exact version. VH record indicates a saved mod record, not verified current contents. Preview reads live files only.")
        note.setWordWrap(True)
        layout.addWidget(note)
        variants=QComboBox()
        for cid in ids:
            status=inv.cutin.get(cid)
            label={"game":"Registered cut-in","yours":"VH record / registered","wiped":"Registration missing"}.get(status,"No cut-in")
            variants.addItem(f"{cid} — {self.db.name(cid)} — {label}",cid)
        layout.addWidget(variants)
        quality=QComboBox()
        quality.addItem("HD — HighEnd_HD","HighEnd_HD")
        quality.addItem("SD — Standard","SD")
        layout.addWidget(quality)
        preview=_btn("Preview",dialog.accept,"Primary")
        def update(*_):
            preview.setEnabled(inv.cutin.get(variants.currentData()) in ("game","yours"))
        variants.currentIndexChanged.connect(update)
        update()
        layout.addWidget(_row(_btn("Cancel",dialog.reject),preview))
        if dialog.exec()!=QDialog.Accepted:
            return
        cid=int(variants.currentData())
        name=self.db.name(cid)
        def show(result):
            viewer=InstalledPreviewDialog(self,result,f"{name} (ID {cid})",allow_select=True)
            if viewer.exec()==QDialog.Accepted:
                self.cut_card.setValue(cid)
                self.tabs.setCurrentWidget(self.t_cutin)
        self.run(sequence,cid,quality.currentData(),allow_native=True,done=show)

    def _send(self, spin, tab):
        card = selected_card(self.card_tbl, getattr(self, '_card_rows', ()))
        if card is None:
            QMessageBox.information(self, 'Pick a card', 'Click a card in the table first.')
        else:
            spin.setValue(card.id)
            self.tabs.setCurrentWidget(tab)

    # ------------------------------------------------------------------ cut-in


    def _remove_selected(self, picker, operation, kind):
        if not self.need_game():
            return
        card = picker.value()
        if self._confirm(f'Restore the original {kind} for card {card}? Only VH-recorded changes can be removed.'):
            self.run(operation, card)


    # ------------------------------------------------------------------ run-effect

        # Resolution and frame count are user choices; changing modes must not reset them.


    def on_fs_inject(self):
        from vh_engine.studio.studio_actions import sound_request
        try:
            label, source = sound_request(self.fs_label.currentText(), self.fs_wav.text())
        except VHError as exc:
            QMessageBox.information(self, 'Sound source', str(exc))
            return
        self.run(_switch_and_inject, self.fx_card.peek(), label, source)


    # ------------------------------------------------------------------ mod export
    def _tab_mods(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        group = QGroupBox("Share your animations")
        body = QVBoxLayout(group)
        note = QLabel("Create a single ZIP with the 0000 folder, ready to extract into a compatible game installation. No VH installation is required for recipients. Back up the original resources first.")
        note.setWordWrap(True)
        body.addWidget(note)
        body.addWidget(_btn("Export Mod ZIP…", self.on_mod_export, "Primary"))
        layout.addWidget(group)
        private = QGroupBox("Private archives — for your own VH library")
        private_body = QVBoxLayout(private)
        note = QLabel("Preserve selected animations, original backups, history and saved source media in a .vhmod.zip archive. Import directly without extracting. Keep these archives private; do not upload them to Nexus.")
        note.setWordWrap(True)
        private_body.addWidget(note)
        private_body.addWidget(_btn("Export Private VH Archive…", lambda: self.on_mod_export(private=True), "Primary"))
        private_body.addWidget(_btn("Import Private VH Archive…", self.on_private_import))
        layout.addWidget(private)
        library = QGroupBox("Local mod library")
        library_body = QVBoxLayout(library)
        library_note = QLabel("Save named animation editions only when requested. Switching does not save the displaced edition. Older recovery archives are separate.")
        library_note.setWordWrap(True)
        library_body.addWidget(library_note)
        library_body.addWidget(_btn("Save installed animations to library…", lambda: self.on_mod_export(private=True, library=True), "Primary"))
        library_body.addWidget(_btn("Browse saved variants…", self._browse_mod_library))
        library_body.addWidget(_btn("Storage & cache…", self._storage))
        layout.addWidget(library)
        layout.addStretch(1)
        return w

    def _browse_mod_library(self):
        from vh_engine.ops import mod_library as L
        from PySide6.QtWidgets import QInputDialog
        from pathlib import Path
        if not self.need_game() or self._busy:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("VH — Local mod library")
        dialog.resize(1040, 620)
        layout = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setPlaceholderText("Search name, card ID or category…")
        layout.addWidget(search)
        category = QComboBox()
        category.addItem("All categories", None)
        collection = QComboBox()
        card_filter = QComboBox()
        layout.addWidget(_row(category, collection, card_filter))
        legacy = QCheckBox("Show legacy automatic recovery archives")
        legacy.setChecked(False)
        layout.addWidget(legacy)
        choices = QListWidget()
        choices.setSelectionMode(QAbstractItemView.ExtendedSelection)
        layout.addWidget(choices, 1)
        storage = QLabel()
        layout.addWidget(storage)
        rows = []
        def refresh_categories():
            card = card_filter.currentData()
            previous = category.currentData()
            available = {r["category"] for r in rows if r["valid"] and
                         (card is None or any(c["id"] == card for c in r["cards"]))}
            with QSignalBlocker(category):
                category.clear()
                category.addItem("All categories", None)
                for tag in L.CATEGORIES:
                    if tag in available:
                        category.addItem(tag, tag)
                index = category.findData(previous)
                category.setCurrentIndex(max(0, index))
        def populate():
            try:
                loaded = L.entries(self.ctx.journal, include_legacy=legacy.isChecked())
            except (VHError, OSError) as exc:
                QMessageBox.warning(dialog, "Local mod library", str(exc))
                return
            choices.clear()
            rows[:] = loaded
            with QSignalBlocker(collection), QSignalBlocker(card_filter):
                collection.clear()
                collection.addItem("All collections", None)
                collection.addItem("No collection", "")
                for group in sorted({r["collection"] for r in rows if r["valid"] and r["collection"]}, key=str.casefold):
                    collection.addItem(group, group)
                card_filter.clear()
                card_filter.addItem("All cards", None)
                for group in L.card_groups(rows):
                    label = (self.db.name(group["id"]) if self.db else None) or group["label"]
                    card_filter.addItem(f'P{group["id"]} · {label} ({len(group["editions"])} saved)', group["id"])
            refresh_categories()
            for row in rows:
                item = QListWidgetItem(row["display"])
                item.setData(Qt.UserRole, str(row["path"]) if row["valid"] else None)
                choices.addItem(item)
        populate()
        action = [None]
        def choose(value):
            action[0] = value
            dialog.accept()
        go = _btn("Activate selected", lambda: choose("quick"), "Primary")
        review = _btn("Review / activate…", lambda: choose("activate"))
        hint = QLabel("Select a card to see only its saved editions, with your titles and manual categories. Close Master Duel before activating. A multi-card pack switches all its cards; unsaved displaced files are not backed up.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        verify = _btn("Verify installed", lambda: choose("verify"))
        edit = _btn("Rename / classify…", lambda: choose("edit"))
        export = _btn("Export saved ZIP…", lambda: choose("export"))
        preview = _btn("Preview saved…", lambda: choose("preview"))
        delete = _btn("Delete saved…", lambda: choose("delete"), "Danger")
        singles = (review, verify, edit, preview)
        def selected_rows():
            return [rows[choices.row(item)] for item in choices.selectedItems()
                    if not item.isHidden() and item.data(Qt.UserRole)]
        def selection(*_):
            picked = selected_rows()
            for button in singles:
                button.setEnabled(len(picked) == 1)
            go.setEnabled(len(picked) == 1 and not picked[0]["legacy"])
            export.setEnabled(1 <= len(picked) <= 64)
            delete.setEnabled(len(picked) == 1 and not picked[0]["legacy"])
            total = sum(r.get("size", 0) for r in rows)
            size = sum(r.get("size", 0) for r in picked)
            storage.setText(f"{len(picked)} selected · {size / 1024**2:,.1f} MiB | Listed readable archives: {total / 1024**2:,.1f} MiB (archive bytes)")
        def filter_list(*_):
            for i, row in enumerate(rows):
                item = choices.item(i)
                item.setHidden(search.text().casefold().strip() not in item.text().casefold() or
                               (category.currentIndex() != 0 and row.get("category") != category.currentText()) or
                               (collection.currentIndex() != 0 and row.get("collection") != collection.currentData()) or
                               (card_filter.currentIndex() != 0 and card_filter.currentData() not in {c["id"] for c in row.get("cards", [])}))
                if item.isHidden():
                    item.setSelected(False)
            selection()
        search.textChanged.connect(filter_list)
        category.currentIndexChanged.connect(filter_list)
        collection.currentIndexChanged.connect(filter_list)
        def card_changed(*_):
            refresh_categories()
            filter_list()
        card_filter.currentIndexChanged.connect(card_changed)
        choices.itemSelectionChanged.connect(selection)
        def reload_legacy(*_):
            populate()
            filter_list()
        legacy.toggled.connect(reload_legacy)
        selection()
        layout.addWidget(_row(preview, verify, edit, export))
        layout.addWidget(_row(delete, review, _btn("Close", dialog.reject), go))
        if dialog.exec() != QDialog.Accepted:
            return
        picked = selected_rows()
        if not picked or (action[0] != "export" and len(picked) != 1):
            return
        row = picked[0]
        path = str(row["path"])
        if action[0] == "quick":
            def activated(result):
                if result["dry_run"]:
                    message = "Dry run verified — no animation changed."
                else:
                    message = f'{row["title"]} is active. {result["imported"]} applied; {result["already_registered"]} already active. You can now launch Master Duel.'
                QMessageBox.information(self, "Activate saved edition", message)
            self.run(L.activate_saved, path, done=activated)
        elif action[0] == "activate":
            self.on_private_import(path)
        elif action[0] == "preview":
            from vh_engine.ops import cutin as C
            from vh_engine.gui.video_preview import InstalledPreviewDialog
            cards = row["cards"]
            labels = [f'P{c["id"]} — {c["label"]}' for c in cards]
            chosen, ok = QInputDialog.getItem(self, "Preview saved animation", "Card:", labels, 0, False)
            if not ok:
                return
            quality, ok = QInputDialog.getItem(self, "Preview quality", "Quality:", [C.HD, C.SD], 0, False)
            if not ok:
                return
            def viewed(result):
                InstalledPreviewDialog(self, result, row["title"]).exec()
            self.run(L.preview_saved, path, cards[labels.index(chosen)]["id"], quality, done=viewed)
        elif action[0] == "verify":
            def verified(result):
                QMessageBox.information(self, "Installed variant", "\n".join(f'P{r["card"]} {r["label"]}: {r["status"]}' for r in result))
            self.run(L.installed_status, path, done=verified)
        elif action[0] == "edit":
            title, ok = QInputDialog.getText(self, "Rename variant", "Local display name:", text=row["title"])
            if not ok:
                return
            tag, ok = QInputDialog.getItem(self, "Classify variant", "Category:", list(L.CATEGORIES), L.CATEGORIES.index(row["category"]), False)
            if not ok:
                return
            group, ok = QInputDialog.getText(self, "Collection", "Local collection name (empty = no collection):", text=row["collection"])
            if ok:
                self.run(L.edit, path, title, tag, group)
        elif action[0] == "delete":
            try:
                token = L.delete_token(self.ctx.journal, path)
            except (VHError, OSError) as exc:
                QMessageBox.warning(self, "Delete saved variant", str(exc))
                return
            if self._confirm(f'Permanently delete "{row["title"]}" ({row["size"] / 1024**2:,.1f} MiB) from the library? No backup or recycle copy will be created. The installed animation and original backups will not be changed.'):
                def deleted(result):
                    QMessageBox.information(self, "Delete saved variant", "Saved edition deleted." if result else "Dry run — nothing deleted.")
                self.run(L.delete_saved, path, token, done=deleted)
        elif action[0] == "export":
            name, ok = QInputDialog.getText(self, "Export saved variant", "Public ZIP name (choose what recipients will see):", text="VCVH - Animation")
            if not ok:
                return
            root = Path(__file__).resolve().parents[3]
            folder = QFileDialog.getExistingDirectory(self, "Public ZIP destination", str(root / "Exports" if (root / "Exports").is_dir() else root))
            if folder:
                def exported(result):
                    QMessageBox.information(self, "Export saved variant", f"Created:\n{result}" if result else "Dry run verified; no ZIP created.")
                self.run(L.export_selection, [str(r["path"]) for r in picked], folder, name, done=exported)

    def on_private_import(self, path=None):
        from vh_engine.ops import private_archive as P
        if not self.need_game():
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Import your private archive", "", "VH private archive (*.vhmod.zip)")
        if not path:
            return
        def complete(result):
            text = ("Dry run verified. " if result["dry_run"] else "Import complete. ") + (
                f'{result["imported"]} imported; {result["replaced"]} prior records replaced; '
                f'{result["already_registered"]} already registered. Unrelated history preserved.')
            text += "\n\nNo displaced edition was saved. Previously saved library files and original backups are unchanged."
            QMessageBox.information(self,"Private archive",text)
        def reviewed(review):
            dialog=QDialog(self)
            dialog.setWindowTitle("Review private archive — " + review["name"])
            dialog.resize(720,540)
            layout=QVBoxLayout(dialog)
            description=QLabel("Review the cards and their current installation state. Only trusted private archives should be imported.")
            description.setWordWrap(True)
            layout.addWidget(description)
            details=QPlainTextEdit()
            details.setReadOnly(True)
            descriptions={"install":"Install and register","adopt":"Recover missing history (matching files)",
                          "already_registered":"Already registered — no duplicate",
                          "replace_registered":"Replace registered version",
                          "reinstall_registered":"Reinstall registered version",
                          "replace_unregistered":"Replace files with no VH record — compatibility unverified"}
            lines=[]
            for row in review["rows"]:
                name=self.db.name(row["card"]) if self.db else row["label"]
                lines.append(f'{name or row["label"]} (ID {row["card"]}) — {descriptions[row["action"]]}')
                lines.append(f'Incoming: {row["incoming"]}')
                if row["existing"]:
                    lines.append(f'Existing: {row["existing"]} (record {row["record"]})')
                lines.append("Resources: "+", ".join(row["files"]))
                lines.append("")
            details.setPlainText("\n".join(lines))
            layout.addWidget(details,1)
            risky=any(r["action"]=="replace_unregistered" for r in review["rows"])
            warning=QLabel("Unknown resources may be from another mod or game update. They will be overwritten without a permanent backup; archive originals may not match this game version. Only continue if you accept losing those files and the risk of needing game repair." if risky else
                           "Replacing an edition discards the currently installed custom files unless you have explicitly saved them. Original backups and unrelated records are preserved. Cancel and Save to library first if you want to keep this edition.")
            warning.setWordWrap(True)
            layout.addWidget(warning)
            consent=QCheckBox("I understand unsaved custom versions will not be backed up")
            consent.setToolTip("Confirm only after reviewing archive conflicts, replacements and backup warnings.")
            layout.addWidget(consent)
            go=_btn("Yes, import / replace",dialog.accept,"Primary")
            go.setEnabled(False)
            consent.toggled.connect(go.setEnabled)
            layout.addWidget(_row(_btn("Cancel",dialog.reject),go))
            if dialog.exec()==QDialog.Accepted:
                # Defer until the review job's refresh/cleanup has finished.
                QTimer.singleShot(0,lambda:self.run(P.import_private,path,approval=review["token"],done=complete))
        self.run(P.inspect_private,path,done=reviewed)

    def on_mod_export(self, private=False, library=False):
        from vh_engine.ops import mod_export as E
        if not self.need_game():
            return
        try:
            records = E.candidates(self.ctx.journal)
        except VHError as e:
            QMessageBox.warning(self, "Export mod", str(e))
            return
        if not records:
            QMessageBox.information(self, "Export mod", "No native replacements in this installation history. Build an animation first.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("VH — Save to local library" if library else ("VH — Export Private Archive" if private else "VH — Export Mod ZIP"))
        dialog.resize(720, 680)
        v = QVBoxLayout(dialog)
        name = QLineEdit()
        name.setPlaceholderText("e.g. VCVH - Crusadia Summon Animations")
        name.setToolTip("Choose the name of the exported mod collection or private archive.")
        name.setMaxLength(100)
        v.addWidget(_row(QLabel("Edition title" if library else "Mod name"), name))
        if library:
            from vh_engine.ops import mod_library as L
            category = QComboBox()
            category.addItems(list(L.CATEGORIES))
            category.setCurrentText("Unclassified")
            collection = QLineEdit()
            collection.setMaxLength(100)
            collection.setPlaceholderText("Optional collection")
            pack = QCheckBox("Save multiple selected cards as one pack")
            v.addWidget(_row(QLabel("My category"), category))
            v.addWidget(_row(QLabel("Collection"), collection))
            v.addWidget(pack)
            manual = QLabel("Only you classify your editions. Leave Unclassified if you do not want a label. A single-card edition is easiest to switch independently.")
            manual.setWordWrap(True)
            v.addWidget(manual)
        search = QLineEdit()
        search.setPlaceholderText("Search animation name or ID…")
        search.setToolTip("Filter the list. Checked hidden results remain selected.")
        v.addWidget(search)
        info = QLabel("Select replacements to include. Integrity and registration are checked before export. "
                      "Animations that require a donor or shared registration cannot be exported as a direct mod.")
        info.setWordWrap(True)
        v.addWidget(info)
        choices = QListWidget()
        choices.setSelectionMode(QAbstractItemView.NoSelection)
        choices.setToolTip("Check each replacement to include in the ZIP; unchecked entries are not exported.")
        labels = {}
        for rec in records:
            label = self.db.name(rec.card) if self.db else str(rec.card)
            labels[rec.card] = label or str(rec.card)
            item = QListWidgetItem(f"{labels[rec.card]}  ·  {rec.card}  ·  {len(rec.modified)} files")
            item.setData(Qt.UserRole, rec.id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            choices.addItem(item)
        v.addWidget(choices, 1)
        count = QLabel("0 selected")
        def selected():
            return [choices.item(i).data(Qt.UserRole) for i in range(choices.count())
                    if choices.item(i).checkState() == Qt.Checked]
        def filter_list(text):
            for i in range(choices.count()):
                it = choices.item(i)
                it.setHidden(text.casefold().strip() not in it.text().casefold())
        def check_visible(check):
            for i in range(choices.count()):
                it = choices.item(i)
                if not check or not it.isHidden():
                    it.setCheckState(Qt.Checked if check else Qt.Unchecked)
        search.textChanged.connect(filter_list)
        choices.itemChanged.connect(lambda _: count.setText(f"{len(selected())} selected (including hidden)"))
        v.addWidget(_row(_btn("Select visible", lambda: check_visible(True)),
                         _btn("Clear selection", lambda: check_visible(False)), count))
        custom = QCheckBox("Customize animation message")
        custom.setToolTip("Add your own message to the public installation instructions. The standard installation information is still included.")
        custom.setChecked(False)
        message = QPlainTextEdit()
        message.setPlaceholderText(E.DEFAULT_MESSAGE)
        message.setToolTip("Optional custom animation message, up to 10,000 characters.")
        message.setMaximumHeight(115)
        message.setEnabled(False)
        custom.toggled.connect(message.setEnabled)
        manifest = QCheckBox("Include optional compatibility manifest (JSON)")
        manifest.setChecked(False)
        manifest.setToolTip("For technical compatibility checks only. Export validation always runs, even without this file.")
        if not private:
            v.addWidget(custom)
            v.addWidget(message)
            v.addWidget(manifest)
        else:
            for widget in (custom, message, manifest):
                widget.hide()
                widget.setParent(dialog)
        hint = QLabel("Private archive includes original backups and saved source media, if available. Keep it separate from public ZIPs." if private else
                      "VCVH Mods, the selected animation names and IDs, Pixiv link and installation instructions are always included.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        def accept():
            if not selected():
                QMessageBox.information(dialog, "Selection", "Select at least one animation.")
                return
            try:
                E._name(name.text())
                if library:
                    if len(selected()) != 1 and not pack.isChecked():
                        raise VHError("Select one card for an individual edition, or explicitly enable the multi-card pack option.")
                    if collection.text().strip():
                        E._name(collection.text())
                if custom.isChecked() and len(message.toPlainText()) > 10000:
                    raise VHError("Use a custom message of at most 10,000 characters.")
            except VHError as e:
                QMessageBox.warning(dialog, "Mod name", str(e))
                return
            dialog.accept()
        v.addWidget(_row(_btn("Cancel", dialog.reject), _btn("Save edition" if library else "Export ZIP…", accept, "Primary")))
        if dialog.exec() != QDialog.Accepted:
            return
        if library:
            from vh_engine.ops import mod_library as L
            ids = selected()
            selected_cards = {r.card for r in records if r.id in ids}
            def saved(path):
                QMessageBox.information(self, "Local mod library", f"Saved inside VH data:\n{path}" if path is not None else "Dry run verified. No variant saved.")
            self.run(L.save, ids, name.text(), labels={c: labels[c] for c in selected_cards},
                     category=category.currentText(), collection=collection.text(), done=saved)
            return
        from pathlib import Path
        default_export = Path(__file__).resolve().parents[3] / "Exports"
        folder = QFileDialog.getExistingDirectory(self, "Save installable mod ZIP to", str(default_export if default_export.is_dir() else default_export.parent))
        if folder:
            def complete(path):
                if path is not None:
                    QMessageBox.information(self, "Export complete", f"Created:\n{path}\n\nCopy the included 0000 folder into a compatible installation.")
                else:
                    QMessageBox.information(self, "Dry run", "Selection verified. No ZIP was created.")
            ids = selected()
            selected_cards = {r.card for r in records if r.id in ids}
            if private:
                from vh_engine.ops import private_archive as P
                def private_done(path):
                    QMessageBox.information(self, "Private archive", f"Created:\n{path}\n\nKeep this archive for your own VH history. Do not upload to Nexus." if path is not None else "Dry run verified; no archive created.")
                self.run(P.export_private, ids, folder, name.text(),
                         labels={c: labels[c] for c in selected_cards}, done=private_done)
            else:
                self.run(E.export_mod, ids, folder, name.text(),
                         labels={c: labels[c] for c in selected_cards},
                         message=message.toPlainText() if custom.isChecked() else None,
                         include_manifest=manifest.isChecked(), done=complete)

    # ------------------------------------------------------------------ history
    def _tab_history(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.hist = QTableWidget(0, 4)
        self.hist.setHorizontalHeaderLabels(["Time", "What", "Card", "From"])
        _fit_columns(self.hist)
        self.hist.setAlternatingRowColors(True)
        self.hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.hist.verticalHeader().hide()
        v.addWidget(self.hist)
        self.hist_note = QLabel("Journal + backups: -")
        self.hist_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.hist_note)
        return w

    # ------------------------------------------------------------------ synchronization
    def _tab_sync(self):
        w = QWidget()
        v = QVBoxLayout(w)
        heading = QLabel("Animation library & integrity")
        heading.setObjectName("SectionTitle")
        v.addWidget(heading)
        self.sync_label = QLabel("Integrity is checked at startup or when you select Verify now / Check assets. No automatic asset writes.")
        self.sync_label.setWordWrap(True)
        v.addWidget(self.sync_label)
        self.sync_table = QTableWidget(0, 4)
        self.sync_table.setHorizontalHeaderLabels(["ID", "Animation", "Integrity", "Source"])
        self.sync_table.setAlternatingRowColors(True)
        self.sync_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.sync_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        _fit_columns(self.sync_table)
        v.addWidget(self.sync_table, 1)
        v.addWidget(_btn("Preview installed animation…", self.on_sync_preview))
        v.addWidget(_row(_btn("Verify now", lambda: self._scan_sync(True), "Primary"),
                         _btn("Rebuild selected", self.on_rebuild),
                         _btn("Restore registrations", self.on_resync), 1))
        v.addWidget(_btn("Unlink stale record…", self.on_unlink_stale))
        note = QLabel("Rebuild uses the saved source on current compatible resources. Mixed or missing bundles are blocked. "
                      "For an older installation, open Animations and Save source & settings with the original file.")
        note.setWordWrap(True)
        v.addWidget(note)
        return w

    def _scan_sync(self, fresh=False):
        if not self.ctx or self._busy or self._scan_job is not None:
            return
        from vh_engine.ops.autosync import scan
        ctx = self.ctx
        # Refresh the active resource group on startup or explicit check.
        try:
            active = ctx.game._active_root(fresh=fresh)
            if active != ctx.game.root:
                self._open_game(str(ctx.game.dir))
                return
        except Exception as e:
            self.sync_label.setText(f"Check unavailable: {e}")
            return
        job = Job(lambda: scan(ctx, fresh=fresh))
        self._scan_job = job
        def finish(result):
            self._scan_job = None
            self._jobs.discard(job)
            if self.ctx is not ctx or self._busy:
                return
            self._show_sync(result)
        def fail(msg):
            self._scan_job = None
            self._jobs.discard(job)
            if self.ctx is ctx:
                self.sync_label.setText(f"Check unavailable: {msg}")
        job.signals.done.connect(finish)
        job.signals.failed.connect(fail)
        self._start(job)

    def _show_sync(self, result):
        from vh_engine.studio.views import fill_table
        from vh_engine.studio.studio_actions import sync_snapshot
        rows, problems, signature = sync_snapshot(result, self.db)
        self.sync_label.setText(f"{result['count']} registered animations · {len(rows)} native replacements · "
                                f"{problems} need review · checked {time.strftime('%H:%M:%S')}")
        current = self.sync_table.currentRow()
        selected = self.sync_table.item(current, 0) if current >= 0 else None
        key = selected.text() if selected is not None else None
        with QSignalBlocker(self.sync_table):
            self.sync_table.clearSelection()
            self.sync_table.setCurrentCell(-1, -1)
            fill_table(self.sync_table, rows, _cell, _autosize)
            for index, row in enumerate(rows):
                if str(row[0]) == key:
                    self.sync_table.selectRow(index)
                    break
        previous, self._scan_signature = self._scan_signature, signature
        if previous is not None and previous != signature:
            log.info('Resource catalog changed; refreshing local names and animation list')
            self._load_names()
            self.refresh()

    def on_link_source(self):
        from vh_engine.ops.autosync import link_source
        from vh_engine.ops.video.cutin_flip import scaled_size
        source = self.cv_src.text()
        if not source:
            raise VHError("Choose the original video first.")
        if not self._confirm("Save this source and the current conversion settings for the selected animation? No animation will be changed."):
            return
        self.run(link_source, self.cut_card.value(), source, dict(n=self.cv_frames.value(), cell=self.cv_cell.value(),
                 duration=self.cv_dur.value(), size=scaled_size(self.cv_size.value(), self.cv_scale.value()), mode=self.cv_mode.currentData(),
                 sharp=self._sharp_options(), pop=self.cv_pop.isChecked(), offset_y=self.cv_offset_y.value(),
                  sd_scale=1.0 if self.cv_full_sd.isChecked() else 0.5, lossless=self.cv_hd_format.currentData(), sd_lossless=self.cv_sd_format.currentData(), reuse_exact_frames=self.cv_exact_reuse.isChecked(), reuse_static_regions=self.cv_region_reuse.isChecked(),
                 key_options=self._key_options(), motion_options=self._motion_options(), **({"matte_options": self._matte_options()} if self._matte_options() is not None else {})))

    def on_sync_preview(self):
        row=self.sync_table.currentRow()
        if row<0:
            QMessageBox.information(self,"Preview","Select an installed animation first.")
            return
        self.preview_installed_card(int(self.sync_table.item(row,0).text()))

    def on_rebuild(self):
        from vh_engine.ops.autosync import rebuild
        row = self.sync_table.currentRow()
        if row < 0:
            raise VHError("Select an animation first.")
        card = int(self.sync_table.item(row, 0).text())
        if self._confirm("Rebuild from the saved video on the CURRENT resources? Verify they are original and not another modification. "
                         "Only complete overwrites can be rebuilt; old backups will not be restored."):
            self.run(rebuild, card)

    def on_unlink_stale(self):
        from vh_engine.ops.autosync import unlink_stale
        row = self.sync_table.currentRow()
        if row < 0:
            QMessageBox.information(self, 'Unlink record', 'Select a native animation first.')
            return
        card = int(self.sync_table.item(row, 0).text())
        if not self._confirm('Archive this stale record? VH will verify that no tracked mod resources remain. Game files, saved source and backups will not change. Use Rebuild selected instead if you intend to rebuild directly from this record.'):
            return
        def done(path):
            if path:
                self.sync_table.removeRow(row)
                QMessageBox.information(self, 'Record archived', 'No game files changed. Record saved at:\n' + path)
        self.run(unlink_stale, card, done=done)

    # ------------------------------------------------------------------ refresh / resync
    def on_resync(self):
        from vh_engine.ops.tx import resync
        from vh_engine.studio.studio_actions import resync_report
        if not self.need_game():
            return
        def present(result):
            summary, issues = resync_report(result)
            log.info('%s', summary)
            for issue in issues:
                log.warning('%s', issue)
            if issues:
                visible = list(issues[:20])
                if len(issues) > 20:
                    visible.append(f'And {len(issues) - 20} more. See the activity log.')
                QMessageBox.warning(self, 'Sync review', '\n'.join(visible))
        self.run(resync, done=present)

    def refresh(self):
        from vh_engine.ops import cutin, runfx
        from vh_engine.studio.views import history_rows, fill_table
        if self.ctx is None or self._busy:
            return
        self._inv = None
        page = self.tabs.currentWidget()
        game, journal = self.ctx.game, self.ctx.journal
        try:
            if page is self.t_cards:
                self._card_search()
            elif page is self.t_cutin:
                self._fill_cards(self.cut_list, cutin.list_cards(game, journal))
            elif page is self.t_runfx:
                self._fill_cards(self.fx_list, runfx.list_cards(game, journal))
                first = self.fx_donors.item(0, 1) if self.fx_donors.rowCount() else None
                if first is None or (self.db and not first.text()):
                    self._fill_donors(runfx.list_effects(game))
            elif page is self.t_hist:
                fill_table(self.hist, history_rows(journal.load(), self.db), _cell, _autosize)
        except VHError as exc:
            log.error('%s', exc)

    def _fill_cards(self, lst, rows):
        from vh_engine.studio.views import STATUS, COLORS
        enabled = lst.updatesEnabled()
        lst.setUpdatesEnabled(False)
        try:
            lst.clear()
            for cid, state in rows:
                if state == 'game':
                    continue
                name = self.db.name(cid) if self.db else ''
                item = QListWidgetItem(f"●  {cid}  {name}    {STATUS.get(state, '-')}")
                if state in COLORS:
                    item.setForeground(QColor(COLORS[state]))
                item.setData(Qt.UserRole, cid)
                lst.addItem(item)
        finally:
            lst.setUpdatesEnabled(enabled)

    def _fill_donors(self, rows):
        from vh_engine.studio.views import donor_rows, fill_table
        fill_table(self.fx_donors, donor_rows(rows, self.db), _cell, _autosize)

def _crash(exc_type, exc, tb):
    from traceback import format_exception
    from vh_engine.installation.settings import history_home
    from tempfile import gettempdir
    from pathlib import Path
    diagnostic = ''.join(format_exception(exc_type, exc, tb))
    destination = None
    for directory in (history_home(), Path(gettempdir())):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            candidate = directory / 'gui_crash.log'
            candidate.write_text(diagnostic, encoding='utf-8')
            destination = candidate
            break
        except OSError:
            continue
    message = f'{exc_type.__name__}: {exc}\n\nLog: {destination or "unavailable"}'
    if QApplication.instance() is not None:
        QMessageBox.critical(None, 'VH crashed', message)
    elif sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, 'VH crashed', 0x10)
    elif sys.stderr is not None:
        sys.stderr.write(diagnostic)


def main(argv=None, game_dir=None, storage_locked=False, storage_reclaimed=0, update_applied=0):
    sys.excepthook = _crash
    try:
        app = QApplication(sys.argv if argv is None else argv)
        app.setStyle("Fusion")
        from .help_ui import studio_stylesheet
        app.setStyleSheet(studio_stylesheet())
        from vh_engine.installation.settings import setting
        from vh_engine.bootstrap.storage import maintain
        # The pre-1.3.14 launcher can load this GUI in the process that applied
        # the update. Refresh the simple package version for that first launch.
        import importlib
        import vh_engine
        global __version__
        __version__ = importlib.reload(vh_engine).__version__
        if not storage_locked:
            storage_reclaimed+=maintain()
        w = Main(game_dir or setting("VH_GAME"))
        w._storage_locked=storage_locked
        if storage_reclaimed:
            log.info("Automatic storage maintenance reclaimed %.1f MiB",storage_reclaimed/1024**2)
        if update_applied:
            w.status.setText(f"VH {__version__} — update applied ({update_applied} files)")
            log.info("Update applied successfully: VH %s (%s files)", __version__, update_applied)
        w.show()
        w.raise_()
        w.activateWindow()
        result = app.exec()
        if w._restart_requested and result == 0:
            from pathlib import Path
            from vh_engine.bootstrap.restart import spawn_restart
            try:
                spawn_restart(Path(__file__).resolve().parents[3])
            except Exception as exc:
                QMessageBox.warning(None, "VH Update", f"Automatic restart failed. The staged update is preserved. Open VH.bat manually.\n{exc}")
                return 1
        return result
    except Exception:
        _crash(*sys.exc_info())
        return 1


if __name__ == "__main__":
    sys.exit(main())
