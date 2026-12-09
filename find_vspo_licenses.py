# yt-dlp executable path (absolute or relative to this script).
YTDLP_PATH = r"H:\yt-dlp\yt-dlp.exe"

import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


# Same yt-dlp settings and retry delays as find_vspo_channels.py.
YTDLP_ARGS = [
    '--ignore-config',
    '--encoding', 'utf-8',
    '--skip-download',
    '--no-progress',
    '--socket-timeout', '20',
    '--retries', '2',
    '--extractor-retries', '2',
    '--proxy', 'socks5://127.0.0.1:1080',
]
DELAY = 1.5
BOT_RETRY_DELAYS = (9, 5)

ROOT = Path(__file__).resolve().parent
EXE = ROOT / Path(YTDLP_PATH).expanduser()
INPUT_FILE = ROOT / 'new_channels.tsv'
OUTPUT_FILE = ROOT / 'vspo-clipper.tsv'
LICENSE_COLUMN = 'ぶいすぽっ！許諾番号'
INPUT_HEADER = [LICENSE_COLUMN, 'Channel', 'URL']
LEGACY_HEADER = ['Channel', 'URL', '', LICENSE_COLUMN]
LEGACY_THREE_HEADER = ['Channel', 'URL', LICENSE_COLUMN]
LEGACY_TWO_HEADER = ['Channel', 'URL']
VSPO_KEYWORDS = ('ぶいすぽ', 'vspo')
OUTPUT_HEADER = INPUT_HEADER + ['Last update']
CHANNEL_ID = re.compile(r'UC[A-Za-z0-9_-]{22}\Z')
LICENSE_PATTERN = re.compile(r'ぶいすぽっ[!！]\s*許諾番号\s*[:：]\s*([0-9]{6}[A-Za-z](?![A-Za-z0-9])|[0-9]{5}(?!\d))')
FALLBACK_PATTERN = re.compile(r'(?<!\d)[0-9]{5}(?!\d)')
FULLWIDTH_DIGITS = str.maketrans('０１２３４５６７８９', '0123456789')


def log(message):
    print(message, flush=True)


def id_from_url(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value.strip())
        if url.hostname not in ('www.youtube.com', 'youtube.com', 'm.youtube.com'):
            return None
        parts = url.path.strip('/').split('/')
        if len(parts) >= 2 and parts[0] == 'channel' and CHANNEL_ID.fullmatch(parts[1]):
            return parts[1]
    except ValueError:
        pass
    return None


def read_channels(path, header):
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, delimiter='\t')
        if reader.fieldnames != header:
            raise ValueError(f'{path.name}: expected columns {header!r}')
        for row in reader:
            if not any(row.values()):
                continue
            name = row.get('Channel')
            cid = id_from_url(row.get('URL'))
            if None in row or not cid or not isinstance(name, str) or not name.strip():
                raise ValueError(f'{path.name}:{reader.line_num}: invalid row {row!r}')
            yield name, cid



def load_input():
    # Normalize supported legacy formats to the current license-first schema.
    with INPUT_FILE.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, delimiter='\t')
        header = next(reader, None)
        if header not in (INPUT_HEADER, LEGACY_TWO_HEADER, LEGACY_THREE_HEADER, LEGACY_HEADER):
            raise ValueError(f'{INPUT_FILE.name}: invalid columns {header!r}')
        width = len(header)
        rows = []
        for row in reader:
            if not any(row):
                continue
            if len(row) > width:
                raise ValueError(f'{INPUT_FILE.name}:{reader.line_num}: invalid row {row!r}')
            row += [''] * (width - len(row))
            if header == LEGACY_HEADER and row[2]:
                raise ValueError(f'{INPUT_FILE.name}:{reader.line_num}: '
                                 'legacy third column is not empty; refusing to discard data')
            name = row[header.index('Channel')]
            url = row[header.index('URL')]
            license_no = row[header.index(LICENSE_COLUMN)] if LICENSE_COLUMN in header else ''
            if not name.strip() or not id_from_url(url):
                raise ValueError(f'{INPUT_FILE.name}:{reader.line_num}: invalid row {row!r}')
            row = [license_no, name, url]
            rows.append(row)
    if header != INPUT_HEADER:
        save_input(INPUT_HEADER, rows)
        log(f'[MIGRATE] {INPUT_FILE.name}: {width} columns -> license-first format')
    return INPUT_HEADER.copy(), rows


def save_input(header, rows):
    # Atomically replace the input TSV, so interruption during a rewrite
    # cannot truncate it. Use the same directory for the temporary file.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8-sig', newline='',
                dir=INPUT_FILE.parent, prefix=INPUT_FILE.name + '.',
                suffix='.tmp', delete=False) as f:
            temp_path = Path(f.name)
            writer = csv.writer(f, delimiter='\t', lineterminator='\n')
            writer.writerow(header)
            writer.writerows(rows)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, INPUT_FILE)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def has_vspo_mention(title, description):
    return any(keyword in text.casefold()
               for text in (title, description) if isinstance(text, str)
               for keyword in VSPO_KEYWORDS)

def load_existing():
    # Use the renamed registry directly; do not recreate the old registry.
    if not OUTPUT_FILE.is_file():
        raise FileNotFoundError(f'Missing {OUTPUT_FILE.name}')
    found = {cid for _, cid in read_channels(OUTPUT_FILE, OUTPUT_HEADER)}
    with OUTPUT_FILE.open('rb') as f:
        f.seek(-1, 2)
        needs_newline = f.read(1) not in (b'\n', b'\r')
    return found, needs_newline


def run_ytdlp(url):
    # /videos excludes Shorts and Streams tabs. Extract metadata for only
    # the first entry; a flat playlist may omit the full description.
    cmd = [str(EXE), *YTDLP_ARGS, '--no-flat-playlist',
           '--playlist-items', '1', '--dump-json', '--', url]
    result = subprocess.run(
        cmd, cwd=ROOT, capture_output=True, encoding='utf-8', errors='replace'
    )
    return result.returncode, result.stdout, result.stderr.strip()


def fetch_first_video(label, url):
    rc, stdout, error = run_ytdlp(url)
    for attempt, delay in enumerate(BOT_RETRY_DELAYS, 1):
        if 'not a bot' not in error.casefold():
            break
        log(f'[RETRY {attempt}/{len(BOT_RETRY_DELAYS)}] {label} '
            f'Anti-bot error; waiting {delay}s')
        time.sleep(delay)
        rc, stdout, error = run_ytdlp(url)
    if rc or 'not a bot' in error.casefold():
        raise RuntimeError(error or f'yt-dlp exit code {rc}')
    for line in stdout.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get('id') and row.get('_type', 'video') == 'video':
            return row
    raise RuntimeError(f'No first video returned{": " + error if error else ""}')


def extract_license(description):
    if not isinstance(description, str):
        return None, 'missing', []
    description = description.translate(FULLWIDTH_DIGITS)
    match = LICENSE_PATTERN.search(description)
    if match:
        return match.group(1), 'exact', []
    candidates = list(dict.fromkeys(FALLBACK_PATTERN.findall(description)))
    if candidates:
        return candidates[0], 'fallback', candidates
    return None, 'missing', []


def main():
    if not EXE.is_file():
        raise FileNotFoundError(f'Missing {EXE}')
    if DELAY < 0 or any(delay < 0 for delay in BOT_RETRY_DELAYS):
        raise ValueError('Delays must be non-negative')

    input_header, input_rows = load_input()
    channels = [(row[1], id_from_url(row[2])) for row in input_rows]
    found, needs_newline = load_existing()
    previous_count = len(found)
    # Deduplicate by channel ID, not by license number. Keep input order.
    queued = set(found)
    pending = []
    for name, cid in channels:
        if cid not in queued:
            pending.append((name, cid))
            queued.add(cid)
    log(f'[INPUT] {len(channels)} channels / existing={previous_count} / '
        f'skipped={len(channels) - len(pending)} / pending={len(pending)}')
    stats = dict(exact=0, fallback=0, no_hashtag=0, removed=0, missing=0, errors=0)
    stopped = False
    # No BOM is inserted into the existing TSV; only append new records.
    with OUTPUT_FILE.open('a', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, delimiter='\t', lineterminator='\n')
        try:
            for i, (name, cid) in enumerate(pending, 1):
                channel_url = f'https://www.youtube.com/channel/{cid}'
                label = f'[{i}/{len(pending)}] {name} | {channel_url}'
                log(f'[CHECK] {label}')
                try:
                    video = fetch_first_video(label, channel_url + '/videos')
                except (RuntimeError, OSError) as exc:
                    stats['errors'] += 1
                    log(f'[ERROR] {label}\n{exc}')
                else:
                    video_url = f'https://www.youtube.com/watch?v={video["id"]}'
                    description = video.get('description')
                    has_mention = has_vspo_mention(video.get('title'), description)
                    license_no, method, candidates = extract_license(description)
                    if license_no is None:
                        stats['missing'] += 1
                        log(f'[NOT FOUND] {label} | {video_url}')
                    elif not has_mention:
                        # Keep the channel in the pending TSV; only update column 1.
                        updated = [[license_no] + row[1:] if id_from_url(row[2]) == cid
                                   else row for row in input_rows]
                        save_input(input_header, updated)
                        input_rows = updated
                        stats['no_hashtag'] += 1
                        log(f'[NO HASHTAG] {license_no} | {label} | {video_url} '
                            f'| saved to {INPUT_FILE.name} column 1 | method={method}'
                            + (f' | candidates={", ".join(candidates)}' if candidates else ''))
                    else:
                        if needs_newline:
                            f.write('\n')
                            needs_newline = False
                        writer.writerow([license_no, name, channel_url, ''])
                        f.flush()
                        os.fsync(f.fileno())
                        found.add(cid)
                        # Remove only after the new output record has been saved.
                        updated = [row for row in input_rows if id_from_url(row[2]) != cid]
                        save_input(input_header, updated)
                        stats['removed'] += len(input_rows) - len(updated)
                        input_rows = updated
                        stats[method] += 1
                        if method == 'fallback':
                            log(f'[FALLBACK] {license_no} | {label} | {video_url} '
                                f'| candidates={", ".join(candidates)}')
                        else:
                            log(f'[NEW] {license_no} | {label} | {video_url}')
                if i < len(pending):
                    time.sleep(DELAY)
        except KeyboardInterrupt:
            stopped = True
            log('\n[STOPPED] Partial results retained.')

    log(f'[DONE] previous={previous_count} / new={stats["exact"] + stats["fallback"]} / '
        f'exact={stats["exact"]} / fallback={stats["fallback"]} / '
        f'no_hashtag={stats["no_hashtag"]} / removed={stats["removed"]} / '
        f'not_found={stats["missing"]} / errors={stats["errors"]} / total={len(found)}')
    log(f'Output: {OUTPUT_FILE}')
    return 130 if stopped else (1 if stats['errors'] else 0)


if __name__ == '__main__':
    # Keep Japanese channel names readable in redirected Windows console logs.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    try:
        raise SystemExit(main())
    except (OSError, ValueError, csv.Error) as exc:
        log(f'[ERROR] {exc}')
        raise SystemExit(1)
