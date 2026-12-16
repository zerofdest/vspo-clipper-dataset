import csv
import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlencode


# ==================== Configuration ====================

YTDLP_PATH = r"H:\yt-dlp\yt-dlp.exe"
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

SEARCH_ARGS = [
    '--flat-playlist',
    '--extractor-args', 'youtubetab:approximate_date',
    '--print', '%(.{id,url,title,upload_date,channel,uploader,ie_key})j',
]

DELAY = 8
SEARCH_TIMEOUT = 600

ROOT = Path(__file__).resolve().parent
EXE = Path(YTDLP_PATH)
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}\Z')
FIELDS = ['url', 'title', 'upload_date', 'channel']


# ==================== Program ====================

def safe_folder_name(target):
    # Prevent invalid Windows paths and reserved device names.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', target).strip(' .')
    if not name:
        name = '_target'
    if re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])', name.split('.')[0]):
        name = '_' + name
    return name


def build_search_jobs(target):
    jobs = []
    for query in (target, f'{target} 中文', f'{target} 精華'):
        jobs.append(('ytsearchall', query, f'ytsearchall:{query}'))
        params = urlencode({'search_query': query, 'sp': 'CAMSAhAB'})
        jobs.append(('popular', query, f'https://www.youtube.com/results?{params}'))
    return jobs


def parse_json_lines(output):
    if isinstance(output, bytes):
        output = output.decode('utf-8', errors='replace')
    for line in (output or '').splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def run_search(url):
    cmd = [str(EXE), *YTDLP_ARGS, *SEARCH_ARGS, '--', url]
    try:
        result = subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            encoding='utf-8',
            errors='replace',
            timeout=SEARCH_TIMEOUT,
        )
        return list(parse_json_lines(result.stdout)), result.returncode, result.stderr.strip()
    except subprocess.TimeoutExpired as error:
        return list(parse_json_lines(error.stdout)), -1, 'Timed out; partial results retained.'
    except OSError as error:
        return [], -1, str(error)


def clean_text(value):
    if not isinstance(value, str) or value == 'NA':
        return ''
    # Keep each record on a single TSV line.
    return re.sub(r'[\t\r\n]+', ' ', value).strip()


def load_results(path):
    results = {}
    if not path.exists() or path.stat().st_size == 0:
        return results
    with path.open('r', encoding='utf-8-sig', newline='') as file:
        reader = csv.DictReader(file, delimiter='\t')
        if reader.fieldnames != FIELDS:
            raise ValueError(f'Unexpected TSV header: {path}')
        for row in reader:
            if None in row or any(row.get(field) is None for field in FIELDS):
                raise ValueError(f'Malformed TSV row at line {reader.line_num}: {path}')
            prefix = 'https://www.youtube.com/watch?v='
            url = row['url']
            vid = url[len(prefix):] if url.startswith(prefix) else ''
            if not VIDEO_ID.fullmatch(vid):
                raise ValueError(f'Invalid video URL at line {reader.line_num}: {path}')
            results.setdefault(vid, row)
    return results


def merge_results(results, rows):
    new = {}
    for row in rows:
        vid = row.get('id')
        if not isinstance(vid, str) or not VIDEO_ID.fullmatch(vid):
            continue
        if row.get('ie_key') not in (None, '', 'Youtube'):
            continue
        if vid in results:
            continue
        record = {
            'url': f'https://www.youtube.com/watch?v={vid}',
            'title': clean_text(row.get('title')),
            'upload_date': clean_text(row.get('upload_date')),
            'channel': clean_text(row.get('channel')) or clean_text(row.get('uploader')),
        }
        if vid not in new:
            new[vid] = record
        else:
            for field in FIELDS:
                if not new[vid][field] and record[field]:
                    new[vid][field] = record[field]
    return new


def append_results(path, new):
    # Never rewrite existing records. Write a header only for a new or empty file.
    empty = not path.exists() or path.stat().st_size == 0
    if not empty and not new:
        return
    needs_newline = False
    if not empty:
        with path.open('rb') as file:
            file.seek(-1, 2)
            needs_newline = file.read(1) not in (b'\n', b'\r')
    with path.open('a', encoding='utf-8-sig' if empty else 'utf-8', newline='') as file:
        if needs_newline:
            file.write('\r\n')
        writer = csv.DictWriter(file, fieldnames=FIELDS, delimiter='\t')
        if empty:
            writer.writeheader()
        writer.writerows(new.values())


def main():
    try:
        target = input('Enter target: ').strip()
        if not target:
            print('[STOPPED] Target cannot be empty.')
            return
        if not EXE.is_file():
            print(f'[ERROR] Missing yt-dlp executable: {EXE}')
            return

        out = ROOT / 'Clips' / safe_folder_name(target)
        out.mkdir(parents=True, exist_ok=True)
        path = out / 'results.tsv'
        results = load_results(path)
        initial_count = len(results)
        print(f'[RESUME] {initial_count} existing unique videos | {path}', flush=True)
        append_results(path, {})

        jobs = build_search_jobs(target)
        search_errors = 0
        completed = 0

        try:
            for index, (mode, query, url) in enumerate(jobs, 1):
                if index > 1:
                    time.sleep(DELAY)
                print(f'[{index}/{len(jobs)}] [SEARCH] {mode} | {query}', flush=True)
                rows, rc, error = run_search(url)
                new = merge_results(results, rows)
                append_results(path, new)
                results.update(new)
                completed += 1
                if rc:
                    search_errors += 1
                    print(f'[SEARCH ERROR] {error or f"exit code {rc}"}', flush=True)
                elif error:
                    print(f'[WARNING] {error}', flush=True)
                print(f'[SEARCH DONE] {len(rows)} returned | +{len(new)} new | {len(results)} unique', flush=True)
        except KeyboardInterrupt:
            print('\n[STOPPED] Search interrupted; previously saved results retained.', flush=True)
        finally:
            print(f'[DONE] {completed}/{len(jobs)} rounds | {initial_count} existing | '
                  f'+{len(results) - initial_count} new | {len(results)} unique videos | '
                  f'{search_errors} search errors', flush=True)
            print(f'Output: {path}', flush=True)
    except (KeyboardInterrupt, EOFError):
        print('\n[STOPPED] No search started.')
    except (OSError, ValueError, csv.Error) as error:
        print(f'[ERROR] {error}', flush=True)


if __name__ == '__main__':
    main()
