const find = (selector) => document.querySelector(selector);
const pageSize = 12;
const homeCategories = [
  ['全部', '▦', 'blue'], ['影视', '▷', 'violet'], ['软件', '◇', 'sky'],
  ['游戏', '✥', 'peach'], ['学习', '✎', 'green'], ['书籍', '▤', 'rose'],
];
const categories = [...new Set(resources.map(resource => resource.category))].sort((a, b) => a.localeCompare(b, 'zh-CN'));
const months = [...new Set(resources.map(resource => resource.added.slice(0, 7)))].sort().reverse();
const years = [...new Set(months.map(month => month.slice(0, 4)))];
const ordered = [...resources].sort((a, b) => b.added.localeCompare(a.added) || b.id.localeCompare(a.id));
const byId = new Map(resources.map(resource => [resource.id, resource]));
const archive = find('#archive');
const detail = find('#detail');
const category = find('#archive-category');
const year = find('#archive-year');
const month = find('#archive-month');
const sort = find('#archive-sort');
const query = find('#archive-query');
const pageNumber = find('#page-number');
let archiveLocation = '#catalog';
let pageTotal = 1;
let previousRoute;
let activeTag = '';
const staticSite = document.body.hasAttribute('data-static-site');

function resourcePath(id) {
  return staticSite ? `resources/${encodeURIComponent(id.replaceAll(':', '~'))}/` : `#resource=${encodeURIComponent(id)}`;
}

function catalogUrl(filters = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) params.set(key, value);
  }
  return `#catalog${params.size ? `?${params}` : ''}`;
}

function dateLabel(date) {
  return `${date.slice(0, 4)} 年 ${Number(date.slice(5, 7))} 月`;
}

function setOptions(select, label, values, display = value => value) {
  select.replaceChildren(new Option(label, ''), ...values.map(value => new Option(display(value), value)));
}

setOptions(category, '全部分类', categories);
setOptions(year, '全部年份', years, value => `${value} 年`);

function setMonths(selectedYear) {
  setOptions(month, '全部月份', months.filter(value => !selectedYear || value.startsWith(selectedYear)), dateLabel);
}

for (const [name, symbol, color] of homeCategories) {
  const link = document.createElement('a');
  link.className = 'category';
  link.href = catalogUrl({ category: name === '全部' ? '' : name });
  const icon = document.createElement('span');
  icon.className = `category-icon ${color}`;
  icon.setAttribute('aria-hidden', 'true');
  icon.textContent = symbol;
  link.append(icon, name);
  find('#categories').append(link);
}

for (const resource of staticSite ? [] : ordered.filter(resource => resource.cover).slice(0, 12)) {
  const card = find('#card-template').content.cloneNode(true);
  card.querySelector('a').href = `#resource=${encodeURIComponent(resource.id)}`;
  card.querySelector('img').src = resource.cover;
  card.querySelector('.tag').textContent = resource.category;
  card.querySelector('h3').textContent = resource.title;
  card.querySelector('p').textContent = resource.summary;
  const time = card.querySelector('time');
  time.dateTime = resource.added;
  time.textContent = resource.added.replaceAll('-', '.');
  find('#results').append(card);
}

function archiveInputs() {
  return {q: query.value.trim(), category: category.value, year: year.value, month: month.value, tag: activeTag, sort: sort.value === 'old' ? 'old' : ''};
}

function shareLink(url, label) {
  const target = URL.canParse(url) ? new URL(url) : null;
  if (target?.protocol !== 'https:') return null;

  const link = document.createElement('a');
  link.href = target.href;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.textContent = `${label} ↗`;
  link.setAttribute('aria-label', `${label}（在新标签页打开）`);
  return link;
}

function archiveRow(resource) {
  const row = document.createElement('tr');
  const name = row.insertCell();
  const link = document.createElement('a');
  link.href = resourcePath(resource.id);
  link.textContent = resource.title;
  name.append(link);
  row.insertCell().textContent = resource.category;
  const providers = row.insertCell();
  providers.className = 'archive-links';
  for (const {provider, url} of resource.links) {
    const share = shareLink(url, provider);
    if (share) {
      share.textContent = `${provider.replace('网盘', '')} ↗`;
      providers.append(share);
    }
  }
  if (!providers.childElementCount) providers.textContent = '暂无链接';
  const time = document.createElement('time');
  time.dateTime = resource.added;
  time.textContent = resource.added;
  row.insertCell().append(time);
  return row;
}

function renderArchive(params) {
  activeTag = params.get('tag') ?? '';
  const tagLabel = find('#active-tag');
  tagLabel.hidden = !activeTag;
  tagLabel.textContent = activeTag ? `标签：${activeTag}` : '';
  query.value = params.get('q') ?? '';
  category.value = categories.includes(params.get('category')) ? params.get('category') : '';
  year.value = years.includes(params.get('year')) ? params.get('year') : '';
  setMonths(year.value);
  const selectedMonth = params.get('month');
  month.value = [...month.options].some(option => option.value === selectedMonth) ? selectedMonth : '';
  sort.value = params.get('sort') === 'old' ? 'old' : 'new';
  const filters = archiveInputs();
  const terms = filters.q.toLowerCase().split(/\s+/u).filter(Boolean);
  const matched = ordered.filter(resource => {
    const tags = resource.tags ?? [];
    const searchable = [resource.title, resource.originalTitle, resource.category, resource.summary, ...resource.keywords, ...tags].join(' ').toLowerCase();
    return (!filters.category || filters.category === resource.category)
      && (!filters.year || resource.added.startsWith(filters.year))
      && (!filters.month || resource.added.startsWith(filters.month))
      && (!filters.tag || tags.includes(filters.tag))
      && terms.every(term => searchable.includes(term));
  });
  if (filters.sort === 'old') matched.reverse();
  pageTotal = Math.max(1, Math.ceil(matched.length / pageSize));
  const requestedPage = Number(params.get('page'));
  const current = Number.isSafeInteger(requestedPage) ? Math.max(1, Math.min(requestedPage, pageTotal)) : 1;
  const start = (current - 1) * pageSize;
  archiveLocation = catalogUrl({...filters, page: current > 1 ? current : ''});
  find('#result-count').textContent = `共 ${matched.length} 条资源`;
  find('#reset').hidden = !Object.values(filters).some(Boolean);
  find('#empty').hidden = matched.length > 0;
  find('#table-wrap').hidden = matched.length === 0;
  find('#archive-rows').replaceChildren(...matched.slice(start, start + pageSize).map(archiveRow));
  find('#pagination').hidden = pageTotal < 2;
  find('#page-summary').textContent = `第 ${current} / ${pageTotal} 页 · 每页 ${pageSize} 条`;
  pageNumber.max = pageTotal;
  pageNumber.value = '';

  const pages = [...new Set([1, current - 1, current, current + 1, pageTotal])].filter(n => n >= 1 && n <= pageTotal).sort((a, b) => a - b);
  const links = find('#page-links');
  links.replaceChildren();
  const addLink = (label, target, selected = false) => {
    const enabled = target >= 1 && target <= pageTotal;
    const item = document.createElement(enabled && !selected ? 'a' : 'span');
    item.textContent = label;
    if (item.tagName === 'A') item.href = catalogUrl({...filters, page: target > 1 ? target : ''});
    if (selected) item.setAttribute('aria-current', 'page');
    if (!enabled) item.setAttribute('aria-disabled', 'true');
    links.append(item);
  };
  addLink('上一页', current - 1);
  pages.forEach((page, index) => {
    if (index && page - pages[index - 1] > 1) {
      const gap = document.createElement('span');
      gap.className = 'page-gap';
      gap.textContent = '…';
      links.append(gap);
    }
    addLink(String(page), page, page === current);
  });
  addLink('下一页', current + 1);
}

function renderRoute() {
  const hash = location.hash.slice(1);
  const isArchive = hash === 'catalog' || hash.startsWith('catalog?');
  const id = new URLSearchParams(hash).get('resource');
  if (staticSite && id !== null && byId.has(id)) {
    location.replace(new URL(resourcePath(id), document.baseURI));
    return;
  }
  const isHome = !isArchive && id === null;
  find('#home').hidden = !isHome;
  archive.hidden = !isArchive;
  detail.hidden = id === null;
  for (const [selector, active] of [['#home-link', isHome], ['#catalog-link', isArchive]]) {
    if (active) find(selector).setAttribute('aria-current', 'page');
    else find(selector).removeAttribute('aria-current');
  }

  if (isArchive) {
    renderArchive(new URLSearchParams(hash.split('?')[1]));
    document.title = '资源目录 · 万物站';
    if (previousRoute === 'archive') {
      find('#records-title').focus({preventScroll: true});
      find('#records').scrollIntoView();
    } else {
      window.scrollTo(0, 0);
      find('#archive-title').focus({preventScroll: true});
    }
    previousRoute = 'archive';
    return;
  }
  if (isHome) {
    document.title = homeTitle;
    previousRoute = 'home';
    return;
  }
  previousRoute = 'detail';
  const resource = byId.get(id);
  if (!resource) {
    detail.innerHTML = '<a class="back-link" href="#catalog">← 返回资源目录</a><div class="empty"><h1 tabindex="-1">资源不存在</h1></div>';
  } else {
    const article = find('#detail-template').content.cloneNode(true);
    const cover = article.querySelector('img');
    if (resource.cover) cover.src = resource.cover;
    else cover.remove();
    article.querySelector('.detail-card').classList.toggle('without-cover', !resource.cover);
    article.querySelector('.detail-category').textContent = resource.category;
    article.querySelector('h1').textContent = resource.title;
    const time = article.querySelector('time');
    time.dateTime = resource.added;
    time.textContent = `收录于 ${resource.added} · 更新于 ${resource.updated}`;
    const description = article.querySelector('.description');
    description.textContent = resource.description ?? '正在加载简介…';
    const links = article.querySelector('.resource-links');
    for (const { provider, url } of resource.links) {
      const link = shareLink(url, `打开${provider}`);
      if (link) {
        links.append(link);
      } else {
        const label = document.createElement('span');
        label.textContent = `${provider} · 暂无分享链接`;
        links.append(label);
      }
    }
    if (!resource.links.length) links.textContent = '暂无网盘链接';
    detail.replaceChildren(article);
    if (resource.description === undefined) {
      fetch(`details/${encodeURIComponent(id.replaceAll(':', '~'))}.json`)
        .then(response => {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          return response.json();
        })
        .then(data => { description.textContent = data.description; })
        .catch(() => { description.textContent = '简介加载失败，请刷新重试。'; });
    }
  }
  detail.querySelector('.back-link').href = archiveLocation;
  const heading = detail.querySelector('h1');
  document.title = `${heading.textContent} · 万物站`;
  window.scrollTo(0, 0);
  heading.focus({ preventScroll: true });
}

find('#search').addEventListener('submit', event => {
  event.preventDefault();
  location.hash = catalogUrl({q: find('#keyword').value.trim()});
});

find('#archive-filters').addEventListener('submit', event => {
  event.preventDefault();
  location.hash = catalogUrl(archiveInputs());
});
year.addEventListener('change', () => setMonths(year.value));
for (const select of [category, year, month, sort]) {
  select.addEventListener('change', () => { location.hash = catalogUrl(archiveInputs()); });
}
find('#page-jump').addEventListener('submit', event => {
  event.preventDefault();
  const target = pageNumber.valueAsNumber;
  if (Number.isInteger(target) && target >= 1 && target <= pageTotal) {
    location.hash = catalogUrl({...archiveInputs(), page: target > 1 ? target : ''});
  }
});

window.addEventListener('hashchange', renderRoute);
window.addEventListener('pageshow', event => { if (event.persisted) renderRoute(); });
const homeTitle = document.title || '万物站 · 资源目录';
renderRoute();
