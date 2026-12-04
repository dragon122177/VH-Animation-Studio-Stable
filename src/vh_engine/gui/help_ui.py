"""Contextual studio help and high-contrast check indicators; UI only."""
from html import escape
from functools import lru_cache

# Human-readable titles mirror the controls, rather than internal identifiers.
FIELDS={
"Animation target": {
"cut_card":("Card ID","Target card to animate. Search by name or exact game ID; same-name printings can have different IDs."),
"cut_donor":("Donor card ID","Existing animation to borrow or clone. Ignored in Replace existing animation mode."),
"cut_force":("Replace the game's own cut-in","Permit Borrow/Clone to replace an existing cut-in. This is not the direct native video replacement option."),
"cut_list":("Your animations","Select an installed or recorded animation. Double-click to open the installed preview."),
},
"Source and image processing": {
"cv_src":("Source","Choose a video, GIF or ordered frame folder. The original file is not edited."),
"cv_mode":("Mode","Full keeps the complete frame; Square crops its center; White/native keys a solid color; Subject cut-out uses local AI to remove complex backgrounds."),
"cv_sharp":("Enhancement","Original quality leaves RGB unchanged by enhancement. Native sharpen increases edge contrast. AI restoration models may change fine details; compare the preview. Optional runtime and weights may be needed."),
"cv_sharp_strength":("Enhancement intensity","0% retains original RGB at output resolution; 100% uses full enhancement. Does not change alpha or frame geometry."),
"cv_tolerance":("Tolerance","Higher chroma-key color distance removes more similar colors; may erase matching artwork."),
"cv_edge":("Edge radius","Search around the chroma mask boundary in source pixels."),
"cv_despill":("Despill","Suppress the selected key hue near the matte boundary. Neutral keys have no hue to suppress."),
"cv_feather":("Edge feather","Soften the matte inward in source pixels. High values can soften fine lineart."),
"cv_shrink":("Mask shrink","Contract the matte in source pixels. Can remove thin details."),
"cv_enclosed":("Remove all enclosed background","Remove enclosed regions matching the key color as well as outer background; may remove artwork with the same color."),
"cv_matte_model":("AI model","ISNet Anime is the established illustration model; BiRefNet Lite is lighter; BiRefNet HQ uses more compute. Compare previews."),
"cv_matte_edge":("Edge refinement","Off keeps the base mask. ViTMatte Light uses a 3 px guide; Strong uses 8 px and may alter delicate edges."),
"cv_matte_temporal":("Gentle temporal stabilization","Optional stabilization of nearly unchanged partially transparent edge pixels. Review moving flames, hair and fast motion."),
"cv_matte_framing":("Keep original framing","Keep the source canvas/aspect ratio instead of the shared square subject crop; resolution settings still apply."),
},
"Motion and composition": {
"cv_entrance":("Entrance animation","Choose no entrance, fade, slide, wipe or zoom. The entrance is part of the selected duration, not extra time."),
"cv_entrance_time":("Entrance seconds","Time allocated to the selected entrance within the total animation duration. No effect with None."),
"cv_backdrop":("Square background (optional)","Choose your own still or animated background behind a transparent subject. Does not automatically extract the original game scene."),
"cv_backdrop_scale":("Background size (%)","Scale the background layer relative to its fitted size. Does not change the character's game size."),
"cv_backdrop_opacity":("Background opacity (%)","0% invisible; 100% fully visible subject to the background's own alpha."),
"cv_overlay":("Overlay (optional)","Choose media placed above the processed animation; animated overlays loop across the animation."),
"cv_blend":("Blend","Original alpha uses source transparency. Remove black is for light effects; Remove white is for dark effects; Normal uses ordinary composition."),
"cv_opacity":("Opacity (%)","Opacity of the overlay, not of the character. 0% hides it; 100% keeps full overlay contribution."),
},
"Render settings": {
"cv_frames":("Frame count","Number of sampled timeline images. Higher values can improve motion sampling but increase memory. Exact reuse never removes temporal samples."),
"cv_cell":("Frame resolution","Original avoids explicit resizing of the processed frame; subject crop or enhancement may affect dimensions. Manual values resize frames."),
"cv_full_sd":("Same resolution in SD and HD","Checked: use the same pixel dimensions for both qualities. Unchecked: SD is reduced to approximately half its width and height; HD is unchanged."),
"cv_hd_format":("HD texture format","RGBA32: uncompressed, 512 MiB per page limit. BC7: about one quarter of RGBA32 texture storage, with some loss of precision. Independent of SD."),
"cv_sd_format":("SD texture format","RGBA32: uncompressed. BC7: compressed without reducing pixel dimensions. For a large native one-page SD atlas, BC7 may fit when RGBA32 does not. HD is unchanged."),
"cv_exact_reuse":("Reuse identical atlas frames","Store byte-identical final RGBA frames once, while retaining every timeline sample and timestamp. Disable to use separate full-frame images."),
"cv_region_reuse":("Adaptive static region reuse (experimental)","For native RGBA32, share exactly matching patches with guard pixels. Each quality chooses independently; requires 25% savings when ordinary packing fits, otherwise a valid exact layout within safety limits. No BC7 regional mode yet. If unsuitable, use ordinary packing."),
"cv_dur":("Duration (seconds)","Selected animation playback duration, not the number of samples. With a fixed frame count, longer duration spaces samples farther apart. The native Unity timeline may be extended to accommodate it."),
"cv_scale":("Animation size","Relative in-game display size as a percentage of base width. Does not resample textures."),
"cv_offset_y":("Vertical position","Move the native Body bone relative to animation height. Negative lowers the character, positive raises it. Keeps original Konami zoom and does not change texture pixels."),
"cv_size":("Base width (advanced)","Reference size in game units; 4800 is the full-screen reference and 2750 the subject reference. Not texture pixels."),
"cv_pop":("Konami pop-in zoom","Apply the original game-style scale curve independently of the custom entrance."),
"cv_native":("Replace existing animation (no donor)","Replace the target's own compatible native resources. No donor, new catalog entries or additional materials."),
"cv_reuse_preview":("Reuse preview for build","Reuse verified full-resolution processed frames from the last successful preview if source/settings/model fingerprints match. Temporary cache, up to 2 GiB, never exported."),
"mp_src":("Spine source","Choose a Spine 4.x folder, ZIP or bundle. Batch imports need mapped card IDs; existing cut-ins are skipped."),
},
"Effects and sound": {
"fx_card":("Effect target","Exact card whose activation effect or sound will be edited."),
"fx_donor":("Effect donor","Card with an installed activation effect to borrow."),
"fx_replace":("Replace the game's own effect","Allow borrowing to replace an existing effect on the target."),
"fx_list":("Your effects","Select an effect to set the current target card."),
"fx_filter":("Effect catalog search","Filter installed effect donors by the visible catalog text."),
"fx_donors":("Effect donors","Click a row to select its card as the donor; the columns identify the trigger, sound and effect."),
"fv_src":("Effect source","Video, GIF or frame folder for an activation effect."),
"fv_mode":("Effect mode","Select full, square, solid-color removal or AI subject cut-out."),
"fv_frames":("Frames","Number of sampled images for the activation effect. More images use more atlas space."),
"fv_cell":("Frame height px","Original uses the processed frame's native size. A manual value changes texture dimensions."),
"fv_dur":("Seconds","Activation effect playback duration; not an extra delay."),
"fv_lossless":("Uncompressed RGBA32 textures","Checked: RGBA32 avoids BC7 compression and uses more texture memory. Unchecked: prefer BC7. This is separate from animation HD/SD controls."),
"fv_audio":("Use the video's audio","Extract the video's audio and assign it to the selected existing sound label. Shared sounds may affect other cards."),
"fv_sound":("Effect sound","Select an installed sound label to carry the audio or effect sound. Empty with audio disabled means silent."),
"fx_size":("Screen height","Adjust in-game effect framing without rebuilding its texture; 1.0 is full screen height."),
"fs_label":("Activation sound","Select an existing sound label. Changing a shared label affects every card using it."),
"fs_wav":("WAV / video","Choose a WAV or extractable audio from video for the selected sound replacement."),
},
"Catalog, synchronization and history": {
"card_q":("Search","Find cards by name or game ID; choose the exact printing."),
"card_has":("Resource filter","Filter the card catalog by its available animation/effect resources."),
"card_tbl":("Card catalog","Select a card to view details and send its ID to an editor."),
"sync_table":("Animation library and integrity","Select a native replacement to preview or rebuild from its saved source. Status reflects resource and history checks."),
"hist":("History","Inspect recorded operations and backup location; does not alter resources."),
"dry":("Dry run","Validate and simulate operations without writing game files. Export validation does not create ZIPs."),
"console":("Activity log","Read processing progress, selected strategies, memory estimates and failures."),
}
}

ACTIONS={
"Preview installed animation…":"Read and play the selected animation's live installed textures, without rebuilding or writing game files.",
"Borrow":"Use the selected donor's existing resource on the target. For direct native video builds choose Replace existing animation instead.",
"Clone (editable copy)":"Create an editable copy of the donor cut-in for the target; supports texture reskinning.",
"Restore original":"Restore the relevant original resource using verified backups or the original sound state; shared sounds may affect multiple cards.",
"Use custom local Real-ESRGAN weights… (optional)":"Select compatible local model weights for this session; review the result before building.",
"Pick color…":"Sample the solid background color from the first source frame.",
"Remove region…":"Mark an enclosed region of near-key-color background to remove; review tracking across motion.",
"Protect region…":"Mark an enclosed region to keep even when it matches the background color.",
"Reset":"Reset the selected key color and region selections.",
"ⓘ How to choose…":"Open the background removal model and chroma key guide.",
"Clear background":"Remove the optional background media path from the current settings.",
"Inspect original game scene…":"Read original scene information and resource candidates. Does not automatically replace or extract the scene.",
"Clear overlay":"Remove the overlay media path from the current settings.",
"Animated preview…":"Process and compare original and output frames locally without installing; optionally cache verified frames for Build. Game viewport is a calibratable estimate using the exported Spine zoom and translation.",
"Fit to safe area":"Reduce skeleton display size only as needed for all sample intervals to fit the estimated camera margin; no texture resampling.",
"Apply framing":"Copy display size and vertical position from preview to render settings. Does not build or install.",
"Save camera":"Remember diagnostic camera width, height and center locally. Does not change the game camera.",
"Go to first clipping":"Pause preview at the first sample interval at risk of clipping.",
"Save source & settings":"Link a source and conversion settings to an existing recorded animation for future rebuilds; does not build it.",
"Build animation":"Build the selected cut-in with the current settings, validate atlas capacity, and stage compatible native replacements.",
"Import to this card":"Import compatible Spine resources for the selected card.",
"Import all":"Batch-import compatible Spine resources with mapped card IDs; existing cut-ins are skipped.",
"Check installed":"Check installed Spine cut-in resources.",
"Export textures…":"Export atlas pages for editing a cloned animation. Preserve atlas regions and pixel dimensions.",
"Import PNGs…":"Import edited texture pages for a cloned animation; retain required dimensions.",
"Remove":"Remove the selected VH effect and restore original resources where applicable.",
"Build effect":"Create the activation effect from the chosen video settings and optional sound.",
"Apply":"Apply the current framing or dialog settings.",
"Replace sound":"Replace the selected sound label using the chosen audio. Shared labels can affect other cards.",
"Installation…":"Choose the Master Duel installation and its active local resource group.",
"Check assets":"Refresh local resource integrity and registration information.",
"Update from GitHub":"Check for a verified studio update, then restart VH automatically after approval. A pending update can be retried without downloading again.",
"Repository…":"Choose the trusted GitHub update repository.",
"Appearance…":"Change the local studio wallpaper and darkness; no game assets change.",
"Storage & cache…":"Inspect disk usage and clean safe temporary files, not source media or backups.",
"Recover interrupted operation…":"Restore a verified interrupted transaction only if game files and backup hashes match; close Master Duel first.",
"Function guide…":"Open a searchable reference of VH controls and actions, without modifying any assets.",
"Clean safe temporary files":"Clean recognized disposable caches; preserve models, backups and source media.",
"Previous":"Show the previous page of catalog results.",
"Next":"Show the next page of catalog results.",
"Preview animation / other printings…":"Choose a card printing and HD/SD quality, then read its installed animation. Original Spine playback is approximate.",
"Animate this card":"Send the selected exact card ID to Animations.",
"Use as animation donor":"Send the selected card ID to the animation donor field.",
"Create effect":"Send the selected card ID to Effects.",
"Use as effect donor":"Send the selected ID to the effect donor field.",
"Export Mod ZIP…":"Package selected verified native replacements and installation instructions for players. VH is not required by recipients.",
"Export Private VH Archive…":"Export a private archive with history, original backups and linked source media if available. Not for public sharing.",
"Import Private VH Archive…":"Review and import a private VH archive; inspect conflicts before approving replacement.",
"Yes, import / replace":"Proceed with reviewed archive replacements only after explicit consent.",
"Select visible":"Check all currently visible results; previously checked hidden items remain selected.",
"Clear selection":"Uncheck every result, including hidden items.",
"Export ZIP…":"Validate the selected records and choose where to save the ZIP.",
"Verify now":"Refresh the integrity scan without automatically rebuilding animations.",
"Rebuild selected":"Rebuild the selected native replacement using its saved source and settings on compatible resources.",
"Restore registrations":"Repair missing supported registrations from history; not a video re-render.",
"Unlink stale record…":"Archive a fully displaced native replacement record without touching game files, backups or source media. Active or shared resources are blocked.",
"Browse…":"Open a source file picker.",
"Folder…":"Select a source directory.",
"Preview":"Open the preview using the selected options.",
"Cancel":"Dismiss the current dialog without approving the proposed action.",
"Close":"Close the current dialog.",
"Play":"Start or pause animation playback.",
"Show activity log":"Show or hide processing progress and diagnostics.",
"Copy activity log":"Copy the current diagnostic log and running version to the clipboard. Review local paths and personal information before sharing.",
}


def tip(widget,description,*,replace=False):
    """Keep existing detailed help unless a new explicit description is supplied."""
    if replace or not widget.toolTip():
        widget.setToolTip(description)
    widget.setAccessibleDescription(widget.toolTip())
    # Tooltips on composite source pickers must also reach the editable field.
    edit=getattr(widget,"edit",None)
    if edit is not None and hasattr(edit,"setToolTip"):
        edit.setToolTip(widget.toolTip())
        edit.setAccessibleDescription(widget.toolTip())


def combo_help(box,descriptions):
    """Explain each dropdown item, also while the popup is closed."""
    from PySide6.QtCore import Qt
    fallback=box.toolTip()
    for i in range(box.count()):
        desc=descriptions.get(box.itemData(i),descriptions.get(box.itemText(i),fallback))
        if desc:
            box.setItemData(i,desc,Qt.ToolTipRole)
    def update(i):
        desc=box.itemData(i,Qt.ToolTipRole) or fallback
        if desc:
            tip(box,desc,replace=True)
    box.currentIndexChanged.connect(update)
    update(box.currentIndex())


def attach_workspace_help(window):
    from PySide6.QtWidgets import QFormLayout,QAbstractButton
    from PySide6.QtCore import Qt
    window.setAttribute(Qt.WA_AlwaysShowToolTips,True)
    for entries in FIELDS.values():
        for attr,(_,description) in entries.items():
            widget=getattr(window,attr,None)
            if widget is not None:
                tip(widget,description)
    for button in window.findChildren(QAbstractButton):
        desc=ACTIONS.get(button.text())
        if desc:
            tip(button,desc)
    # A field's visible form label offers the same help.
    for form in window.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            item=form.itemAt(row,QFormLayout.FieldRole)
            field=item.widget() if item else None
            label=form.labelForField(field) if field else None
            if field is not None and label is not None and field.toolTip():
                tip(label,field.toolTip())
                from PySide6.QtWidgets import QComboBox
                if isinstance(field,QComboBox) and not field.property("vh_help_label_bound"):
                    field.setProperty("vh_help_label_bound",True)
                    field.currentIndexChanged.connect(lambda _i,f=field,l=label:tip(l,f.toolTip(),replace=True))


def guide_entries(window):
    """Read the installed workspace's actual tooltips and all dropdown choices.

    New documented widgets appear automatically. Static reference entries remain
    available for actions in dialogs not currently open. Never fabricate help.
    """
    from PySide6.QtWidgets import (QAbstractButton,QComboBox,QFormLayout,
                                  QLabel,QWidget)
    from PySide6.QtCore import Qt
    groups={title:dict(entries.values()) for title,entries in FIELDS.items()}
    groups["Actions"]=dict(ACTIONS)
    known={}
    for group,entries in FIELDS.items():
        for attr,(name,_) in entries.items():
            w=getattr(window,attr,None)
            if isinstance(w,QWidget):
                known[w]=(group,name)
    for form in window.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            item=form.itemAt(row,QFormLayout.FieldRole)
            w=item.widget() if item else None
            label=form.labelForField(w) if w else None
            if w is not None and isinstance(label,QLabel) and label.text().strip():
                known.setdefault(w,("Live workspace controls",label.text().strip()))
    for w in window.findChildren(QWidget):
        if isinstance(w,QLabel):
            continue
        desc=w.toolTip().strip()
        group="Live workspace controls"
        if w in known:
            group,name=known[w]
        elif isinstance(w,QAbstractButton):
            name=w.text().replace("&","").strip()
            group="Actions"
        else:
            name=w.accessibleName().strip()
        if not name:
            continue
        if desc:
            entries=groups.setdefault(group,{})
            previous=entries.get(name)
            if not previous:
                entries[name]=desc
            elif desc!=previous and desc not in previous:
                entries[name+" — current help"]=desc
        if isinstance(w,QComboBox):
            for i in range(w.count()):
                label=w.itemText(i).strip()
                item_tip=w.itemData(i,Qt.ToolTipRole)
                if label and isinstance(item_tip,str) and item_tip.strip():
                    groups.setdefault(group,{})[name+" / "+label]=item_tip.strip()
    return [(title,list(entries.items())) for title,entries in groups.items() if entries]


def show_guide(parent):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QLineEdit,QTextBrowser,QPushButton,QLabel
    dialog=QDialog(parent)
    from vh_engine import __version__
    dialog.setWindowTitle(f"VH · Function guide v{__version__}")
    dialog.resize(760,660)
    layout=QVBoxLayout(dialog)
    layout.addWidget(QLabel("Search controls, actions and dropdown options from this installed version. Read-only."))
    count=QLabel()
    layout.addWidget(count)
    search=QLineEdit()
    search.setPlaceholderText("Search e.g. BC7, overlay, donor, preview…")
    search.setToolTip("Filter function names and descriptions.")
    layout.addWidget(search)
    browser=QTextBrowser()
    browser.setOpenExternalLinks(False)
    layout.addWidget(browser,1)
    groups=guide_entries(parent)
    def render(query=""):
        words=query.strip().casefold().split()
        html=[]
        total=0
        for title,entries in groups:
            matches=[(name,desc) for name,desc in entries if all(word in (name+" "+desc+" "+title).casefold() for word in words)]
            total+=len(matches)
            if matches:
                html.append("<h3>"+escape(title)+"</h3>")
                html.extend("<p><b>"+escape(name)+"</b><br>"+escape(desc)+"</p>" for name,desc in matches)
        count.setText(f"{total} matching help entries")
        browser.setHtml("".join(html) or "<p>No matching functions.</p>")
    search.textChanged.connect(render)
    render()
    search.setFocus()
    close=QPushButton("Close")
    close.setToolTip(ACTIONS["Close"])
    close.clicked.connect(dialog.accept)
    layout.addWidget(close)
    dialog.exec()


# Keep the temporary image files alive for the complete Qt application lifetime.
_icons=None
@lru_cache(maxsize=1)
def studio_stylesheet():
    from vh_engine.studio.theme import QSS
    from PySide6.QtCore import QTemporaryDir,Qt,QPointF
    from PySide6.QtGui import QImage,QPainter,QColor,QPen
    global _icons
    _icons=QTemporaryDir()
    if not _icons.isValid():
        return QSS
    rules=[]
    for state,fill,ink in (("checked","#8ee3d3","#122b31"),("checked:disabled","#617d83","#192931"),("indeterminate","#8ee3d3","#122b31")):
        im=QImage(22,22,QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor(fill))
        painter=QPainter(im)
        painter.setRenderHint(QPainter.Antialiasing)
        pen=QPen(QColor(ink))
        pen.setWidthF(3.0)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        if state=="indeterminate":
            painter.drawLine(QPointF(5,11),QPointF(17,11))
        else:
            painter.drawLine(QPointF(5,11),QPointF(9,15))
            painter.drawLine(QPointF(9,15),QPointF(17,7))
        painter.end()
        path=_icons.filePath(state.replace(":","_")+".png").replace("\\","/")
        if im.save(path,"PNG"):
            rules.append('QCheckBox::indicator:'+state+', QAbstractItemView::indicator:'+state+' { image: url("'+path+'"); }')
    return QSS+"\n"+"\n".join(rules)
