"""Interactive source preview; builds dispatch through the existing guarded workspace."""
import json
import pickle
import sys
import tempfile
import time
from pathlib import Path
from PySide6.QtCore import Qt, QProcess, QProcessEnvironment, Signal, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QDialog,QLabel,QVBoxLayout,QHBoxLayout,QPushButton,QComboBox,QSlider,QProgressBar,QPlainTextEdit,QMessageBox)
from PIL import Image, ImageDraw
from vh_engine.imaging.preview import composite


def pixmap(im):
    im=im.convert('RGB')
    return QPixmap.fromImage(QImage(im.tobytes(),im.width,im.height,im.width*3,QImage.Format_RGB888).copy())


class ClickImage(QLabel):
    picked=Signal(float,float)
    def mousePressEvent(self,event):
        p=self.pixmap()
        if not p or p.isNull():
            return
        x=event.position().x()-(self.width()-p.width())/2
        y=event.position().y()-(self.height()-p.height())/2
        if 0<=x<p.width() and 0<=y<p.height():
            self.picked.emit(x/max(1,p.width()-1),y/max(1,p.height()-1))


def pick_region(parent, source, action):
    from vh_engine.ops.video.frames import sample
    raw=sample(source,1)
    if not raw:
        raise ValueError('No frames decoded')
    image=Image.fromarray(raw[0])
    display=image.copy()
    display.thumbnail((850,650))
    dialog=QDialog(parent)
    dialog.setWindowTitle('VH · Select first-frame region')
    layout=QVBoxLayout(dialog)
    label=QLabel('Click the background color' if action=='color' else
                 'Click inside the enclosed region to '+action+'. Select a near-background-color area, not its outline.')
    label.setWordWrap(True)
    layout.addWidget(label)
    canvas=ClickImage()
    canvas.setAlignment(Qt.AlignCenter)
    canvas.setPixmap(pixmap(display))
    layout.addWidget(canvas)
    result=[]
    def picked(x,y):
        x=min(1,max(0,x))
        y=min(1,max(0,y))
        if action == 'color':
            result.append(list(image.getpixel((round(x*(image.width-1)), round(y*(image.height-1))))))
        else:
            result.append([action,x,y])
        dialog.accept()
    canvas.picked.connect(picked)
    cancel=QPushButton('Cancel')
    cancel.clicked.connect(dialog.reject)
    layout.addWidget(cancel)
    dialog.exec()
    return result[0] if result else None


def edit_protect_masks(parent, source, existing):
    from copy import deepcopy
    from vh_engine.imaging.protection import validate_polygons
    from vh_engine.ops.video.frames import sample
    raw=sample(source,1)
    if not raw:
        raise ValueError("No frames decoded")
    image=Image.fromarray(raw[0]).convert("RGB")
    image.thumbnail((850,600))
    masks=deepcopy(existing)
    points=[]
    dialog=QDialog(parent)
    dialog.setWindowTitle("VH · Protect mask area")
    layout=QVBoxLayout(dialog)
    info=QLabel("Click around a detail, then Add polygon. Green areas preserve original pixels during background removal. Fixed source coordinates apply to all frames; review moving artwork.")
    info.setWordWrap(True)
    layout.addWidget(info)
    canvas=ClickImage()
    canvas.setAlignment(Qt.AlignCenter)
    layout.addWidget(canvas)
    status=QLabel()
    layout.addWidget(status)
    row=QHBoxLayout()
    add=QPushButton("Add polygon")
    undo=QPushButton("Undo")
    clear=QPushButton("Clear all")
    save=QPushButton("Apply masks")
    cancel=QPushButton("Cancel")
    for button in (add,undo,clear,save,cancel):
        row.addWidget(button)
    layout.addLayout(row)
    def coords(poly):
        return [(round(x*(image.width-1)),round(y*(image.height-1))) for x,y in poly]
    def redraw():
        overlay=Image.new("RGBA",image.size)
        draw=ImageDraw.Draw(overlay)
        for poly in masks:
            draw.polygon(coords(poly),fill=(0,200,100,80),outline=(0,255,130,255),width=2)
        xy=coords(points)
        if len(xy)>1:
            draw.line(xy,fill=(255,210,40,255),width=2)
        for x,y in xy:
            draw.ellipse((x-3,y-3,x+3,y+3),fill=(255,210,40,255))
        canvas.setPixmap(pixmap(Image.alpha_composite(image.convert("RGBA"),overlay)))
        status.setText(f"{len(masks)} masks · {len(points)} draft points")
        add.setEnabled(len(points)>=3 and len(masks)<32)
        save.setEnabled(not points)
    def picked(x,y):
        if len(points)<128 and len(masks)<32:
            points.append([x,y])
            redraw()
    def add_polygon():
        try:
            masks[:]=validate_polygons(masks+[points])
        except Exception as exc:
            QMessageBox.warning(dialog,"Invalid polygon",str(exc))
            return
        points.clear()
        redraw()
    def undo_last():
        if points:
            points.pop()
        elif masks:
            masks.pop()
        redraw()
    def clear_all():
        points.clear()
        masks.clear()
        redraw()
    canvas.picked.connect(picked)
    add.clicked.connect(add_polygon)
    undo.clicked.connect(undo_last)
    clear.clicked.connect(clear_all)
    save.clicked.connect(dialog.accept)
    cancel.clicked.connect(dialog.reject)
    redraw()
    return masks if dialog.exec()==QDialog.Accepted else None


class PreviewDialog(QDialog):
    def __init__(self,parent,args,duration,*,base_width=2750,initial_percent=100,offset_y=0):
        super().__init__(parent)
        self.setWindowTitle('VH · Animated preview')
        self.duration=duration
        self.frames=None
        self.base_width=base_width
        self.initial_framing=(initial_percent,offset_y)
        self.pop=bool(args.get('pop',False))
        self.framing_result=None
        self.settings_result=None
        self.build_requested=False
        self.approved_state=None
        self.render_state=None
        self.playhead=0.
        self.play_origin=0.
        self.clipping=[]
        self.safe_clipping=[]
        self.times=[]
        args=dict(args,framing_raw=True)
        self.base_args=args
        from vh_engine.bootstrap.storage import PreviewWork
        self.work = PreviewWork()
        self.work_path = Path(self.work.name)
        (self.work_path / "args.json").write_text(json.dumps(args), encoding="utf-8")
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("TORCH_FORCE_WEIGHTS_ONLY_LOAD", "1")
        self.process.setProcessEnvironment(env)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.worker_finished)
        self.process.errorOccurred.connect(self.process_error)
        self.pending = b""
        self.stage = "preview"
        self.cancelled = False
        self.missing = None
        self.attempted = set()
        self.failure = None
        self.started = time.monotonic()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.update_clock)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.advance)
        outer=QVBoxLayout(self)
        from PySide6.QtWidgets import QWidget,QScrollArea,QSplitter,QFrame
        area=QScrollArea()
        area.setAccessibleName('Preview and framing')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        area.setMinimumWidth(220)
        preview_body=QWidget()
        layout=QVBoxLayout(preview_body)
        area.setWidget(preview_body)
        from .preview_controls import PreviewControls
        self.edit_controls=PreviewControls(parent,args["source"])
        self.edit_controls.setMinimumWidth(250)
        self.resize(1200,850)
        self.info=QLabel('Processing selected frames without installing anything…')
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.status = QLabel("Starting preview worker…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.bar)
        self.elapsed = QLabel("Elapsed: 0 s")
        self.device = QLabel("Device: not loaded")
        layout.addWidget(self.elapsed)
        layout.addWidget(self.device)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(105)
        self.details.document().setMaximumBlockCount(250)
        layout.addWidget(self.details)
        row=QHBoxLayout()
        layout.addLayout(row)
        self.before=QLabel()
        self.after=QLabel()
        for title,canvas in [('Original',self.before),('Processed / game framing',self.after)]:
            column=QVBoxLayout()
            column.addWidget(QLabel(title))
            canvas.setAlignment(Qt.AlignCenter)
            canvas.setMinimumSize(300,300)
            column.addWidget(canvas)
            row.addLayout(column)
        controls=QHBoxLayout()
        layout.addLayout(controls)
        self.play=QPushButton('Play')
        self.play.setToolTip('Play or pause the animation preview; no game changes.')
        self.play.clicked.connect(self.toggle)
        controls.addWidget(self.play)
        self.bg=QComboBox()
        self.bg.setToolTip('Change the preview background to inspect transparency and edge artifacts. Does not change exported pixels.')
        self.bg.addItems(['checker','dark','light'])
        self.bg.currentTextChanged.connect(self.redraw)
        controls.addWidget(self.bg)
        self.seek=QSlider(Qt.Horizontal)
        self.seek.setToolTip('Scrub through sampled animation frames.')
        self.seek.valueChanged.connect(self.scrub)
        layout.addWidget(self.seek)
        from PySide6.QtWidgets import QCheckBox,QSpinBox,QGroupBox
        from .widgets import _row
        from .help_ui import tip
        from .appearance import settings
        self.viewport_settings=settings()
        self.framing_panel=QGroupBox("In-game framing preview — estimated camera, native zoom")
        panel=QVBoxLayout(self.framing_panel)
        self.framing_mode=QComboBox()
        self.framing_mode.addItem("Game viewport (estimated)",True)
        self.framing_mode.addItem("Full processed frame",False)
        tip(self.framing_mode,"Simulate the selected camera bounds using exported Spine motion, or view the uncropped processed image.")
        self.framing_mode.currentIndexChanged.connect(self.redraw)
        self.guide=QCheckBox("Safe area")
        self.guide.setChecked(True)
        tip(self.guide,"Show a 5% inner margin. Red viewport border indicates possible clipping.")
        self.guide.toggled.connect(self.redraw)
        panel.addWidget(_row(self.framing_mode,self.guide))
        def spin(low,high,value,suffix,help_text):
            control=QSpinBox()
            control.setRange(low,high)
            control.setValue(value)
            control.setSuffix(suffix)
            tip(control,help_text)
            return control
        self.framing_size=spin(25,200,initial_percent," %","Native skeleton display size relative to base width; no texture resampling.")
        self.framing_y=spin(-50,50,offset_y," %","Vertical position relative to animation height. Negative lowers the character, positive raises it. Keeps the original zoom curve.")
        self.framing_size.setSingleStep(1)
        panel.addWidget(_row(QLabel("Animation size"),self.framing_size,QLabel("Vertical position"),self.framing_y))
        self.viewport_w=spin(1000,16000,self.viewport_settings.value("framing/width",4800,int),"","Estimated visible world width; calibrate against a game screenshot. Does not affect exported animation.")
        self.viewport_h=spin(500,16000,self.viewport_settings.value("framing/height",2700,int),"","Estimated visible world height; independent of actual texture size.")
        self.viewport_y=spin(-8000,8000,self.viewport_settings.value("framing/center_y",0,int),"","Estimated camera center in world units, positive down. Only affects the simulation.")
        panel.addWidget(_row(QLabel("Camera W"),self.viewport_w,QLabel("H"),self.viewport_h,QLabel("Center Y"),self.viewport_y))
        save=QPushButton("Save camera")
        tip(save,"Remember these diagnostic camera settings locally for future previews. No game assets are changed.")
        save.clicked.connect(self.save_camera)
        reset=QPushButton("Reset framing")
        tip(reset,"Restore the animation size and vertical position used when opening this preview.")
        reset.clicked.connect(lambda:(self.framing_size.setValue(self.initial_framing[0]),self.framing_y.setValue(self.initial_framing[1])))
        self.fit_button=QPushButton("Fit to safe area")
        tip(self.fit_button,"Reduce display size only as needed to keep the entire visible animation within the 5% safe margin throughout playback.")
        self.fit_button.clicked.connect(self.fit_framing)
        self.apply_button=QPushButton("Apply framing")
        tip(self.apply_button,"Copy the chosen size and vertical position to render settings. Does not install, build or alter frame pixels.")
        self.apply_button.clicked.connect(self.apply_framing)
        panel.addWidget(_row(save,reset,self.fit_button))
        self.framing_status=QLabel("Camera estimates are not a verified Master Duel camera.")
        self.framing_status.setWordWrap(True)
        panel.addWidget(self.framing_status)
        self.first_clip=QPushButton("Go to first clipping")
        tip(self.first_clip,"Pause and inspect the first sample interval at risk of crossing the viewport edge.")
        self.first_clip.clicked.connect(self.jump_clip)
        panel.addWidget(self.first_clip)
        for control in (self.framing_size,self.framing_y,self.viewport_w,self.viewport_h,self.viewport_y):
            control.valueChanged.connect(self.update_framing)
        layout.addWidget(self.framing_panel)
        self.framing_panel.setEnabled(False)
        self.retry_button=QPushButton("Retry preview")
        self.retry_button.setToolTip("Retry the same settings after a failed model load or processing error. No game resources are changed.")
        self.retry_button.setEnabled(False)
        self.retry_button.clicked.connect(self.retry)
        controls.addWidget(self.retry_button)
        self.close_button=QPushButton('Cancel Preview')
        self.close_button.setToolTip('Cancel processing or close the preview; no game files are modified.')
        self.close_button.clicked.connect(self.reject)
        actions=QHBoxLayout()
        self.render_button=QPushButton("Reprocess preview")
        self.render_button.setToolTip("Render from original source with current cleanup and enhancement, not from processed thumbnails.")
        self.render_button.clicked.connect(self.reprocess)
        self.reset_button=QPushButton("Reset preview edits")
        self.reset_button.clicked.connect(self.reset_edits)
        self.build_button=QPushButton("Build animation")
        self.build_button.setToolTip("Approve latest successful preview and invoke the guarded animation builder.")
        self.build_button.clicked.connect(self.request_build)
        self.apply_button.setText("Apply settings")
        self.apply_button.setToolTip("Approve rendered settings and return to the editor without building.")
        for button in (self.render_button,self.reset_button,self.apply_button,self.build_button,self.close_button):
            actions.addWidget(button)
        # Independent scroll panes; drag the divider without reprocessing any frames.
        splitter=QSplitter(Qt.Horizontal)
        splitter.setObjectName('PreviewSplitter')
        splitter.setChildrenCollapsible(False)
        splitter.setOpaqueResize(False)
        splitter.addWidget(area)
        splitter.addWidget(self.edit_controls)
        splitter.setStretchFactor(0,3)
        splitter.setStretchFactor(1,2)
        splitter.setSizes([710,460])
        outer.addWidget(splitter,1)
        # Approval and build remain accessible even when either panel is scrolled.
        outer.addLayout(actions)
        self.edit_controls.changed.connect(self.settings_changed)
        self.render_state=self.edit_controls.snapshot()
        for w in (self.play,self.seek,self.bg):
            w.setEnabled(False)
        self.clock.start(500)
        self.start_preview()

    def python(self):
        exe = Path(sys.executable)
        console = exe.with_name("python.exe")
        return str(console if sys.platform == "win32" and console.is_file() else exe)

    def settings_changed(self):
        dirty=self.approved_state!=self.edit_controls.snapshot()
        ready=self.frames is not None and not dirty and self.process.state()==QProcess.NotRunning
        self.build_button.setEnabled(ready)
        self.apply_button.setEnabled(ready)
        if dirty and self.frames is not None:
            self.status.setText("Settings changed — reprocess before approving or building.")

    def request_build(self):
        self.approve(build=True)

    def approve(self,build=False):
        if (self.frames is None or self.process.state()!=QProcess.NotRunning
                or self.approved_state!=self.edit_controls.snapshot()):
            return
        self.settings_result=self.approved_state
        self.framing_result=(self.framing_size.value(),self.framing_y.value())
        self.build_requested=build
        self.timer.stop()
        self.accept()

    def reset_edits(self):
        if self.process.state()!=QProcess.NotRunning:
            return
        self.edit_controls.restore(self.edit_controls.initial)
        self.framing_size.setValue(self.initial_framing[0])
        self.framing_y.setValue(self.initial_framing[1])
        self.reprocess()

    def reprocess(self):
        if self.process.state()!=QProcess.NotRunning:
            return
        self.timer.stop()
        self.play.setText("Play")
        self.frames=None
        self.approved_state=None
        self.times=[]
        self.playhead=0.
        self.seek.setValue(0)
        self.before.clear()
        self.after.clear()
        self.info.setText("Reprocessing original source with selected settings…")
        for w in (self.play,self.seek,self.bg,self.framing_panel):
            w.setEnabled(False)
        self.cancelled=False
        self.attempted.clear()
        self.started=time.monotonic()
        self.close_button.setText("Cancel Preview")
        self.clock.start(500)
        self.render_state=self.edit_controls.snapshot()
        args=self.edit_controls.recipe(self.base_args)
        self.duration=args["duration"]
        self.pop=bool(args["pop"])
        try:
            from vh_engine.bootstrap.storage import PreviewWork
            fresh=PreviewWork()
            try:
                path=Path(fresh.name)
                (path/"args.json").write_text(json.dumps(args),encoding="utf-8")
            except Exception:
                fresh.cleanup()
                raise
            old=self.work
            self.work,self.work_path=fresh,path
            old.cleanup()
        except Exception as exc:
            self.error(str(exc))
            self.finish_ui()
            return
        self.start_preview()

    def start_preview(self):
        self.edit_controls.setEnabled(False)
        self.render_button.setEnabled(False)
        self.reset_button.setEnabled(False)
        self.build_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.retry_button.setEnabled(False)
        self.stage = "preview"
        self.missing = None
        self.failure = None
        self.pending = b""
        self.status.setText("Checking selected runtime…")
        self.bar.setRange(0, 0)
        self.process.start(self.python(), ["-u", "-m", "vh_engine.ops.video.preview", "--worker", str(self.work_path)])

    def retry(self):
        if self.process.state()!=QProcess.NotRunning or self.frames is not None:
            return
        self.reprocess()

    def update_clock(self):
        self.elapsed.setText(f"Elapsed: {int(time.monotonic()-self.started)} s")

    def read_output(self, final=False):
        self.pending += bytes(self.process.readAllStandardOutput())
        self.pending = self.pending.replace(b"\r", b"\n")
        lines = self.pending.split(b"\n")
        self.pending = b"" if final else lines.pop()
        for line in lines:
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            if text.startswith("VH_EVENT "):
                try:
                    event = json.loads(text[9:])
                    kind = event["kind"]
                    if kind == "missing":
                        self.missing = event["model"]
                    elif kind == "error":
                        self.failure = event["text"]
                    elif kind == "progress" and not self.cancelled:
                        message = event["text"]
                        i, n = event["i"], event["n"]
                        self.status.setText(message)
                        if message.startswith(("Device:","Matte device:","ViTMatte device:")):
                            self.device.setText(message)
                        if n and i is not None:
                            self.bar.setRange(0, 1000)
                            self.bar.setValue(min(1000, int(1000*i/n)))
                            self.bar.setFormat(f"{i:,} / {n:,} (%p%)")
                        else:
                            self.bar.setRange(0, 0)
                        continue
                except (ValueError, KeyError, TypeError):
                    pass
            self.details.appendPlainText(text)
            if self.stage == "install" and not self.cancelled:
                self.status.setText(text[-250:])

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.error("Could not start the local Python worker: " + self.process.errorString())
            self.finish_ui()

    def finish_ui(self):
        self.clock.stop()
        self.update_clock()
        self.bar.setRange(0,100)
        self.bar.setValue(100 if self.frames is not None else 0)
        self.bar.setFormat("%p%")
        self.close_button.setText("Close")
        self.close_button.setEnabled(True)
        self.retry_button.setEnabled(self.frames is None and not self.cancelled)
        self.edit_controls.setEnabled(True)
        self.render_button.setEnabled(True)
        self.reset_button.setEnabled(True)
        self.settings_changed()

    def worker_finished(self, code, exit_status):
        self.read_output(final=True)
        if self.cancelled:
            self.info.setText("Preview canceled. No game files changed. Valid downloads and partial model cache retained.")
            self.finish_ui()
            super().reject()
            return
        if self.stage == "install":
            if code == 0 and exit_status == QProcess.NormalExit:
                self.details.appendPlainText("Runtime verified. Retrying preview using installed packages.")
                self.start_preview()
                return
            self.error("Optional runtime installation failed. See installer output. Retry to check missing packages.")
            self.finish_ui()
            return
        if code == 3 and self.missing in {"esrgan", "enhancement", "matte", "vitmatte"}:
            model = self.missing
            if model in self.attempted:
                self.error("Runtime is still unavailable after installation. Review installer output.")
                self.finish_ui()
                return
            if QMessageBox.question(self, "Optional dependency required",
                    f"The {model} runtime is unavailable. Install missing packages in VH's local Python environment? "
                    "The installation log will appear here. Existing working GPU packages are retained.") != QMessageBox.Yes:
                self.error("Optional runtime installation declined.")
                self.finish_ui()
                return
            self.attempted.add(model)
            self.stage = "install"
            self.status.setText("Installing missing optional dependencies…")
            self.details.appendPlainText("Preparing optional runtime. Installer output follows.")
            self.bar.setRange(0,0)
            self.pending = b""
            self.process.start(self.python(), ["-u", "-m", "vh_engine.bootstrap.setup", "PreviewRuntime", model])
            return
        if code == 0 and exit_status == QProcess.NormalExit:
            try:
                # This private temporary file is written only by our local preview child.
                with (self.work_path / "result.pkl").open("rb") as f:
                    self.loaded(pickle.load(f))
                self.status.setText("Preview ready")
            except Exception as exc:
                self.error(str(exc))
        else:
            self.error(self.failure or f"Preview worker exited with code {code}. See details.")
        self.finish_ui()

    def reject(self):
        if self.process.state() == QProcess.NotRunning:
            self.clock.stop()
            self.timer.stop()
            super().reject()
            return
        self.cancelled = True
        self.close_button.setEnabled(False)
        if self.stage == "install":
            self.status.setText("Cancel requested. Finishing the current dependency preparation safely; preview will not start.")
        else:
            self.status.setText("Canceling read-only preview…")
            self.process.kill()

    def closeEvent(self,event):
        if self.process.state() != QProcess.NotRunning:
            self.reject()
            event.ignore()
        else:
            self.timer.stop()
            self.clock.stop()
            super().closeEvent(event)

    def error(self,message):
        self.frames=None
        self.approved_state=None
        self.build_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.info.setText('Preview failed: '+message)
        self.status.setText("Preview not completed")

    def loaded(self,frames):
        from vh_engine.imaging.framing import time_at
        if not isinstance(frames,(tuple,list)) or len(frames)!=3 or not frames[1] or len(frames[0])!=len(frames[1]) or len(frames[2])!=len(frames[1]):
            raise ValueError("Incomplete preview result")
        self.frames=frames
        self.approved_state=self.render_state
        self.times=[time_at(i,len(frames[1]),self.duration) for i in range(len(frames[1]))]
        self.seek.setRange(0,len(frames[1])-1)
        for w in (self.play,self.seek,self.bg,self.framing_panel):
            w.setEnabled(True)
        self.update_framing()

    def viewport(self):
        return self.viewport_w.value(),self.viewport_h.value(),self.viewport_y.value()

    def world_width(self):
        return round(self.base_width*self.framing_size.value()/100)

    def save_camera(self):
        for key,value in zip(("width","height","center_y"),self.viewport()):
            self.viewport_settings.setValue("framing/"+key,value)
        self.viewport_settings.sync()
        self.status.setText("Diagnostic camera settings saved locally")

    def update_framing(self,*_):
        if not self.frames:
            return
        from vh_engine.imaging.framing import clipped_frames
        stats=self.frames[2]
        args=(stats,self.world_width(),self.duration,self.pop,self.framing_y.value(),self.viewport())
        self.clipping=clipped_frames(*args)
        self.safe_clipping=clipped_frames(*args,margin=.05)
        if self.clipping:
            message=f"Possible clipping in {len(self.clipping)}/{len(stats)} sample intervals."
            color="#ff9b9b"
        elif self.safe_clipping:
            message=f"Within viewport; {len(self.safe_clipping)} intervals enter the 5% margin."
            color="#ffd083"
        else:
            message="All sample intervals fit inside the estimated safe area."
            color="#8ee3d3"
        self.framing_status.setText(message+" Camera is approximate; calibrate against the game.")
        self.framing_status.setStyleSheet("color:"+color)
        self.first_clip.setEnabled(bool(self.clipping))
        self.redraw()

    def fit_framing(self):
        if not self.frames:
            return
        from vh_engine.imaging.framing import fit_percent
        p=fit_percent(self.frames[2],self.base_width,self.duration,self.pop,self.framing_y.value(),
                      self.viewport(),self.framing_size.value())
        if p is None:
            QMessageBox.information(self,"Fit to safe area","No safe size in the current range. Adjust vertical position or the estimated camera bounds.")
        else:
            self.framing_size.setValue(p)

    def apply_framing(self):
        self.approve()

    def jump_clip(self):
        if self.clipping:
            self.timer.stop()
            self.play.setText("Play")
            self.seek.setValue(self.clipping[0])
            self.scrub(self.clipping[0])

    def scrub(self,index):
        if not self.times:
            return
        self.playhead=self.times[index]
        if self.timer.isActive():
            self.play_origin=time.monotonic()-self.playhead
        self.redraw()

    def toggle(self):
        if not self.frames:
            return
        if self.timer.isActive():
            self.timer.stop()
            self.play.setText('Play')
        else:
            self.play_origin=time.monotonic()-self.playhead
            self.timer.start(33)
            self.play.setText('Pause')

    def advance(self):
        from bisect import bisect_right
        self.playhead=min(self.duration,(time.monotonic()-self.play_origin)%(self.duration+.1))
        i=max(0,bisect_right(self.times,self.playhead)-1)
        blocked=self.seek.blockSignals(True)
        self.seek.setValue(i)
        self.seek.blockSignals(blocked)
        self.redraw()

    def redraw(self,*_):
        if not self.frames:
            return
        from vh_engine.imaging import framing as F
        before,after,stats=self.frames
        i=self.seek.value()
        a=stats[i]
        self.before.setPixmap(pixmap(before[i]))
        if self.framing_mode.currentData():
            image=F.render(after[i],a,self.world_width(),self.duration,self.pop,
                           self.framing_y.value(),self.playhead,self.viewport())
            shown=composite(image,self.bg.currentText())
            if self.guide.isChecked():
                F.draw_guides(shown,clipped=i in self.clipping)
        else:
            shown=composite(after[i],self.bg.currentText())
        self.after.setPixmap(pixmap(shown))
        self.info.setText(f'Frame {i+1}/{len(after)} · {self.playhead:.2f} s · {a["width"]} × {a["height"]} · Display size {self.framing_size.value()}% · Native zoom {"on" if self.pop else "off"} · No game files changed.')


class InstalledPreviewDialog(QDialog):
    """Play decoded live or archived atlas frames; not the Unity scene."""
    def __init__(self,parent,result,title,allow_select=False):
        super().__init__(parent)
        origin = "Saved animation preview" if result.get("source") == "archive" else "Catalog / installed preview"
        self.setWindowTitle("VH · "+origin+" — "+title)
        self.resize(650,660)
        self.frames=result["frames"]
        self.times=result["times"]
        self.result=result
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.advance)
        self.playing=False
        layout=QVBoxLayout(self)
        self.mode=result.get("mode","flipbook")
        description=result.get("note") or "Live installed texture frames. Unity camera, shaders and skeleton motion are not simulated."
        note=QLabel(f'ID {result["card"]} • {result["quality"]} • Clip {result["clip"]} • '+description)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.image=QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.image,1)
        self.info=QLabel()
        layout.addWidget(self.info)
        self.seek=QSlider(Qt.Horizontal)
        self.seek.setRange(0,len(self.frames)-1)
        self.seek.setToolTip('Scrub through sampled animation frames.')
        self.seek.valueChanged.connect(self.redraw)
        layout.addWidget(self.seek)
        controls=QHBoxLayout()
        self.play=QPushButton("Play")
        self.play.setToolTip('Play or pause the animation preview; no game changes.')
        self.play.clicked.connect(self.toggle)
        self.play.setEnabled(self.mode!="atlas" and len(self.frames)>1)
        controls.addWidget(self.play)
        self.bg=QComboBox()
        self.bg.setToolTip('Change the preview background to inspect transparency and edge artifacts. Does not change exported pixels.')
        self.bg.addItems(["checker","dark","light"])
        self.bg.currentTextChanged.connect(self.redraw)
        controls.addWidget(QLabel("Background"))
        controls.addWidget(self.bg)
        if allow_select:
            choose=QPushButton(f"Use ID {result['card']} as target")
            choose.setToolTip("Select this exact printing in Animations. Does not build or modify anything.")
            choose.clicked.connect(self.accept)
            controls.addWidget(choose)
        close=QPushButton("Close")
        close.clicked.connect(self.reject)
        controls.addWidget(close)
        layout.addLayout(controls)
        self.finished.connect(lambda _:self.timer.stop())
        self.redraw()
    def redraw(self,*_):
        i=self.seek.value()
        self.image.setPixmap(pixmap(composite(self.frames[i],self.bg.currentText())))
        w,h=self.result["dimensions"]
        if self.mode=="atlas":
            self.info.setText(f'Texture page {i+1}/{len(self.frames)} — {self.result["page_names"][i]} (not animation)')
        elif self.mode=="spine":
            self.info.setText(f'Approximate pose {i+1}/{len(self.frames)} · {self.times[i]:.2f}/{self.times[-1]:.2f} s')
        else:
            self.info.setText(f'Frame {i+1}/{len(self.frames)} · {self.times[i]:.2f}/{self.times[-1]:.2f} s · Stored {w} × {h}px (scaled for preview)')
        if self.playing:
            self.schedule()
    def schedule(self):
        i=self.seek.value()
        gap=(self.times[i+1]-self.times[i]) if i+1<len(self.times) else (self.times[-1]-self.times[-2])
        self.timer.start(max(1,round(1000*gap)))
    def toggle(self):
        self.playing=not self.playing
        self.play.setText("Pause" if self.playing else "Play")
        if self.playing:
            self.schedule()
        else:
            self.timer.stop()
    def advance(self):
        if self.playing:
            self.seek.setValue((self.seek.value()+1)%len(self.frames))
