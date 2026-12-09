import csv
import json
import re
import subprocess
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# yt-dlp executable path.
YTDLP_PATH = r"H:\yt-dlp\yt-dlp.exe"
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

STREAM_LIMIT = 10  # Number of latest videos from the selected channel's /streams tab.

OFFICIAL_CHANNELS = [
    ('花芽すみれ / Kaga Sumire', 'UCyLGcqYs7RsBb3L0SJfzGYA'),
    ('花芽なずな / Nazuna Kaga', 'UCiMG6VdScBabPhJ1ZtaVmbw'),
    ('小雀とと / Toto Kogara', 'UCgTzsBI0DIRopMylJEDqnog'),
    ('一ノ瀬うるは', 'UC5LyYg6cCA4yHEYvtUsir3g'),
    ('胡桃のあ', 'UCIcAj6WkJ8vZ7DeJVgmeqKw'),
    ('兎咲ミミ / Tosaki Mimi', 'UCnvVG9RbOW3J6Ifqo-zKLiw'),
    ('空澄セナ -Asumi Sena-', 'UCF_U2GCKHvDz52jWdizppIA'),
    ('橘ひなの / Hinano Tachibana', 'UCvUc0m317LWTTPZoBQV479A'),
    ('英リサ.Hanabusa Lisa', 'UCurEA8YoqFwimJcAuSHU0MQ'),
    ('如月れん -Ren kisaragi-', 'UCGWa1dMU_sDCaRQjdabsVgg'),
    ('神成きゅぴ / Kaminari Qpi', 'UCMp55EbT_ZlqiMS3lCj01BQ'),
    ('八雲べに', 'UCjXBuHmWkieBApgBhDuJMMQ'),
    ('藍沢エマ / Aizawa Ema', 'UCPkKpOHxEDcwmUAnRpIu-Ng'),
    ('紫宮るな /shinomiya runa', 'UCD5W21JqNMv_tV9nfjvF9sw'),
    ('猫汰つな / Nekota Tsuna', 'UCIjdfjcSaEgdjwbgjxC3ZWg'),
    ('白波らむね / Shiranami Ramune', 'UC61OwuYOVuKkpKnid-43Twg'),
    ('Met Channel / 小森めと', 'UCzUNASdzI4PV5SlqtYwAkKQ'),
    ('Akari ch.夢野あかり', 'UCS5l_Y0oMVTjEos2LuyeSZQ'),
    ('夜乃くろむ / Yano Kuromu', 'UCX4WL24YEOUYd7qDsFSLDOw'),
    ('紡木こかげ', 'UC-WX1CXssCtCtc2TNIRnJzg'),
    ('千燈ゆうひ', 'UCuDY3ibSP2MFRgf7eo3cojg'),
    ('甘結もか / Amayui Moka', 'UC8vKBjGY2HVfbW9GAmgikWw'),
    ('蝶屋はなび / Choya Hanabi', 'UCL9hJsdk9eQa0IlWbFB2oRg'),
    ('銀城サイネ / Ginjo Saine', 'UC2xXx1m1jeL0W84_0jTg-Yw'),
    ('龍巻ちせ / Tatsumaki Chise', 'UCoW8qQy80mKH0RJTKAK-nNA'),
    ('Arya Kuroha 【VSPO! EN】', 'UCLlJpxXt6L5d-XQ0cDdIyDQ'),
    ('Jira Jisaki 【VSPO! EN】', 'UCeCWj-SiJG9SWN6wGORiLmw'),
    ('Remia Aotsuki 【VSPO! EN】', 'UCCra1t-eIlO3ULyXQQMD9Xw'),
    ('Narin Mikure【VSPO! EN】', 'UCKSpM183c85d5V2cW5qaUjA'),
    ('Riko Solari【VSPO! EN】', 'UC7Xglp1fske9zmRe7Oj8YyA'),
    ('Eris Suzukami 【VSPO! EN】', 'UCp_3ej2br9l9L1DSoHVDZGw'),
    ('Juno Umezono【VSPO! EN】', 'UCRJV_1aV4aZjFAEUn6o5arw'),
    ('ぶいすぽっ！', 'UCuI5XaO-6VkOEhHao6ij7JA'),
    ('VSPO! EN', 'UC7nyueGsb-5VDNPRh6pHtCA'),
]

TARGET_LIMIT = 0  # Search limit for the TARGET video ID; 0 means unlimited.
LIMIT = 2  # Search limit for both title-based and QUERIES searches; 0 means unlimited.

QUERIES = [
    # 'Additional search keywords',
]

SOURCES = [
    # 'https://www.youtube.com/@channel/videos',
    # 'https://www.youtube.com/playlist?list=...',
]

DELAY = 1.5

# On YouTube anti-bot errors, wait for each specified delay and retry fetching the same video.
# Use an empty tuple () to disable additional retries.
BOT_RETRY_DELAYS = (8, 5)

REFRESH = False

SEARCH_TIMEOUT = 600
FETCH_TIMEOUT = 120


# ==================== Program ====================

ROOT = Path(__file__).resolve().parent
EXE = Path(YTDLP_PATH)
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}\Z')


def safe_channel_name(name):
    return name.replace(' / ', ' ').replace(' /', ' ')


def parse_json_lines(text):
    for line in text.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield obj


def watch(vid):
    return f'https://www.youtube.com/watch?v={vid}'


def run_ytdlp(args, timeout):
    cmd = [str(EXE), *YTDLP_ARGS, *args]

    try:
        p = subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout
        )

        return (
            list(parse_json_lines(p.stdout)),
            p.returncode,
            p.stderr.strip()
        )

    except subprocess.TimeoutExpired as e:
        output = e.stdout or b''

        if isinstance(output, bytes):
            output = output.decode('utf-8', errors='replace')

        return (
            list(parse_json_lines(output)),
            -1,
            'Timed out; partial results retained'
        )

    except OSError as e:
        return [], -1, str(e)


def fetch(vid, *, title_only=False):
    rows, _, error = run_ytdlp(
        ['--no-playlist', '--dump-json', watch(vid)],
        FETCH_TIMEOUT
    )

    for row in rows:
        if (
            row.get('id') == vid
            and (
                isinstance(row.get('title'), str) and bool(row['title'].strip())
                if title_only
                else isinstance(row.get('description'), str)
            )
        ):
            result = {
                k: row.get(k)
                for k in ('id', 'title', 'channel', 'upload_date')
            }
            if not title_only:
                result['description'] = row['description']  # In memory only.
            return result, ''

    return None, error or (
        'Source title unavailable' if title_only else 'Full description unavailable'
    )


def fetch_with_retry(vid, *, title_only=False):
    row, error = fetch(vid, title_only=title_only)

    for attempt, delay in enumerate(BOT_RETRY_DELAYS, 1):
        if row is not None or 'not a bot' not in error.casefold():
            break

        print(
            f'[RETRY {attempt}/{len(BOT_RETRY_DELAYS)}] {vid} '
            f'Anti-bot error; waiting {delay}s',
            flush=True
        )
        time.sleep(delay)
        row, error = fetch(vid, title_only=title_only)

    return row, error


def save_json(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')

    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding='utf-8'
    )

    tmp.replace(path)


def load_cache(path, target):
    if not path.exists():
        return {}

    raw = json.loads(path.read_text(encoding='utf-8'))
    cache = {}
    for vid, row in raw.items():
        matched = row.get('matched')
        # Migrate older cache entries without persisting their descriptions.
        if not isinstance(matched, bool):
            description = row.get('description')
            if not isinstance(description, str):
                continue
            matched = target in description

        cache[vid] = {
            k: row.get(k)
            for k in ('id', 'title', 'channel', 'upload_date')
        }
        cache[vid]['matched'] = matched

    return cache


MATCH_FIELDS = ['url', 'title', 'streamID', 'upload_date', 'channel']


def prepare_matches(out):
    path = out / 'matches.csv'
    if not path.exists() or path.stat().st_size == 0:
        with path.open('w', encoding='utf-8-sig', newline='') as f:
            csv.DictWriter(f, fieldnames=MATCH_FIELDS).writeheader()
    else:
        # Validate the header and line ending only once per run.
        with path.open('r', encoding='utf-8-sig', newline='') as f:
            if next(csv.reader(f), None) != MATCH_FIELDS:
                raise ValueError(f'Unexpected CSV header in {path}')

        with path.open('rb') as f:
            f.seek(-1, 2)
            needs_newline = f.read(1) not in (b'\n', b'\r')

        if needs_newline:
            with path.open('a', encoding='utf-8', newline='') as f:
                f.write('\r\n')

    return path


def append_match(path, row, target):
    # Append one newly matched video without reading existing CSV rows.
    with path.open('a', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=MATCH_FIELDS)
        writer.writerow({
            'url': watch(row['id']),
            'title': row.get('title'),
            'streamID': target,
            'upload_date': row.get('upload_date'),
            'channel': row.get('channel')
        })


def choose_number(prompt, count):
    while True:
        value = input(prompt).strip()
        if value.isascii() and value.isdecimal():
            number = int(value)
            if 1 <= number <= count:
                return number
        print(f'Please enter a single number between 1 and {count}.', flush=True)


def select_targets():
    print('1. Search by official channel')
    print('2. Search by video ID')
    mode = choose_number('Select mode (1/2): ', 2)

    if mode == 2:
        while True:
            target = input('Enter YouTube video ID: ').strip()
            if VIDEO_ID.fullmatch(target):
                return [target]
            print('Please enter an 11-character YouTube video ID.', flush=True)

    for i, (name, _) in enumerate(OFFICIAL_CHANNELS, 1):
        print(f'{i:2d}. {name}')
    index = choose_number('Select one official channel: ', len(OFFICIAL_CHANNELS))
    name, channel_id = OFFICIAL_CHANNELS[index - 1]
    if not EXE.is_file():
        raise FileNotFoundError(f'Missing {EXE}')
    url = f'https://www.youtube.com/channel/{channel_id}/streams'
    print(f'[STREAMS] {name} | {url} | limit={STREAM_LIMIT}', flush=True)
    rows, rc, error = run_ytdlp(
        ['--flat-playlist', '--playlist-end', str(STREAM_LIMIT), '--dump-json', url],
        SEARCH_TIMEOUT
    )
    targets = list(dict.fromkeys(
        row['id'] for row in rows
        if isinstance(row.get('id'), str) and VIDEO_ID.fullmatch(row['id'])
    ))[:STREAM_LIMIT]
    if rc:
        print(f'[STREAMS ERROR] {error or f"exit code {rc}"}', flush=True)
    print(f'[STREAMS DONE] {len(targets)}/{STREAM_LIMIT} video IDs', flush=True)
    for i, target in enumerate(targets, 1):
        print(f'  {i:2d}. {watch(target)}', flush=True)
    return targets


def prepare_target(target):
    print(f'[SOURCE] {watch(target)}', flush=True)
    source, error = fetch_with_retry(target, title_only=True)
    if source is None:
        print(f'[SOURCE ERROR] {target} | {error}', flush=True)
        return None

    channel = source.get('channel')
    if not isinstance(channel, str) or not channel.strip():
        print(f'[SOURCE ERROR] {target} | Target channel unavailable', flush=True)
        return None

    out = ROOT / 'Clips' / safe_channel_name(channel)
    out.mkdir(parents=True, exist_ok=True)
    cache_path = out / f'{target}.cache.json'
    cache = load_cache(cache_path, target)
    save_json(cache_path, cache)
    return {
        'target': target,
        'source': source,
        'out': out,
        'cache_path': cache_path,
        'cache': cache,
        'matches_path': prepare_matches(out),
        'candidates': dict.fromkeys(cache),
        'search_errors': 0,
        'failures': {},
        'attempted': set(),
    }


def search_target(state):
    target = state['target']
    source = state['source']
    candidates = state['candidates']
    source_title = re.sub(r'【[^】]*】', '', source['title']).strip()
    print(f'[ORIGINAL TITLE] {source["title"]}', flush=True)
    print(f'[SOURCE_TITLE] {source_title}', flush=True)

    queries = [target]
    if source_title:
        queries.append(f'{source_title} 切り抜き')
        queries.append(f'{source_title} clip')
        queries.append(f'{source_title} 中文')
    else:
        print('[WARNING] SOURCE_TITLE unavailable; skipping title search', flush=True)
    queries.extend(QUERIES)

    search_prefix = (
        f'ytsearch{LIMIT}'
        if LIMIT
        else 'ytsearchall'
    )

    target_search_prefix = (
        f'ytsearch{TARGET_LIMIT}'
        if TARGET_LIMIT
        else 'ytsearchall'
    )

    search_jobs = [
        (q, f'{target_search_prefix if q == target else search_prefix}:{q}')
        for q in dict.fromkeys(queries)
    ]

    search_jobs.extend(
        (url, url)
        for url in SOURCES
    )

    # One worker per search job; only the main thread merges results.
    print(f'[SEARCH WORKERS] {len(search_jobs)}', flush=True)
    with ThreadPoolExecutor(max_workers=len(search_jobs)) as executor:
        futures = {}
        for label, url in search_jobs:
            print(f'[SEARCH] {label}', flush=True)
            future = executor.submit(
                run_ytdlp,
                ['--flat-playlist', '--dump-json', url],
                SEARCH_TIMEOUT
            )
            futures[future] = label

        for future in as_completed(futures):
            label = futures[future]
            rows, rc, error = future.result()
            before = len(candidates)

            for row in rows:
                vid = row.get('id')

                if vid == target:
                    continue

                if isinstance(vid, str) and VIDEO_ID.fullmatch(vid):
                    candidates.setdefault(vid, None)

            print(
                f'[SEARCH DONE] {label} | '
                f'+{len(candidates) - before} new / '
                f'{len(candidates)} total',
                flush=True
            )

            if rc:
                state['search_errors'] += 1
                print(
                    f'[SEARCH ERROR] {label} | {error or f"exit code {rc}"}',
                    flush=True
                )



def verify_candidates(states):
    # Keep per-stream candidate associations and caches. Fetch each unique clip
    # only once, then check its description for every pending associated target.
    pending = {}
    for state in states:
        for vid in state['candidates']:
            if REFRESH or vid not in state['cache']:
                pending.setdefault(vid, []).append(state)

    print(
        f'[VERIFY] {len(pending)} unique candidates / '
        f'{sum(map(len, pending.values()))} target-candidate pairs',
        flush=True
    )
    for i, (vid, related) in enumerate(pending.items(), 1):
        row, error = fetch_with_retry(vid)
        for state in related:
            target = state['target']
            cache = state['cache']
            state['attempted'].add(vid)
            if row is None:
                state['failures'][vid] = error
                status = 'ERROR'
            else:
                # Do not persist the full description; retain the old cache schema.
                result = {k: row.get(k) for k in ('id', 'title', 'channel', 'upload_date')}
                result['matched'] = target in row['description']
                if result['matched'] and not cache.get(vid, {}).get('matched', False):
                    append_match(state['matches_path'], result, target)
                cache[vid] = result
                save_json(state['cache_path'], cache)
                status = 'MATCH' if result['matched'] else 'NO MATCH'

            print(
                f'[{i}/{len(pending)}] [{status}] {vid} '
                f'| stream={target} | {row.get("title", "") if row else error}',
                flush=True
            )
        if i < len(pending):
            time.sleep(DELAY)


def report_target(state):
    cache = state['cache']
    candidates = state['candidates']
    save_json(state['cache_path'], cache)
    count = sum(row['matched'] for row in cache.values())
    unchecked = [vid for vid in candidates if vid not in cache]
    not_attempted = [
        vid for vid in candidates
        if (REFRESH or vid not in cache) and vid not in state['attempted']
    ]
    for vid in not_attempted:
        print(f'[UNCHECKED] {vid} | stream={state["target"]}', flush=True)
    print(
        f'[DONE] stream={state["target"]} candidates={len(candidates)} '
        f'cached={len(cache)} matches={count} unchecked={len(unchecked)} '
        f'not_attempted={len(not_attempted)} '
        f'fetch_errors={len(state["failures"])} '
        f'search_errors={state["search_errors"]}',
        flush=True
    )
    print(f'Output: {state["out"]}', flush=True)


def main():
    if TARGET_LIMIT < 0 or LIMIT < 0 or DELAY < 0:
        raise ValueError('TARGET_LIMIT, LIMIT and DELAY must be non-negative')
    if not isinstance(STREAM_LIMIT, int) or STREAM_LIMIT < 1:
        raise ValueError('STREAM_LIMIT must be a positive integer')
    if any(delay < 0 for delay in BOT_RETRY_DELAYS):
        raise ValueError('BOT_RETRY_DELAYS must be non-negative')

    states = []
    try:
        targets = select_targets()
        if not targets:
            print('[STOPPED] No source video IDs found.', flush=True)
            return
        if not EXE.is_file():
            raise FileNotFoundError(f'Missing {EXE}')

        # Phase 1: finish all search workers for one stream before the next.
        for i, target in enumerate(targets, 1):
            print(f'\n[SEARCH PHASE {i}/{len(targets)}] {target}', flush=True)
            state = prepare_target(target)
            if state is None:
                continue
            states.append(state)
            search_target(state)

        # Phase 2: only after all streams have finished searching.
        if states:
            print('\n[DESCRIPTION VERIFICATION PHASE]', flush=True)
            verify_candidates(states)
        else:
            print('[STOPPED] No source metadata available.', flush=True)
    except (KeyboardInterrupt, EOFError):
        print('\n[STOPPED] Saving available results.', flush=True)
    finally:
        for state in states:
            report_target(state)


if __name__ == '__main__':
    main()
