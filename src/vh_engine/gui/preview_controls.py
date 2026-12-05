"""Independent preview settings. Only an approved render updates the workspace."""
from copy import deepcopy
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QFormLayout,QComboBox,QSpinBox,
    QDoubleSpinBox,QCheckBox,QGroupBox,QLabel,QPushButton,QHBoxLayout,QScrollArea,QMessageBox,QFrame)

FIELDS=(
    ("Processing",(("cv_mode","Background / crop"),("cv_sharp","Enhancement"),
        ("cv_sharp_strength","Enhancement intensity"))),
    ("Chroma cleanup",(("cv_tolerance","Tolerance"),("cv_edge","Edge radius"),
        ("cv_despill","Despill"),("cv_feather","Edge feather"),("cv_shrink","Mask shrink"),
        ("cv_enclosed","Remove enclosed matching background"))),
    ("AI background removal",(("cv_matte_model","AI model"),("cv_matte_edge","Edge refinement"),
        ("cv_matte_temporal","Temporal stabilization"),("cv_matte_framing","Keep original framing"))),
    ("Render",(("cv_frames","Frame count"),("cv_cell","Frame resolution"),
        ("cv_dur","Duration"),("cv_pop","Native zoom"),("cv_reuse_preview","Reuse verified preview for build"),
        ("cv_full_sd","Same resolution SD / HD"),("cv_hd_format","HD format"),("cv_sd_format","SD format"),
        ("cv_exact_reuse","Reuse identical atlas frames"),("cv_region_reuse","Adaptive region reuse"))),
)

def value(w):
    if isinstance(w,QComboBox):
        return w.currentIndex()
    if isinstance(w,QCheckBox):
        return w.isChecked()
    return w.value()

def set_value(w,v):
    if isinstance(w,QComboBox):
        w.setCurrentIndex(v)
    elif isinstance(w,QCheckBox):
        w.setChecked(v)
    else:
        w.setValue(v)

def clone(w):
    if isinstance(w,QComboBox):
        c=QComboBox()
        for i in range(w.count()):
            c.addItem(w.itemText(i),w.itemData(i))
    elif isinstance(w,QCheckBox):
        c=QCheckBox()
    else:
        c=QDoubleSpinBox() if isinstance(w,QDoubleSpinBox) else QSpinBox()
        if isinstance(c,QDoubleSpinBox):
            c.setDecimals(w.decimals())
        c.setRange(w.minimum(),w.maximum())
        c.setSingleStep(w.singleStep())
        c.setSuffix(w.suffix())
        c.setSpecialValueText(w.specialValueText())
    set_value(c,value(w))
    c.setToolTip(w.toolTip())
    return c

class PreviewControls(QWidget):
    changed=Signal()
    def __init__(self,workspace,source):
        super().__init__()
        self.source=source
        self.fields={}
        self.color=deepcopy(workspace.cv_key_color)
        self.seeds=deepcopy(workspace.cv_key_seeds)
        self.protect_masks=deepcopy(getattr(workspace,'cv_protect_masks',[]))
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        scroll=QScrollArea()
        scroll.setAccessibleName('Preview processing and render settings')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        body=QWidget()
        column=QVBoxLayout(body)
        self.groups={}
        for title,fields in FIELDS:
            group=QGroupBox(title)
            self.groups[title]=group
            form=QFormLayout(group)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            for name,label in fields:
                c=clone(getattr(workspace,name))
                self.fields[name]=c
                form.addRow(label,c)
                signal=(c.currentIndexChanged if isinstance(c,QComboBox) else
                        c.toggled if isinstance(c,QCheckBox) else c.valueChanged)
                signal.connect(self._changed)
            if title=="Chroma cleanup":
                row=QHBoxLayout()
                for label,action in (("Pick color","color"),("Remove region","remove"),("Protect region","protect")):
                    button=QPushButton(label)
                    button.clicked.connect(lambda _,a=action:self.pick(a))
                    row.addWidget(button)
                form.addRow(row)
                self.key_label=QLabel()
                self.key_label.setWordWrap(True)
                form.addRow(self.key_label)
                reset=QPushButton("Reset chroma")
                reset.clicked.connect(self.reset_chroma)
                form.addRow(reset)
            column.addWidget(group)
        self.mask_group=QGroupBox('Manual protection · both removal engines')
        mask_form=QFormLayout(self.mask_group)
        self.mask_label=QLabel()
        self.mask_label.setWordWrap(True)
        mask_button=QPushButton('Protect mask area…')
        mask_button.clicked.connect(self.edit_masks)
        mask_form.addRow(mask_button)
        mask_form.addRow(self.mask_label)
        column.addWidget(self.mask_group)
        column.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll)
        self.initial=self.snapshot()
        self._changed()

    def snapshot(self):
        return dict(values={k:value(w) for k,w in self.fields.items()},
                    color=deepcopy(self.color),seeds=deepcopy(self.seeds),protect_masks=deepcopy(self.protect_masks))

    def restore(self,state):
        for k,w in self.fields.items():
            blocked=w.blockSignals(True)
            set_value(w,state["values"][k])
            w.blockSignals(blocked)
        self.color=deepcopy(state["color"])
        self.seeds=deepcopy(state["seeds"])
        self.protect_masks=deepcopy(state.get("protect_masks",[]))
        self._changed()

    def _changed(self,*_):
        mode=self.fields["cv_mode"].currentData()
        self.groups["Chroma cleanup"].setEnabled(mode=="white")
        self.groups["AI background removal"].setEnabled(mode=="matte")
        self.key_label.setText(f"RGB {tuple(self.color)} · {len(self.seeds)} selected regions")
        self.mask_group.setEnabled(mode in ('white','matte'))
        self.mask_label.setText(f'{len(self.protect_masks)} fixed source masks')
        self.changed.emit()

    def reset_chroma(self):
        state=self.snapshot()
        state["color"]=[255,255,255]
        state["seeds"]=[]
        state["values"].update(cv_tolerance=20,cv_edge=1,cv_despill=0,cv_feather=0,cv_shrink=0,cv_enclosed=False)
        self.restore(state)

    def pick(self,action):
        from .video_preview import pick_region
        try:
            result=pick_region(self,self.source,action)
        except Exception as exc:
            QMessageBox.warning(self,"Selection failed",str(exc))
            return
        if result is not None:
            if action=="color":
                self.color=result
                self.seeds=[]
            else:
                self.seeds.append(result)
            self._changed()

    def edit_masks(self):
        from .video_preview import edit_protect_masks
        try:
            masks=edit_protect_masks(self,self.source,self.protect_masks)
        except Exception as exc:
            QMessageBox.warning(self,"Protection mask failed",str(exc))
            return
        if masks is not None:
            self.protect_masks=masks
            self._changed()

    def recipe(self,base):
        args=deepcopy(base)
        f=self.fields
        mode=f["cv_mode"].currentData()
        model=f["cv_sharp"].currentData()
        intensity=f["cv_sharp_strength"].value()
        args.update(mode=mode,sharp=model if model is False or intensity==100 else
                    {"model":model,"intensity":intensity},
                    n=f["cv_frames"].value(),cell=f["cv_cell"].value(),
                    duration=f["cv_dur"].value(),pop=f["cv_pop"].isChecked(),
                    reuse_preview=f["cv_reuse_preview"].isChecked(),key_options=None,matte_options=None)
        if mode=="white":
            args["key_options"]=dict(color=deepcopy(self.color),seeds=deepcopy(self.seeds),
                tolerance=f["cv_tolerance"].value(),edge=f["cv_edge"].value(),
                despill=f["cv_despill"].value(),feather=f["cv_feather"].value(),
                shrink=f["cv_shrink"].value(),enclosed=f["cv_enclosed"].isChecked())
        elif mode=="matte":
            args["matte_options"]=dict(model=f["cv_matte_model"].currentData(),
                edge=f["cv_matte_edge"].currentData(),temporal=f["cv_matte_temporal"].isChecked(),
                keep_framing=f["cv_matte_framing"].isChecked())
        if self.protect_masks and mode in ('white','matte'):
            args['key_options' if mode=='white' else 'matte_options']['protect_masks']=deepcopy(self.protect_masks)
        return args

    @staticmethod
    def apply(workspace,state,base_width,framing):
        for k,v in state["values"].items():
            set_value(getattr(workspace,k),v)
        workspace.cv_key_color=deepcopy(state["color"])
        workspace.cv_key_seeds=deepcopy(state["seeds"])
        workspace.cv_protect_masks=deepcopy(state.get("protect_masks",[]))
        workspace._key_status()
        workspace.cv_size.setValue(base_width)
        workspace.cv_scale.setValue(framing[0])
        workspace.cv_offset_y.setValue(framing[1])
