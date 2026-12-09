# Atelier — local library candidate

This development branch is not a stable channel release. The stable version and update manifest remain unchanged.

- New data roots default to `data/` beside VH. Existing explicit or legacy data locations remain selected until a verified offline migration; never hide previous journals.
- Save named private native-animation archives in the selected profile's `mod-library/`; browse these and automatically archived `private-versions/`. Activation uses the existing review and transaction engine. Invalid archives remain untouched.
- Storage & cache reports each recognized profile's library, prior editions, source media, original backups and recovery data as a breakdown of the protected total.
- Offline migration of default legacy AppData: Storage & cache copies a PowerShell command; close all VH instances and CLI jobs before running. The tool locks the installation, copies and verifies SHA-256, refuses conflicting destinations and interrupted recovery, and writes VH-PORTABLE only after verification. The old copy is retained. Explicit VH_HOME roots are deliberately blocked pending manual review.
- Mirror: local display names and category filters (SFW, NSFW, Alternative, Experimental); explicit live SHA-256 status check; public ZIP directly from a saved archive without installing, verified private members excluded from the output. One archive per export; current game context required and compatibility with future game updates is not guaranteed. Existing activation review remains unchanged.
- Planned: local staging of all VH-owned temporary operations; offline preview; cross-archive collections, deduplication and explicit safe library deletion. No automatic deletion of personal assets. External game resources, user-selected source files, OS caches and explicit exports are separate.
- Existing private archives are not encrypted. Do not publish them or personal data. No new dependency.
- Validate full Windows workflow and regression suite before publishing source with a regenerated update manifest.
