#!/usr/bin/env python3
"""
generate_mc10_hash.py

Generate a MAME software list XML for the TRS-80 MC-10 from two sources:
  1. Color Computer Archive MC-10 section
     https://colorcomputerarchive.com/repo/MC-10/
  2. Jim Gerrie's trs80mc10 repository
     https://github.com/jggames/trs80mc10

Output:
  hash/mc10.xml          — MAME software list (place in MAME hashpath)
  software/mc10/*.zip    — zipped .c10 files  (place in MAME rompath)

No external tools required.  File type (BASIC vs ML) is detected directly
from the .c10 cassette header bytes.

Usage:
    python generate_mc10_hash.py [options]

Options:
    --no-download     Skip CCA download and JIMG git pull; use existing files
    --deploy          Copy mc10.xml to the MAME hash directory
    --verbose         Show per-item detail during processing
    --output FILE     Override the output XML path
    --jimg-path DIR   Path to the trs80mc10 git repo
                      (default: ~/source/trs80mc10)
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import URLError
from urllib.parse import unquote, urljoin
from urllib.request import urlopen

# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------

IS_WINDOWS = sys.platform == 'win32'

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

SCRIPT_DIR   = Path(__file__).parent
HASH_DIR     = SCRIPT_DIR / 'hash'
ARCHIVE_DIR  = SCRIPT_DIR / 'archive'
DOWNLOAD_DIR = SCRIPT_DIR / 'downloads'
OUTPUT_XML   = HASH_DIR / 'mc10.xml'
SOFTWARE_DIR = SCRIPT_DIR / 'software' / 'mc10'

JIMG_COMPILATION = Path('quicktype') / 'Latest_Jim_G_MC-10_Compilation'
JIMG_REPO_URL    = 'https://github.com/jggames/trs80mc10.git'
DEFAULT_JIMG_PATH = Path.home() / 'source' / 'trs80mc10'

if IS_WINDOWS:
    MAME_HASH_DIR = Path(os.environ.get('USERPROFILE', Path.home())) / 'mame' / 'hash'
else:
    MAME_HASH_DIR = Path.home() / '.mame' / 'hash'

# ---------------------------------------------------------------------------
# Archive source URLs
# ---------------------------------------------------------------------------

# Target Software/ directly — other top-level dirs (Bios, Docs, Emulators,
# Hardware, Images, etc.) contain no .c10 files and would waste scrape time.
CCA_URLS = [
    'https://colorcomputerarchive.com/repo/MC-10/Software/',
]

# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------

CCA_EXCLUDE_PATTERNS = [
    'french', 'portuguese',
]


def should_exclude(path_str, patterns):
    low = path_str.lower()
    return any(pat in low for pat in patterns)

# ---------------------------------------------------------------------------
# HTML link scraper
# ---------------------------------------------------------------------------

class _LinkParser(HTMLParser):
    """Collect href links from an Apache directory listing."""
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            href = dict(attrs).get('href', '')
            # Skip anchors, absolute paths, parent dir, and bare fragments
            if (href and href != '#'
                    and not href.startswith('?')
                    and not href.startswith('/')
                    and href != '../'):
                self.links.append(href)


def _scrape(url, results, seen_urls, depth, verbose, extensions,
            exclude_patterns, max_depth=6):
    """Recursively scrape a directory listing for files with given extensions."""
    if depth > max_depth or url in seen_urls:
        return
    seen_urls.add(url)
    if verbose:
        print(f'  Scanning: {url}')
    try:
        with urlopen(url, timeout=30) as resp:
            html = resp.read().decode('utf-8', errors='replace')
    except Exception as exc:
        print(f'  Warning: could not fetch {url}: {exc}')
        return

    parser = _LinkParser()
    parser.feed(html)

    # The CCA Apache listing includes each entry twice (icon + text).
    # Deduplicate hrefs while preserving order.
    seen_hrefs = set()
    for href in parser.links:
        if href in seen_hrefs:
            continue
        seen_hrefs.add(href)

        decoded = unquote(href)
        if should_exclude(decoded, exclude_patterns):
            continue
        full_url = urljoin(url, href)
        if href.endswith('/'):
            _scrape(full_url, results, seen_urls, depth + 1, verbose,
                    extensions, exclude_patterns, max_depth)
        elif any(decoded.lower().endswith(ext) for ext in extensions):
            if full_url not in seen_urls:
                results.append((full_url, decoded))
                seen_urls.add(full_url)


def scrape_cca(verbose=False):
    """Return deduplicated list of (url, filename) for MC-10 files on the Archive."""
    results = []
    seen_urls = set()
    for base_url in CCA_URLS:
        _scrape(base_url, results, seen_urls, depth=0, verbose=verbose,
                extensions=['.c10', '.zip'], exclude_patterns=CCA_EXCLUDE_PATTERNS)
    return results

# ---------------------------------------------------------------------------
# Download / extract
# ---------------------------------------------------------------------------

DOWNLOAD_TIMEOUT = 30   # seconds per file

def download_files(urls, dest_dir, verbose=False):
    """Download files into dest_dir, skipping files already present."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    new_count = 0
    err_count = 0
    for url, filename in urls:
        dest = dest_dir / Path(filename).name
        if dest.exists():
            if verbose:
                print(f'  Cached:  {dest.name}')
            continue
        print(f'  Download: {dest.name}')
        tmp = dest.with_suffix(dest.suffix + '.tmp')
        try:
            with urlopen(url, timeout=DOWNLOAD_TIMEOUT) as resp, \
                 open(tmp, 'wb') as fh:
                shutil.copyfileobj(resp, fh)
            tmp.rename(dest)
            new_count += 1
        except Exception as exc:
            print(f'  Error downloading {dest.name}: {exc}')
            tmp.unlink(missing_ok=True)
            err_count += 1
    print(f'  {new_count} new file(s) downloaded'
          + (f', {err_count} error(s)' if err_count else '') + '.')


def extract_archives(verbose=False):
    """
    Extract .c10 files from ZIPs in DOWNLOAD_DIR into ARCHIVE_DIR.
    Bare .c10 files in DOWNLOAD_DIR are copied directly.
    Preserves any subfolder structure inside ZIPs.
    """
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

    for zpath in sorted(DOWNLOAD_DIR.glob('*.zip')):
        try:
            with zipfile.ZipFile(zpath) as zf:
                for member in zf.infolist():
                    if member.is_dir():
                        continue
                    if not member.filename.lower().endswith('.c10'):
                        continue
                    target = ARCHIVE_DIR / member.filename
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists():
                        if verbose:
                            print(f'  Exists:  {member.filename}')
                        continue
                    with zf.open(member) as src, open(target, 'wb') as dst:
                        shutil.copyfileobj(src, dst)
                    if verbose:
                        print(f'  Extract: {member.filename}')
        except zipfile.BadZipFile as exc:
            print(f'  Bad ZIP {zpath.name}: {exc}')

    for c10 in sorted(DOWNLOAD_DIR.glob('*.c10')):
        dest = ARCHIVE_DIR / c10.name
        if not dest.exists():
            shutil.copy2(c10, dest)
            if verbose:
                print(f'  Copy:    {c10.name}')

# ---------------------------------------------------------------------------
# JIMG — Jim Gerrie's trs80mc10 repo
# ---------------------------------------------------------------------------

def update_jimg(jimg_path, verbose=False):
    """
    Clone the trs80mc10 repo if it doesn't exist, or pull to update it.
    Returns True on success, False on failure.
    """
    git = shutil.which('git')
    if git is None:
        print('  Warning: git not found in PATH — cannot update JIMG repo.')
        print('  Install git or use --no-download and point --jimg-path at an existing clone.')
        return False

    if (jimg_path / '.git').exists():
        print(f'Updating JIMG repo at {jimg_path} ...')
        result = subprocess.run(
            ['git', '-C', str(jimg_path), 'pull'],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f'  Warning: git pull failed:\n{result.stderr.strip()}')
            print('  Continuing with existing files.')
        else:
            print(f'  {result.stdout.strip() or "Already up to date."}')
    else:
        print(f'Cloning JIMG repo to {jimg_path} ...')
        jimg_path.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            ['git', 'clone', JIMG_REPO_URL, str(jimg_path)],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f'  Error: git clone failed:\n{result.stderr.strip()}')
            return False
        print('  Clone complete.')
    return True


def collect_jimg_files(jimg_path):
    """
    Yield (c10_path, is_4k) for each .c10 file in the JIMG compilation folder.
    is_4k is True for files in the 4K/ subfolder (require only 4K RAM).
    """
    base = jimg_path / JIMG_COMPILATION
    if not base.exists():
        print(f'  Warning: JIMG compilation folder not found: {base}')
        return

    for c10 in sorted(f for f in base.iterdir()
                      if f.is_file() and f.suffix.upper() == '.C10'):
        yield c10, False

    subdir_4k = base / '4K'
    if subdir_4k.exists():
        for c10 in sorted(f for f in subdir_4k.iterdir()
                          if f.is_file() and f.suffix.upper() == '.C10'):
            yield c10, True

# ---------------------------------------------------------------------------
# CCA file collection
# ---------------------------------------------------------------------------

def collect_cca_files():
    """
    Yield (c10_path, title, publisher) for each .c10 in ARCHIVE_DIR.
    Metadata is parsed from the enclosing folder name when available,
    falling back to the filename stem.
    """
    if not ARCHIVE_DIR.exists():
        return

    for item in sorted(ARCHIVE_DIR.rglob('*')):
        if not item.is_file() or item.suffix.upper() != '.C10':
            continue
        rel = item.relative_to(ARCHIVE_DIR)
        # Use the first folder level as the metadata source if present
        source_name = rel.parts[0] if len(rel.parts) > 1 else item.stem
        title, publisher = parse_folder_metadata(source_name)
        yield item, title, publisher

# ---------------------------------------------------------------------------
# .c10 cassette header parsing
# ---------------------------------------------------------------------------

def parse_c10_header(path):
    """
    Parse the first name block of a .c10 cassette file.

    The MC-10 cassette block layout:
      [0x55 leader bytes ...] 0x3C [block_type] [length] [payload] [checksum]

    Name block (block_type == 0x00) payload:
      bytes 0-7  filename, space-padded
      byte  8    file type: 0 = BASIC tokenized, 1 = data, 2 = ML binary

    Returns (tape_name, load_cmd) where:
      tape_name — program name from header (stripped), or None if unreadable
      load_cmd  — 'CLOAD' for BASIC, 'CLOADM' for ML, None for data or unknown
    """
    try:
        data = path.read_bytes()
    except OSError:
        return None, None

    if len(data) < 12:
        return None, None

    # Find sync byte 0x3C followed by name block type 0x00
    i = data.find(b'\x3C\x00')
    if i < 0 or i + 2 >= len(data):
        return None, None

    length = data[i + 2]
    payload_start = i + 3

    if length < 9 or payload_start + length > len(data):
        return None, None

    tape_name = data[payload_start:payload_start + 8].decode('latin-1').strip()
    file_type = data[payload_start + 8]

    if file_type == 0:
        return tape_name or None, 'CLOAD'
    elif file_type == 2:
        return tape_name or None, 'CLOADM'
    else:
        return tape_name or None, None   # data file

# ---------------------------------------------------------------------------
# Hashing
# ---------------------------------------------------------------------------

def hash_file(path):
    """Return (sha1_hex, crc32_8hex) for a file."""
    sha1 = hashlib.sha1()
    crc  = 0
    with open(path, 'rb') as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            sha1.update(chunk)
            crc = zlib.crc32(chunk, crc)
    return sha1.hexdigest(), f'{crc & 0xFFFFFFFF:08x}'

# ---------------------------------------------------------------------------
# Metadata parsing
# ---------------------------------------------------------------------------

def parse_folder_metadata(name):
    """
    Parse title and publisher from a folder or filename such as:
      'Poker (Jim Gerrie)'
      'Space Invaders (Tandy)'
      'ABCSONG'   <- no publisher

    Returns (title, publisher).
    """
    s = name.strip()
    pub_match = re.search(r'\(([^)]+)\)\s*$', s)
    if pub_match:
        publisher = pub_match.group(1).strip()
        title     = s[:pub_match.start()].strip()
    else:
        publisher = 'unknown'
        title     = s
    return title or s, publisher


def make_xml_name(s):
    """Convert a string to a valid MAME software list entry name."""
    s = s.lower()
    s = re.sub(r'[^a-z0-9]', '_', s)
    s = re.sub(r'_+', '_', s).strip('_')
    return s or 'unknown'

# ---------------------------------------------------------------------------
# XML helpers
# ---------------------------------------------------------------------------

def _esc_text(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def _esc_attr(s):
    return s.replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;')


_XML_HEADER = (
    '<?xml version="1.0"?>\n'
    '<!DOCTYPE softwarelist SYSTEM "softwarelist.dtd">\n\n'
    '<softwarelist name="mc10" '
    'description="TRS-80 MC-10 cassette software">\n'
)
_XML_FOOTER = '\n</softwarelist>\n'


def build_xml_entry(name, description, publisher, year, usage,
                    c10_filename, filesize, crc32, sha1):
    t = '\t'
    lines = [
        f'{t}<software name="{name}">',
        f'{t}{t}<description>{_esc_text(description)}</description>',
        f'{t}{t}<year>{year}</year>',
        f'{t}{t}<publisher>{_esc_text(publisher)}</publisher>',
    ]
    if usage:
        lines.append(f'{t}{t}<info name="usage" value="{_esc_attr(usage)}" />')
    lines += [
        f'{t}{t}<part name="cass" interface="mc10_cass">',
        f'{t}{t}{t}<dataarea name="cass" size="{filesize}">',
        f'{t}{t}{t}{t}<rom name="{_esc_attr(c10_filename)}" size="{filesize}" '
        f'crc="{crc32}" sha1="{sha1}" offset="0" />',
        f'{t}{t}{t}</dataarea>',
        f'{t}{t}</part>',
        f'{t}</software>',
        '',
    ]
    return '\n'.join(lines)

# ---------------------------------------------------------------------------
# Main processing
# ---------------------------------------------------------------------------

def process(args, output_path):
    # -----------------------------------------------------------------------
    # Step 1: Download / update sources
    # -----------------------------------------------------------------------
    if not args.no_download:
        print(f'Scraping {CCA_URLS[0]} ...')
        urls = scrape_cca(verbose=args.verbose)
        print(f'  Found {len(urls)} file(s) on the Archive.')
        if urls:
            print('Downloading CCA files ...')
            download_files(urls, DOWNLOAD_DIR, verbose=args.verbose)
            print('Extracting archives ...')
            extract_archives(verbose=args.verbose)
        print()

        update_jimg(args.jimg_path, verbose=args.verbose)
        print()
    else:
        print('Skipping download/update (--no-download).\n')

    # -----------------------------------------------------------------------
    # Step 2: Collect all .c10 files, deduplicate by SHA1 (CCA wins)
    # -----------------------------------------------------------------------
    print('Processing .c10 files ...')

    entries_xml  = []
    seen_sha1    = {}   # sha1 -> xml_name
    seen_names   = {}   # xml_name_base -> collision counter
    software_map = []   # [(xml_name, c10_path)]
    stats = {'cca': 0, 'jimg': 0, 'dup': 0, 'noheader': 0}

    def add_entry(c10_path, description, publisher, year, load_cmd, is_4k=False):
        """
        Hash the file, deduplicate, generate a unique XML name, and append
        an XML entry.  Returns True if the entry was added.
        """
        try:
            sha1, crc32 = hash_file(c10_path)
            filesize = c10_path.stat().st_size
        except OSError as exc:
            print(f'  [ERROR] Cannot read {c10_path.name}: {exc}')
            return False

        if sha1 in seen_sha1:
            if args.verbose:
                print(f'  [DUP] {c10_path.name} matches {seen_sha1[sha1]} — skipping')
            stats['dup'] += 1
            return False

        # Derive a unique XML name from the description
        xml_base = make_xml_name(description)
        if xml_base in seen_names:
            seen_names[xml_base] += 1
            xml_name = f'{xml_base}_{seen_names[xml_base]}'
        else:
            seen_names[xml_base] = 0
            xml_name = xml_base

        seen_sha1[sha1] = xml_name

        # Build usage string; note 4K requirement if applicable
        usage = load_cmd or ''
        if is_4k:
            usage = f'{usage} (4K)'.strip()

        entries_xml.append(build_xml_entry(
            name=xml_name,
            description=description,
            publisher=publisher,
            year=year,
            usage=usage,
            c10_filename=c10_path.name.lower(),
            filesize=filesize,
            crc32=crc32,
            sha1=sha1,
        ))
        software_map.append((xml_name, c10_path))

        if args.verbose:
            tag = 'JIMG/4K' if is_4k else ('JIMG' if publisher == 'Jim Gerrie' else 'CCA ')
            print(f'  [{tag}] {c10_path.name}: {xml_name}  usage={usage or "(none)"}')
        return True

    # --- CCA files first (priority in deduplication) ---
    cca_files = list(collect_cca_files())
    print(f'  CCA:  {len(cca_files)} .c10 file(s) in archive/')
    for c10_path, title, publisher in cca_files:
        tape_name, load_cmd = parse_c10_header(c10_path)
        if load_cmd is None and tape_name is None:
            stats['noheader'] += 1
        description = title or tape_name or c10_path.stem
        if add_entry(c10_path, description, publisher, '19xx', load_cmd):
            stats['cca'] += 1

    # --- JIMG files second ---
    jimg_files = list(collect_jimg_files(args.jimg_path))
    jimg_base  = args.jimg_path / JIMG_COMPILATION
    print(f'  JIMG: {len(jimg_files)} .c10 file(s) in {jimg_base}')
    for c10_path, is_4k in jimg_files:
        tape_name, load_cmd = parse_c10_header(c10_path)
        if load_cmd is None and tape_name is None:
            stats['noheader'] += 1
        description = tape_name or c10_path.stem
        if add_entry(c10_path, description, 'Jim Gerrie', '19xx', load_cmd, is_4k=is_4k):
            stats['jimg'] += 1

    if not entries_xml:
        print('\nNo entries generated.  Run without --no-download to fetch files first.')
        return False

    print()

    # -----------------------------------------------------------------------
    # Step 3: Write XML
    # -----------------------------------------------------------------------
    HASH_DIR.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as fh:
        fh.write(_XML_HEADER)
        for entry in entries_xml:
            fh.write('\n')
            fh.write(entry)
        fh.write(_XML_FOOTER)

    # -----------------------------------------------------------------------
    # Step 4: Package .c10 files for MAME software path
    # -----------------------------------------------------------------------
    print('Packaging .c10 files for MAME software path ...')
    SOFTWARE_DIR.mkdir(parents=True, exist_ok=True)
    expected_zips = {f'{xml_name}.zip' for xml_name, _ in software_map}
    removed = 0
    for old_zip in SOFTWARE_DIR.glob('*.zip'):
        if old_zip.name not in expected_zips:
            old_zip.unlink()
            removed += 1
    packaged = 0
    for xml_name, c10_path in software_map:
        zip_path = SOFTWARE_DIR / f'{xml_name}.zip'
        if not zip_path.exists():
            try:
                with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                    zf.write(c10_path, c10_path.name.lower())
                packaged += 1
            except OSError as exc:
                print(f'  [ERROR] Could not package {c10_path.name}: {exc}')
    already = len(software_map) - packaged
    print(f'  {packaged} new zip(s) created, {already} already present'
          + (f', {removed} stale zip(s) removed' if removed else '') + '.')

    # -----------------------------------------------------------------------
    # Summary
    # -----------------------------------------------------------------------
    total = stats['cca'] + stats['jimg']
    print(f'\nWrote {total} entries → {output_path}')
    print(f'  CCA:        {stats["cca"]}')
    print(f'  JIMG:       {stats["jimg"]}')
    print(f'  Duplicates: {stats["dup"]}  (CCA wins; JIMG copy skipped)')
    if stats['noheader']:
        print(f'  No header:  {stats["noheader"]}  (load command unknown — usage field empty)')

    # -----------------------------------------------------------------------
    # Deploy
    # -----------------------------------------------------------------------
    if args.deploy:
        try:
            MAME_HASH_DIR.mkdir(parents=True, exist_ok=True)
            dest = MAME_HASH_DIR / output_path.name
            shutil.copy2(output_path, dest)
            print(f'\nDeployed → {dest}')
        except OSError as exc:
            print(f'\nError deploying to {MAME_HASH_DIR}: {exc}')
            return False

    return True

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description='Generate MAME MC-10 software list XML from CCA and Jim Gerrie\'s repo.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            'Sources:\n'
            f'  CCA:  {CCA_URLS[0]} (and subdirectories)\n'
            f'  JIMG: {JIMG_REPO_URL}\n'
            f'        subpath: {JIMG_COMPILATION}\n'
            '\n'
            'MAME usage after deploying:\n'
            '  mame mc10 -cass mc10:<softwarename>\n'
        ),
    )
    ap.add_argument('--no-download', action='store_true',
                    help='skip CCA download and JIMG git pull; process existing files')
    ap.add_argument('--deploy', action='store_true',
                    help='copy mc10.xml to MAME hash directory after generating')
    ap.add_argument('--verbose', action='store_true',
                    help='show per-item detail during processing')
    ap.add_argument('--output', default=None, metavar='FILE',
                    help='override output XML path')
    ap.add_argument('--jimg-path', type=Path, default=DEFAULT_JIMG_PATH,
                    metavar='DIR',
                    help=f'path to trs80mc10 git repo (default: {DEFAULT_JIMG_PATH})')
    args = ap.parse_args()

    out = Path(args.output) if args.output else OUTPUT_XML
    success = process(args, out)
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
