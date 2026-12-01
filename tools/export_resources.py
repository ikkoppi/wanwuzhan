"""Build and review Wanwuzhan snapshots without writing to the resource library."""

import argparse
import csv
import hashlib
import io
import json
import re
import shutil
import sqlite3
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from site_pages import render_pages
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageOps, UnidentifiedImageError


ROOT = Path(__file__).resolve().parents[1]
LOCAL_ZONE = timezone(timedelta(hours=8))
PROVIDERS = {'quark': ('夸克网盘', 'pan.quark.cn'), 'baidu': ('百度网盘', 'pan.baidu.com')}
FILM = {'电影', '剧集', '纪录片'}
ID = re.compile(r'[a-zA-Z0-9_:-]+')
INDEX_PREFIX = 'const resources = '
MAX_IMAGE_BYTES = 16 * 1024 * 1024


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def write_json(path, value):
    path.write_text(json_text(value) + '\n', encoding='utf-8')


def read_index(site):
    return json.loads((site / 'resources.js').read_text(encoding='utf-8').strip().removeprefix(INDEX_PREFIX).removesuffix(';'))


def share(platform, payload):
    if payload.get('transfer_status') != '已完成' or payload.get('status_code') not in (None, '', 'completed', 'succeeded'):
        return None
    url = payload.get('transferred_url') or ''
    label, host = PROVIDERS[platform]
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme != 'https' or parsed.netloc != host or not re.fullmatch(r'/s/[\w-]+/?', parsed.path, re.ASCII):
        return None
    return {'provider': label, 'url': url}


def description(title, content):
    parts = []
    for line in re.split(r'\n|<br\s*/?>', content or '', flags=re.I):
        line = line.strip()
        if re.match(r'^(?:名称|标题|链接|标签|下载|资源链接|来源|频道|群组|交流群|网盘分享)\s*[:：]', line):
            continue
        line = re.sub(r'^(?:简介|描述|资源介绍)\s*[:：]\s*', '', line)
        line = re.split(r'(?:(?:链接|标签|来源|频道|群组)\s*[:：]|📢|https?://|@[\w-]+)', line, maxsplit=1)[0]
        line = re.sub(r'<[^>]+>|#[\w]+', '', line).strip(' \t-#：:')
        line = line.removeprefix(title).lstrip(' ：:，,。')
        if line and not re.search(r'关注.*频道|加入.*群|点击.*关注|长按.*关注|免责声明|资源均来源于网络', line):
            parts.append(line)
    text = '\n'.join(dict.fromkeys(parts))
    return text[:500] if len(re.findall(r'\w', text)) >= 16 and text != title else ''


def picture_bytes(source, artifacts):
    if source.startswith('artifact://'):
        object_path = artifacts.get(source)
        if object_path is None or not object_path.is_file() or object_path.stat().st_size > MAX_IMAGE_BYTES:
            return None, False
        return object_path.read_bytes(), False
    try:
        target = urlsplit(source)
        if target.scheme != 'https' or not target.hostname or target.username or target.password:
            return None, False
        with requests.get(source, stream=True, timeout=(4, 7)) as response:
            if response.status_code in (401, 403, 408, 425, 429) or response.status_code >= 500:
                return None, True
            if not response.ok:
                return None, False
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > MAX_IMAGE_BYTES:
                    return None, False
            return data, False
    except requests.RequestException:
        return None, True
    except ValueError:
        return None, False


def cover_file(sources, artifacts):
    temporary_failure = False
    for source in dict.fromkeys(sources):
        raw, temporary = picture_bytes(source, artifacts)
        temporary_failure |= temporary
        if raw is None:
            continue
        try:
            with Image.open(io.BytesIO(raw)) as image:
                if min(image.size) < 24:
                    continue
                cover = ImageOps.exif_transpose(image).convert('RGB')
                cover.thumbnail((900, 900))
                output = io.BytesIO()
                cover.save(output, 'WEBP', quality=82)
                return output.getvalue(), False
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            continue
    return None, temporary_failure


def create_site(site, label):
    site.mkdir()
    for name in ('index.html', 'app.js', 'styles.css'):
        shutil.copyfile(ROOT / 'src' / name, site / name)
    html = site / 'index.html'
    html.write_text(html.read_text(encoding='utf-8').replace('本地预览 · 资源库选录', label).replace(' 本地预览</span>', f' {label}</span>'), encoding='utf-8')
    for name in ('hero.webp', 'favicon.png'):
        target = site / 'assets' / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / 'src/assets' / name, target)
    (site / 'assets/library').mkdir()
    (site / 'details').mkdir()


def date(value):
    return datetime.fromisoformat(value).astimezone(LOCAL_ZONE).date().isoformat()


def load_library(db_path):
    with closing(sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        sources = defaultdict(list)
        for rid, uri in db.execute("SELECT resource_id,url FROM resource_image_selection WHERE kind='collection' AND url<>''"):
            sources[rid].append(uri)
        for rid, uri in db.execute("SELECT resource_id,value FROM resource_external_assets WHERE asset_kind IN ('image','image_uploaded') AND value<>'' ORDER BY asset_kind DESC,position"):
            sources[rid].append(uri)
        artifacts = {}
        for rid, uri, digest in db.execute("SELECT resource_id,uri,content_hash FROM resource_assets WHERE media_type LIKE 'image/%' ORDER BY created_at DESC"):
            if uri.startswith('artifact://') and re.fullmatch(r'[a-f0-9]{64}', digest):
                sources[rid].append(uri)
                artifacts[uri] = db_path.parent.parent / 'artifacts' / 'objects' / digest
        links = defaultdict(list)
        for rid, platform, payload in db.execute("SELECT resource_id,platform,payload_json FROM resource_link_details WHERE platform IN ('quark','baidu') ORDER BY platform DESC"):
            item = share(platform, json.loads(payload))
            if item:
                links[rid].append(item)
        rows = db.execute('''SELECT r.resource_id,r.title,r.content,r.created_at,r.updated_at,t.value_json
            FROM resources r LEFT JOIN resource_field_values t ON t.resource_id=r.resource_id AND t.field_key='类型'
            ORDER BY r.created_at DESC,r.resource_id DESC''').fetchall()
    return rows, sources, artifacts, links


def index_site(site, entries):
    (site / 'resources.js').write_text(INDEX_PREFIX + json_text(entries) + ';\n', encoding='utf-8')


def file_key(rid):
    return rid.replace(':', '~')


def review_digest(site, entry):
    rid = file_key(entry['id'])
    digest = hashlib.sha256(json_text(entry).encode('utf-8'))
    digest.update((site / 'details' / f'{rid}.json').read_bytes())
    digest.update((site / entry['cover']).read_bytes())
    return digest.hexdigest()


def replace_directory(stage, target):
    with tempfile.TemporaryDirectory(dir=target.parent) as backup:
        previous = Path(backup) / 'previous'
        if target.exists():
            target.rename(previous)
        try:
            stage.rename(target)
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise


def export(db_path, runtime, baseline, intro_db=None):
    rows, sources, artifacts, links = load_library(db_path)
    intros = {}
    if intro_db is not None and intro_db.is_file():
        with closing(sqlite3.connect(intro_db.resolve().as_uri() + '?mode=ro', uri=True)) as database:
            columns = {row[1] for row in database.execute('PRAGMA table_info(introductions)')}
            website_fields = 'website_title,website_tags,website_details' if 'website_title' in columns else "'','[]','[]'"
            intros = {row[0]: row[1:] for row in database.execute(
                f'SELECT resource_id,source_digest,status,intro,{website_fields} FROM introductions')}
    approved = {entry['id']: entry for entry in read_index(baseline)} if baseline.is_dir() else {}
    records, candidates, pending = {}, [], []
    runtime.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime) as work, ThreadPoolExecutor(max_workers=12) as pool:
        site = Path(work) / 'candidate'
        create_site(site, '本地待审核')

        def find_cover(rid):
            return cover_file(sources[rid], artifacts)

        for rid, raw_title, content, added, updated, kind in rows:
            title = re.sub(r'^名称\s*[:：]\s*', '', raw_title or '').strip()
            title = re.split(r'https?://|@[\w-]+', title, maxsplit=1)[0].strip()
            tags, specs = [], []
            original_title = title
            if intro_db is None:
                intro, intro_status = description(title, content), 'legacy'
            else:
                digest = hashlib.sha256(json.dumps([raw_title, content], ensure_ascii=False).encode()).hexdigest()
                saved_digest, intro_status, intro, website_title, raw_tags, raw_specs = intros.get(rid, ('', 'pending', '', '', '[]', '[]'))
                if saved_digest != digest:
                    intro, intro_status = '', 'pending'
                elif intro_status != 'generated' or re.search(r'频道|群组|防失联|福利群|资源链接|立即下载|扫码', intro):
                    intro = ''
                else:
                    tags, specs = json.loads(raw_tags), json.loads(raw_specs)
                    if not website_title or not 2 <= len(tags) <= 5:
                        intro, intro_status = '', 'pending'
                    else:
                        title = website_title
            reasons = []
            if not ID.fullmatch(rid) or not title:
                reasons.append('无有效标题或记录标识')
            if not intro:
                reasons.append({'pending': '待生成 AI 简介', 'needs_facts': '缺有效简介资料',
                                'failed': 'AI 网站字段生成失败', 'needs_review': '网站字段待复核'}.get(intro_status, '缺简介'))
            if not links.get(rid):
                reasons.append('缺已完成转存链接')
            if not sources.get(rid):
                reasons.append('缺图')
            records[rid] = {'id': rid, 'title': title, 'reasons': reasons,
                            'introduction_status': intro_status,
                            'completed_providers': [item['provider'] for item in links.get(rid, [])]}
            if not reasons:
                category = json.loads(kind) if kind else None
                category = category if isinstance(category, str) and category else '未分类'
                entry = {'id': rid, 'title': title, 'category': '影视' if category in FILM else category,
                         'summary': ' '.join(intro.split())[:88], 'cover': f'assets/library/{file_key(rid)}.webp',
                         'added': date(added), 'updated': date(updated), 'keywords': [category], 'links': links[rid],
                         'tags': tags, 'originalTitle': original_title}
                pending.append((entry, {'description': intro, 'specs': specs}))

        for count, ((entry, intro), (cover, temporary)) in enumerate(zip(pending, pool.map(find_cover, (item['id'] for item, _ in pending))), 1):
            if count % 500 == 0:
                print(f'Cover checks: {count}/{len(pending)}', flush=True)
            record = records[entry['id']]
            if cover is None:
                record['reasons'].append('图片暂不可核验' if temporary else '图片不可用')
                continue
            (site / entry['cover']).write_bytes(cover)
            write_json(site / 'details' / f"{file_key(entry['id'])}.json", intro)
            record['reasons'].append('待核对公开范围')
            record['review_digest'] = review_digest(site, entry)
            candidates.append(entry)

        index_site(site, candidates)
        render_pages(site, candidates, preview=True)
        current = {entry['id']: entry for entry in candidates}
        updated_ids = []
        for rid in sorted(current.keys() & approved.keys()):
            if current[rid] != approved[rid] or any(
                (site / path).read_bytes() != (baseline / path).read_bytes()
                for path in (current[rid]['cover'], f'details/{file_key(rid)}.json')
            ):
                updated_ids.append(rid)
        report = {'scanned': len(rows), 'candidates': len(candidates),
                  'reason_counts': dict(Counter(reason for item in records.values() for reason in item['reasons'])),
                  'delta': {'added': sorted(current.keys() - approved.keys()), 'updated': updated_ids,
                            'removed': sorted(approved.keys() - current.keys())},
                  'introduction_policy': 'website_fields' if intro_db is not None else 'legacy',
                  'share_checks': {}, 'records': list(records.values())}
        replace_directory(site, runtime / 'candidate')
        temporary_report = Path(work) / 'report.json'
        write_json(temporary_report, report)
        temporary_report.replace(runtime / 'report.json')
    return report


def promote(runtime, approval, baseline):
    candidate = runtime / 'candidate'
    approval_data = read_approval(approval)
    report = json.loads((runtime / 'report.json').read_text(encoding='utf-8'))
    approved = approval_data['approved']
    entries = read_index(candidate)
    index_ids = {entry['id'] for entry in entries}
    if approved.keys() - index_ids:
        raise ValueError(f'审核名单包含不在本轮候选中的 ID：{sorted(approved.keys() - index_ids)[:10]}')
    if not approved:
        raise ValueError('审核名单为空')
    if baseline.is_dir():
        previous = {entry['id'] for entry in read_index(baseline)}
        withdraw = set(approval_data.get('withdrawn_ids', []))
        blocked = (previous - withdraw) & {item['id'] for item in report['records']
                                            if '图片暂不可核验' in item['reasons']
                                            or item.get('introduction_status') in {'pending', 'failed', 'needs_review'}}
        if blocked:
            raise ValueError(f'{len(blocked)} 条已上线资源的图片暂不可核验或 AI 简介尚未就绪，保留现有发布版本')
    with tempfile.TemporaryDirectory(dir=runtime) as work:
        stage = Path(work) / 'publish'
        create_site(stage, '资源目录')
        chosen = [entry for entry in entries if entry['id'] in approved]
        for entry in chosen:
            if approved[entry['id']] != review_digest(candidate, entry):
                raise ValueError(f"资源内容与已核对的版本不同：{entry['id']}")
            for name in (entry['cover'], f"details/{file_key(entry['id'])}.json"):
                shutil.copyfile(candidate / name, stage / name)
        index_site(stage, chosen)
        render_pages(stage, chosen, preview=False)
        replace_directory(stage, runtime / 'publish')
    return len(chosen)


def review_csv(runtime):
    target = runtime / 'review.csv'
    if target.exists():
        raise FileExistsError(f'审核表已存在，请先备份：{target}')
    report = json.loads((runtime / 'report.json').read_text(encoding='utf-8'))
    with target.open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('resource_id', 'title', 'review_digest', 'approved'))
        for item in report['records']:
            if 'review_digest' in item:
                title = item['title']
                if title.lstrip().startswith(('=', '+', '-', '@')):
                    title = "'" + title
                writer.writerow((item['id'], title, item['review_digest'], ''))


def read_approval(approval):
    if approval.suffix.lower() != '.csv':
        return json.loads(approval.read_text(encoding='utf-8'))
    with approval.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.DictReader(stream)
        return {'approved': {row['resource_id']: row['review_digest'] for row in rows if row['approved'].strip() == '1'}}


def check_shares(runtime):
    entries = read_index(runtime / 'candidate')
    report_path = runtime / 'report.json'
    report = json.loads(report_path.read_text(encoding='utf-8'))
    checks = {}
    for provider, _ in PROVIDERS.values():
        eligible = [entry for entry in entries if any(item['provider'] == provider for item in entry['links'])]
        for entry in eligible[:2] + eligible[-2:]:
            key = (entry['id'], provider)
            if key in checks:
                continue
            url = next(item['url'] for item in entry['links'] if item['provider'] == provider)
            result = {'id': entry['id'], 'provider': provider, 'checked_at': datetime.now(timezone.utc).isoformat(),
                      'availability': '未确认'}
            try:
                with requests.get(url, timeout=(4, 8), stream=True) as response:
                    result['http_status'] = response.status_code
            except requests.RequestException as error:
                result['error'] = type(error).__name__
            checks[key] = result
    report['share_checks'] = list(checks.values())
    temporary = report_path.with_suffix('.tmp')
    write_json(temporary, report)
    temporary.replace(report_path)
    return len(checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=ROOT.parent / 'my-ai-factory/runtime/data/resource/resource.db')
    parser.add_argument('--runtime', type=Path, default=ROOT / 'runtime')
    parser.add_argument('--baseline', type=Path, default=ROOT / 'public')
    parser.add_argument('--intro-db', type=Path, help='网站 AI 简介库，默认取资源数据库同级数据根目录')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--approve', type=Path, help='从现有候选快照生成仅含审核通过条目的发布产物')
    action.add_argument('--check-shares', action='store_true', help='抽查新旧分享页的 HTTP 连通性并记录结果')
    action.add_argument('--review-csv', action='store_true', help='为当前候选生成可填写的审核表')
    args = parser.parse_args()
    args.runtime.mkdir(parents=True, exist_ok=True)
    lock = args.runtime / '.export.lock'
    try:
        lock.mkdir()
    except FileExistsError:
        parser.error(f'已有导出或审核正在运行：{lock}')
    try:
        if args.approve:
            report = json.loads((args.runtime / 'report.json').read_text(encoding='utf-8'))
            if report.get('introduction_policy') != 'website_fields':
                parser.error('请先按网站标题、简介和标签标准重新导出候选站')
            print(f'Approved for release: {promote(args.runtime, args.approve, args.baseline)}')
        elif args.check_shares:
            print(f'Share pages checked: {check_shares(args.runtime)}')
        elif args.review_csv:
            review_csv(args.runtime)
        else:
            intro_db = args.intro_db or args.db.parent.parent / 'website/introductions.db'
            report = export(args.db, args.runtime, args.baseline, intro_db)
            print(json_text({key: report[key] for key in ('scanned', 'candidates', 'reason_counts')}))
    finally:
        lock.rmdir()


if __name__ == '__main__':
    main()
