# VH architecture

All runtime Python modules live under `src/vh_engine`. Setuptools discovers the package automatically.

| Package | Responsibility |
| --- | --- |
| `bootstrap` | Local Python setup, launch, component updates and source migration support |
| `core` | Game resource access, catalog and registration adapters, CRC/codec and journal interfaces |
| `installation` | Settings, card mapping, resource discovery, indexes and diagnostics |
| `history` | Transaction coordination, registration records, restoration and journal operations |
| `imaging` | Decode, raster geometry, segmentation, animation motion and previews |
| `formats` | Texture, audio, bundle, timeline and serialized data adapters |
| `spine` | Source discovery, validation, atlas parsing and writing |
| `effects` | Activation-effect generation and framing |
| `ops` | Game-facing animation, effect, audio and mod export workflows |
| `gui` / `studio` | Qt workspaces, controls, view models, task dispatch and shared studio services |

`gui/app.py` is the desktop shell. The animation and effect workspaces have their own modules and share the shell's game session. The Mods workspace exports a ZIP with the `0000/` tree, branded instructions, selected animation names and optional compatibility metadata. Export validation remains mandatory regardless of the manifest option.

Catalog and registration writes share verified snapshot persistence; history and backups remain compatible with earlier installed replacements. Persisted operation identifiers, resource paths, case-sensitive CRC inputs, registration fields and codec constants are data contracts. Do not rename those contracts as part of a source refactor.

The GitHub source channel validates supported previous source hashes, downloads files to a staging area, and applies verified changes on restart with transaction backups. Local dependencies, assets and data are outside its write scope.
