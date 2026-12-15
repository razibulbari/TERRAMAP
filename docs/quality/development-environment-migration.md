# Development Environment Migration — C: to D:

Date: 2026-12-15. Scope: relocate TERRAMAP development infrastructure from C:
to D: before Docker Desktop installation. Synthetic Aster Vale data only; no
project code or behavior changed.

## 1. Drive state

| Drive | Total | Free before migration | Free after pre-reboot migration |
|---|---|---|---|
| C: | 118.62 GB | 6.56 GB | 14.10 GB |
| D: | 916.60 GB | 110.52 GB | 144.62 GB |

C: remains low and must not receive new development data. About 7.54 GB was
freed on C: by moving the repository, caches, Rust toolchain and portable
PostgreSQL; the old C: repository copy (541 MB) was removed after verification,
bringing the total to about 8.1 GB.

## 2. Directory structure on D:

| Directory | Purpose |
|---|---|
| `D:\Development\TERRAMAP\` | Project repository (primary working copy) |
| `D:\Development\Tools\` | Development tools (`Docker\` after install, `postgresql-portable\`) |
| `D:\Development\Environments\` | Rust toolchain (`cargo\`, `rustup\`) and npm global packages (`npm-global\`) |
| `D:\Development\Caches\` | npm cache (`npm-cache\`) and pip cache (`pip\`) |
| `D:\Development\Installers\` | Downloaded installers |
| `D:\Docker\` | Docker data root (created; populated after install) |
| `D:\WSL\` | Reserved for user-managed WSL distributions (none present) |
| `D:\Development\Backups\` | Migration backups, logs and mission artifacts |

## 3. Migration inventory

| Component | Source | Size | Destination | Relocated | Risk / notes |
|---|---|---|---|---|---|
| TERRAMAP repository | `C:\Users\Kitsune\.config\freebuff-desktop\local-projects\b4059e61-6372-4296-bfff-c8a645c03978` | 541 MiB (15 820 files) | `D:\Development\TERRAMAP` | Yes, hash-verified | `.git`, ignored files and local config preserved |
| Python virtual environment | repository `.venv` | 246 MB | `D:\Development\TERRAMAP\.venv` | Recreated | venvs are not relocatable; requirements-dev reinstalled, Rust extension rebuilt |
| Portable PostgreSQL 16.10 + PostGIS 3.7.0 | `C:\tmp\terramap-pg` | 3.89 GB (48 395 files) | `D:\Development\Tools\postgresql-portable` | Yes, count/size verified | Server stopped during move; all databases preserved and started on port 55432 |
| npm cache | `C:\Users\Kitsune\AppData\Local\npm-cache` | 1.6 GB | `D:\Development\Caches\npm-cache` | Yes | `npm config set cache` (user) |
| npm global prefix | `C:\Users\Kitsune\AppData\Roaming\npm` | 188 MB | `D:\Development\Environments\npm-global` | Yes | `npm config set prefix` (user), added to user PATH |
| pip cache | `C:\Users\Kitsune\AppData\Local\pip` | 159 MB | `D:\Development\Caches\pip` | Yes | `PIP_CACHE_DIR` (user env) and `pip config global.cache-dir` |
| Cargo home / registry | `C:\Users\Kitsune\.cargo` | 220 MB | `D:\Development\Environments\cargo` | Yes, count/size verified | `CARGO_HOME` (user env), `cargo\bin` added to user PATH |
| Rustup toolchains | `C:\Users\Kitsune\.rustup` | 844 MB | `D:\Development\Environments\rustup` | Yes, count/size verified | `RUSTUP_HOME` (user env) |
| Docker Desktop installer | `C:\tmp\docker-install\DockerDesktopInstaller.exe` | 576.98 MB | `D:\Development\Installers\DockerDesktopInstaller.exe` | Yes, SHA-256 verified | Source removed after verification |
| Mission 017 test artifacts | `C:\tmp\mission017-*`, `C:\tmp\terramap-*-storage` | 244 MB | `D:\Development\Backups\mission-017-artifacts` | Yes | Copies verified; C: originals removed |
| Git for Windows | `C:\Program Files\Git` | 409 MB | unchanged | No | Windows-managed installer location; no supported move; executable works and PATH intact |
| Node.js / npm | `C:\Program Files\nodejs` | 94 MB | unchanged | No | Windows-managed installer location; configurable cache/global moved |
| Python 3.14 | `C:\Users\Kitsune\AppData\Local\Programs\Python\Python314` | 387 MB | unchanged | No | Installer-managed location; project venv and cache moved |
| VS Code / extensions | `C:\Users\Kitsune\AppData\Local\Programs\Microsoft VS Code`, `C:\Users\Kitsune\.vscode` | 870 MB | unchanged | No | Extension directory needs per-shortcut `--extensions-dir`; left intact |
| Existing Docker leftovers | `C:\Users\Kitsune\AppData\Local\Docker`, `C:\ProgramData\DockerDesktop` | 34 MB | unchanged | No | Not deleted; no active installation or data |
| WSL distributions | none | 0 | `D:\WSL` reserved | n/a | `wsl --list --verbose` showed no distributions |

Exact file hashes were compared for the repository (15 820 files, 0 missing,
0 extra, 0 mismatch) and the Docker installer. The large trees (PostgreSQL,
Cargo, Rustup, npm/pip caches, npm globals, artifacts) were verified by equal
file count and total byte size; npm/pip caches grew slightly because new
packages were installed into D: during verification.

## 4. Environment variables and paths (user scope only)

Set for the current user; no machine-wide variable was changed:

- `CARGO_HOME=D:\Development\Environments\cargo`
- `RUSTUP_HOME=D:\Development\Environments\rustup`
- `PIP_CACHE_DIR=D:\Development\Caches\pip`
- User `Path` appended with `D:\Development\Environments\npm-global` and
  `D:\Development\Environments\cargo\bin`.

Tool configuration files:

- npm user config: cache `D:\Development\Caches\npm-cache`, prefix
  `D:\Development\Environments\npm-global`.
- pip user config (`C:\Users\Kitsune\AppData\Roaming\pip\pip.ini`):
  `global.cache-dir = D:\Development\Caches\pip`.

New shells (after reboot) load these values automatically. Shells already open
keep their old environment until restarted.

## 5. Verification results

- Repository copy: all SHA-256 hashes match the original; `git status`,
  branch `main`, 34 commits, HEAD `7ed68b4`, and remote
  `origin https://github.com/razibulbari/TERRAMAP.git` match.
- Recoverable backup before cleanup:
  `D:\Development\Backups\TERRAMAP-C-original-2026-12-15`.
- PostgreSQL started from `D:\Development\Tools\postgresql-portable` on
  `127.0.0.1:55432`; `PostgreSQL 16.10` reported; databases `terramap_test`,
  `terramap_bench`, `terramap_migrate`, `terramap_demo17`, `terramap_restore17`
  present.
- Python venv on D: imports `terramap_spatial`, `fastapi`, `shapely`.
- Rust extension rebuilt with `maturin develop --release` using relocated
  `CARGO_HOME`/`RUSTUP_HOME`; `rustc 1.100.1`, `cargo 1.100.1`.
- Backend unit tests from D: 262 passed, 12 skipped, 189 deselected
  (`pytest -m "not integration"`).
- Frontend `npm run typecheck` from D: passes. npm cache and prefix report D:
  paths; global packages listed from `D:\Development\Environments\npm-global`.
- pip cache directory reports `D:\Development\Caches\pip`.
- Docker installer SHA-256:
  `2316010B90643B9B762B57BB3B1711994A1B508478513D24CB63D6B24A9E2862`.

## 6. Remaining C: components

Unavoidable or intentionally left on C::

- Windows, Program Files and user application installations: Git for Windows,
  Node.js, Python 3.14, VS Code and its extensions, Freebuff desktop app.
- Old Docker installer leftovers (34 MB, no installation or data).
- User temporary files and other non-TERRAMAP data.

## 7. Docker installation (completed 2026-12-15 after reboot)

- Installed from `D:\Development\Installers\DockerDesktopInstaller.exe` with
  `install --quiet --accept-license --backend=wsl-2 --installation-dir=D:\Development\Tools\Docker --wsl-default-data-root=D:\Docker\wsl`.
  Installer exit code 0; install log is
  `D:\Development\Backups\docker-install-2026-12-15.log`.
- Docker Desktop 4.102.0, Docker Engine 29.10.1, Docker Compose v5.8.1.
- Application binaries: `D:\Development\Tools\Docker` (3.2 GB).
- Data: `D:\Docker\wsl\disk\docker_data.vhdx` (about 4.4 GB) and
  `D:\Docker\wsl\main\ext4.vhdx` (100 MB). No VHDX exists on C:.
- Only small Docker files remain on C: (`C:\Program Files\Docker\cli-plugins`,
  34 MB of old installer leftovers and log files under
  `C:\Users\Kitsune\AppData\Local\Docker`).
- One Docker-managed WSL distribution (`docker-desktop`) exists in
  `D:\Docker\wsl`; it is not manipulated outside Docker Desktop.
- Docker data persisted after `docker desktop restart`; containers restarted
  automatically and database rows were still present. C: free space after
  Docker: 13.30 GB; D: free: 136.98 GB.

## 8. Remaining actions requiring user interaction

- The reboot is complete and Docker is operational; no action is required for
  the migration.
- Docker lifecycle verification for Mission 017 (V-213) is recorded in
  `docs/quality/mission-017-report.md` section 10.
