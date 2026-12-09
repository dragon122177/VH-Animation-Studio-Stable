# Version history

## 1.4.1 — Gallery workspace

- Put the saved library directly inside Mods: searchable card rail, editions table, visible category and size, persistent selection during refresh, and a single details form. Save, preview and activate are accessible without reopening a browser dialog. Advanced archive operations remain in More. Recorded history is not a live verification; use Verify installed. No new dependencies or changes to archive write/activation semantics.

## 1.4.0 — Atelier

- Local mod library with manually named and classified editions, exact card ID grouping, collections and explicit size reporting. Save, rename, preview, activate, export or delete saved editions; public ZIPs exclude private originals, sources and library metadata. Multiple archives can be exported together if their cards/resources do not overlap.
- Explicit save policy: no permanent backup of displaced custom editions, and source/settings are saved only when requested. Original backups and transaction rollback remain. New data defaults to the installation folder; existing legacy data is retained until verified offline migration.
- Reuse the installed animation preview for saved archives, with HD/SD selection. Quick activation blocks unknown resource conflicts. Multi-card packs activate their full card set.
- Windows regression suites separate native Qt runtime tests from engine tests; both interpreters passed 619 tests each, one optional PyTorch test skipped. Real game/GUI validation remains pending. No dependency or launcher change. Temporary private-import extraction still uses the OS temp directory.

## 1.3.23 — Responsive preview and scrollbars

- Give Preview two independently scrollable, resizable panes with non-live splitter dragging, wrapped settings and fixed approval/build actions. Make scrollbars wider and higher contrast throughout Studio. Add an offscreen scroll regression; Windows UI validation pending. No engine or model changes.

## 1.3.22 — Faster verified updates

- Rolling eight-request download window removes batch stalls; verified cache hits avoid redundant disk writes. Keep pinned revisions, hash and syntax checks, bounded downloads, transactional backups and post-write verification. CI runs the full regression suite once per supported Python version and cancels superseded PR runs. Real Windows/network timing not measured.

## 1.3.21 — Manual protection masks

- Add Protect mask area to Preview and the source workspace. Draw multiple fixed source-space polygons that preserve selected pixels during chroma key and AI cut-out, including edge refinement. Masks remain independent of chroma seeds and enhancement selection. The same settings feed Preview and Build; no new dependencies. Masks do not track motion or lock subsequent enhancement. Real Windows/model validation pending.

## 1.3.20 — Interactive animated preview

- Edit chroma key and AI matte settings, enhancement model/intensity, frame count/resolution, timing, native zoom and SD/HD packing options in Preview. Reprocess from source, reset edits, compare before/after, and approve settings or invoke the existing guarded builder. Pending or failed renders cannot be approved. Verified full-resolution cache reuse remains conditional on matching fingerprints. Motion/composition source settings remain in the main workspace. Live Windows UI/model validation pending.

## 1.3.19 — Independent atlas page recovery

- Record the active native decode page or pose reconstruction phase. After a native crash, preserve completed thumbnails, skip the identified interrupted page and recover other missing pages in separate processes under a shared time budget. Report exactly which pages could not be recovered. No changes to exact VH flipbooks, game files or export quality. Actual P22959 atlas validation remains pending.

## 1.3.18 — Isolated native Spine preview

- Native installed-animation preview now decodes and reconstructs in a separate read-only process using verified temporary bundle snapshots. Completed page thumbnails survive native access violations, with explicit partial-result labels; no game writes. Validate texture dimensions before native decode and keep existing memory budgets. Inactive registrations have a clearer diagnostic. Exact VH flipbook decoding remains unchanged. Real game validation pending.

## 1.3.17 — Faster stable update detection

- Resolve main through the GitHub API on each manual check, then pin the manifest and every payload to the same immutable commit. Bounded four-way downloads reuse verified cached payloads. Existing hash checks, transaction, backups and automatic restart remain. CI enables pip caching without dropping either regression suite. GitHub availability and API limits still apply.

## 1.3.16 — Installed animation preview compatibility

- Installed animation preview uses the same read-only native Spine fallback as Catalog when the exact VH flipbook reader cannot reconstruct an atlas. Exact and regional VH decoding still take precedence. Unsupported animation tracks show explicitly labeled texture pages when readable. UTF-8 BOM accepted. No installed game resources are modified.

## 1.3.15 — Unlink stale native animation records

- Explicit Synchronization action verifies all owned resources, blocks active or shared records, and archives fully displaced records locally without deleting backups, saved media or changing game files. Archive precedes active journal removal; failure retains the record. Dry run remains non-mutating.

## 1.3.14 — Automatic restart after verified updates

- Approved updates are staged and VH closes normally, then relaunches with the same Python interpreter. The replacement launcher waits for the old process to release its update lock, preserving transactional verification and rollback. No dependency reinstall. Active jobs block restart; failed relaunch keeps the staged update for manual recovery.
- Pending updates can be retried from Update from GitHub without downloading again. The new launcher reports a successful application in the activity log and status. Unsaved editor fields and temporary previews close only after approval. Initial upgrade from an older updater still needs a manual restart.

## 1.3.13 — On-demand integrity checks

- Removed the recurring 60-second integrity scan and automatic scans after operations. Verify native replacement hashes when opening an installation (including startup) or explicitly selecting Verify now / Check assets. After an operation, the integrity panel prompts for a manual refresh. No changes to installed resources, source media, backups or history.

## 1.3.12 — Calibratable in-context framing preview

- Animated Preview uses uncropped processed thumbnails and full-resolution alpha bounds, with native Spine zoom/translation evaluated from the exported keys. Estimated camera viewport, 5% safe area, clipping diagnostics across attachment hold intervals, continuous playback and fit-to-safe-area control. Adjustable camera world width, height and center, saved locally; default 4800 × 2700 is an estimate, not a measured the target application camera.
- Live size and vertical position adjustments, applied explicitly to render settings without reprocessing frames. Vertical position is native Body setup translation, supported by traditional and regional skeletons, saved recipes and private archives. No changes to the existing zoom curve, frame timeline, resolution, encoding or standalone mod ZIP. Actual Unity camera calibration and game validation remain pending.

## 1.3.11 — Live function guide and regression maintenance

- The guide reads documented controls and every documented dropdown option from the running workspace, retaining the static reference for dialogs. Search supports multiple words, shows match counts and installed version, and opens with F1. New controls with proper tooltip and label/name appear automatically; meaningful documentation is still required when adding a function.
- Form-label help follows dropdown changes. Added one-click clipboard copy of the activity log with running version (review local paths before sharing). No animation engine, texture, backup or ZIP changes.
- Updated stale regression fixtures for resumable model downloads, version metadata, journaled deletion, UTF-8 source, independent format selectors, enhancement signatures and literal diagnostic matching. Prior CI reported 10 failures, 547 passes and one skip; fresh validation required.

## 1.3.10 — Contextual function help and visible checkboxes

- Contextual tooltips across animation, motion/composition, render, effects/sound, catalog, synchronization, preview and export controls. Dropdown item explanations, source picker help, searchable sidebar Function guide, and form-label help. Existing detailed tooltips retained.
- Larger high-contrast checkbox indicators for controls and checkable list items; clear checked/unchecked/disabled states and generated check marks. Consistent with wallpaper settings, no external assets or changes to animation processing, export or game data. Windows UI validation pending.

## 1.3.9 — Independent HD/SD texture formats

- Separate HD and SD RGBA32/BC7 controls, defaulting to the previous uncompressed selection. Native planning and serialization honor each selected format, keeping frame timing, resolution, existing pages and standalone ZIP export. Exact regional reuse remains available for RGBA32 qualities; BC7 uses the conventional/exact-frame layout. Explicit format selection refuses silent codec fallback. BC7 pages are aligned with transparent padding outside atlas regions, not resampled. Logs report estimated texture bytes and raw atlas canvas memory. Saved recipes/private archives retain separate format settings; older recipes continue to use their shared format. Actual Windows/game validation pending.

## 1.3.8 — Independent quality atlas planning

- Each native HD/SD quality selects its own standard, exact-frame or exact-region atlas. Preflight both before staging; preserve page/material counts, timing, display geometry, explicit resolution and encoding. Mixed regional/traditional resources export via the same native ZIP.
- Regional savings gate is 25% only when ordinary packing fits; if it fails, any exact regional layout within the existing texture/aggregate limits may be selected. Additional tile sizes and compact conventional grids improve packing without dropping images.
- Logs report selected strategy and precise failing quality. No automatic resolution or format changes. Real game rendering remains pending.

## 1.3.7 — Native page-aware regional reuse and automatic version display

- Regional RGBA32 analysis now supports existing multi-page native resources and separate HD/SD scales. Plans are independent per quality; all required pages and material references remain intact. If either quality cannot save 25% within the per-page 512 MiB and aggregate 1 GiB planning limits, use conventional packing. Multi-page regional preview reconstructs installed samples with a memory guard.
- Activity log reports actual native page counts, encoding, SD scale, per-quality analysis, and failed atlas dimensions/estimated MiB. No automatic changes to resolution, duration or frame count.
- Window title and header show the running engine version from `vh_engine.__version__` automatically after restart. Experimental game validation remains pending.

## 1.3.6 — Adaptive static region reuse (experimental)

- Exact final RGBA tiles with surrounding four-pixel guards; no fuzzy matching or frame removal. Native region slots share atlas attachments while retaining every original timeline key. Evaluate multiple tile sizes; select only when at least 25% smaller than conventional exact-frame atlas, bounded by 256 slots, 8192 regions and 512 MiB/page. Otherwise use standard packing.
- First version limited to verified native single-page RGBA32 with identical HD/SD resolution. No new material slots, no runtime dependency for ZIP recipients, no automatic quality reduction. Experimental default-on checkbox can be disabled; saved in recipes/private archives. Installed preview reconstructs actual tile samples. Native game rendering, filtering and draw-call performance still need validation.

## 1.3.5 — Exact atlas frame reuse

- Compare final RGBA8 images after all processing using SHA-256 and exact equality. Keep every timeline attachment key and its timestamp, duration and runtime bone motion. No tolerance or temporal decimation.
- Pack unique frames in native single/multi-page atlases. Preserve existing page/material count; fall back to traditional packing if too few unique images. Validate timeline, skin and atlas references in both qualities. Default-on compatibility switch is stored in recipes/private archives.
- Standalone ZIP format remains unchanged. Logs distinguish temporal samples and stored images. Existing 15-second duration limit and encoding unchanged. in-context validation pending.

## 1.3.4 — Reliability and interrupted-operation recovery

- Durable pre-write snapshots and SHA-256 intent records for staged game/history transactions. An interrupted operation is detected at startup and blocks new writes. Explicit verified rollback requires the target application closed and the same LocalData profile; unknown external changes or bad backups block recovery. Legacy pre-1.3.4 recovery directories remain untouched. No silent overwrite of target updates.
- Early source decode and conservative render RAM checks; no automatic quality reduction. Memory estimates are not guarantees and do not include every AI/VRAM allocation. Existing optional ViTMatte CPU retry remains.
- Installed/catalog preview decoding runs in the existing supervised child process. Native atlas-only fallback also handles unsupported timeline/attachment metadata; cumulative reconstructed region and mesh budgets.
- Synthetic recovery, memory and fallback tests added. Windows/game validation and full-suite execution pending.

## 1.3.3 — Automatic storage maintenance

- New preview files use the installation's managed preview-cache directory and independent OS leases for GUI owner and worker. Normal close/replacement still clears the current preview; startup removes only recognized inactive previews older than one hour. Unknown files, legacy TEMP folders and reparse points are retained.
- Under the launcher update lock, remove downloaded hash-named update blobs only if no stable/channel update or recovery is pending. Keep the five newest explicitly completed and verified source-update backups; pre-existing or unverified recovery folders are never pruned. New successful transactions receive a completion marker. Startup cleanup is best effort and cannot block startup on ordinary storage errors.
- Storage & cache dialog reports managed disk usage, offers manual safe cleanup and describes protected model/library data. External/shared model caches and partial weights are not deleted. No changes to mods, target resources, saved media or private archives.
- Added synthetic storage safety tests; Windows file-lock behavior and runtime tests remain pending.

## 1.3.2 — Catalog animation / printing preview

- Catalog selection and double-click open an exact-ID printing selector with registered cut-in, VH record, missing-registration or no-cut-in state. Preview live HD/SD resources and explicitly send the selected ID to Animations without building.
- Existing VH flipbook playback remains available. Original Spine cut-ins use an approximate read-only diagnostic renderer for common region and mesh attachments, basic bone transforms and attachment swaps. Complex curves, deform, constraints, draw order, shader and Unity camera effects are not simulated. If pose reconstruction fails, a clearly labeled texture-page viewer is shown instead of fake animation. No automatic substitution of another printing or resource writes.
- Synthetic regression tests added; actual target assets and Windows playback validation pending.

## 1.3.1 — Matte stability and preview reuse

- Session-only, optional full-resolution RGBA preview cache (2 GiB maximum, disk-space guard). Build verifies source/overlay/backdrop content, render settings, selected local model weights, runtime package versions and every frame hash. Cache miss/corruption triggers normal processing. No cache in game files, saved recipes or mod ZIPs.
- Blend overlapping ViTMatte tiles, protect existing weak alpha (1–30) and include faint nonzero alpha in refined subject bounds. Temporal filter excludes faint alpha and neighborhoods of changed pixels. No RGB reconstruction.
- Release the ONNX session before the next stage; ViTMatte CUDA OOM retries the same tile on CPU with an explicit progress message. Preview supports retry with unchanged settings and displays matte device information.
- Added synthetic cache and matte tests; actual model quality, CUDA performance and Windows execution remain unverified.

## 1.3.0 — Advanced local AI matting

- In Subject cut-out mode, choose ISNet Anime (unchanged default), BiRefNet General Lite or BiRefNet General HQ via rembg's local ONNX sessions. HQ is not the separate HR-matting checkpoint. Actual provider is logged; no automatic replacement of installed GPU runtime.
- Optional ViTMatte Small edge refinement (Light 3px / Strong 8px), pinned upstream revision, SHA-256 verified safetensors, local inference. Only tiles with uncertain alpha are inferred, with full-resolution context; no RGB reconstruction. Optional gentle temporal filter uses stable partial-alpha pixels only. Keep original framing disables common square crop. New options default off.
- Reuse consecutive identical RGB frames for the entire AI matte stage, retaining independent output arrays and frame count. Existing enhancement optimizations remain unchanged. Preview, build, linked recipe and private ZIP all carry the same settings. Tooltips and a help button explain use and tradeoffs.
- First-use models require downloads; prepare missing optional dependencies via Animated preview. Synthetic tests added; execution, Windows/CUDA and real-art quality validation pending.

## 1.2.9 — Conservative enhancement performance

- Reuse consecutive exactly identical RGBA frames during Real-ESRGAN and optional restoration; retain every frame and independent output arrays. Skip inference when a frame has no opaque pixels.
- For Spandrel models, skip tiles whose output would be entirely discarded; keep original tile geometry, padding, model precision and inputs for retained tiles.
- Apply partial Real-ESRGAN intensity during the frame loop instead of retaining the entire input sequence for a second pass. Preserve original alpha and nonopaque RGB.
- Log processing times by stage and actual inference/reuse counts. No persistent cache, quality reduction or changed defaults. Speedup depends on source footage and hardware; no measured Windows benchmark yet.
- Added synthetic equivalence, alpha, independence and tile-skip tests; execution pending.

## 1.2.8 — Installed animation preview

- Open the installed flipbook from Animations (button or double click) or Synchronization. Select HD or SD, play/pause, scrub frames and inspect on checker, dark or white backgrounds.
- Decode the current game atlas textures and attachment timing, including multi-page atlases and premultiplied alpha. No source video, AI inference, rebuild, game writes or journal writes required.
- This is a texture-frame diagnostic for VH-style flipbooks, not a full Unity/Spine runtime: camera, shaders and bone animation are not simulated. General rigged Spine animations are unsupported. Display thumbnails are limited to 480px; stored frame dimensions are shown.
- Added synthetic tests for page ordering, timing, PMA and malformed bounds. Execution and Windows validation pending.

## 1.2.7 — Review and switch private animation variants

- Review card names/IDs, resource filenames, incoming archive and existing records before importing; explicitly approve replacements.
- Switch compatible independent native replacements (e.g. SFW/NSFW) without manually restoring first. Preserve previous records, original backups and live bytes; automatically export an importable prior version when its registered resources are intact.
- Adopt matching resources even without a journal record. Allow explicit replacement of unknown unregistered files, with a compatibility warning and separate recovery snapshot. Archive originals are kept distinct from unknown live resources.
- Bind approval to reviewed archive metadata, journal, registration and resource hashes; recheck before writes. Missing resources, invalid archives, incompatible registered layouts and unsafe paths remain blocked.
- Added regression cases for swapping, adoption, unknown-file recovery and stale approval. Tests and Windows validation remain pending.

## 1.2.6 — Private animation archives

- Separate private .vhmod.zip export/import from the unchanged public Nexus ZIP exporter.
- Archive selected native animation resources, original backups, portable operation history, and linked source media/settings (if present).
- Import directly, preserve operation IDs and unrelated history, restore originals or adopt matching installed assets, and reject incompatible resources or overlapping records. Existing identical registered animations are recognized rather than duplicated.
- Verify ZIP entries and checksums before the transaction; use the existing rollback coordinator for synchronous write failures. Only import your own trusted archives; not a signed format or a crash-proof backup.
- Added synthetic round-trip, conflict, missing backup and public-archive rejection tests; execution and Windows validation remain pending. No changes to the public mod format.

## 1.2.5 — Cancelable preview and visible model preparation

- Run read-only animated previews in a separate local process; Cancel or window close stops the preview worker, not the game or a game-write job.
- Display elapsed time, current stage, actual frame/download progress, CPU/CUDA for enhancement, and installer output. Missing optional runtime prompts for approval before installation; cancel during package installation defers until preparation finishes safely.
- Resume verified model downloads from bounded .part files when HTTP Range is supported; restart if the server ignores the range, and publish only after SHA-256 verification. Completed models and packages are reused. Package installs are retried by checking what's missing, not resumed byte-for-byte.
- Added targeted tests for download resume, verification and missing runtime. Live inference, Windows UI and full suite still require validation. Partial preview frames themselves are not cached.

## 1.2.4 — Optional enhancement models

- Add AnimeVideo v3, APISR RRDB 2x / 4x and experimental APISR DAT 4x using the optional Spandrel loader.
- Download individual SHA-256-pinned model weights on demand; never redistribute weights or silently replace corrupted cached models.
- Use CUDA when available in the existing PyTorch runtime, otherwise CPU. Preserve frame dimensions and alpha; use tiled framewise RGB restoration and adjustable intensity.
- Share enhancement settings between preview, native build and saved source recipes. Older sharpening options remain supported.
- Re-run VH-Install-Sharpening.bat once to prepare the optional loader. No changes to target assets, mod exports or existing models.
- New regression cases added. Real model downloads, inference, Windows UI and full-suite execution are not yet validated. Anime4K and SeedVR2 are deferred.

## 1.2.3 — 2026-11-30

- Require a user-chosen ZIP name in the Mods export dialog.
- Brand the included instructions as VCVH Mods, list all selected animation names and game IDs, and include the Pixiv link.
- Add an optional custom message and an optional compatibility manifest (off by default in the desktop dialog). Internal export verification is unchanged; existing programmatic callers retain their manifest default.
- Add regression coverage for selected-only instructions, Unicode messages, optional manifests and stale-resource rejection. Windows UI and full-suite execution remain pending.

## 1.2.2 — 2026-11-30

- Add color-adaptive despill (0–100%), inward edge feather (0–3 source pixels), and matte shrink (0–3 source pixels) to chroma key refinement.
- Despill follows the sampled RGB hue, is restricted to the matte boundary and respects protected regions. Neutral background keys do not receive hue suppression.
- Preview and native build use the same settings; saved recipes retain the controls. Older recipes default to zero for all three new controls.
- Synthetic refinement checks passed with green, magenta, blue, red, yellow and neutral white. Full suite, Windows UI and real-video verification remain pending.

## 1.2.1 — 2026-11-30

- Fix native video cut-ins using numbered Spine animation clips, including Avramax (P14297, `animation5`).
- Detect the native clip before building textures and preserve its name as a generated skeleton alias for both SD and HD.
- Retain the legacy `animation` path; reject ambiguous Spine tracks rather than guess.
- Maintainer confirmed the Avramax MP4 replacement worked on the local hotfix. Other native layouts still require validation.

## 1.2.0 — Stable source baseline

- Animation and effect workspaces, original-resolution textures, independent SD/HD settings, Spine imports and sound replacement.
- AI-assisted subject extraction and Real-ESRGAN sharpening.
- Local resource catalog, replacement synchronization, history and restoration.
- Compatible mod ZIP export, customizable wallpaper and configurable GitHub source channel.
- Modular source architecture and verified source updates with transaction backups.

Windows UI and actual game-resource validation remain required as documented in `VH-STATUS.md`.

## Earlier private development — approximately April–November 2026

Development began around April 2026, according to the maintainer's recollection. The stable source baseline consolidates approximately 60 internal development iterations that preceded public publication.

The following groups summarize the earlier development work retrospectively, rather than assigning unverified version numbers or exact dates to individual builds:

- **Animation foundations:** media imports, animation conversion, texture handling and game-resource integration.
- **Visual controls and quality:** framing, display size, entrances, zoom, transparency, subject extraction and sharpening.
- **Expanded studio workflows:** Spine support, activation effects, audio, catalog and resource management.
- **Stability and distribution:** history, backups, restoration, compatibility, mod ZIP export and source update infrastructure.

Individual private build dates, feature introduction dates and source snapshots are not reconstructed here. These milestones are a maintainer-reported retrospective, not separate published releases or Git tags.
