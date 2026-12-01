from html import escape
from urllib.parse import urlencode
from xml.etree.ElementTree import Element, SubElement, ElementTree
import json


ORIGIN = 'https://wanwuzhan.com'
PAGE_SIZE = 12


def key(resource_id):
    return resource_id.replace(':', '~')


def tags_html(tags):
    return '<div class="website-tags">' + ''.join(
        f'<a href="./#{escape("catalog?" + urlencode({"tag": tag}))}">{escape(tag)}</a>' for tag in tags
    ) + '</div>' if tags else ''


def card(entry):
    title, category, cover, added, summary = (escape(entry[field]) for field in ('title', 'category', 'cover', 'added', 'summary'))
    return (f'<article class="card"><a class="card-link" href="resources/{key(entry["id"])}/">'
            f'<div class="cover-wrap"><img class="cover" src="{cover}" alt="" loading="lazy" width="768" height="512">'
            f'<span class="tag">{category}</span></div><div class="card-content"><h3>{title}</h3><p>{summary}</p>'
            f'<div class="card-meta"><time datetime="{added}">{added}</time></div></div></a>'
            f'{tags_html(entry.get("tags", []))}</article>')


def page_path(number):
    return '' if number == 1 else f'page/{number}/'


def pagination(current, last):
    if last <= 1:
        return ''
    def link(number, title):
        path = page_path(number) or './'
        return f'<a href="{path}#recent">{title}</a>'
    numbers = sorted({1, last, current, *range(max(1, current - 1), min(last, current + 1) + 1)})
    items = [link(current - 1, '上一页')] if current > 1 else []
    for i, number in enumerate(numbers):
        if i and number - numbers[i - 1] > 1:
            items.append('<span>…</span>')
        items.append(f'<span aria-current="page">{number}</span>' if number == current else link(number, number))
    if current < last:
        items.append(link(current + 1, '下一页'))
    return '<div class="pagination home-pagination"><nav aria-label="首页分页">' + ''.join(items) + '</nav></div>'


def metadata(title, summary, path, preview):
    robots = '<meta name="robots" content="noindex, nofollow">' if preview else f'<link rel="canonical" href="{ORIGIN}/{path}">'
    return f'<title>{escape(title)}</title><meta name="description" content="{escape(summary)}">{robots}'


def render_pages(site, entries, preview):
    template = (site / 'index.html').read_text(encoding='utf-8')
    ordered = sorted(entries, key=lambda entry: (entry['added'], entry['id']), reverse=True)
    last = max(1, (len(ordered) + PAGE_SIZE - 1) // PAGE_SIZE)
    for number in range(1, last + 1):
        path = page_path(number)
        title = '万物站 · 资源目录' if number == 1 else f'最近收录第 {number} 页 · 万物站'
        start = (number - 1) * PAGE_SIZE
        cards = ''.join(map(card, ordered[start:start + PAGE_SIZE])) or '<p>暂无通过审核标准的资源。</p>'
        html = template.replace('<!-- PAGE_HEAD -->', metadata(title, '万物站影视、游戏、软件与学习资源目录。' if number == 1 else f'万物站最近收录资源，第 {number} 页。', path, preview))
        html = html.replace('<!-- SITE_BASE -->', '<base href="../../">' if number > 1 else '<base href="./">')
        html = html.replace('<!-- STATIC_CARDS -->', cards).replace('<!-- HOME_PAGINATION -->', pagination(number, last))
        html = html.replace('<body>', '<body data-static-site>')
        target = site / path / 'index.html'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding='utf-8')

    sitemap = Element('urlset', xmlns='http://www.sitemaps.org/schemas/sitemap/0.9')
    SubElement(SubElement(sitemap, 'url'), 'loc').text = f'{ORIGIN}/'
    for entry in entries:
        rid = key(entry['id'])
        detail = json.loads((site / 'details' / f'{rid}.json').read_text(encoding='utf-8'))
        path = f'resources/{rid}/'
        render_detail(site / path, entry, detail, path, preview)
        SubElement(SubElement(sitemap, 'url'), 'loc').text = f'{ORIGIN}/{path}'
    if not preview:
        ElementTree(sitemap).write(site / 'sitemap.xml', encoding='utf-8', xml_declaration=True)
        (site / 'robots.txt').write_text(f'User-agent: *\nAllow: /\nSitemap: {ORIGIN}/sitemap.xml\n', encoding='utf-8')


def render_detail(directory, entry, detail, path, preview):
    directory.mkdir(parents=True)
    title, category, cover, added, updated = (escape(entry[field]) for field in ('title', 'category', 'cover', 'added', 'updated'))
    specs = ''.join(f'<li>{escape(item)}</li>' for item in detail.get('specs', []))
    specs = f'<section class="website-specs"><h2>版本与规格（来源标注）</h2><ul>{specs}</ul></section>' if specs else ''
    links = ''.join(f'<a href="{escape(link["url"])}" target="_blank" rel="noopener noreferrer">打开{escape(link["provider"])} ↗</a>' for link in entry['links'])
    head = metadata(f'{entry["title"]} · 万物站', detail['description'], path, preview)
    html = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<base href="../../">{head}<link rel="icon" href="assets/favicon.png"><link rel="stylesheet" href="styles.css"></head>
<body><header class="site-header"><div class="shell header-row"><a class="brand" href="./">万物站</a><nav aria-label="主导航"><a href="./">首页</a><a href="./#catalog">资源目录</a></nav></div></header>
<main class="shell detail-page"><a class="back-link" href="./#catalog">← 返回资源目录</a>
<article class="detail-card"><img class="detail-cover" src="{cover}" alt="{title}封面" width="768" height="512"><div class="detail-content"><span class="detail-category">{category}</span><h1>{title}</h1>
<time datetime="{added}">收录于 {added} · 更新于 {updated}</time><p class="description">{escape(detail['description'])}</p>
{tags_html(entry.get('tags', []))}{specs}<h2>获取资源</h2><div class="resource-links">{links}</div></div></article></main></body></html>'''
    (directory / 'index.html').write_text(html, encoding='utf-8')
