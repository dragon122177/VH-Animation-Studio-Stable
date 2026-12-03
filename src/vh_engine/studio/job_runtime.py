"""Process supervision independent of Qt. No process is terminated during a game write."""
import importlib
import logging
import multiprocessing
import pickle
import queue


def callable_reference(fn):
    module = getattr(fn, '__module__', '')
    name = getattr(fn, '__qualname__', '')
    if not module or module == '__main__' or not name or '<' in name:
        return False
    try:
        value = importlib.import_module(module)
        for part in name.split('.'):
            value = getattr(value, part)
        pickle.dumps(fn)
        return value is fn
    except (AttributeError, ImportError, TypeError, pickle.PickleError):
        return False


def failure(exc):
    from vh_engine.errors import VHError
    if isinstance(exc, VHError):
        return str(exc)
    return f'{type(exc).__name__}: {exc}'


def perform(fn, args, kwargs):
    try:
        return 'done', fn(*args, **kwargs)
    except Exception as exc:
        logging.getLogger('vh_engine').debug('Job error', exc_info=True)
        return 'fail', failure(exc)


def child(fn, spec, args, kwargs, channel):
    from vh_engine import progress
    from vh_engine.core.context import Ctx
    from vh_engine.core.game import Game
    from vh_engine.core.journal import Journal
    logger = logging.getLogger('vh_engine')
    class Forward(logging.Handler):
        def emit(self, record):
            channel.put(('log', self.format(record), record.levelno))
    handler = Forward()
    handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    unsubscribe = progress.listen(lambda text,i,n: channel.put(('prog',str(text),-1 if i is None else int(i),int(n or 0))))
    try:
        path, dry, journal, check = spec
        ctx = Ctx(Game(path), dry_run=dry, journal=Journal(journal), check_running=check)
        result = perform(fn, (ctx,*args), kwargs)
        try:
            payload = pickle.dumps(result)
        except Exception as exc:
            payload = pickle.dumps(('fail','Operation completed but result could not be serialized: '+failure(exc)))
        channel.put(('result',payload))
    except Exception as exc:
        channel.put(('result',pickle.dumps(('fail',failure(exc)))))
    finally:
        unsubscribe()
        logger.removeHandler(handler)


def supervise(fn, spec, args, kwargs, emit, *, context=None):
    ctx = context or multiprocessing.get_context('spawn')
    channel = ctx.Queue()
    process = ctx.Process(target=child,args=(fn,spec,args,kwargs,channel))
    started = False
    result = None
    try:
        process.start()
        started = True
        while True:
            try:
                event = channel.get(timeout=.2)
            except queue.Empty:
                if process.is_alive():
                    continue
                # A child may have exited just before the feeder completed. Drain once more.
                try:
                    event = channel.get(timeout=.25)
                except queue.Empty:
                    break
            if event[0] == 'result':
                result = pickle.loads(event[1])
            else:
                try:
                    emit(*event)
                except Exception:
                    logging.getLogger('vh_engine').debug('Job observer error', exc_info=True)
            if result is not None and not process.is_alive():
                break
        process.join()
        if process.exitcode != 0:
            return 'fail',f'Worker exited with code {process.exitcode}; verify operation history before retrying.'
        return result if result is not None else ('fail','Worker returned no result; verify operation history before retrying.')
    except Exception as exc:
        return 'fail', failure(exc)
    finally:
        if started:
            # Wait rather than kill a process which might still be committing game files.
            process.join()
        channel.close()
        channel.join_thread()
        if started:
            process.close()
