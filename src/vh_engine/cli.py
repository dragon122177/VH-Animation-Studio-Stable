"""VH terminal entry point. Declarative command grammar and operation dispatch."""
import argparse
from dataclasses import asdict, is_dataclass
import json
import logging
import sys

from vh_engine import __version__, pick
from vh_engine.errors import VHError, Ambiguous


def arg(name, **kwargs):
    return (name, kwargs)


def flag(name):
    return arg(name, action='store_true')


CARD = arg('card', nargs='?')
DONOR = arg('donor', nargs='?')
SEARCH = (arg('query', nargs='+'), arg('--has', choices=['cutin','runfx','any','none']), arg('--limit', type=int, default=30))
SHOW = (arg('ids', nargs='+'),)
ADD = (CARD, DONOR, flag('--clone'), flag('--force'))
FX = (CARD, DONOR, flag('--replace'))
MEDIA = (CARD, arg('source', nargs='?'), arg('--frames', type=int, default=120),
         arg('--cell', type=int, default=1080), arg('--mode', choices=['full','square','matte','white'], default='full'),
         flag('--sharp'), arg('--preview'))
VIDEO = MEDIA + (arg('--duration', type=float, default=4.8), arg('--size', type=int),
                 flag('--pop'), flag('--no-pop'), arg('--donor'), flag('--replace-existing'), flag('--save-source'))
FXVIDEO = MEDIA + (arg('--duration', type=float, default=5.0), arg('--max-size', type=float), arg('--sound'), flag('--no-audio'))
# Keep existing public command names, aliases, options and defaults.
COMMANDS = [
 ('ui','ui',('menu',),()), ('find','search',('f','search'),SEARCH), ('show','show',(),SHOW),
 ('add','add',(),ADD), ('fx','fx',(),FX), ('rm','rm',('remove',),(CARD,)),
 ('undo','undo',(),(arg('ids',nargs='*'),)), ('mine','mine',('ls',),()),
 ('info','info',(),()), ('resync','resync',(),()), ('history','history',('log',),(flag('--names'),)),
 ('cards search','search',(),SEARCH), ('cards show','show',(),SHOW),
 ('cards list','cards_list',(),(arg('what',choices=['cutin','runfx']),arg('--source',choices=['game','yours','wiped']))),
 ('cutin list','cut_list',(),(flag('--all'),)), ('cutin add','add',(),ADD),
 ('cutin remove','cut_remove',(),(CARD,)), ('cutin verify','verify',(),(CARD,)),
 ('cutin video','video',(),VIDEO), ('cutin reskin-export','texture_out',(),(arg('card'),arg('out'))),
 ('cutin reskin-import','texture_in',(),(arg('card'),arg('png',nargs='+'))),
 ('runfx list','fx_list',(),(flag('--donors'),)), ('runfx add','fx',(),FX), ('runfx remove','fx_remove',(),(CARD,)),
 ('runfx video','fxvideo',(),FXVIDEO), ('runfx framing','framing',(),(arg('card'),arg('max_size',type=float))),
 ('video','video',(),VIDEO), ('fxvideo','fxvideo',(),FXVIDEO),
 ('spine','spine',(),(arg('source',nargs='?'),arg('cards',nargs='*'),flag('--all'),flag('--list'),flag('--check'),flag('--force'),arg('--anim'),arg('--scale',type=float,default=1.0))),
 ('sound info','sound_info',(),(arg('label'),)), ('sound card','sound_card',(),(arg('card'),)),
 ('sound inject','sound_inject',(),(arg('label'),arg('wav',nargs='?'))),
 ('sound use','sound_use',(),(arg('card'),arg('label'))), ('sound restore','sound_restore',(),(arg('label'),)),
 ('mod export','mod',(),(arg('out',nargs='?',default='.'),arg('--name',required=True),arg('--record',action='append',required=True))),
]


def build_parser():
    root = argparse.ArgumentParser(prog='vh_engine', description='VH animation editor and terminal operations')
    for names, options in [(('--game',),{}),(('-n','--dry-run'),{'action':'store_true'}),(('-v','--verbose'),{'action':'store_true'}),(('--lang',),{}),(('--version',),{'action':'version','version':f'vh_engine {__version__}'})]:
        root.add_argument(*names, **options)
    menus = {'':root.add_subparsers(dest='cmd')}
    for route, action, aliases, arguments in COMMANDS:
        group, _, name = route.rpartition(' ')
        if group not in menus:
            parent = menus[''].add_parser(group, aliases=['fxsound'] if group=='sound' else [])
            menus[group] = parent.add_subparsers(dest='sub', required=True)
        entry = menus[group].add_parser(name, aliases=list(aliases))
        for option, settings in arguments:
            entry.add_argument(option, **settings)
        entry.set_defaults(action=action)
    return root


def _interactive():
    return bool(getattr(sys.stdin, 'isatty', lambda: False)())


def _input(value, prompt):
    if value is not None and str(value).strip():
        return value
    if not _interactive():
        raise VHError(f'Required argument: {prompt}')
    try:
        result = input(prompt + ': ').strip()
    except EOFError as exc:
        raise VHError('Input cancelled') from exc
    if not result:
        raise VHError('Input cancelled')
    return result


def _path(value, prompt='source'):
    result = pick.path(_input(value,prompt))
    if not result.exists():
        raise VHError(f'Path not found: {result}')
    return result


def _print(value):
    def convert(obj):
        if is_dataclass(obj):
            return asdict(obj)
        if isinstance(obj,set):
            return sorted(obj)
        return str(obj)
    if value is not None:
        print(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2,default=convert))


class Session:
    def __init__(self, ctx, options):
        self.ctx, self.options = ctx, options
        self._names = None
        self._loaded = False
        self._inventory = None

    @property
    def names(self):
        if not self._loaded:
            from vh_engine.core.cards import CardDB
            try:
                self._names = CardDB(self.ctx.game,self.options.lang).load()
            except VHError as exc:
                logging.getLogger('vh_engine').warning('Names unavailable: %s',exc)
            self._loaded = True
        return self._names

    @property
    def inventory(self):
        if self._inventory is None:
            from vh_engine.ops.inventory import Inventory
            self._inventory = Inventory(self.ctx.game,self.ctx.journal,self.names)
        return self._inventory

    def card(self,value,want=None):
        query = _input(value,'Card name or ID')
        if not pick.needs_names(query):
            return pick.card(None,query)
        try:
            return pick.card(self.names,query,self.inventory,want)
        except Ambiguous as exc:
            if not _interactive():
                raise
            for i,cid in enumerate(exc.candidates,1):
                print(f'{i}: {cid} {self.names.name(cid)}')
            answer = _input(None,'Choose result number or card ID')
            if not str(answer).isdigit():
                raise VHError('Invalid card selection')
            number=int(answer)
            return exc.candidates[number-1] if 1<=number<=len(exc.candidates) else number

    def execute(self):
        a,ctx=self.options,self.ctx
        action=a.action
        from vh_engine.ops import cutin,runfx,tx
        if action=='info':
            from vh_engine.core.catalog import Catalog
            from vh_engine.core.game import is_running
            return dict(game=str(ctx.game.dir),group=ctx.game.group,manifest=len(Catalog(ctx.game).data['informations']),running=is_running(),history=str(ctx.journal.folder),records=len(ctx.journal.load()))
        if action=='search':
            return self.inventory.search(' '.join(a.query),has=a.has,limit=a.limit) if self.names else []
        if action=='show':
            return [self.inventory.info(self.card(c)) for c in a.ids]
        if action=='cards_list':
            return self.inventory.cards_with(a.what,a.source)
        if action=='mine':
            from vh_engine.history.mod_history import kinds_by_card
            return kinds_by_card(ctx.journal)
        if action=='history':
            rows=[]
            for record in ctx.journal.load():
                row=asdict(record)
                if a.names and self.names and record.card:
                    row['name']=self.names.name(record.card)
                rows.append(row)
            return rows
        if action=='resync':
            return tx.resync(ctx)
        if action=='undo':
            history=ctx.journal.load()
            if not history:
                raise VHError('No operations to undo')
            return tx.undo_ids(ctx,a.ids or [max(history,key=lambda r:r.time).id])
        if action=='rm':
            records=ctx.journal.for_card(self.card(a.card))
            if not records:
                raise VHError('No VH history for this card')
            return tx.undo_ids(ctx,[r.id for r in records])
        if action=='cut_list':
            return [r for r in cutin.list_cards(ctx.game,ctx.journal) if a.all or r[1]!='game']
        if action=='fx_list':
            return runfx.list_effects(ctx.game) if a.donors else [r for r in runfx.list_cards(ctx.game,ctx.journal) if r[1]!='game']
        if action in ('add','verify'):
            from vh_engine.core.catalog import Catalog
            cid=self.card(a.card)
            if action=='add':
                operation=cutin.clone if a.clone else cutin.borrow
                operation(ctx,cid,self.card(a.donor or '11016','cutin'),force=a.force)
                if ctx.dry_run:
                    return 'Dry run complete'
            return {'card':cid,'missing':cutin.missing(Catalog(ctx.game),cid)}
        if action=='cut_remove':
            return cutin.remove(ctx,self.card(a.card))
        if action=='fx':
            return runfx.borrow(ctx,self.card(a.card),self.card(a.donor,'runfx'),replace=a.replace)
        if action=='fx_remove':
            return runfx.remove(ctx,self.card(a.card))
        if action=='texture_out':
            return [str(p) for p in cutin.reskin_export(ctx,self.card(a.card),pick.path(a.out))]
        if action=='texture_in':
            inputs=[]
            for item in a.png:
                path=_path(item)
                inputs.extend(sorted(path.glob('*.png')) if path.is_dir() else [path])
            return cutin.reskin_import(ctx,self.card(a.card),inputs)
        if action in ('video','fxvideo','framing'):
            from vh_engine.ops.video import cutin_flip,runfx_flip,audio
            cid=self.card(a.card)
            if action=='framing':
                return runfx_flip.set_framing(ctx,cid,a.max_size)
            source=_path(a.source)
            common=dict(n=a.frames,cell=a.cell,duration=a.duration,mode=a.mode,sharp=a.sharp,preview_dir=a.preview)
            if action=='video':
                donor=None if a.replace_existing else self.card(a.donor or '11016','cutin')
                return cutin_flip.apply(ctx,cid,source,**common,size=a.size,pop=False if a.no_pop else True if a.pop else None,donor=donor,replace_existing=a.replace_existing,save_source=a.save_source)
            video_audio=not a.no_audio and source.is_file() and audio.has_audio(source)
            label=a.sound or (runfx_flip.DEFAULT_CARRIER if video_audio else '')
            return runfx_flip.apply(ctx,cid,source,**common,max_size=a.max_size,se_label=label,video_audio=video_audio)
        if action=='spine':
            from vh_engine.ops import spine
            source=_path(a.source)
            if spine._single(source):
                if len(a.cards)!=1:
                    raise VHError('Specify exactly one target card for one Spine source')
                return spine.port_card(ctx,self.card(a.cards[0]),source,force=a.force,anim=a.anim,scale=a.scale)
            if a.check:
                return spine.check_all(ctx,source)
            if a.all:
                return spine.port_all(ctx,source,force=a.force)
            if a.cards:
                return [spine.port_card(ctx,self.card(c),source,force=a.force,anim=a.anim,scale=a.scale) for c in a.cards]
            return spine.scan(source,ctx.game)
        if action.startswith('sound_'):
            from vh_engine.ops import sound
            if action=='sound_info':
                return {'label':a.label,'available':sound.on_disk(ctx.game,a.label),'reason':sound.why_missing(a.label) if not sound.on_disk(ctx.game,a.label) else ''}
            if action=='sound_card':
                from vh_engine.core.gate import RunFxGate
                return {label:sound.on_disk(ctx.game,label) for label in sound.labels_of_card(RunFxGate(ctx.game),self.card(a.card))}
            if action=='sound_inject':
                return sound.inject(ctx,a.label,_path(a.wav,'WAV'))
            if action=='sound_use':
                return runfx.set_sound(ctx,self.card(a.card),a.label)
            if action=='sound_restore':
                return sound.restore(ctx,a.label)
        if action=='mod':
            from vh_engine.ops.mod_export import export_mod
            return str(export_mod(ctx,a.record,pick.path(a.out),a.name))
        raise VHError(f'Unknown operation: {action}')


def open_desktop(game_dir=None, dry_run=False):
    """Open the editing workspace only when its write policy permits it."""
    from vh_engine.installation.settings import read_only

    if dry_run or read_only():
        raise VHError("Desktop editing requires write access. Use a CLI operation with --dry-run instead.")
    from vh_engine.gui.app import main as gui_main

    return gui_main(argv=[], game_dir=game_dir)


def main(argv=None):
    raw=list(sys.argv[1:] if argv is None else argv)
    # Global switches remain accepted after a command. Never interpret literal arguments after --.
    boundary=raw.index('--') if '--' in raw else len(raw)
    flags={'-n','--dry-run','-v','--verbose'}
    ordered=[x for x in raw[:boundary] if x in flags]+[x for x in raw[:boundary] if x not in flags]+raw[boundary:]
    parser=build_parser()
    a=parser.parse_args(ordered)
    if not getattr(a,'action',None):
        if not _interactive():
            parser.print_help()
            return 0
        a.action='ui'
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError, OSError):
            pass
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,format='%(message)s')
    try:
        if a.action=='ui':
            return open_desktop(game_dir=a.game, dry_run=a.dry_run) or 0
        from vh_engine.core.context import Ctx
        _print(Session(Ctx.open(a.game,dry_run=a.dry_run),a).execute())
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        if a.verbose and not isinstance(exc,VHError):
            raise
        print(f'VH: {exc}',file=sys.stderr)
        return 1
