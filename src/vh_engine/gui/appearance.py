"""Local workspace wallpaper; never modifies animation assets."""
from PySide6.QtCore import Qt, QRectF, QSettings
from PySide6.QtGui import QPixmap, QPainter, QColor, QImageReader
from PySide6.QtWidgets import QWidget, QDialog, QFormLayout, QPushButton, QSlider, QFileDialog, QDialogButtonBox, QLabel, QMessageBox
from pathlib import Path
from PySide6.QtCore import QSignalBlocker
from vh_engine.installation.settings import history_home
from .help_ui import studio_stylesheet


class Wallpaper(QWidget):
    def __init__(self):
        super().__init__()
        self.pixmap = QPixmap()
        self.dim = 55
        self.setObjectName('WorkspaceRoot')

    def paintEvent(self,event):
        p = QPainter(self)
        p.fillRect(self.rect(),QColor('#101420'))
        if not self.pixmap.isNull():
            s = max(self.width()/self.pixmap.width(),self.height()/self.pixmap.height())
            w,h = self.pixmap.width()*s,self.pixmap.height()*s
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF((self.width()-w)/2,(self.height()-h)/2,w,h),self.pixmap,QRectF(self.pixmap.rect()))
            p.fillRect(self.rect(),QColor(8,12,20,round(255*self.dim/100)))
        p.end()


def settings():
    path = history_home() / 'appearance.ini'
    path.parent.mkdir(parents=True,exist_ok=True)
    return QSettings(str(path),QSettings.IniFormat)


def load_image(path):
    if not path: return QPixmap()
    reader = QImageReader(str(path))
    size = reader.size()
    if not size.isValid() or size.width()*size.height()>40_000_000:
        raise ValueError('Unsupported image or image larger than 40 megapixels.')
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull(): raise ValueError('Could not read wallpaper.')
    return QPixmap.fromImage(image)


def apply(window, path, dim):
    root = window.centralWidget()
    if getattr(root, "wallpaper_path", None) != path:
        root.pixmap = load_image(path)
        root.wallpaper_path = path
    root.dim = max(0,min(100,int(dim)))
    # Keep text and editing controls opaque enough for legibility.
    window.setStyleSheet(studio_stylesheet() + ('''
QWidget#WorkspaceRoot { background: transparent; }
QFrame#TopBar, QFrame#Sidebar, QFrame#WorkspacePanel, QFrame#ActivityPanel {
    background-color: rgba(20, 27, 40, 225);
}
''' if path else ''))
    root.update()


def restore(window):
    try:
        s = settings()
        apply(window,s.value('wallpaper','',str),s.value('dim',55,int))
    except (ValueError, OSError):
        apply(window,'',55)


def edit(window):
    s = settings()
    old_path = s.value('wallpaper','',str)
    old_dim = s.value('dim',55,int)
    path = [old_path]
    dialog = QDialog(window)
    dialog.setWindowTitle('Studio appearance')
    form = QFormLayout(dialog)
    name = QLabel(Path(old_path).name if old_path else 'Default studio background')
    name.setTextFormat(Qt.PlainText)
    form.addRow('Background',name)
    choose = QPushButton('Choose image…'); reset = QPushButton('Use default background')
    slider = QSlider(Qt.Horizontal); slider.setRange(0,100); slider.setValue(old_dim)
    choose.setToolTip('Choose a local image for the studio wallpaper; does not affect game assets.')
    reset.setToolTip('Return to the built-in studio background.')
    slider.setToolTip('Darken the wallpaper to improve interface legibility. 0% is lightest, 100% darkest.')
    def preview():
        try: apply(window,path[0],slider.value())
        except (ValueError,OSError) as error: QMessageBox.warning(dialog,'Appearance',str(error)); return False
        return True
    def select():
        file,_ = QFileDialog.getOpenFileName(dialog,'Choose studio background','','Images (*.png *.jpg *.jpeg *.webp *.bmp)')
        if file:
            previous=path[0]; path[0]=file
            if preview(): name.setText(Path(file).name)
            else: path[0]=previous
    def clear():
        path[0]=''; name.setText('Default studio background'); preview()
    choose.clicked.connect(select); reset.clicked.connect(clear); slider.valueChanged.connect(lambda _:preview())
    form.addRow(choose); form.addRow(reset); form.addRow('Dark overlay',slider)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); form.addRow(buttons)
    if dialog.exec()==QDialog.Accepted:
        if preview():
            s.setValue('wallpaper',path[0]); s.setValue('dim',slider.value()); s.sync()
    else:
        try: apply(window,old_path,old_dim)
        except ValueError: apply(window,'',55)
