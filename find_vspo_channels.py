# yt-dlp executable path (absolute or relative to this script).
YTDLP_PATH = r"H:\yt-dlp\yt-dlp.exe"

import csv
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


YTDLP_ARGS = [
    '--ignore-config',
    '--encoding', 'utf-8',
    '--skip-download',
    '--no-progress',
    '--socket-timeout', '20',
    '--retries', '2',
    '--extractor-retries', '2',
    '--proxy', 'socks5://127.0.0.1:1080'
]

DELAY = 1.5
BOT_RETRY_DELAYS = (9, 5)

SEARCH_JOBS = [
    ('ytsearch', 'ytsearchall:ぶいすぽっ！許諾番号：'),
    ('#vspo', 'ytsearchall:#vspo'),
    ('#ぶいすぽ', 'ytsearchall:#ぶいすぽ'),
]

EXCLUDE_FILES = (
    'vspo-clipper.tsv',
    'blacklist.tsv',
    'Shorts.tsv',
)
OUTPUT_FILE = 'new_channels.tsv'
LICENSE_COLUMN = 'ぶいすぽっ！許諾番号'
OUTPUT_HEADER = [LICENSE_COLUMN, 'Channel', 'URL']
LEGACY_HEADER = ['Channel', 'URL', '', LICENSE_COLUMN]
LEGACY_THREE_HEADER = ['Channel', 'URL', LICENSE_COLUMN]
LEGACY_TWO_HEADER = ['Channel', 'URL']

ROOT = Path(__file__).resolve().parent
EXE = ROOT / Path(YTDLP_PATH).expanduser()
CHANNEL_ID = re.compile(r'UC[A-Za-z0-9_-]{22}\Z')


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


def load_excluded():
    excluded = set()
    for filename in EXCLUDE_FILES:
        path = ROOT / filename
        ids = set()
        with path.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f, delimiter='\t')
            if not reader.fieldnames or 'URL' not in reader.fieldnames:
                raise ValueError(f'{filename}: missing URL column')
            for row in reader:
                if not any(row.values()):
                    continue
                cid = id_from_url(row.get('URL'))
                if not cid:
                    raise ValueError(f'{filename}:{reader.line_num}: invalid channel URL: {row.get("URL")!r}')
                ids.add(cid)
        excluded.update(ids)
        print(f'[EXCLUDE] {filename}: {len(ids)} unique channels', flush=True)
    return excluded


def migrate_output(output, rows):
    # Atomically normalize legacy files before appending new records.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8-sig', newline='',
                dir=output.parent, prefix=output.name + '.',
                suffix='.tmp', delete=False) as f:
            temp_path = Path(f.name)
            writer = csv.writer(f, delimiter='\t', lineterminator='\n')
            writer.writerow(OUTPUT_HEADER)
            writer.writerows(rows)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, output)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_found(output):
    found = set()
    if not output.exists() or output.stat().st_size == 0:
        return found, True, False

    rows = []
    with output.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, delimiter='\t')
        header = next(reader, None)
        if header is None:
            # Empty file (possibly containing only the UTF-8 BOM).
            return found, True, False
        if header not in (OUTPUT_HEADER, LEGACY_TWO_HEADER, LEGACY_THREE_HEADER, LEGACY_HEADER):
            raise ValueError(f'{output.name}: invalid columns {header!r}')
        width = len(header)
        for row in reader:
            if not any(row):
                continue
            if len(row) > width:
                raise ValueError(f'{output.name}:{reader.line_num}: invalid channel row')
            row += [''] * (width - len(row))
            if header == LEGACY_HEADER and row[2]:
                raise ValueError(f'{output.name}:{reader.line_num}: '
                                 'legacy third column is not empty; refusing to discard data')
            name = row[header.index('Channel')]
            url = row[header.index('URL')]
            license_no = row[header.index(LICENSE_COLUMN)] if LICENSE_COLUMN in header else ''
            cid = id_from_url(url)
            if not name.strip() or not cid:
                raise ValueError(f'{output.name}:{reader.line_num}: invalid channel row')
            row = [license_no, name, url]
            found.add(cid)
            rows.append(row)

    if header != OUTPUT_HEADER:
        migrate_output(output, rows)
        print(f'[MIGRATE] {output.name}: {width} columns -> license-first format', flush=True)
        return found, False, False

    # Avoid concatenating a new record to a manually edited last line.
    with output.open('rb') as f:
        f.seek(-1, 2)
        needs_newline = f.read(1) not in (b'\n', b'\r')
    return found, False, needs_newline


def get_channel_id(row):
    cid = row.get('channel_id')
    if isinstance(cid, str) and CHANNEL_ID.fullmatch(cid):
        return cid
    # Flat results sometimes only contain a canonical channel URL.
    for field in ('channel_url', 'uploader_url'):
        cid = id_from_url(row.get(field))
        if cid:
            return cid
    return None


def get_channel_name(row):
    for field in ('channel', 'uploader'):
        name = row.get(field)
        if isinstance(name, str) and name.strip() and name.strip() != 'NA':
            return name.strip()
    return None


def run_ytdlp(url, consume):
    cmd = [str(EXE), *YTDLP_ARGS, '--flat-playlist', '--dump-json', url]
    # Read JSON lines as they arrive. Redirect stderr to a temporary file
    # so a full stderr pipe cannot block stdout. No overall search timeout.
    with tempfile.TemporaryFile(mode='w+b') as stderr:
        with subprocess.Popen(
            cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=stderr,
            encoding='utf-8', errors='replace'
        ) as p:
            try:
                for line in p.stdout:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        consume(row)
                rc = p.wait()
            except BaseException:
                if p.poll() is None:
                    p.kill()
                p.wait()
                raise
        stderr.seek(0)
        error = stderr.read().decode('utf-8', errors='replace').strip()
    return rc, error


def search_with_retry(label, url, consume):
    rc, error = run_ytdlp(url, consume)
    for attempt, delay in enumerate(BOT_RETRY_DELAYS, 1):
        if 'not a bot' not in error.casefold():
            break
        print(
            f'[RETRY {attempt}/{len(BOT_RETRY_DELAYS)}] {label} '
            f'Anti-bot error; waiting {delay}s', flush=True
        )
        time.sleep(delay)
        # Previously collected rows remain in the output; deduplication
        # also applies to repeated results returned by this retry.
        rc, error = run_ytdlp(url, consume)
    return rc, error


def main():
    if not EXE.is_file():
        raise FileNotFoundError(f'Missing {EXE}')
    if DELAY < 0 or any(delay < 0 for delay in BOT_RETRY_DELAYS):
        raise ValueError('Delays must be non-negative')

    excluded = load_excluded()
    output = ROOT / OUTPUT_FILE
    found, needs_header, needs_newline = load_found(output)
    previous_count = len(found)
    if output.exists():
        print(f'[EXCLUDE] {output.name}: {previous_count} unique channels', flush=True)
    print(f'[EXCLUDE TOTAL] {len(excluded | found)}', flush=True)
    failed = []
    stopped = False

    # Preserve existing records and deduplicate across all runs.
    # Flush every accepted row so partial results survive interruption.
    with output.open('a', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f, delimiter='\t', lineterminator='\n')
        if needs_header:
            writer.writerow(OUTPUT_HEADER)
            f.flush()
        elif needs_newline:
            f.write('\n')
            f.flush()

        try:
            for i, (label, url) in enumerate(SEARCH_JOBS, 1):
                print(f'[SEARCH {i}/{len(SEARCH_JOBS)}] {url}', flush=True)
                stats = dict(rows=0, excluded=0, duplicate=0, missing_id=0, missing_name=0, new=0)

                def consume(row):
                    stats['rows'] += 1
                    cid = get_channel_id(row)
                    if not cid:
                        stats['missing_id'] += 1
                        return
                    if cid in excluded:
                        stats['excluded'] += 1
                        return
                    if cid in found:
                        stats['duplicate'] += 1
                        return
                    name = get_channel_name(row)
                    if not name:
                        stats['missing_name'] += 1
                        return
                    channel_url = f'https://www.youtube.com/channel/{cid}'
                    writer.writerow(['', name, channel_url])
                    f.flush()
                    found.add(cid)
                    stats['new'] += 1
                    print(f'[NEW] {name} | {channel_url}', flush=True)

                rc, error = search_with_retry(label, url, consume)
                print('  ' + ' / '.join(f'{k}={v}' for k, v in stats.items()), flush=True)
                if rc or 'not a bot' in error.casefold():
                    failed.append(label)
                    print(f'[SEARCH ERROR] {label}: {error or f"exit code {rc}"}', flush=True)
                elif error:
                    print(f'[SEARCH STDERR] {label}: {error}', flush=True)
                if i < len(SEARCH_JOBS):
                    time.sleep(DELAY)
        except KeyboardInterrupt:
            stopped = True
            print('\n[STOPPED] Partial results retained.', flush=True)

    print(
        f'[DONE] previous={previous_count} / new_channels={len(found) - previous_count} / '
        f'total_channels={len(found)} / search_errors={len(failed)}', flush=True
    )
    if failed:
        print(f'[INCOMPLETE] Failed sources: {", ".join(failed)}', flush=True)
    print(f'Output: {output}', flush=True)
    return 130 if stopped else (1 if failed else 0)


if __name__ == '__main__':
    raise SystemExit(main())
