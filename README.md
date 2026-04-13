# mc10-hash

Generates a MAME-compatible software list XML for the TRS-80 MC-10 from two sources:

| Source | URL |
|---|---|
| Color Computer Archive | `https://colorcomputerarchive.com/repo/MC-10/` |
| Jim Gerrie's trs80mc10 | `https://github.com/jggames/trs80mc10` |

| Output | Contents |
|---|---|
| `hash/mc10.xml` | MAME software list |
| `software/mc10/*.zip` | Zipped `.c10` files for MAME rompath |

No external tools required — file type (BASIC vs ML) is detected directly
from the `.c10` cassette header bytes.

---

## Requirements

- **Python 3.8+**
- **git** in PATH — for cloning/updating the JIMG repo (not needed with `--no-download`)

No third-party Python packages required — stdlib only.

---

## Usage

```
python generate_mc10_hash.py [options]
```

| Option | Description |
|---|---|
| *(no options)* | Download from CCA, pull JIMG repo, generate `hash/mc10.xml` |
| `--no-download` | Skip download and git pull; process existing files |
| `--deploy` | Copy `mc10.xml` to MAME hash directory after generating |
| `--verbose` | Show per-item detail during processing |
| `--output FILE` | Override output XML path |
| `--jimg-path DIR` | Path to trs80mc10 repo (default: `~/source/trs80mc10`) |

### First run

```bash
python generate_mc10_hash.py
```

Downloads CCA files, clones or pulls the JIMG repo, generates the XML and
packages all `.c10` files.

### Subsequent runs (files already downloaded)

```bash
python generate_mc10_hash.py --no-download
```

### Generate and deploy to MAME

```bash
python generate_mc10_hash.py --deploy
```

Copies `hash/mc10.xml` to:
- **Linux:** `~/.mame/hash/mc10.xml`
- **Windows:** `%USERPROFILE%\mame\hash\mc10.xml`

---

## MAME setup

### Step 1 — Link project folders into MAME

Run **once** to create symlinks (Linux) or junctions (Windows) from your MAME
directory into this project.  Both `mc10-hash` and `coco-hash` can coexist —
the scripts manage individual file links, not whole-directory links.

**Linux:**
```bash
./create-mame-links.sh
```

**Windows:**
```powershell
.\create-mame-links.ps1
```

Each script is safe to run multiple times.  It converts any old whole-directory
symlinks to real directories automatically, then adds `mc10.xml` and
`software/mc10/` alongside any existing CoCo entries.

### Step 2 — Edit mame.ini

Two settings in `mame.ini` need updating (`~/.mame/mame.ini` on Linux,
`%USERPROFILE%\mame\mame.ini` on Windows).

> **Important:** Use **absolute paths** — MAME does not expand `~` or
> `%USERPROFILE%` in ini files.  Relative paths in `rompath` are resolved
> relative to the **current working directory**, not the MAME home directory.
> This means they silently break whenever MAME is launched from a different
> directory (e.g. from a launcher script or IDE terminal).

**`hashpath`** — your user hash directory must come **before** the MAME
install's `hash` directory so custom software lists override the built-in ones:

Linux:
```
hashpath    /home/<user>/.mame/hash;hash;/opt/mame/hash
```

Windows:
```
hashpath    C:\Users\<user>\mame\hash;hash
```

**`rompath`** — software list zip archives are found via `rompath`, not `swpath`.
Include your software directory with an **absolute path**:

Linux:
```
rompath    /home/<user>/.mame/software;/home/<user>/.mame/roms;/media/share1/roms
```

Windows:
```
rompath    C:\Users\<user>\mame\software;C:\Users\<user>\mame\roms;C:\Users\<user>\roms
```

> **CoCo-Pi-Launcher users:** the launcher automatically prepends
> `~/.mame/software` (Linux) or `%USERPROFILE%\mame\software` (Windows) to
> its `-rompath` argument, so software list entries work correctly regardless
> of what `mame.ini` contains.  No manual rompath edit is required if you only
> launch MAME through the launcher.

### Using the software list in MAME

**Launch directly:**
```
mame mc10 -cass mc10:<softwarename>
```

**Via file manager:**  
TAB → File Manager → Cassette → software list → **TRS-80 MC-10 cassette software**

---

## Load commands

Unlike cartridges, MC-10 cassette programs require a manual load command after
the machine boots to the `OK` prompt.

| File type | Header byte | Command |
|---|---|---|
| Tokenized BASIC | `0x00` | `CLOAD` then `RUN` |
| ML / binary | `0x02` | `CLOADM` then `EXEC` |

The `usage` field in each software list entry shows the correct command.
Entries sourced from the JIMG 4K subfolder are tagged `(4K)` — these require
only 4K RAM and will run on an unexpanded MC-10.

---

## Sources and deduplication

Files are collected from both sources and deduplicated by SHA1 hash.
**CCA takes priority** — if the same file appears in both sources, the CCA
entry (which typically has better title/publisher metadata) is used and the
JIMG copy is silently skipped.

**CCA metadata** comes from folder names, which follow patterns like:
```
Poker (Jim Gerrie)
Space Invaders (Tandy)
```

**JIMG metadata:** publisher is always `Jim Gerrie`; the program name comes
from the cassette header (up to 8 characters) or the filename if the header
is unreadable.

---

## Project layout

```
generate_mc10_hash.py   Main script
create-mame-links.sh    One-time symlink setup (Linux)
create-mame-links.ps1   One-time junction setup (Windows)
downloads/              Downloaded files from CCA (created on first run)
archive/                Extracted .c10 files from CCA
hash/                   Generated output (mc10.xml)
software/mc10/          Zipped .c10 files for MAME rompath
```

---

## Troubleshooting

### MAME shows no MC-10 software list

- Confirm `hashpath` lists your user hash directory **before** the MAME install's `hash`.
- Validate the XML: `xmllint --noout hash/mc10.xml`
- Confirm the symlink exists: `ls -la ~/.mame/hash/mc10.xml`

### MAME can't find the cassette images

- Confirm `rompath` (not `swpath`) contains the **absolute** path to your
  `~/.mame/software` directory.  Relative entries like `software` only work
  when MAME's working directory is `~/.mame`.
- If using the CoCo-Pi-Launcher, no mame.ini edit is needed — the launcher
  injects the absolute path automatically.
- Zip filenames must match the software name in the XML — the script handles
  this automatically.

### JIMG repo not found

If `~/source/trs80mc10` doesn't exist, run without `--no-download` to clone it,
or point `--jimg-path` at an existing clone:
```bash
python generate_mc10_hash.py --jimg-path /path/to/trs80mc10
```

---

Special thanks to **Guillaume Major** for hosting the Color Computer Archive,
and to **Jim Gerrie** for his extensive MC-10 software collection.
