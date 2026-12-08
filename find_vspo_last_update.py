# yt-dlp executable path (absolute or relative to this script).
YTDLP_PATH = r"H:\yt-dlp\yt-dlp.exe"

import argparse
import csv
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


# Same yt-dlp settings and retry delays as find_vspo_licenses.py.
YTDLP_ARGS = [
    '--ignore-config',
    '--encoding', 'utf-8',
    '--skip-download',
    '--no-progress',
    '--socket-timeout', '20',
    '--retries', '2',
    '--extractor-retries', '2',
    '--proxy', 'socks5://127.0.0.1:1080',
    '--flat-playlist',
    '--playlist-end', '1',
    '--extractor-args', 'youtubetab:approximate_date',
    '--print', '%(upload_date)s',
]
DELAY = 0.5
MAX_WORKERS = 8
BOT_RETRY_DELAYS = (9, 5)

ROOT = Path(__file__).resolve().parent
EXE = ROOT / Path(YTDLP_PATH).expanduser()
TSV_FILE = ROOT / 'vspo-clipper.tsv'
HEADER = ['ぶいすぽっ！許諾番号', 'Channel', 'URL', 'Last update']
CHANNEL_ID = re.compile(r'UC[A-Za-z0-9_-]{22}\Z')
WORKER_STATE = threading.local()


def log(message):
    print(message, flush=True)


def videos_url(value):
    url = urlsplit(value.strip())
    parts = url.path.strip('/').split('/')
    if (url.scheme not in ('http', 'https')
            or url.hostname not in ('www.youtube.com', 'youtube.com', 'm.youtube.com')
            or len(parts) < 2 or parts[0] != 'channel'
            or not CHANNEL_ID.fullmatch(parts[1])):
        raise ValueError(f'Invalid channel URL: {value!r}')
    # Match find_vspo_licenses.py: ordinary videos only, not Shorts/Streams.
    return f'https://www.youtube.com/channel/{parts[1]}/videos'


def month_index(value):
    if not re.fullmatch(r'[0-9]{6}', value):
        raise ValueError(f'Invalid last update (expected YYYYMM): {value!r}')
    year, month = int(value[:4]), int(value[4:])
    if not 1 <= year <= 9999 or not 1 <= month <= 12:
        raise ValueError(f'Invalid last update (expected YYYYMM): {value!r}')
    return year * 12 + month - 1


def needs_update(value, current_month, mode):
    value = value.strip()
    if mode == 'blank':
        return not value
    if not value:
        return False
    try:
        last_month = month_index(value)
    except ValueError:
        return False
    age = month_index(current_month) - last_month
    if mode == 'stale':
        return age > 12
    if mode == 'recent':
        return age <= 12
    raise ValueError(f'Invalid mode: {mode!r}')


def load_tsv():
    with TSV_FILE.open('rb') as f:
        has_bom = f.read(3) == b'\xef\xbb\xbf'
    encoding = 'utf-8-sig' if has_bom else 'utf-8'
    with TSV_FILE.open(encoding=encoding, newline='') as f:
        reader = csv.reader(f, delimiter='\t')
        header = next(reader, None)
        if header != HEADER:
            raise ValueError(f'{TSV_FILE.name}: invalid columns {header!r}')
        rows = []
        for row in reader:
            if not any(row):
                rows.append([''] * 4)
                continue
            if len(row) != 4:
                raise ValueError(f'{TSV_FILE.name}:{reader.line_num}: invalid row {row!r}')
            if not row[1].strip():
                raise ValueError(f'{TSV_FILE.name}:{reader.line_num}: missing Channel')
            videos_url(row[2])
            rows.append(row)
    return rows, encoding


def save_tsv(rows, encoding):
    # Atomic replacement, retaining all rows and the original BOM convention.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
                mode='w', encoding=encoding, newline='',
                dir=TSV_FILE.parent, prefix=TSV_FILE.name + '.',
                suffix='.tmp', delete=False) as f:
            temp_path = Path(f.name)
            writer = csv.writer(f, delimiter='\t', lineterminator='\n')
            writer.writerow(HEADER)
            writer.writerows(rows)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, TSV_FILE)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def run_ytdlp(url):
    cmd = [str(EXE), *YTDLP_ARGS, '--', url]
    result = subprocess.run(
        cmd, cwd=ROOT, capture_output=True, encoding='utf-8', errors='replace'
    )
    return result.returncode, result.stdout, result.stderr.strip()


def fetch_upload_date(label, url):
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
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if not lines or lines == ['NA']:
        return None
    if len(lines) != 1 or not re.fullmatch(r'[0-9]{8}', lines[0]):
        raise RuntimeError(f'Unexpected upload_date output: {stdout.strip()!r}')
    try:
        datetime.strptime(lines[0], '%Y%m%d')
    except ValueError as exc:
        raise RuntimeError(f'Invalid upload_date: {lines[0]!r}') from exc
    return lines[0]


def check_channel(label, url):
    # Apply DELAY between checks on each worker, not globally.
    last_finished = getattr(WORKER_STATE, 'last_finished', None)
    if last_finished is not None:
        remaining = DELAY - (time.monotonic() - last_finished)
        if remaining > 0:
            time.sleep(remaining)
    log(f'[CHECK] {label}')
    try:
        return fetch_upload_date(label, url)
    finally:
        WORKER_STATE.last_finished = time.monotonic()


def main():
    parser = argparse.ArgumentParser(description='Check last upload months for VSPO clipper channels.')
    parser.add_argument(
        '--mode', required=True, choices=('blank', 'stale', 'recent'),
        help='blank: empty Last update; stale: more than 12 months old; '
             'recent: 12 months old or less (non-blank only). '
             'Invalid Last update values are skipped in all modes.')
    args = parser.parse_args()

    if not EXE.is_file():
        raise FileNotFoundError(f'Missing {EXE}')
    if DELAY < 0 or any(delay < 0 for delay in BOT_RETRY_DELAYS):
        raise ValueError('Delays must be non-negative')

    rows, encoding = load_tsv()
    save_tsv(rows, encoding)
    current_month = datetime.now().strftime('%Y%m')
    channels = [row for row in rows if any(row)]
    pending = [row for row in channels if needs_update(row[3], current_month, args.mode)]
    skipped = len(channels) - len(pending)
    log(f'[INPUT] {len(channels)} channels | {TSV_FILE.name} | '
        f'mode={args.mode} | pending={len(pending)} / skipped={skipped} | '
        f'current_month={current_month}')
    stats = dict(updated=0, unchanged=0, missing=0, errors=0)
    stopped = False
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {}
        try:
            for i, row in enumerate(pending, 1):
                url = videos_url(row[2])
                label = f'[{i}/{len(pending)}] {row[1]} | {url}'
                future = executor.submit(check_channel, label, url)
                futures[future] = (row, label)

            # Only the main thread modifies rows, stats and the TSV.
            for future in as_completed(futures):
                row, label = futures[future]
                try:
                    upload_date = future.result()
                except (RuntimeError, OSError) as exc:
                    stats['errors'] += 1
                    log(f'[ERROR] {label}\n{exc}')
                else:
                    if upload_date is None:
                        stats['missing'] += 1
                        log(f'[NOT FOUND] {label} | upload_date=NA; kept previous value')
                    else:
                        month = upload_date[:6]
                        if row[3] == month:
                            stats['unchanged'] += 1
                            log(f'[UNCHANGED] {label} | {upload_date} -> {month}')
                        else:
                            previous = row[3]
                            row[3] = month
                            # Persist each changed month atomically, on the main thread only.
                            save_tsv(rows, encoding)
                            stats['updated'] += 1
                            log(f'[UPDATED] {label} | {upload_date} | {previous or "(blank)"} -> {month}')
        except KeyboardInterrupt:
            stopped = True
            for future in futures:
                future.cancel()
            log('\n[STOPPED] Cancelled queued checks; waiting for running checks to finish. '
                'Saved results retained.')

    log(f'[DONE] updated={stats["updated"]} / unchanged={stats["unchanged"]} / '
        f'not_found={stats["missing"]} / errors={stats["errors"]} / '
        f'skipped={skipped} / pending={len(pending)} / total={len(channels)}')
    log(f'Output: {TSV_FILE}')
    return 130 if stopped else (1 if stats['errors'] else 0)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    try:
        raise SystemExit(main())
    except (OSError, ValueError, csv.Error) as exc:
        log(f'[ERROR] {exc}')
        raise SystemExit(1)
