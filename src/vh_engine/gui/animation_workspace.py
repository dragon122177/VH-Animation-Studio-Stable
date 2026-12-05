"""Animation, image processing, Spine import and texture editing workspace."""
import logging
import os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFrame, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QMessageBox, QPlainTextEdit, QSpinBox, QVBoxLayout)
from vh_engine.errors import VHError
from .widgets import (FilePick, _btn, _card_spin, _editor_panel, _form_card,
                      _heading, _mode_box, _row)

log = logging.getLogger("vh_engine")


class AnimationWorkspace:
    def _tab_cutin(self):
        from vh_engine.ops import cutin as C
        left = QVBoxLayout()
        left.setContentsMargins(12, 12, 12, 12)
        self.cut_list = QListWidget()
        self.cut_list.itemClicked.connect(lambda it: self.cut_card.setValue(it.data(Qt.UserRole)))
        left.addWidget(_heading("Your animations", "PanelTitle"))
        left.addWidget(_heading("Select a card to edit its animation."))
        left.addWidget(self.cut_list, 1)
        self.cut_list.itemDoubleClicked.connect(self.on_installed_double_click)
        left.addWidget(_btn("Preview installed animation…", self.on_installed_preview, "Primary"))

        right = QVBoxLayout()
        g, f = _form_card("01  /  Animation target")
        self.cut_card = _card_spin()
        self.cut_donor = _card_spin(C.DEFAULT_DONOR, "donor")
        self.cut_force = QCheckBox("Replace the game's own cut-in")
        f.addRow("Card ID", self.cut_card)
        f.addRow("Donor card ID", self.cut_donor)
        f.addRow("", self.cut_force)
        self.cut_borrow_btn = _btn("Borrow", lambda: self.run(C.borrow, self.cut_card.value(), self.cut_donor.value(),
                                                            force=self.cut_force.isChecked()), "Primary")
        self.cut_clone_btn = _btn("Clone (editable copy)", lambda: self.run(C.clone, self.cut_card.value(),
                                                                           self.cut_donor.value(), force=self.cut_force.isChecked()))
        f.addRow(_row(self.cut_borrow_btn, self.cut_clone_btn,
                      _btn("Restore original", self.on_cut_remove, "Danger"), 1))
        hint = QLabel("Borrow = donor's animation on your card. Clone = editable donor copy. For direct video replacement, use the checkbox below.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#8a8f98")
        f.addRow(hint)
        right.addWidget(g)

        g, f = _form_card("02  /  Source & image processing")
        self.cv_src = FilePick("Video", "Video (*.mp4 *.webm *.mov *.gif);;All (*)", allow_folder=True)

        self.cv_mode = _mode_box()
        self.cv_mode.setToolTip("Full: keep everything. Square: center crop. White/native: pick any solid chroma color. Subject cut-out: local AI segmentation for complex backgrounds.")
        self.cv_frames = QSpinBox()
        self.cv_frames.setRange(4, 200)
        self.cv_frames.setValue(48)
        self.cv_cell = QSpinBox()
        self.cv_cell.setRange(0, 4096)
        self.cv_cell.setSpecialValueText("Original")
        self.cv_cell.setValue(0)
        self.cv_cell.setToolTip("Original keeps decoded source pixels; manual values resize the frame. Atlas limits still apply.")
        self.cv_full_sd = QCheckBox("Same resolution in SD and HD")
        self.cv_full_sd.setChecked(True)
        self.cv_full_sd.setToolTip("Prevent the SD texture from being reduced to half size.")
        self.cv_hd_format=QComboBox()
        self.cv_sd_format=QComboBox()
        from .help_ui import combo_help
        for control in (self.cv_hd_format,self.cv_sd_format):
            control.addItem("RGBA32 — uncompressed",True)
            control.addItem("BC7 — compressed",False)
            control.setToolTip("Choose independently. RGBA32 avoids texture compression (512 MiB per page); BC7 uses about one quarter of texture memory with some loss. Resolution and timing do not change. No automatic format fallback.")
            combo_help(control,{True:"RGBA32: uncompressed texture, maximum 512 MiB per page. No BC7 compression.",False:"BC7: roughly one quarter of RGBA32 texture memory; some precision loss, same pixel dimensions and timing."})
        self.cv_dur = QDoubleSpinBox()
        self.cv_dur.setRange(0.4, 15.0)
        self.cv_dur.setValue(8.0)
        self.cv_size = QSpinBox()
        self.cv_size.setRange(500, 8000)
        self.cv_size.setValue(2750)
        self.cv_size.setToolTip("Base width in game units: 4800 = full-screen reference; 2750 = subject reference")
        self.cv_scale = QSpinBox()
        self.cv_scale.setRange(25, 200)
        self.cv_scale.setSingleStep(5)
        self.cv_scale.setSuffix(" %")
        self.cv_scale.setValue(100)
        self.cv_scale.setToolTip("In-game size relative to base width; does not change texture resolution.")
        self.cv_offset_y=QSpinBox()
        self.cv_offset_y.setRange(-50,50)
        self.cv_offset_y.setSuffix(" %")
        self.cv_offset_y.setValue(0)
        self.cv_offset_y.setToolTip("Vertical position relative to animation height. Negative lowers the character; positive raises it. Native skeleton translation only; original zoom curve retained.")
        self.cv_pop = QCheckBox("Konami pop-in zoom")
        self._pop_explicit = False
        self.cv_pop.clicked.connect(lambda _: setattr(self, "_pop_explicit", True))
        self.cv_pop.setToolTip("Original game-style 0.70 → 0.95 → 1.10 scale curve. Independent of your custom entrance.")
        self.cv_pop.setChecked(False)
        f.addRow(self.cv_pop)

        self.cv_mode.currentIndexChanged.connect(self._cut_mode_defaults)
        self.cv_native = QCheckBox("Replace existing animation (no donor)")
        self.cv_native.setToolTip("Use existing compatible bundles. No donor is copied. Restore is allowed only if integrity checks pass.")
        self.cv_native.toggled.connect(self._sync_cut_native_mode)
        self.cv_sharp = QComboBox()
        for label, value in [("Original quality", False), ("Sharpen (native)", True),
                             ("Real-ESRGAN (anime)", "esrgan"), ("AnimeVideo v3 - Fast (2.5 MB)", "animevideo"),
                             ("APISR RRDB 2x (18 MB)", "apisr2"), ("APISR RRDB 4x (18 MB)", "apisr4"),
                             ("APISR DAT 4x - Experimental (87 MB)", "apisrdat")]:
            self.cv_sharp.addItem(label, value)
        self.cv_sharp.setToolTip("Optional models download verified weights on first use. Close VH and run VH-Install-Sharpening.bat if the runtime is missing. CUDA is used when available. Models restore individual frames; review motion consistency.")
        self.cv_sharp_strength = QSpinBox()
        self.cv_sharp_strength.setRange(0,100)
        self.cv_sharp_strength.setValue(100)
        self.cv_sharp_strength.setSuffix("%")
        self.cv_sharp_strength.setToolTip("Blend the restored RGB with the original at the chosen output resolution. Alpha and geometry are unchanged.")
        f.addRow("Enhancement", self.cv_sharp)
        f.addRow("Enhancement intensity", self.cv_sharp_strength)
        f.addRow(_btn("Use custom local Real-ESRGAN weights… (optional)", self.on_esrgan_weights))
        f.addRow("Source", self.cv_src)
        f.addRow("Mode", self.cv_mode)
        self.cv_key_color = [255,255,255]
        self.cv_key_seeds = []
        self.cv_protect_masks = []
        self.cv_tolerance = QSpinBox()
        self.cv_tolerance.setRange(0,100)
        self.cv_tolerance.setValue(20)
        self.cv_edge = QSpinBox()
        self.cv_edge.setRange(0,3)
        self.cv_edge.setValue(1)
        self.cv_despill = QSpinBox()
        self.cv_despill.setRange(0,100)
        self.cv_despill.setSuffix("%")
        self.cv_despill.setToolTip("Remove spill of the sampled color near the matte boundary. Neutral keys have no hue to suppress.")
        self.cv_feather = QSpinBox()
        self.cv_feather.setRange(0,3)
        self.cv_feather.setSuffix(" px")
        self.cv_feather.setToolTip("Soften the matte inward, in source pixels. Use sparingly for fine lineart.")
        self.cv_shrink = QSpinBox()
        self.cv_shrink.setRange(0,3)
        self.cv_shrink.setSuffix(" px")
        self.cv_shrink.setToolTip("Contract the foreground matte in source pixels; may remove delicate details.")
        self.cv_enclosed = QCheckBox("Remove all enclosed background (may remove matching artwork)")
        self.cv_key_status = QLabel("White · no selected regions")
        self.cv_key_group = QGroupBox("Chroma key / background refinement")
        key_layout = QVBoxLayout(self.cv_key_group)
        key_layout.addWidget(_row(QLabel("Tolerance"),self.cv_tolerance,QLabel("Edge radius"),self.cv_edge,1))
        key_layout.addWidget(_row(QLabel("Despill"),self.cv_despill,1))
        key_layout.addWidget(_row(QLabel("Edge feather"),self.cv_feather,QLabel("Mask shrink"),self.cv_shrink,1))
        key_layout.addWidget(self.cv_enclosed)
        key_layout.addWidget(_row(_btn("Pick color…",lambda:self.on_pick_key("color")),
                                  _btn("Remove region…",lambda:self.on_pick_key("remove")),
                                  _btn("Protect region…",lambda:self.on_pick_key("protect")),1))
        key_layout.addWidget(_row(self.cv_key_status,_btn("Reset",self.on_reset_key),1))
        hint = QLabel("Select enclosed regions on the first frame. Tracking uses overlap between frames; review motion for lost matches. Use Pick color for any background hue. Despill targets that hue; feather and shrink act in source pixels. Color tolerance can also remove similarly colored artwork.")
        hint.setWordWrap(True)
        key_layout.addWidget(hint)
        f.addRow(self.cv_key_group)
        self.cv_matte_group=QGroupBox("AI cut-out / edge refinement")
        from PySide6.QtWidgets import QFormLayout
        matte_form=QFormLayout(self.cv_matte_group)
        self.cv_matte_model=QComboBox()
        for label,value,tip in [
            ("ISNet Anime — original","isnet-anime","Original anime-focused model. Best starting point for drawn characters; keeps the established behavior."),
            ("BiRefNet Lite — faster","birefnet-general-lite","Lighter general segmentation model. Try for quick previews of creatures and complex backgrounds."),
            ("BiRefNet HQ — general","birefnet-general","Full general BiRefNet model; higher compute and memory than Lite. Not the separate HR Matting checkpoint.")]:
            self.cv_matte_model.addItem(label,value)
            self.cv_matte_model.setItemData(self.cv_matte_model.count()-1,tip,Qt.ToolTipRole)
        self.cv_matte_model.currentIndexChanged.connect(lambda i:self.cv_matte_model.setToolTip(self.cv_matte_model.itemData(i,Qt.ToolTipRole)))
        self.cv_matte_model.setToolTip(self.cv_matte_model.itemData(0,Qt.ToolTipRole))
        matte_form.addRow("AI model",self.cv_matte_model)
        self.cv_matte_edge=QComboBox()
        for label,value,tip in [
            ("Off — base mask","off","No second model. Fastest and closest to the original VH behavior."),
            ("ViTMatte Light — 3 px","light","Refines uncertain alpha near the border, using a 3-pixel guide radius and local context. Optional download."),
            ("ViTMatte Strong — 8 px","strong","Wider 8-pixel guide radius for difficult edges. May alter fine silhouettes; always preview.")]:
            self.cv_matte_edge.addItem(label,value)
            self.cv_matte_edge.setItemData(self.cv_matte_edge.count()-1,tip,Qt.ToolTipRole)
        self.cv_matte_edge.currentIndexChanged.connect(lambda i:self.cv_matte_edge.setToolTip(self.cv_matte_edge.itemData(i,Qt.ToolTipRole)))
        self.cv_matte_edge.setToolTip(self.cv_matte_edge.itemData(0,Qt.ToolTipRole))
        matte_form.addRow("Edge refinement",self.cv_matte_edge)
        self.cv_matte_temporal=QCheckBox("Gentle temporal stabilization")
        self.cv_matte_temporal.setToolTip("Blend only partially transparent pixels with nearly unchanged color and alpha. Moving or clear/opaque pixels are untouched. Off by default; check flames and fast motion.")
        matte_form.addRow(self.cv_matte_temporal)
        self.cv_matte_framing=QCheckBox("Keep original framing")
        self.cv_matte_framing.setToolTip("Keep source canvas and aspect ratio instead of the shared square subject crop. Render resolution setting still applies.")
        matte_form.addRow(self.cv_matte_framing)
        help_button=_btn("ⓘ How to choose…",lambda:QMessageBox.information(self,"Background removal guide",
            "Solid color background: use White/native and Pick color for chroma key. This usually preserves colored fire and lightning best.\n\n"
            "Complex background: start with ISNet Anime, compare BiRefNet Lite and HQ using Animated preview.\n\n"
            "ViTMatte: optional second AI model for uncertain edges, not a replacement for chroma key. Light first; Strong can remove fine details. "
            "Model weights download only when selected. All AI inference is local. CUDA is used when the installed runtime supports it; otherwise CPU.\n\n"
            "Temporal stabilization: optional gentle anti-flicker for still edges. Keep original framing: avoids the square crop. "
            "AI matte preserves source RGB where alpha remains visible; use chroma despill for actual background color contamination. "
            "Separate image enhancement can still change RGB if enabled."))
        matte_form.addRow(help_button)
        self.cv_mode.currentIndexChanged.connect(lambda _:self.cv_matte_group.setEnabled(self.cv_mode.currentData()=="matte"))
        self.cv_matte_group.setEnabled(self.cv_mode.currentData()=="matte")
        f.addRow(self.cv_matte_group)
        self.cv_mask_group=QGroupBox('Manual protection · both removal engines')
        mask_layout=QVBoxLayout(self.cv_mask_group)
        self.cv_mask_status=QLabel('No fixed source masks')
        mask_layout.addWidget(_row(_btn('Protect mask area…',self.on_protect_masks),self.cv_mask_status,1))
        f.addRow(self.cv_mask_group)
        self.cv_mode.currentIndexChanged.connect(lambda _:self.cv_mask_group.setEnabled(self.cv_mode.currentData() in ('white','matte')))
        self.cv_mask_group.setEnabled(self.cv_mode.currentData() in ('white','matte'))
        self.cv_tolerance.setToolTip("Color distance threshold for chroma key. Higher values remove more matching colors and can erase artwork.")
        self.cv_edge.setToolTip("Search radius around the chroma mask boundary, in source pixels.")
        self.cv_enclosed.setToolTip("Also remove enclosed areas matching the selected background color; may remove similarly colored subject details.")
        self.cv_frames.setToolTip("Number of sampled animation frames. Exact reuse can reduce stored atlas images, but never removes timeline samples. More unique frames increase texture memory.")
        self.cv_dur.setToolTip("Playback duration in seconds; does not change the source frame count.")
        right.addWidget(g)
        motion, ml = _form_card("03  /  Motion & composition")
        self.cv_overlay = FilePick("Overlay", "Media (*.mp4 *.webm *.mov *.gif *.png *.apng *.webp);;All (*)")
        self.cv_blend = QComboBox()
        for label, value in [("Original alpha / transparent", "alpha"), ("Remove black · light effects", "black"),
                             ("Remove white · dark effects", "white"), ("Normal", "normal")]:
            self.cv_blend.addItem(label,value)
        self.cv_opacity = QSpinBox()
        self.cv_opacity.setRange(0,100)
        self.cv_opacity.setValue(100)
        self.cv_entrance = QComboBox()
        for label,value in [("None","none"),("Fade in","fade"),("Slide from left","slide_left"),
                            ("Slide from right","slide_right"),("Slide from top","slide_up"),
                            ("Slide from bottom","slide_down"),("Wipe from left","wipe_left"),
                            ("Wipe from right","wipe_right"),("Wipe from bottom","wipe_up"),("Zoom in","zoom")]:
            self.cv_entrance.addItem(label,value)
        self.cv_entrance_time = QDoubleSpinBox()
        self.cv_entrance_time.setRange(.05,5.0)
        self.cv_entrance_time.setSingleStep(.1)
        self.cv_entrance_time.setValue(.6)
        self.cv_backdrop = FilePick("Background", "Media (*.mp4 *.webm *.mov *.gif *.png *.apng *.webp);;All (*)")
        self.cv_backdrop_scale = QSpinBox()
        self.cv_backdrop_scale.setRange(5,100)
        self.cv_backdrop_scale.setValue(100)
        self.cv_backdrop_opacity = QSpinBox()
        self.cv_backdrop_opacity.setRange(0,100)
        self.cv_backdrop_opacity.setValue(100)
        ml.addRow("Entrance animation",self.cv_entrance)
        ml.addRow("Entrance seconds",self.cv_entrance_time)
        ml.addRow("Square background (optional)",self.cv_backdrop)
        ml.addRow("Background size (%)",self.cv_backdrop_scale)
        ml.addRow("Background opacity (%)",self.cv_backdrop_opacity)
        ml.addRow(_row(_btn("Clear background",lambda:self.cv_backdrop.edit.clear()),
                       _btn("Inspect original game scene…",self.on_inspect_scene)))
        bg_hint = QLabel("Use a transparent character mode to see the background. Choose your own media or a locally extracted game asset. The inspector identifies candidates; it does not guess or automatically substitute a game asset.")
        bg_hint.setWordWrap(True)
        ml.addRow(bg_hint)
        ml.addRow("Overlay (optional)",self.cv_overlay)
        ml.addRow("Blend",self.cv_blend)
        ml.addRow("Opacity (%)",self.cv_opacity)
        ml.addRow(_btn("Clear overlay",lambda:self.cv_overlay.edit.clear()))
        hint = QLabel("Overlay loops on top of the processed frame. Use black key for light effects. Entrance is included in the selected duration, not added to it.")
        hint.setWordWrap(True)
        ml.addRow(hint)
        from .help_ui import combo_help
        combo_help(self.cv_blend,{"alpha":"Preserve the overlay's alpha channel.","black":"Remove dark/black background for light effects.","white":"Remove light/white background for dark effects.","normal":"Use ordinary overlay composition."})
        combo_help(self.cv_entrance,{"none":"No custom entrance.","fade":"Fade the subject into view.","slide_left":"Slide in from the left.","slide_right":"Slide in from the right.","slide_up":"Slide in from the top.","slide_down":"Slide in from the bottom.","wipe_left":"Reveal from the left.","wipe_right":"Reveal from the right.","wipe_up":"Reveal from the bottom.","zoom":"Zoom in during the chosen entrance time."})
        combo_help(self.cv_sharp,{False:"No image enhancement.",True:"Native sharpening; increases edge contrast.","esrgan":"Anime Real-ESRGAN restoration; optional model and runtime.","animevideo":"Fast AnimeVideo v3 model; compare restored lineart.","apisr2":"APISR RRDB 2x model; optional local AI restoration.","apisr4":"APISR RRDB 4x model; optional local AI restoration.","apisrdat":"Experimental APISR DAT 4x; heavier restoration. Preview before building."})
        right.addWidget(motion)
        g, f = _form_card("04  /  Render settings")
        self.cv_mode.currentIndexChanged.connect(lambda _: self.cv_key_group.setEnabled(self.cv_mode.currentData()=="white"))
        self.cv_src.edit.textChanged.connect(lambda _: self.on_reset_key())
        self.cv_src.edit.textChanged.connect(lambda _: self._reset_protect_masks())
        f.addRow("Frame count", self.cv_frames)
        f.addRow("Frame resolution", self.cv_cell)
        f.addRow(self.cv_full_sd)
        f.addRow("HD texture format",self.cv_hd_format)
        f.addRow("SD texture format",self.cv_sd_format)
        self.cv_exact_reuse=QCheckBox("Reuse identical atlas frames")
        self.cv_exact_reuse.setChecked(True)
        self.cv_exact_reuse.setToolTip("Store only byte-identical final RGBA images once. All timeline samples and timestamps remain. Native Spine references; no VH runtime in exported ZIPs. Uncheck for traditional packing if a card is incompatible.")
        f.addRow(self.cv_exact_reuse)
        self.cv_region_reuse=QCheckBox("Adaptive static region reuse (experimental)")
        self.cv_region_reuse.setChecked(True)
        self.cv_region_reuse.setToolTip("Only exact final RGBA patches, including surrounding guard pixels, are shared. Applies independently to native RGBA32 qualities; supports existing multiple pages and separate SD/HD resolution. Selects separately for HD/SD; requires 25% savings if ordinary packing fits, otherwise any valid exact regional layout within safety limits. Motion, frame count and duration unchanged. Uncheck for standard native flipbook packing.")
        f.addRow(self.cv_region_reuse)
        f.addRow("Duration (seconds)", self.cv_dur)
        f.addRow("Animation size", self.cv_scale)
        f.addRow("Vertical position",self.cv_offset_y)
        f.addRow("Base width (advanced)", self.cv_size)
        f.addRow(self.cv_native)
        actions = QFrame()
        actions.setObjectName("ActionBar")
        action_layout = QHBoxLayout(actions)
        action_layout.setContentsMargins(10, 8, 10, 8)
        self.cv_reuse_preview=QCheckBox("Reuse preview for build")
        self.cv_reuse_preview.setChecked(True)
        self.cv_reuse_preview.setToolTip("Keep the latest successful preview's full-resolution RGBA frames in a private temporary folder (up to 2 GiB). Build reuses them only if source content, settings and model fingerprints match. Uncheck to force reprocessing. Nothing is exported.")
        self.cv_reuse_preview.toggled.connect(lambda enabled: None if enabled else self._clear_preview_cache())
        f.addRow(self.cv_reuse_preview)
        action_layout.addWidget(_btn("Animated preview…", self.on_preview))
        action_layout.addWidget(_btn("Save source & settings", self.on_link_source))
        action_layout.addStretch(1)
        action_layout.addWidget(_btn("Build animation", self.on_cut_video, "Primary"))
        self.cv_mode.setCurrentIndex(2)
        self.cv_cell.setValue(0)
        self.cv_pop.setChecked(False)
        self.cv_native.setChecked(True)
        right.addWidget(g)

        self._add_spine_workspace(right)
        right.addStretch(1)
        return _editor_panel(left, right, actions)

    def _add_spine_workspace(self, layout):
        self.mp_src = FilePick("Spine source", "Spine / bundle / zip (*)", allow_folder=True)
        sections = (
            ("05  /  Spine import", "Choose a Spine 4.x folder, ZIP or bundle. For batch imports use P<game ID>, a mapped passcode or cards.json. Existing cut-ins are skipped.",
             self.mp_src, (("Import to this card", self.on_spine_card, "Primary"),
                           ("Import all", self.on_spine_all, None),
                           ("Check installed", self.on_spine_check, None))),
            ("Reskin (clones only)", "Export the atlas and texture pages, paint inside their regions, keep their dimensions and import the PNGs.",
             None, (("Export textures…", self.on_reskin_export, None),
                    ("Import PNGs…", self.on_reskin_import, None))),
        )
        for title, description, source, commands in sections:
            card, form = _form_card(title)
            form.addRow(_heading(description))
            if source is not None:
                form.addRow("Source", source)
            buttons = [_btn(*command) for command in commands]
            form.addRow(_row(*buttons, 1))
            layout.addWidget(card)

    def _sharp_options(self):
        mode = self.cv_sharp.currentData()
        intensity = self.cv_sharp_strength.value()
        if mode is False or intensity == 100:
            return mode
        return {"model": mode, "intensity": intensity}

    def on_esrgan_weights(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select existing Real-ESRGAN anime_6B weights", "", "Model (*.pth)")
        if path:
            os.environ["VH_ESRGAN"] = path
            self.cv_sharp.setCurrentIndex(self.cv_sharp.findData("esrgan"))
            self.cv_sharp.setToolTip("Model selected for this session: " + path)

    def _motion_options(self):
        source = self.cv_overlay.text()
        mode = self.cv_entrance.currentData()
        backdrop = self.cv_backdrop.text()
        if not source and not backdrop and mode == "none":
            return None
        return dict(overlay=source, blend=self.cv_blend.currentData(), opacity=self.cv_opacity.value()/100,
                    entrance=mode, seconds=self.cv_entrance_time.value(), backdrop=backdrop,
                    backdrop_scale=self.cv_backdrop_scale.value()/100, backdrop_opacity=self.cv_backdrop_opacity.value()/100)

    def on_inspect_scene(self):
        from vh_engine.ops.scene_inspect import inspect_scene
        def show(report):
            import json
            dialog = QDialog(self)
            dialog.setWindowTitle("VH · Original game scene inspection")
            layout = QVBoxLayout(dialog)
            info = QLabel("Read-only report. Candidate names are clues, not confirmed backgrounds. Copy the report to identify the original resource.")
            info.setWordWrap(True)
            layout.addWidget(info)
            output = QPlainTextEdit()
            output.setReadOnly(True)
            output.setPlainText(json.dumps(report,ensure_ascii=False,indent=2))
            layout.addWidget(output)
            layout.addWidget(_btn("Close",dialog.accept))
            dialog.resize(850,650)
            dialog.exec()
        self.run(inspect_scene,self.cut_card.value(),done=show)

    def _matte_options(self):
        if self.cv_mode.currentData()!="matte":
            return None
        return dict(model=self.cv_matte_model.currentData(),edge=self.cv_matte_edge.currentData(),
                    temporal=self.cv_matte_temporal.isChecked(),keep_framing=self.cv_matte_framing.isChecked(),
                    **({'protect_masks':self.cv_protect_masks} if self.cv_protect_masks else {}))

    def _key_options(self):
        if self.cv_mode.currentData() != "white":
            return None
        return dict(color=list(self.cv_key_color), tolerance=self.cv_tolerance.value(),
                    enclosed=self.cv_enclosed.isChecked(), edge=self.cv_edge.value(),
                    seeds=[list(seed) for seed in self.cv_key_seeds],
                    despill=self.cv_despill.value(), feather=self.cv_feather.value(),
                    shrink=self.cv_shrink.value(),
                    **({'protect_masks':self.cv_protect_masks} if self.cv_protect_masks else {}))

    def _key_status(self):
        self.cv_key_status.setText(f"RGB {tuple(self.cv_key_color)} · {len(self.cv_key_seeds)} selected regions")
        self.cv_mask_status.setText(f"{len(self.cv_protect_masks)} fixed source masks")

    def _reset_protect_masks(self):
        self.cv_protect_masks=[]
        self._key_status()

    def on_protect_masks(self):
        from .video_preview import edit_protect_masks
        source=self.cv_src.text()
        if not source:
            QMessageBox.information(self,"Protect mask","Choose a source first.")
            return
        try:
            masks=edit_protect_masks(self,source,self.cv_protect_masks)
        except Exception as exc:
            QMessageBox.warning(self,"Protection mask failed",str(exc))
            return
        if masks is not None:
            self.cv_protect_masks=masks
            self._key_status()

    def on_reset_key(self):
        self.cv_key_color = [255,255,255]
        self.cv_key_seeds = []
        self.cv_tolerance.setValue(20)
        self.cv_edge.setValue(1)
        self.cv_despill.setValue(0)
        self.cv_feather.setValue(0)
        self.cv_shrink.setValue(0)
        self.cv_enclosed.setChecked(False)
        self._key_status()

    def on_pick_key(self,action):
        from vh_engine.gui.video_preview import pick_region
        source = self.cv_src.text()
        if not source:
            QMessageBox.information(self,"Background refinement","Choose a source first.")
            return
        try:
            result = pick_region(self,source,action)
        except Exception as exc:
            QMessageBox.warning(self,"Selection failed",str(exc))
            return
        if result is not None:
            if action == "color":
                self.cv_key_color = result
                self.cv_key_seeds = []
            else:
                self.cv_key_seeds.append(result)
            self._key_status()

    def on_installed_double_click(self,item):
        self.cut_card.setValue(item.data(Qt.UserRole))
        self.on_installed_preview()

    def on_installed_preview(self):
        self.preview_installed_card(self.cut_card.value())

    def preview_installed_card(self,card):
        from vh_engine.ops.video.installed_preview import sequence
        from vh_engine.gui.video_preview import InstalledPreviewDialog
        if not self.need_game():
            return
        if self._busy:
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("Preview installed animation")
        layout=QVBoxLayout(dialog)
        name=self.db.name(card) if self.db else ""
        layout.addWidget(QLabel(f"{name or 'Card'} (ID {card}) — read installed resources"))
        quality=QComboBox()
        quality.setToolTip("Choose which installed quality to read. Does not change either texture.")
        quality.addItem("HD — HighEnd_HD","HighEnd_HD")
        quality.addItem("SD — Standard","SD")
        layout.addWidget(quality)
        layout.addWidget(_row(_btn("Cancel",dialog.reject),_btn("Preview",dialog.accept,"Primary")))
        if dialog.exec()!=QDialog.Accepted:
            return
        def show(result):
            viewer=InstalledPreviewDialog(self,result,f"{name or 'Card'} ({card})")
            viewer.exec()
        self.run(sequence,card,quality.currentData(),allow_native=True,done=show)

    def _clear_preview_cache(self):
        work=getattr(self,"_last_preview_work",None)
        self._last_preview_work=None
        if work is not None:
            try:
                work.cleanup()
            except OSError as exc:
                log.warning("Temporary preview cleanup failed: %s",exc)

    def on_preview(self):
        from vh_engine.gui.video_preview import PreviewDialog
        source = self.cv_src.text()
        if not source:
            QMessageBox.information(self,"Preview","Choose a source first.")
            return
        from vh_engine.ops.video.cutin_flip import scaled_size
        args = dict(source=source,n=self.cv_frames.value(),cell=self.cv_cell.value(),
                    mode=self.cv_mode.currentData(),sharp=self._sharp_options(),key_options=self._key_options(), matte_options=self._matte_options(),
                    duration=self.cv_dur.value(),motion_options=self._motion_options(),pop=self.cv_pop.isChecked(),
                     size_percent=100 * scaled_size(self.cv_size.value(), self.cv_scale.value()) / (4800 if self.cv_mode.currentData() == "full" else 2750))
        self._clear_preview_cache()
        args["reuse_preview"]=self.cv_reuse_preview.isChecked()
        dialog=PreviewDialog(self,args,self.cv_dur.value(),base_width=self.cv_size.value(),initial_percent=self.cv_scale.value(),offset_y=self.cv_offset_y.value())
        build=False
        try:
            dialog.exec()
            if dialog.settings_result is not None and dialog.framing_result is not None:
                from vh_engine.gui.preview_controls import PreviewControls
                PreviewControls.apply(self,dialog.settings_result,dialog.base_width,dialog.framing_result)
                build=dialog.build_requested
        finally:
            dialog.timer.stop()
            unchanged=dialog.approved_state==dialog.edit_controls.initial
            if ((dialog.settings_result is not None or unchanged) and dialog.frames is not None and not dialog.cancelled
                    and self.cv_reuse_preview.isChecked() and (dialog.work_path/"rgba-cache.json").is_file()):
                self._last_preview_work=dialog.work
            else:
                try:
                    dialog.work.cleanup()
                except OSError as exc:
                    log.warning("Preview cleanup deferred: %s",exc)
            dialog.deleteLater()
        if build:
            self.on_cut_video()

    def on_cut_remove(self):
        from vh_engine.ops.cutin import remove
        self._remove_selected(self.cut_card, remove, 'animation')

    def _sync_cut_native_mode(self, native):
        # Native video replacement does not use any donor or clone operation.
        for widget in (self.cut_donor, self.cut_force, self.cut_borrow_btn, self.cut_clone_btn):
            widget.setEnabled(not native)

    def on_cut_video(self):
        from vh_engine.ops.video import cutin_flip
        src = self.cv_src.text()
        if not src:
            QMessageBox.information(self, "No source", "Pick a video, GIF or frame folder first.")
            return
        native = self.cv_native.isChecked()
        card = self.cut_card.value()
        # IMPORTANT: CardPicker.value() raises on an empty donor. Never call it in native mode.
        donor = None if native else self.cut_donor.value()
        if native and not self._confirm(
                f"Replace the existing animation of card {card} directly? "
                "The donor is ignored. Original bundles will be backed up. Close the application before building."):
            return
        work=getattr(self,"_last_preview_work",None) if self.cv_reuse_preview.isChecked() else None
        self.run(cutin_flip.apply, card, src, n=self.cv_frames.value(), cell=self.cv_cell.value(),
                 duration=self.cv_dur.value(), size=cutin_flip.scaled_size(self.cv_size.value(), self.cv_scale.value()), mode=self.cv_mode.currentData(),
                 sharp=self._sharp_options(), pop=self.cv_pop.isChecked(), offset_y=self.cv_offset_y.value(), donor=donor,
                  replace_existing=native, key_options=self._key_options(), motion_options=self._motion_options(), matte_options=self._matte_options(),
                 preview_cache=work.name if work else None,
                 reuse_exact_frames=self.cv_exact_reuse.isChecked(), reuse_static_regions=self.cv_region_reuse.isChecked(),
                 sd_scale=1.0 if self.cv_full_sd.isChecked() else 0.5, lossless=self.cv_hd_format.currentData(), sd_lossless=self.cv_sd_format.currentData())

    def _spine_src(self):
        from vh_engine.studio.studio_actions import local_source
        try:
            return local_source(self.mp_src.text(), 'Spine source', allow_folder=True)
        except VHError as exc:
            QMessageBox.information(self, 'Check Spine source', str(exc))
            return ''

    def on_spine_card(self):
        self._dispatch_spine(batch=False)

    def _dispatch_spine(self, *, batch):
        from vh_engine.ops.spine import port_card, port_all
        if not self.need_game():
            return
        source = self._spine_src()
        if not source:
            return
        force = self.cut_force.isChecked()
        if batch:
            if self._confirm('Import compatible Spine animations from this source? Existing entries will be handled according to the Force setting.'):
                self.run(port_all, source, force=force)
        else:
            self.run(port_card, self.cut_card.value(), source, force=force)

    def on_spine_all(self):
        self._dispatch_spine(batch=True)

    def on_spine_check(self):
        from vh_engine.ops.spine import check_all
        from vh_engine.studio.studio_actions import spine_check_summary
        source = self._spine_src()
        if not source:
            return
        def report(result):
            count, failures = spine_check_summary(result)
            log.info('Spine check: %d installed; %d need review', count, len(failures))
            for card, name, issues in failures:
                log.warning('Card %s (%s): %s', card, name, '; '.join(issues))
        self.run(check_all, source, done=report)

    def on_reskin_export(self):
        from vh_engine.ops.cutin import reskin_export
        if not self.need_game():
            return
        card = self.cut_card.value()
        folder = QFileDialog.getExistingDirectory(self, 'Choose texture destination')
        if not folder:
            return
        def report(files):
            log.info('Textures saved: %d | %s', len(files or ()), folder)
        self.run(reskin_export, card, folder, done=report)

    def on_reskin_import(self):
        from vh_engine.ops.cutin import reskin_import
        from vh_engine.studio.studio_actions import texture_sources
        if not self.need_game():
            return
        files, _ = QFileDialog.getOpenFileNames(self, 'Choose replacement textures', '', 'PNG (*.png)')
        if not files:
            return
        self.run(reskin_import, self.cut_card.value(), texture_sources(files))

    def _cut_mode_defaults(self):
        full = self.cv_mode.currentData() == "full"
        self.cv_size.setValue(4800 if full else 2750)
        if not self._pop_explicit:
            self.cv_pop.setChecked(self.cv_mode.currentData() not in ("full", "white"))
