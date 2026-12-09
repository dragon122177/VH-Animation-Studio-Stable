# VH Animation Studio

Maintained by VCVH. A Windows desktop studio for animation, compositing, visual effects and asset processing. Designed for personal creative workflows.

## Setup (authorized users)

Extract the source distribution to a writable folder outside the target directory and open `VH.bat`. On Windows x64, setup prepares local Python and missing dependencies. The full profile prepares AI models; use `VH-Core.bat` for the smaller profile or `VH-Install-Sharpening.bat` for Real-ESRGAN alone. Existing environments and models are reused. First setup requires internet and disk space.

Select the target installation if it is not detected. Close the game before writing or restoring resources.

## Studio workflows

**Animations** accepts videos, GIFs, image sequences and Spine sources. Original resolution, uncompressed RGBA32 textures, independent SD/HD resolution, nine entrances, native-style zoom, square framing and a 25–200% display-size control are available. Use native transparency or optional AI subject extraction, and Real-ESRGAN for sharpening. The preview is an approximation of the in-context result. If an atlas exceeds its limits, choose fewer frames, another resolution or compression; VH will not silently reduce quality.

Spine imports can use an individual source or a collection with `P<game ID>.zip`, `P<game ID>` folders or a `cards.json` mapping. `VH-Import-Card-Database.bat` accepts a locally obtained compatible catalog JSON with `misc=yes`; no database is bundled. The game catalog remains authoritative.

**Effects** builds video-backed activation effects and supports sound replacement. **Catalog** reads available local target resources. **Sync** checks native replacements once when VH opens an installation and on demand with **Verify now** or **Check assets**. No periodic checks or automatic asset writes. **History** records changes and supports restoration. Keep original backups and saved sources.

**Mods** exports verified compatible native replacements as a ZIP containing `0000/`, VCVH-branded installation instructions listing selected animations, with an optional custom message and optional compatibility manifest (off by default in the desktop export dialog). Recipients can extract the archive into a compatible target installation without running VH. Share only assets you are authorized to distribute.

**Local mod library (Atelier)** — In Mods, use **Save installed animations to library…** to save a named edition explicitly. Choose a category yourself, optionally assign a collection, and normally save one card per edition. The Mods workspace opens directly into a searchable card rail and edition table. Edit title, category and collection together; browse by card ID, title or category; preview saved animations, activate compatible editions with Master Duel closed, or export selected non-overlapping editions into a public ZIP. A multi-card pack activates all its cards. No automatic classification or permanent backup of displaced custom versions. Existing original backups and explicitly saved source media are preserved. Deleting an edition is explicit and does not uninstall it.

## Local data and updates

`VH_HOME` takes precedence over local settings. Fresh folders with `VH-PORTABLE` keep data under `data/`; other installations default to `%LOCALAPPDATA%\VH`. Preserve the resolved data directory when migrating. Do not rename backups or source-library paths. Local models, `.venv`, `.vh_runtime`, settings, target assets and history are not distributed.

Use **Update from GitHub** to check the configured source channel. Approve the update to download and verify compatible changes, close VH normally, and reopen automatically using the same Python environment. The new launcher waits for the old update lock. A staged update can be retried without downloading again. Save uncommitted editor work first; temporary previews close on restart. If automatic relaunch fails, open VH.bat manually. The first upgrade from 1.3.13 or earlier still requires one manual restart. **Repository…** lets you choose another trusted public GitHub repository with a compatible channel on its `main` branch. **Appearance…** selects a local wallpaper and darkness level. Your media and target assets are unaffected. See [Architecture](ARCHITECTURE.md) and [Development](DEVELOPMENT.md).

Copyright (c) 2026 VCVH. All rights reserved. Prior explicit written permission is required as described in [LICENSE](LICENSE), subject to applicable law and hosting terms. External libraries and model weights retain their own terms; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

### Optional enhancement

Use `VH-Install-Sharpening.bat` to prepare the optional Spandrel runtime. AnimeVideo v3 and APISR RRDB 2x, RRDB 4x and experimental DAT 4x download verified weights on first use. CUDA is selected when the existing PyTorch supports it; CPU is the fallback. Enhancement keeps the selected output dimensions and alpha and is framewise, not temporal video restoration. Check the animated preview for consistency. Use the intensity control to blend with the original. No automatic dependency installation occurs during rendering.

Third-party sources: [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN), [APISR](https://github.com/Kiteretsu77/APISR), [APISR model weights and license](https://huggingface.co/HikariDawn/APISR), [Spandrel](https://github.com/chaiNNer-org/spandrel). Their respective terms apply; weights and external source code are not bundled with VH.

### Preview progress and cancellation (1.2.5)

Animated preview runs in a separate read-only worker. Cancel Preview or window close stops rendering, including model downloads; verified weights are cached and partial downloads can resume if supported by the server. Missing optional runtime prompts before installation, displays installer output, and retries the preview after verification. Cancel during installation stops the preview after the installer completes to avoid damaging the environment. CPU/CUDA and frame progress are shown when enhancement runs. No game files are changed by preview; partial rendered frames are not resumed.

### Private archives (1.2.6)

In Mods, use **Export Private VH Archive** and **Import Private VH Archive** for your own selected native animations. The separate `.vhmod.zip` contains installed resources, verified original backups, operation history, and linked media/settings when available. Import directly with the target application closed. Existing unrelated records are preserved; incompatible or overlapping resources are rejected. Keep private archives to yourself (not encrypted; can include source artwork/video and original target resources). Public export ZIPs remain unchanged and cannot restore VH history. Only import trusted archives. Repeated imports recognize identical registered operations. New tests are included; live Windows validation is pending.

Private import (1.2.7) now reviews each card and existing variant. Compatible registered variants can be swapped after explicit approval; intact previous variants are exported automatically into `private-versions` in the history folder. Displaced live files and previous records are also saved under `import-recovery`. An unregistered matching animation is adopted; unknown unregistered files may be replaced with explicit consent, with separate recovery data. Archive originals are not assumed to match a newer game version. Missing files, incompatible registered layouts and invalid archives remain blocked. No change to public ZIPs.

### Installed animation preview (1.2.8, compatibility extended in 1.3.16)

Select a card in Animations or Synchronization and click **Preview installed animation**, or double-click a card in Your animations. Choose HD or SD. Play, pause, scrub and inspect the live texture frames on checkerboard, dark or white backgrounds. No source media or rebuild needed. This is a read-only diagnostic, not a full Unity/Spine player. Exact VH flipbooks take precedence; native Spine layouts use approximate playback or explicitly labeled texture pages when reconstruction is unavailable. Game scene effects are not simulated. Display thumbnails are scaled to fit; original stored frame dimensions are shown.

### Enhancement performance (1.2.9)

Automatic exact consecutive-frame reuse and nonopaque-output skipping for AI restoration; optional Spandrel models also skip tiles whose outputs would be discarded. No reduction in frame count, resolution, model precision or alpha quality. Activity log reports stage timings and restoration counts. Gains depend on footage, model and device; benchmark on your own hardware. Public exports and installed preview are unchanged.

### Advanced AI matting (1.3.0)

In Animations → Mode → Subject cut-out, choose ISNet Anime (original), BiRefNet General Lite or BiRefNet General HQ (not HR Matting). Optional ViTMatte Small Light/Strong refines uncertain alpha only, on local overlapping tiles with context. Gentle temporal stabilization only blends near-static partial-alpha pixels; keep framing disables square crop. Tooltips and **ⓘ How to choose…** explain each option. AI matte preserves visible source RGB; enhancement and chroma despill are independent. Use native color key for solid backgrounds. Preview and build share the settings; native rebuild recipes/private archives retain them. Consecutive exact RGB duplicates reuse the matte. All new refinements are opt-in. Models download on first use, then run locally; actual ONNX providers and ViTMatte device appear in the log. If optional dependencies are missing, run Animated preview and approve preparation. No change to installed mods. Verify actual footage and CUDA availability before judging quality or speed.

Model credits: BiRefNet (MIT), https://github.com/ZhengPeng7/BiRefNet; rembg local sessions, https://github.com/danielgatis/rembg; ViTMatte Small weights (Apache-2.0), https://huggingface.co/hustvl/vitmatte-small-composition-1k/tree/6a58ad7646403c1df626fbd746900aec7361ea1d. Weights not bundled.

### Stability & preview reuse (1.3.1)

Keep **Reuse preview for build** enabled to save the latest preview's full-resolution RGBA frames in a private temporary folder. Build verifies source and layer contents, render settings, local model weights, package versions and frame checksums before reuse. A mismatch, unavailable model fingerprint, disk budget or corrupt cache falls back to normal processing. Uncheck to force fresh inference; a new preview replaces the previous cache. Cache is never exported. ViTMatte blends overlapping tile predictions, protects existing faint alpha, and retries on CPU if CUDA runs out of memory; temporal stabilization avoids neighborhoods of motion. Review actual results before building. Retry failed previews with unchanged settings. No new model or runtime dependency.

### Catalog preview (1.3.2)

In Catalog, select a card and click **Preview animation / other printings…** (or double-click the row). Choose the exact ID and HD/SD; same-name printings remain separate, and cards with no active cut-in cannot be previewed. VH flipbooks play their live frames. Original Spine clips use an approximate diagnostic playback for basic bone/attachment animation, not a Unity or full Spine runtime; unsupported reconstruction falls back to texture pages. Choose **Use ID … as target** only when satisfied. This selects the ID without building or modifying resources. VH record status is not an integrity check. Real game validation pending.

### Automatic storage maintenance (1.3.3)

The launcher automatically cleans recognized inactive managed preview folders older than one hour. Preview owners and worker processes hold independent OS leases; live work and unknown contents are skipped. A normal preview replacement or close removes the current cache. Source update downloads are removed only with the updater lock and no pending update/recovery. The five latest explicitly completed, verified update backups are retained; old unmarked or uncertain backups remain protected. Models, partial downloads, personal media, archives, target resources and mod history are never cleaned automatically. The **Storage & cache…** button shows local usage and offers safe manual cleanup. Legacy system TEMP folders and external/shared model caches are not automatically removed because ownership or activity cannot be verified. Restart through VH.bat after the update to activate launcher maintenance.

### Reliability (1.3.4)

If VH is interrupted during a staged game/history write, the next launch detects its durable recovery journal and blocks new writes. Close the target application, select **Recover interrupted operation…**, and confirm a verified rollback. Recovery checks the same LocalData profile, all original backup hashes and all current file hashes before restoring anything; unknown external changes block recovery rather than guessing. Keep interrupted-operation folders for diagnosis. Legacy unmarked recovery data is not automatically applied. Early RAM estimates and isolated catalog preview rendering protect the UI without silently reducing animation quality. No new dependencies. Actual Windows/game testing is still required.

### Exact atlas frame reuse (1.3.5)

**Reuse identical atlas frames** in Render settings is enabled by default. Only byte-identical final RGBA images share an atlas region; all sampled timeline keys and timestamps remain. Uncheck to force conventional packing. Mandatory native page/material counts remain unchanged; too few unique images triggers traditional packing. Build validates references in both qualities before committing. The public ZIP remains standalone game bundles. The existing 15-second duration limit and texture encoding are unchanged. Actual game playback and scaled/compressed texture quality still need validation.

### Adaptive static region reuse (1.3.6, experimental)

Enabled by default in Render settings. For native single-page RGBA32 with identical HD/SD resolution, VH evaluates multiple tile sizes, sharing only exact final RGBA regions including four-pixel neighbor guards. The regional layout must save at least 25% of atlas pixels and stay inside bounded page/region/slot budgets; otherwise normal packing is used. No timing, resolution or native material changes. Disable the checkbox for the conventional layout. The installed preview reconstructs each stored sample. Public ZIPs still contain only normal native resources and instructions. in-context rendering compatibility and performance remain to be tested.

### 1.3.7 — Page-aware regional reuse and installed version

The experimental RGBA32 regional method supports existing multi-page native layouts and separate SD/HD scales. Both qualities must meet the exact 25% savings gate and the per-page/aggregate safety budgets; otherwise conventional packing is used. The activity log reports page counts, format, scale and exact budget failures. The main title and header display the running `__version__`, which updates after a successful update and restart. Real game validation remains pending.

### 1.3.8 — Independent quality atlas strategies

Each native HD/SD quality selects traditional, exact frame reuse or experimental exact regional reuse independently. If a conventional layout fits, regional reuse must save at least 25%; otherwise any safe exact regional layout can be considered. Both qualities are preflighted before staging. Existing native page counts, frame timing, resolution/format settings and standalone ZIP format are preserved. If any quality cannot fit, installation is blocked with a quality-specific diagnostic. Actual game playback remains to be validated.

### 1.3.9 — Independent texture formats

Render settings provide separate HD and SD format selectors. To keep HD uncompressed while making a large SD page smaller, choose **HD: RGBA32**, **SD: BC7**, and leave Same resolution in SD and HD enabled. BC7 is lossy, approximately 4:1 versus RGBA32, and does not change pixel dimensions or timeline keys. Explicit encoding will fail rather than silently switch formats. Regional reuse remains experimental and is considered only for RGBA32. The 16,384px dimension limit and 512 MiB RGBA32 cap remain; encoder working RAM can be much larger than compressed texture data. Public native ZIP remains independent. Game validation pending.

### 1.3.10 — Function guide and visible checkboxes

Hover over controls and form labels for contextual explanations; dropdown choices explain their selected mode. Use **Function guide…** in Studio settings to search controls and actions even when they are unavailable in the current mode. Checkboxes and checkable export list entries have larger high-contrast indicators. Processing settings, texture formats and public ZIP behavior are unchanged.

### 1.3.11 — Live function guide

Press F1 or Function guide… to search help from the running workspace, including every documented dropdown option. Newly added controls with a meaningful tooltip and a visible form label or accessible name are discovered automatically. Static entries cover dialog actions not currently open. Developers must still document new functionality; no descriptions are invented. The guide shows the running version and search count. Copy activity log includes the running version; review local paths before sharing. No changes to game-resource processing or public ZIPs.

### 1.3.12 — in-context framing preview

Use Animated preview → Game viewport (estimated). The preview evaluates the same native Spine zoom/Body movement keys as export, shows a 5% safe margin, checks visible alpha bounds across sample intervals, and allows size/vertical adjustment without re-running image processing. Fit to safe area reduces display size only; Apply framing copies selected settings into the editor. Negative vertical position lowers the character, positive raises it. Camera settings are diagnostic estimates; calibrate against actual the target application screenshots and save locally. Full processed frame view remains available. No texture, timing or public ZIP changes.

**Unlink stale record…** (Synchronization) verifies every owned native bundle in the current resource group and archives the record only when none matches the installed mod. Shared records and registration edits are blocked. The record is saved under the installation history `unlinked/` folder; source and backups are retained. Use Rebuild selected instead when you want to rebuild directly. No game files are changed.
