"""Activation effects, effect framing and sound selection workspace."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox,
    QDoubleSpinBox, QLabel, QLineEdit, QListWidget, QMessageBox, QSpinBox,
    QTableWidget, QVBoxLayout)
from vh_engine.errors import VHError
from vh_engine.studio.session import filter_table
from .widgets import (FilePick, _btn, _card_spin, _editor_panel, _fit_columns,
                      _form_card, _heading, _mode_box, _row)


class EffectsWorkspace:
    def _tab_runfx(self):
        from vh_engine.ops import runfx as R
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setContentsMargins(12, 12, 12, 12)
        self.fx_list = QListWidget()
        self.fx_filter = QLineEdit()
        self.fx_filter.setPlaceholderText('Search available effects')
        self.fx_donors = QTableWidget(0, 5)
        self.fx_donors.setHorizontalHeaderLabels(['Card', 'Name', 'When', 'Sound', 'Effect'])
        _fit_columns(self.fx_donors)
        for setter, value in ((self.fx_donors.setAlternatingRowColors, True),
                              (self.fx_donors.setSelectionBehavior, QAbstractItemView.SelectRows),
                              (self.fx_donors.setEditTriggers, QAbstractItemView.NoEditTriggers)):
            setter(value)
        self.fx_donors.verticalHeader().setVisible(False)
        for label, widget, weight in [('Your effects', self.fx_list, 1), ('Effect catalog', self.fx_filter, 0)]:
            left.addWidget(_heading(label, 'PanelTitle'))
            left.addWidget(widget, weight)
        left.addWidget(self.fx_donors, 2)

        def choose_donor(row, column):
            item = self.fx_donors.item(row, 0)
            if item is not None and item.text().isdigit():
                self.fx_donor.setValue(int(item.text()))

        def note(text=''):
            label = _heading(text)
            return label

        def panel(title, entries):
            group, form = _form_card(title)
            for label, widget in entries:
                form.addRow(label, widget)
            right.addWidget(group)
            return form

        def number(kind, minimum, maximum, value, step_size=None):
            control = kind()
            control.setRange(minimum, maximum)
            control.setValue(value)
            if step_size is not None:
                control.setSingleStep(step_size)
            return control

        self.fx_card, self.fx_donor = _card_spin(), _card_spin(4842, 'donor')
        self.fx_replace = QCheckBox('Replace the game’s own effect')
        self.fx_replace.setToolTip('Allow borrowing to replace a target card’s existing activation effect.')
        def borrow():
            self.run(R.borrow, self.fx_card.value(), self.fx_donor.value(), replace=self.fx_replace.isChecked())
        panel('01  /  Effect target', [
            ('Card ID', self.fx_card), ('Donor card ID', self.fx_donor), ('', self.fx_replace),
            ('', _row(_btn('Borrow', borrow, 'Primary', 'Borrow the selected donor activation effect for this target card.'), _btn('Remove', self.on_fx_remove, 'Danger', 'Remove the selected VH activation effect and restore its original resources where supported.'), 1)),
            ('', note('Chain effects play on activation. Other triggers play only on their matching event.')),
        ])
        self.fv_src = FilePick('Video', 'Video (*.mp4 *.webm *.mov *.gif);;All (*)', allow_folder=True)
        self.fv_mode = _mode_box()
        self.fv_frames = number(QSpinBox, 4, 200, 48)
        self.fv_cell = number(QSpinBox, 0, 4096, 0)
        self.fv_cell.setSpecialValueText("Original")
        self.fv_lossless = QCheckBox("Uncompressed RGBA32 textures")
        self.fv_lossless.setChecked(True)
        self.fv_dur = number(QDoubleSpinBox, .5, 15., 5.)
        self.fv_sound, self.fs_label = QComboBox(), QComboBox()
        for control, hint in ((self.fv_sound, 'Search installed sounds (empty = silent)'),
                              (self.fs_label, 'Select an installed sound')):
            control.setEditable(True)
            control.lineEdit().setPlaceholderText(hint)
        self.fv_audio = QCheckBox('Use the video’s audio with the selected sound label')
        self.fv_audio.setChecked(True)
        self.fv_users = note()
        panel('02  /  Build from video', [
            ('Source', self.fv_src), ('Mode', self.fv_mode),
            ('Render', _row(QLabel('Frames'), self.fv_frames, QLabel('Frame height px'), self.fv_cell,
                            QLabel('Seconds'), self.fv_dur, 1)),
            ('', self.fv_lossless), ('', self.fv_audio), ('Sound', self.fv_sound), ('', self.fv_users),
            ('', note('Texture limit: 16384 pixels per side. Lower frame count or resolution if needed.')),
            ('', _row(1, _btn('Build effect', self.on_fx_video, 'Primary'))),
        ])
        self.fx_size = number(QDoubleSpinBox, .1, 3., 1.08, .02)
        panel('03  /  Framing (no rebuild)', [('Screen height (1.0 = full)',
              _row(self.fx_size, _btn('Apply', self.on_fx_framing, tooltip='Apply the selected in-game screen height without rebuilding the atlas.'), 1))])
        self.fs_wav = FilePick('WAV or video', 'WAV or video (*.wav *.mp4 *.webm *.mov *.mkv);;All (*)')
        self.fs_card_note, self.fs_users = note(), note()
        panel('04  /  Activation sound', [('', self.fs_card_note), ('Sound', self.fs_label),
            ('', self.fs_users), ('WAV / video', self.fs_wav),
            ('', note('Replacing a shared sound also affects other cards that use it.')),
            ('', _row(1, _btn('Replace sound', self.on_fs_inject, 'Primary'),
                      _btn('Restore original', self.on_fs_restore, tooltip='Restore the selected original shared sound; all cards using the label may be affected.')))])
        # Connect after all controls exist; initial signals cannot access incomplete panels.
        self.fx_list.itemClicked.connect(lambda item: self.fx_card.setValue(item.data(Qt.UserRole)))
        self.fx_filter.textChanged.connect(self._filter_donors)
        self.fx_donors.cellClicked.connect(choose_donor)
        self.fv_sound.currentTextChanged.connect(lambda *_: self._label_users(self.fv_sound, self.fv_users))
        self.fv_audio.toggled.connect(lambda *_: self._label_users(self.fv_sound, self.fv_users))
        self.fx_card.textChanged.connect(lambda *_: self._auto_sound())
        self.fs_label.currentTextChanged.connect(lambda *_: self._sound_users())
        right.addStretch(1)
        return _editor_panel(left, right)

    def on_fx_remove(self):
        from vh_engine.ops.runfx import remove
        self._remove_selected(self.fx_card, remove, 'activation effect')

    def on_fx_video(self):
        from vh_engine.ops.video.runfx_flip import apply
        from vh_engine.studio.studio_actions import effect_request
        try:
            source, options = effect_request(self.fv_src.text(), self.fv_frames.value(), self.fv_cell.value(),
                                             self.fv_dur.value(), self.fv_mode.currentData(),
                                             self.fv_sound.currentText(), self.fv_audio.isChecked())
        except VHError as exc:
            QMessageBox.information(self, 'Check effect settings', str(exc))
            return
        self.run(apply, self.fx_card.value(), source, lossless=self.fv_lossless.isChecked(), **options)

    def on_fx_framing(self):
        from vh_engine.ops.video.runfx_flip import set_framing
        from vh_engine.studio.studio_actions import framing_size
        if self.need_game():
            self.run(set_framing, self.fx_card.value(), framing_size(self.fx_size.value()))

    def _auto_sound(self):
        from html import escape
        from vh_engine.core.gate import RunFxGate
        from vh_engine.ops import sound, runfx
        from vh_engine.studio.studio_actions import sound_selection
        output = getattr(self, 'fs_card_note', None)
        if output is None or self.ctx is None:
            return
        card = self.fx_card.peek()
        if card is None or not card:
            self.fs_label.setCurrentText('')
            output.clear()
            return
        try:
            gate = RunFxGate(self.ctx.game)
            label, state, message = sound_selection(
                sound.labels_of_card(gate, card),
                available=lambda name: sound.on_disk(self.ctx.game, name),
                custom=bool(runfx._ours(self.ctx, card)), has_effect=bool(gate.for_card(card)),
                why_missing=sound.why_missing)
        except VHError as exc:
            label, state, message = '', 'warning', str(exc)
        self.fs_label.setCurrentText(label)
        color = {'ok': '#3fb27f', 'warning': '#e0a030', 'neutral': '#8a8f98'}[state]
        output.setText(f'<span style="color:{color}">{escape(message)}</span>')

    def _sound_users(self):
        # Qt can emit a selection signal while the panel is being constructed.
        output = getattr(self, 'fs_users', None)
        selector = getattr(self, 'fs_label', None)
        if output is not None and selector is not None:
            self._label_users(selector, output)

    def _label_users(self, box, out):
        from vh_engine.ops import runfx as R
        from vh_engine.studio.views import sound_usage_text
        if self.ctx is None:
            out.clear()
            return
        label = box.currentText().strip()
        if not label:
            silent = box is self.fv_sound and not self.fv_audio.isChecked()
            out.setText('No sound.' if silent else 'Select an existing sound label to carry the audio.')
            return
        out.setText(sound_usage_text(R.list_effects(self.ctx.game), label, self.db))

    def on_fs_restore(self):
        from vh_engine.ops.sound import restore
        from vh_engine.studio.studio_actions import sound_request
        try:
            label = sound_request(self.fs_label.currentText())
        except VHError as exc:
            QMessageBox.information(self, 'Sound restore', str(exc))
            return
        if self._confirm(f'Restore the original shared sound {label}?'):
            self.run(restore, label)

    def _filter_donors(self, text):
        filter_table(self.fx_donors, text)
