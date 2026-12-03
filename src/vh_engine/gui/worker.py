"""Qt adapters for VH job supervision and logging."""
import logging
from PySide6.QtCore import QObject, QRunnable, Signal
from vh_engine.studio.job_runtime import callable_reference as picklable, perform, supervise


class _LogSignals(QObject):
    line = Signal(str,int)
    progress = Signal(str,int,int)


def _send(signal, *args):
    try:
        signal.emit(*args)
    except RuntimeError:
        pass


class LogBridge(logging.Handler):
    def __init__(self):
        super().__init__()
        self.sink = _LogSignals()
        self.setFormatter(logging.Formatter('%(message)s'))

    def emit(self, record):
        _send(self.sink.line,self.format(record),record.levelno)

    def on_progress(self,text,i,n):
        _send(self.sink.progress,str(text),-1 if i is None else int(i),int(n or 0))


class _Result(QObject):
    done = Signal(object)
    failed = Signal(str)


class Job(QRunnable):
    def __init__(self,fn,*args,**kw):
        super().__init__()
        self.fn,self.args,self.kw=fn,args,kw
        self.signals=_Result()
        self.setAutoDelete(False)

    def outcome(self):
        return perform(self.fn,self.args,self.kw)

    def run(self):
        status,value=self.outcome()
        _send(self.signals.done if status=='done' else self.signals.failed,value)


class ProcJob(Job):
    def __init__(self,fn,ctx,*args,**kw):
        super().__init__(fn,*args,**kw)
        self.spec=(str(ctx.game.dir),ctx.dry_run,str(ctx.journal.folder),ctx.check_running)
        self.sink=None

    def forward(self,kind,*values):
        if self.sink is not None:
            if kind=='log':
                _send(self.sink.line,*values)
            elif kind=='prog':
                _send(self.sink.progress,*values)

    def outcome(self):
        return supervise(self.fn,self.spec,self.args,self.kw,self.forward)
