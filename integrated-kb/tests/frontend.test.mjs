// Run: node --experimental-vm-modules --test tests/frontend.test.mjs
// Dependency-free DOM contract tests; no server or production data required.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

class Node {
  constructor(tag, attrs = {}) {
    this.tag = tag; this.attrs = {}; this.children = []; this.events = {}; this.style = {};
    this.value = ''; this.checked = false; this.disabled = false;
    Object.entries(attrs).forEach(([key, value]) => {
      if (key.startsWith('on')) this.addEventListener(key.slice(2), value);
      else this.setAttribute(key, value);
    });
  }
  setAttribute(key, value) { this.attrs[key] = String(value); if (key === 'value') this.value = String(value); }
  get tagName() { return this.tag.toUpperCase(); }
  getAttribute(key) { return this.attrs[key] ?? null; }
  set innerHTML(value) {
    this._html = value; this.children = [];
    for (const match of value.matchAll(/<div data-pdf-id="([^"]+)"><\/div>/g)) {
      this.append(new Node('div', { 'data-pdf-id': match[1] }));
    }
  }
  get innerHTML() { return this._html || ''; }
  querySelectorAll(selector) {
    const nodes = this.children.filter(c => c instanceof Node).flatMap(c => all(c));
    if (selector === 'div[data-pdf-id]') return nodes.filter(n => n.tag === 'div' && n.attrs['data-pdf-id']);
    if (selector === 'iframe[src^="/api/pdfs/"]') return nodes.filter(n => n.tag === 'iframe' && n.src?.startsWith('/api/pdfs/'));
    const attribute = selector.match(/^\[([\w-]+)="([^"]+)"\]$/);
    if (attribute) return nodes.filter(n => n.attrs[attribute[1]] === attribute[2]);
    if (/^[a-z][a-z0-9]*$/.test(selector)) return nodes.filter(n => n.tag === selector);
    throw Error(`Unsupported test DOM selector: ${selector}`);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  replaceWith(node) {
    const index = this.parent.children.indexOf(this);
    this.parent.children.splice(index, 1, node); node.parent = this.parent;
  }
  append(...children) {
    for (const child of children.flat()) {
      if (child == null || child === false) continue;
      this.children.push(child);
      if (child instanceof Node) child.parent = this;
    }
  }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  remove() { this.parent.children = this.parent.children.filter(c => c !== this); }
  addEventListener(type, fn) { (this.events[type] ||= []).push(fn); }
  reportValidity() { return true; }
  get textContent() { return this.children.map(c => c instanceof Node ? c.textContent : String(c)).join(''); }
  set textContent(value) { this.replaceChildren(value); }
}
const el = (tag, attrs = {}, ...children) => { const node = new Node(tag, attrs); node.append(...children); return node; };
const all = (node, tag) => [node, ...node.children.filter(c => c instanceof Node).flatMap(c => all(c, tag))].filter(n => !tag || n.tag === tag);
const button = (root, text) => all(root, 'button').find(n => n.textContent === text || n.attrs['aria-label'] === text ||
  text === 'Вопрос вверх' && /^Вопрос \d+ вверх$/.test(n.attrs['aria-label']) ||
  text === 'Вопрос вниз' && /^Вопрос \d+ вниз$/.test(n.attrs['aria-label']) ||
  text === 'Убрать вопрос' && /^Убрать вопрос \d+$/.test(n.attrs['aria-label']));
const form = (root, text) => all(root, 'form').find(n => all(n, 'button').some(b => b.attrs.type === 'submit' && b.textContent === text));
async function fire(node, type, options = {}) {
  assert.ok(node, `missing node for ${type}`);
  for (const fn of node.events[type] || []) await fn({ preventDefault() {}, currentTarget: node, ...options });
}
const uuid = '11111111-2222-4333-8444-555555555555';
const did = '21111111-2222-4333-8444-555555555555';
const cid = '31111111-2222-4333-8444-555555555555';

function deferred() {
  let resolve, reject;
  const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; });
  return { promise, resolve, reject };
}

async function routerHarness(views, loadTree = async () => {}) {
  const source = await readFile(new URL('../static/js/app.js', import.meta.url), 'utf8');
  const routeSource = source.slice(source.indexOf('let isRendering = false;'), source.indexOf("$('#globalSearch').addEventListener"));
  const attached = [];
  const main = { style: {}, innerHTML: '', append(view) { attached.push(view); } };
  const location = { hash: '#/testing' };
  const state = { user: { roles: ['employee'] }, cache: { tree: [], spaces: [] } };
  const context = vm.createContext({ state, location, el, loadTree, renderTree() {},
    destroyVideoPlayers() {}, initializeVideoPlayers() {},
    $: selector => selector === '#main' ? main : { style: {} },
    document: { querySelector: () => ({ style: {} }), querySelectorAll: () => [] } });
  const mod = new vm.SourceTextModule(routeSource, { context, importModuleDynamically: async spec => {
    assert.ok(views[spec], `unexpected view import: ${spec}`);
    const view = new vm.SyntheticModule(Object.keys(views[spec]), function () {
      for (const [name, fn] of Object.entries(views[spec])) this.setExport(name, fn);
    }, { context });
    await view.link(() => {});
    await view.evaluate();
    return view;
  } });
  await mod.link(() => {});
  await mod.evaluate();
  return { render: mod.namespace.render, location, state, attached };
}

test('router coalesces hashchanges during a delayed view and never attaches stale content', async () => {
  const started = deferred(), gate = deferred();
  const h = await routerHarness({
    './views/testing.js': { renderTesting: async () => { started.resolve(); return gate.promise; } },
    './views/profile.js': { renderProfilePage: async () => 'current profile' }
  });
  const pending = h.render();
  await started.promise;
  h.location.hash = '#/competencies'; await h.render();
  h.location.hash = '#/profile'; await h.render();
  gate.resolve('obsolete testing');
  await pending;
  assert.deepEqual(h.attached, ['current profile']);
});

test('router checks current hash after async tree load even before hashchange dispatch', async () => {
  const gate = deferred(), started = deferred();
  const h = await routerHarness({ './views/profile.js': { renderProfilePage: async () => 'profile' } }, async () => {
    started.resolve(); await gate.promise; h.state.cache.tree = []; h.state.cache.spaces = [];
  });
  h.state.cache.tree = null;
  const pending = h.render();
  await started.promise;
  h.location.hash = '#/profile';
  gate.resolve();
  await pending;
  assert.deepEqual(h.attached, ['profile']);
});

test('router retains same-route refresh requests while a view is pending', async () => {
  const gate = deferred(), started = deferred();
  let calls = 0;
  const h = await routerHarness({ './views/testing.js': { renderTesting: async () => {
    if (++calls > 1) return 'refreshed';
    started.resolve(); return gate.promise;
  } } });
  const pending = h.render();
  await started.promise;
  await h.render();
  gate.resolve('obsolete');
  await pending;
  assert.equal(calls, 2);
  assert.deepEqual(h.attached, ['refreshed']);
});

test('a rejected obsolete load does not lose the queued route or surface its stale error', async () => {
  const gate = deferred(), started = deferred();
  const h = await routerHarness({
    './views/testing.js': { renderTesting: async () => { started.resolve(); return gate.promise; } },
    './views/profile.js': { renderProfilePage: async () => 'profile' }
  });
  const pending = h.render();
  await started.promise;
  h.location.hash = '#/profile'; await h.render();
  gate.reject(new Error('obsolete network failure'));
  await pending;
  assert.deepEqual(h.attached, ['profile']);
});

async function harness(respond, { roles = ['employee'], hash = '#/competencies' } = {}) {
  const calls = [], routes = [], alerts = [];
  let renders = 0;
  const location = { hash };
  const modalRoot = el('div');
  const context = vm.createContext({ URLSearchParams, location, alert: text => alerts.push(text), document: {
    getElementById: () => modalRoot, createElement: tag => el(tag) },
    history: { replaceState(_a, _b, hash) { location.hash = hash; } } });
  const state = { user: { id: uuid, roles }, cache: {} };
  const app = new vm.SyntheticModule(['el', 'state', 'api', 'navigate', 'render'], function () {
    this.setExport('el', el); this.setExport('state', state);
    this.setExport('api', async (method, url, body) => { calls.push({ method, url, body }); return respond(method, url, body); });
    this.setExport('navigate', hash => { routes.push(hash); location.hash = hash; });
    this.setExport('render', () => { renders++; });
  }, { context });
  const modules = new Map();
  async function load(name) {
    if (modules.has(name)) return modules.get(name);
    const source = await readFile(new URL(`../static/js/views/${name}`, import.meta.url), 'utf8');
    const mod = new vm.SourceTextModule(source, { context, importModuleDynamically: async spec => {
      if (spec === '../app.js') return app;
      assert.equal(spec, '../highlight.js');
      const highlight = new vm.SyntheticModule(['highlightAllIn'], function () {
        this.setExport('highlightAllIn', () => {});
      }, { context });
      await highlight.link(() => {}); await highlight.evaluate();
      return highlight;
    } });
    modules.set(name, mod);
    await mod.link(spec => spec === '../app.js' ? app : load(spec.replace('./', '')));
    return mod;
  }
  const competencies = await load('competencies.js');
  await competencies.evaluate();
  const page = await load('page.js');
  await page.evaluate();
  return { testing: modules.get('testing.js').namespace, competencies: competencies.namespace,
    page: page.namespace, modalRoot, calls, routes, location, alerts, get renders() { return renders; } };
}

test('responsible import choices join code-less profile projections to the active catalog by identity', async () => {
  const h = await harness(() => []);
  const mapped = [{ competency_id: cid, name: 'Old name', target_level: 2 },
    { competency_id: did, name: 'Inactive competency', target_level: 1 },
    { competency_id: uuid, name: 'Inactive category', target_level: 1 }];
  const catalog = { categories: [{ id: 'active-category' }], competencies: [
    { id: cid, code: 'CURRENT', name: 'Current name', category_id: 'active-category' },
    { id: uuid, code: 'INACTIVE_CATEGORY', name: 'Hidden', category_id: 'inactive-category' },
    { id: 'outside-map', code: 'OUTSIDE', name: 'Not appointed' }
  ] };
  const before = JSON.stringify({ mapped, catalog });
  assert.deepEqual(JSON.parse(JSON.stringify(h.competencies.activeMapCompetencies(mapped, catalog))),
    [{ competency_id: cid, code: 'CURRENT', name: 'Current name', target_level: 2 }]);
  assert.equal(JSON.stringify({ mapped, catalog }), before);
  assert.equal(h.competencies.activeMapCompetencies([], catalog).length, 0);
});

test('responsible defaults to Questions, lazy-loads maps/tests and keeps legacy import and unrelated URL parameters', async () => {
  const h = await harness((method, url) => {
    if (url === '/api/competencies/departments') return [{ id: did, name: 'Отдел', responsible: true }];
    if (url === '/api/competencies/catalog') return { categories: [], competencies: [] };
    if (url.endsWith('/profiles') || url === '/api/testing/tests' || url.includes('/questions?')) return [];
    if (url.includes('/source-pages?')) return { items: [], total: 0 };
    if (url.includes('/imports?')) return [];
    if (url.includes(`/imports/${uuid}?`)) return { id: uuid, filename: 'synthetic.json', total: 0, items: [] };
    throw Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'], hash: `#/competencies?tab=responsible&import=${uuid}&keep=yes` });
  const root = await h.competencies.renderCompetencies();
  assert.match(h.location.hash, /area=questions/);
  assert.match(h.location.hash, /keep=yes/);
  assert.ok(h.calls.some(c => c.url.includes(`/imports/${uuid}?limit=20`)));
  assert.equal(h.calls.some(c => c.url === '/api/testing/tests'), false);
  assert.equal(form(root, 'Создать тест'), undefined);
  assert.equal(form(root, 'Создать проект'), undefined);
  const maps = all(root, 'a').find(n => n.textContent === 'Карты');
  assert.match(maps.attrs.href, /area=maps/);
  await fire(maps, 'click');
  assert.equal(form(root, 'Создать проект'), undefined);
  await fire(all(root, 'a').find(n => n.textContent === 'Новый пустой проект'), 'click');
  assert.ok(form(root, 'Создать проект'));
  assert.equal(form(root, 'Сохранить вопрос'), undefined);
  const tests = all(root, 'a').find(n => n.textContent === 'Тесты');
  await fire(tests, 'click');
  assert.equal(form(root, 'Создать тест'), undefined);
  await fire(button(root, 'Новый тест'), 'click');
  assert.ok(form(root, 'Создать тест'));
  assert.equal(form(root, 'Создать проект'), undefined);
  assert.equal(form(root, 'Сохранить вопрос'), undefined);
  assert.equal(h.calls.some(c => c.method !== 'GET'), false);
  assert.equal(h.routes.length, 0);
});

const mapId = '41111111-2222-4333-8444-555555555555';
const otherMapId = '51111111-2222-4333-8444-555555555555';
const archiveId = '61111111-2222-4333-8444-555555555555';
const mapProfile = (id, name, status = 'draft', extra = {}) =>
  ({ id, name, status, version: 1, is_active: false, competencies: [], ...extra });
const mapCatalog = [{ id: cid, name: 'Альфа', code: 'CHECK-A' }, { id: uuid, name: 'Бета', code: 'CHECK-B' }];
const storedMapCompetency = { competency_id: cid, name: 'Альфа', target_level: 2 };
const mapParam = (h, key) => new URLSearchParams(h.location.hash.split('?')[1]).get(key);
const mapRoot = root => all(root).find(n => n.attrs.class === 'kk-maps-workbench');
const mapLink = (root, label) => all(root, 'a').find(n => n.textContent === label || n.children[0]?.textContent === label);
const mapControl = (root, name) => all(root).find(n => n.attrs.name === name);
const mapWrites = h => h.calls.filter(c => c.method !== 'GET');
const selectMapControl = async (root, name, value) => {
  const control = mapControl(root, name);
  control.value = value;
  await fire(control, name === 'map_catalog_search' || name === 'map_name' ? 'input' : 'change');
};

async function mapsHarness({ profiles = [], selected = null, roles = ['kk_responsible'], tab = 'responsible', respond } = {}) {
  const hash = `#/competencies?tab=${tab}&area=maps&test=${uuid}&task=sample-task&import=sample-import&keep=yes` +
    (selected ? `&map_profile=${selected}` : '');
  const h = await harness((method, url, body) => {
    const result = respond?.(method, url, body);
    if (result !== undefined) return result;
    if (method !== 'GET') throw Error(`Unexpected ${method} ${url}`);
    if (url === '/api/competencies/departments') return [{ id: did, name: 'Учебный отдел', manager_id: uuid, responsible: true }];
    if (url === '/api/competencies/catalog') return { categories: [], competencies: mapCatalog };
    if (url.endsWith('/profiles')) return profiles;
    if (url.endsWith('/active')) return { id: mapId, version: 1 };
    if (url.includes('/source-pages?')) return { items: [], total: 0 };
    if (url.includes('/imports/sample-import?')) return { id: 'sample-import', filename: 'synthetic.json', total: 0, items: [] };
    if (url.startsWith('/api/testing/tests/')) return { id: uuid, title: 'Проверочный тест' };
    if (url.endsWith('/summary') || url.includes('/api/testing/')) return [];
    throw Error(`Unexpected ${method} ${url}`);
  }, { roles, hash });
  return { ...h, root: await h.competencies.renderCompetencies() };
}

test('maps registry uses is_active only, preserves status semantics and selects by UUID instead of name or version', async () => {
  const h = await mapsHarness({ profiles: [
    mapProfile(mapId, 'Действующая', 'draft', { is_active: true, competencies: [storedMapCompetency] }),
    mapProfile(otherMapId, 'Возврат', 'returned', { review_note: 'Уточнить цели' }),
    mapProfile(archiveId, 'Старая', 'archived'),
    mapProfile(uuid, 'Ожидание', 'pending_approval'),
    mapProfile(did, 'Неактивная', 'approved'),
    mapProfile(cid, 'Иной статус', 'unknown')
  ] });
  assert.equal(all(mapRoot(h.root), 'form').length, 0);
  assert.match(mapLink(h.root, 'Действующая').textContent, /Используется сейчас.*Версия 1.*Компетенции: 1/);
  assert.match(mapLink(h.root, 'Возврат').textContent, /Возвращена.*Уточнить цели/);
  assert.match(mapLink(h.root, 'Ожидание').textContent, /На утверждении/);
  assert.match(mapLink(h.root, 'Неактивная').textContent, /не используется/);
  assert.match(mapLink(h.root, 'Иной статус').textContent, /Неизвестный статус/);
  assert.equal(mapLink(h.root, 'Старая'), undefined);
  let prevented = false;
  await fire(mapLink(h.root, 'Возврат'), 'click', { ctrlKey: true, preventDefault: () => { prevented = true; } });
  assert.equal(prevented, false);
  assert.equal(mapParam(h, 'map_profile'), null);
  await fire(mapLink(h.root, 'Действующая'), 'click');
  assert.equal(mapParam(h, 'map_profile'), mapId);
  assert.match(mapRoot(h.root).textContent, /Только чтение.*АльфаЦелевой уровень 2/);
  assert.equal(all(mapRoot(h.root), 'form').length, 0);
  await fire(mapLink(h.root, 'Возврат'), 'click');
  assert.equal(mapParam(h, 'map_profile'), otherMapId);
  assert.equal(all(mapRoot(h.root), 'form').length, 1);
  await fire(mapLink(h.root, 'Ожидание'), 'click');
  assert.equal(mapParam(h, 'map_profile'), uuid);
  assert.equal(all(mapRoot(h.root), 'form').length, 0);
  assert.deepEqual(['test', 'task', 'import', 'keep'].map(key => mapParam(h, key)), [uuid, 'sample-task', 'sample-import', 'yes']);
  assert.equal(mapWrites(h).length, 0);
});

test('maps opens an archived UUID on reload, toggles the archive without editing and reports unknown IDs only as absent from loaded results', async () => {
  const archived = mapProfile(archiveId, 'Старая', 'archived');
  const h = await mapsHarness({ profiles: [archived], selected: archiveId });
  assert.equal(mapParam(h, 'map_profile'), archiveId);
  assert.equal(button(h.root, 'Архив (1)').attrs['aria-expanded'], 'true');
  assert.equal(all(mapRoot(h.root), 'form').length, 0);
  await fire(button(h.root, 'Архив (1)'), 'click');
  assert.equal(mapParam(h, 'map_archive'), null);
  assert.equal(mapRoot(h.root).hasUnsavedChanges(), false);
  await fire(mapLink(h.root, 'К списку карт'), 'click');
  assert.equal(mapParam(h, 'map_profile'), null);
  assert.ok(mapLink(h.root, 'Старая'));
  const missing = await mapsHarness({ selected: otherMapId,
    profiles: Array.from({ length: 100 }, (_, i) => mapProfile(`sample-${i}`, `Снимок ${i}`, 'archived')) });
  assert.equal(mapParam(missing, 'map_profile'), otherMapId);
  assert.match(mapRoot(missing.root).textContent, /действующая карта не видна.*до 100 карт.*Карта не найдена в списке/);
  assert.doesNotMatch(mapRoot(missing.root).textContent, /нет действующей карты/);
  assert.equal(mapWrites(missing).length + mapWrites(h).length, 0);
});

test('map search matches catalog name/code without dirty navigation, preserves selected values and saves a changed target locally', async () => {
  let profiles = [mapProfile(mapId, 'Проект', 'draft', { competencies: [storedMapCompetency] })];
  const h = await mapsHarness({ selected: mapId, respond(method, url, body) {
    if (method === 'GET' && url.endsWith('/profiles')) return profiles;
    if (method === 'PUT') {
      profiles = [mapProfile(mapId, 'Проект', 'draft', { competencies: [{ ...storedMapCompetency, target_level: body.target_level }] })];
      return { ok: true };
    }
  } });
  const root = mapRoot(h.root), editor = form(root, 'Сохранить компетенцию');
  await selectMapControl(root, 'map_catalog_search', 'альф');
  assert.deepEqual(all(mapControl(root, 'competency_id'), 'option').map(n => n.attrs.value), ['', cid]);
  assert.equal(root.hasUnsavedChanges(), false);
  await selectMapControl(root, 'competency_id', cid);
  assert.equal(mapControl(root, 'target_level').value, '2');
  assert.equal(root.hasUnsavedChanges(), false);
  await selectMapControl(root, 'target_level', '0');
  assert.equal(button(root, 'Отправить на утверждение').disabled, true);
  await selectMapControl(root, 'map_catalog_search', 'check-b');
  assert.deepEqual(all(mapControl(root, 'competency_id'), 'option').map(n => n.attrs.value), ['', cid, uuid]);
  assert.equal(mapControl(root, 'competency_id').value, cid);
  assert.equal(mapControl(root, 'target_level').value, '0');
  assert.equal(root.hasUnsavedChanges(), true);
  await fire(editor, 'submit');
  assert.equal(mapWrites(h).length, 1);
  assert.equal(mapWrites(h)[0].url, `/api/competencies/profiles/${mapId}/competencies`);
  assert.equal(mapWrites(h)[0].body.target_level, 0);
  assert.equal(form(root, 'Сохранить компетенцию'), editor);
  assert.equal(mapControl(root, 'map_catalog_search').value, 'check-b');
  assert.match(root.textContent, /Целевой уровень 0/);
  assert.equal(root.hasUnsavedChanges(), false);
  assert.equal(button(root, 'Отправить на утверждение').disabled, false);
});

test('changing the catalog selection guards a dirty target, restoring the actual UUID and level on cancel', async () => {
  const stored = [storedMapCompetency, { competency_id: uuid, name: 'Бета', target_level: 1 }];
  let profiles = [mapProfile(mapId, 'Проект', 'draft', { competencies: stored })];
  const h = await mapsHarness({ selected: mapId, respond(method, url, body) {
    if (method === 'GET' && url.endsWith('/profiles')) return profiles;
    if (method === 'PUT') {
      profiles = [mapProfile(mapId, 'Проект', 'draft', { competencies: stored.map(c =>
        c.competency_id === body.competency_id ? { ...c, target_level: body.target_level } : c) })];
      return { ok: true };
    }
  } });
  const root = mapRoot(h.root), choice = mapControl(root, 'competency_id'), level = mapControl(root, 'target_level');
  await selectMapControl(root, 'map_catalog_search', 'альфа');
  assert.equal(root.hasUnsavedChanges(), false);
  await selectMapControl(root, 'competency_id', cid);
  await selectMapControl(root, 'target_level', '3');
  await selectMapControl(root, 'map_catalog_search', 'check-b');
  assert.equal(choice.value, cid);
  assert.equal(level.value, '3');
  await selectMapControl(root, 'competency_id', uuid);
  const stale = button(root, 'Сбросить правки и продолжить');
  assert.ok(stale);
  assert.equal(choice.value, cid);
  assert.equal(level.value, '3');
  await fire(button(root, 'Остаться'), 'click');
  await fire(stale, 'click');
  assert.equal(choice.value, cid);
  assert.equal(level.value, '3');
  assert.equal(root.hasUnsavedChanges(), true);
  await selectMapControl(root, 'competency_id', uuid);
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(choice.value, uuid);
  assert.equal(level.value, '1');
  assert.equal(root.hasUnsavedChanges(), false);
  await selectMapControl(root, 'map_catalog_search', 'альфа');
  await selectMapControl(root, 'competency_id', cid);
  assert.equal(level.value, '2');
  assert.equal(mapWrites(h).length, 0);
  await selectMapControl(root, 'target_level', '0');
  await fire(form(root, 'Сохранить компетенцию'), 'submit');
  assert.deepEqual(JSON.parse(JSON.stringify(mapWrites(h)[0].body)), { competency_id: cid, target_level: 0 });
});

test('a detached section-load retry cannot issue GET or remount a dirty map editor after successful retry', async () => {
  let reads = 0;
  const h = await mapsHarness({ selected: mapId, respond(method, url) {
    if (method === 'GET' && url.endsWith('/profiles')) {
      if (++reads === 1) throw Error('offline');
      return [mapProfile(mapId, 'Проект')];
    }
  } });
  const staleRetry = button(h.root, 'Повторить загрузку');
  await fire(staleRetry, 'click');
  const root = mapRoot(h.root);
  const editor = form(root, 'Сохранить компетенцию');
  await selectMapControl(root, 'competency_id', cid);
  await selectMapControl(root, 'target_level', '3');
  assert.equal(root.hasUnsavedChanges(), true);
  const calls = h.calls.length;
  await fire(staleRetry, 'click');
  assert.equal(h.calls.length, calls);
  assert.equal(mapRoot(h.root), root);
  assert.equal(form(root, 'Сохранить компетенцию'), editor);
  assert.equal(mapControl(root, 'target_level').value, '3');
  assert.equal(mapParam(h, 'map_profile'), mapId);
});

test('local map confirmations cannot outlive newer choices, edits, a synchronous write lock or the actual save', async () => {
  const gate = deferred();
  let profiles = [mapProfile(mapId, 'Первый'), mapProfile(otherMapId, 'Второй')];
  const h = await mapsHarness({ selected: mapId, respond(method, url) {
    if (method === 'PUT') return gate.promise;
    if (url.endsWith('/profiles')) return profiles;
  } });
  const maps = mapRoot(h.root);
  await selectMapControl(maps, 'competency_id', cid);
  await fire(mapLink(h.root, 'Второй'), 'click');
  const staleMap = button(h.root, 'Сбросить правки и продолжить');
  await fire(mapLink(h.root, 'Вопросы'), 'click');
  const staleArea = button(h.root, 'Сбросить правки и продолжить');
  assert.notEqual(staleMap, staleArea);
  await fire(staleMap, 'click');
  assert.equal(button(h.root, 'Сбросить правки и продолжить'), staleArea);
  await fire(button(h.root, 'Мои компетенции'), 'click');
  const staleRole = button(h.root, 'Сбросить правки и продолжить');
  const editor = form(maps, 'Сохранить компетенцию'), pending = fire(editor, 'submit');
  assert.equal(maps.hasPendingMutation(), true);
  await fire(editor, 'submit');
  await fire(mapLink(h.root, 'Новый пустой проект'), 'click');
  await fire(staleArea, 'click');
  await fire(staleRole, 'click');
  assert.equal(mapWrites(h).length, 1);
  assert.equal(mapParam(h, 'map_profile'), mapId);
  profiles = [mapProfile(mapId, 'Первый', 'draft', { competencies: [{ ...storedMapCompetency, target_level: 1 }] }), profiles[1]];
  gate.resolve({ ok: true });
  await pending;
  assert.equal(maps.hasUnsavedChanges(), false);
  await fire(staleMap, 'click');
  await fire(staleArea, 'click');
  await fire(staleRole, 'click');
  assert.equal(mapParam(h, 'map_profile'), mapId);
  assert.equal(mapParam(h, 'area'), 'maps');
  assert.equal(mapParam(h, 'tab'), 'responsible');
  await selectMapControl(maps, 'target_level', '3');
  await fire(mapLink(h.root, 'Второй'), 'click');
  assert.equal(mapParam(h, 'map_profile'), mapId);
  await fire(button(h.root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(mapParam(h, 'map_profile'), otherMapId);
  await fire(editor, 'submit');
  assert.equal(mapWrites(h).length, 1);
});

test('dirty create form is guarded across areas and roles, and the newest confirmation disposes the old maps controller', async () => {
  const h = await mapsHarness({ selected: 'new', roles: ['manager', 'kk_responsible'] });
  const maps = mapRoot(h.root);
  await selectMapControl(maps, 'map_name', 'Учебный проект');
  await fire(mapLink(h.root, 'Вопросы'), 'click');
  const old = button(h.root, 'Сбросить правки и продолжить');
  assert.equal(mapParam(h, 'area'), 'maps');
  await fire(button(h.root, 'Руководитель'), 'click');
  assert.equal(mapParam(h, 'tab'), 'responsible');
  await fire(old, 'click');
  assert.equal(mapParam(h, 'area'), 'maps');
  assert.equal(mapControl(maps, 'map_name').value, 'Учебный проект');
  await fire(button(h.root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(mapParam(h, 'tab'), 'manager');
  assert.equal(mapRoot(h.root), undefined);
  await fire(old, 'click');
  assert.equal(mapParam(h, 'tab'), 'manager');
  assert.equal(mapWrites(h).length, 0);
});

test('map creation acknowledges the UUID even when GET fails; retry never recreates and preserves draft fields', async () => {
  let reads = 0;
  const h = await mapsHarness({ respond(method, url) {
    if (method === 'GET' && url.endsWith('/profiles')) {
      if (++reads === 1) return [];
      if (reads === 2) throw Error('offline');
      return [mapProfile(mapId, 'Новый проект')];
    }
    if (method === 'POST' && url.endsWith('/profiles')) return { id: mapId, version: 1 };
  } });
  const maps = mapRoot(h.root);
  await fire(mapLink(h.root, 'Новый пустой проект'), 'click');
  assert.equal(mapParam(h, 'map_profile'), 'new');
  await selectMapControl(maps, 'map_name', 'Новый проект');
  assert.equal(maps.hasUnsavedChanges(), true);
  const create = form(maps, 'Создать проект');
  await fire(create, 'submit');
  assert.equal(mapParam(h, 'map_profile'), mapId);
  assert.match(maps.textContent, /Сохранено, список не обновился/);
  assert.equal(form(maps, 'Создать проект'), undefined);
  await fire(create, 'submit');
  await selectMapControl(maps, 'competency_id', cid);
  await selectMapControl(maps, 'target_level', '3');
  await fire(button(maps, 'Обновить список'), 'click');
  assert.equal(mapControl(maps, 'target_level').value, '3');
  assert.equal(maps.hasUnsavedChanges(), true);
  assert.equal(mapParam(h, 'map_profile'), mapId);
  assert.equal(reads, 3);
  assert.equal(mapWrites(h).length, 1);
});

test('an acknowledged new profile stays selected even when version 1 falls outside the capped GET', async () => {
  const profiles = Array.from({ length: 100 }, (_, i) =>
    mapProfile(`sample-${i}`, `Другие карты ${i}`, 'archived', { version: i + 2 }));
  const h = await mapsHarness({ selected: 'new', profiles, respond(method) {
    if (method === 'POST') return { id: mapId, version: 1 };
  } });
  await selectMapControl(h.root, 'map_name', 'Новая карта');
  await fire(form(h.root, 'Создать проект'), 'submit');
  assert.equal(mapParam(h, 'map_profile'), mapId);
  assert.ok(mapLink(h.root, 'Новая карта'));
  assert.ok(form(h.root, 'Сохранить компетенцию'));
  assert.match(mapRoot(h.root).textContent, /действующая карта не видна/);
  assert.equal(mapWrites(h).length, 1);
});

test('empty map cannot submit, successful PUT survives failed GET and successful submission stays read-only without list refresh', async () => {
  let reads = 0;
  const h = await mapsHarness({ selected: mapId, respond(method, url) {
    if (method === 'GET' && url.endsWith('/profiles')) {
      if (++reads === 1) return [mapProfile(mapId, 'Проект')];
      if (reads < 4) throw Error('offline');
      return [mapProfile(mapId, 'Проект', 'pending_approval', { competencies: [storedMapCompetency] })];
    }
    if (method === 'PUT' || (method === 'POST' && url.endsWith('/submit'))) return { ok: true };
  } });
  const maps = mapRoot(h.root), send = button(maps, 'Отправить на утверждение');
  assert.equal(send.disabled, true);
  await fire(send, 'click');
  assert.equal(mapWrites(h).length, 0);
  await selectMapControl(maps, 'competency_id', cid);
  await selectMapControl(maps, 'target_level', '2');
  await fire(form(maps, 'Сохранить компетенцию'), 'submit');
  assert.match(maps.textContent, /Целевой уровень 2/);
  assert.equal(maps.hasUnsavedChanges(), false);
  assert.equal(send.disabled, false);
  await fire(send, 'click');
  assert.match(maps.textContent, /Карта отправлена на утверждение.*Сохранено, список не обновился/);
  assert.equal(all(maps, 'form').length, 0);
  await fire(send, 'click');
  await fire(button(maps, 'Обновить список'), 'click');
  assert.equal(all(maps, 'form').length, 0);
  assert.equal(mapParam(h, 'map_profile'), mapId);
  assert.deepEqual(mapWrites(h).map(x => x.method), ['PUT', 'POST']);
});

test('409 and 428 lock map writes until explicit GET while preserving the unsaved target and not replaying the mutation', async () => {
  for (const status of [409, 428]) {
    const h = await mapsHarness({ selected: mapId, profiles: [mapProfile(mapId, 'Проект')], respond(method) {
      if (method === 'PUT') throw Object.assign(Error('conflict'), { status });
    } });
    const maps = mapRoot(h.root), editor = form(maps, 'Сохранить компетенцию');
    await selectMapControl(maps, 'competency_id', cid);
    await selectMapControl(maps, 'target_level', '3');
    await fire(editor, 'submit');
    await fire(editor, 'submit');
    assert.equal(button(maps, 'Сохранить компетенцию').disabled, true);
    assert.equal(mapWrites(h).length, 1);
    await fire(button(maps, 'Обновить список'), 'click');
    assert.equal(mapWrites(h).length, 1);
    assert.equal(button(maps, 'Сохранить компетенцию').disabled, false);
    assert.equal(mapControl(maps, 'target_level').value, '3');
    assert.equal(maps.hasUnsavedChanges(), true);
  }
});

test('a detached maps controller cannot apply a delayed mutation, issue its follow-up GET or change the URL', async () => {
  const gate = deferred();
  const h = await mapsHarness({ selected: 'new', respond: method => method === 'POST' ? gate.promise : undefined });
  const maps = mapRoot(h.root);
  maps.isConnected = true;
  await selectMapControl(maps, 'map_name', 'Проект');
  const pending = fire(form(maps, 'Создать проект'), 'submit');
  const calls = h.calls.length, text = maps.textContent;
  maps.isConnected = false;
  h.location.hash = '#/profile';
  gate.resolve({ id: mapId, version: 1 });
  await pending;
  assert.equal(h.calls.length, calls);
  assert.equal(h.location.hash, '#/profile');
  assert.equal(maps.textContent, text);
});

test('manager retains the existing map review card and manager-only active snapshot, without the responsible workbench', async () => {
  const h = await mapsHarness({ tab: 'manager', roles: ['manager', 'kk_responsible'],
    profiles: [mapProfile(otherMapId, 'Проект', 'pending_approval')] });
  assert.equal(mapRoot(h.root), undefined);
  assert.ok(form(h.root, 'Утвердить карту'));
  assert.ok(form(h.root, 'Вернуть на доработку'));
  assert.equal(form(h.root, 'Сохранить компетенцию'), undefined);
  assert.ok(h.calls.some(c => c.url.endsWith('/active')));
  assert.equal(mapWrites(h).length, 0);
});

test('scoped unload guard ignores detached/clean roots and unregisters when the module is removed', async () => {
  const source = await readFile(new URL('../static/js/views/testing.js', import.meta.url), 'utf8');
  const code = source.slice(source.indexOf('export function guardResponsibleUnload'), source.indexOf('export function actionForm'));
  const listeners = new Map();
  let callback, disconnected = 0, dirty = false, prevented = 0;
  const context = vm.createContext({
    window: {
      addEventListener(name, fn) { listeners.set(name, fn); },
      removeEventListener(name, fn) { assert.equal(listeners.get(name), fn); listeners.delete(name); }
    },
    document: { body: {} },
    MutationObserver: class {
      constructor(fn) { callback = fn; }
      observe() {}
      disconnect() { disconnected++; }
    }
  });
  const mod = new vm.SourceTextModule(code, { context });
  await mod.link(() => {}); await mod.evaluate();
  const root = { isConnected: false, hasUnsavedChanges: () => dirty };
  mod.namespace.guardResponsibleUnload(root);
  const warn = listeners.get('beforeunload');
  const event = { preventDefault() { prevented++; } };
  dirty = true; warn(event); assert.equal(prevented, 0);
  root.isConnected = true; callback(); warn(event); assert.equal(prevented, 1);
  dirty = false; warn(event); assert.equal(prevented, 1);
  root.isConnected = false; callback();
  assert.equal(listeners.size, 0); assert.equal(disconnected, 1);
});

test('pending responsible generation blocks area and role transitions without a discard bypass or second POST, then unlocks', async () => {
  const gate = deferred();
  const h = await harness((method, url) => {
    if (url === '/api/competencies/departments') return [{ id: did, name: 'Отдел', responsible: true }];
    if (url === '/api/competencies/catalog') return { categories: [], competencies: [] };
    if (url.endsWith('/profiles') || url === '/api/testing/tests' || url.includes('/questions?') || url.includes('/imports?')) return [];
    if (url.includes('/source-pages?')) return { total: 1, items: [{ id: cid, current_revision_id: did,
      title: 'Синтетическая статья', space_name: 'Отдел', competency_id: cid, competency_name: 'Навык' }] };
    if (url === '/api/testing/imports/generate') return gate.promise;
    if (url.includes(`/imports/${uuid}?`)) return { id: uuid, filename: 'synthetic.json', total: 0, items: [] };
    if (url === '/api/competencies/mine' || url === '/api/testing/results') return [];
    throw Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible', 'employee'], hash: '#/competencies?tab=responsible&keep=yes' });
  const root = await h.competencies.renderCompetencies();
  await fire(button(root, 'Синтетическая статья — Навык · Отдел'), 'click');
  const pending = fire(button(root, 'Сгенерировать'), 'click');
  while (!h.calls.some(c => c.method === 'POST')) await Promise.resolve();
  assert.equal(root.hasPendingMutation(), true);
  const hash = h.location.hash, count = h.calls.length;
  await fire(all(root, 'a').find(n => n.textContent === 'Тесты'), 'click');
  const employee = all(root, 'button').find(n => n.attrs.role === 'tab' && n.textContent === 'Мои компетенции');
  await fire(employee, 'click');
  assert.equal(h.location.hash, hash);
  assert.equal(h.calls.length, count);
  assert.match(root.textContent, /Дождитесь завершения текущего запроса/);
  assert.equal(button(root, 'Сбросить правки и продолжить'), undefined);
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  gate.resolve({ id: uuid, total: 0 }); await pending;
  assert.equal(root.hasPendingMutation(), false);
  await fire(all(root, 'a').find(n => n.textContent === 'Тесты'), 'click');
  assert.match(h.location.hash, /area=tests/);
  await fire(employee, 'click');
  assert.match(h.location.hash, /tab=employee/);
  assert.match(h.location.hash, /keep=yes/);
});

test('responsible lifecycle permits initial loading but retires detached controllers and disconnects their observer', async () => {
  const source = await readFile(new URL('../static/js/views/testing.js', import.meta.url), 'utf8');
  const code = source.slice(source.indexOf('export function responsibleLifecycle'), source.indexOf('export function pendingResponsibleChildren'));
  let callback, disconnected = 0;
  const context = vm.createContext({ document: { body: {} }, MutationObserver: class {
    constructor(fn) { callback = fn; }
    observe() {}
    disconnect() { disconnected++; }
  } });
  const mod = new vm.SourceTextModule(code, { context }); await mod.link(() => {}); await mod.evaluate();
  const root = { isConnected: false };
  const active = mod.namespace.responsibleLifecycle(root);
  assert.equal(active(), true);
  callback(); assert.equal(disconnected, 0);
  root.isConnected = true; callback();
  root.isConnected = false;
  assert.equal(active(), false);
  callback(); assert.equal(disconnected, 1);
  root.isConnected = true;
  assert.equal(active(), false, 'a retired controller cannot be resurrected');
});

test('named result cards group competencies, never show identifier fallbacks, start keeps attempt route', async () => {
  const h = await harness(() => ({ id: cid }));
  const rows = [
    { assignment_id: uuid, test_title: 'Вводный тест', status: 'completed', competency_id: cid, competency_name: 'Коммуникация', level: 2, correct_count: 2, total_count: 2 },
    { assignment_id: uuid, test_title: 'Вводный тест', status: 'completed', competency_id: did, competency_name: 'Аналитика', level: 1, correct_count: 1, total_count: 2 }
  ];
  const cards = h.testing.resultCards(rows, true);
  assert.equal(all(cards, 'section').length, 1);
  assert.match(cards.textContent, /Вводный тест.*Коммуникация.*Аналитика/);
  assert.ok(!cards.textContent.includes(uuid));
  assert.ok(!cards.textContent.includes(cid));
  const assigned = h.testing.resultCards([{ assignment_id: uuid, status: 'assigned' }], true);
  await fire(form(assigned, 'Начать тест'), 'submit');
  assert.deepEqual(h.routes, [`#/testing?attempt=${cid}`]);
  const progress = h.testing.resultCards([{ assignment_id: uuid, status: 'in_progress', attempt_id: cid }], true);
  assert.equal(all(progress, 'a')[0].attrs.href, `#/testing?attempt=${cid}`);
});

test('API transport preserves structured conflicts and legacy error messages', async () => {
  const source = await readFile(new URL('../static/js/app.js', import.meta.url), 'utf8');
  const apiSource = source.slice(source.indexOf('export async function api('), source.indexOf('export async function loadTree('));
  for (const payload of [{ error: 'stale' }, { error: 'No competencies currently available',
    code: 'assessment_unavailable', details: { competencies: [] } }]) {
    const context = vm.createContext({ state: {}, fetch: async () => ({ ok: false, status: 409, json: async () => payload }) });
    const mod = new vm.SourceTextModule(apiSource, { context });
    await mod.link(() => {}); await mod.evaluate();
    await assert.rejects(mod.namespace.api('POST', '/api/testing/assignments/start', {}), error => {
      assert.equal(error.status, 409); assert.equal(error.message, payload.error);
      assert.equal(error.code, payload.code); assert.equal(error.details, payload.details);
      return true;
    });
  }
});

test('unavailable start explains named cooldown dates and busy attempts without stale-state messaging', async () => {
  for (const reason of ['cooldown_30d', 'reserved_active']) {
    const h = await harness(() => { throw Object.assign(new Error('No competencies currently available'), {
      status: 409, code: 'assessment_unavailable', details: { competencies: [
        { competency_id: cid, competency_name: '<Аналитика>', reason,
          available_at: reason === 'cooldown_30d' ? '2090-01-01T12:00:00+00:00' : null },
        { competency_id: did, competency_name: 'Общение', reason, available_at: null }
      ] }
    }); });
    const root = h.testing.resultCards([{ assignment_id: uuid, status: 'assigned' }], true);
    await fire(form(root, 'Начать тест'), 'submit');
    const message = all(root, 'p').find(n => n.attrs.role === 'status').textContent;
    assert.match(message, /Начать тест пока нельзя.*<Аналитика>.*Общение/);
    assert.doesNotMatch(message, /Данные изменились|Не указан|Invalid Date/);
    assert.ok(!root.textContent.includes(cid));
    assert.equal(all(root).some(n => n.attrs.html), false);
    assert.deepEqual(h.routes, []);
    assert.equal(button(root, 'Начать тест').disabled, false);
    if (reason === 'cooldown_30d') {
      assert.match(root.textContent, /период ожидания 30 дней.*доступна с/);
      assert.ok(root.textContent.includes(h.testing.dateLabel('2090-01-01T12:00:00+00:00')));
    } else {
      assert.match(root.textContent, /другая незавершённая попытка.*Завершите её/);
      assert.doesNotMatch(root.textContent, /доступна с|30 дней|2090/);
    }
  }
});

test('attempt shows named exclusions, warns about omissions and submits selected option IDs only', async () => {
  const h = await harness((method) => method === 'GET' ? {
    status: 'in_progress', test_title: 'Проверка навыков',
    competencies: [{ competency_id: cid, competency_name: 'Аналитика', state: 'included' },
      { competency_id: did, competency_name: 'Общение', state: 'excluded', exclusion_reason: 'reserved_active' }],
    questions: [{ id: uuid, type: 'single', body: 'Выберите ответ', options: [{ id: cid, body: 'Ответ А' }, { id: did, body: 'Ответ Б' }] }]
  } : { results: [] }, { hash: `#/testing?attempt=${uuid}` });
  const root = await h.testing.renderTesting();
  assert.match(root.textContent, /Проверка навыков.*Аналитика.*Общение.*незавершённая попытка/);
  assert.ok(!root.textContent.includes(uuid));
  const submit = form(root, 'Отправить ответы');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  assert.match(root.textContent, /Вопросы без ответа считаются неверными.*Повторная отправка невозможна/);
  all(submit, 'input')[0].checked = true;
  await fire(submit, 'submit');
  assert.equal(JSON.stringify(h.calls.at(-1).body), JSON.stringify({ answers: { [uuid]: [cid] } }));
  assert.deepEqual(h.routes, ['#/testing']);
});

test('manager assignments use named member/published test selects and timezone deadline', async () => {
  const h = await harness((_method, url) => url.endsWith('/members') ? [{ id: uuid, display_name: 'Анна Иванова', login: 'anna' }] :
    url.endsWith('/tests') ? [{ id: cid, title: 'Аналитика', version: 1, latest_published_version: 1, status: 'published', assignable: true },
      { id: did, title: 'Черновой тест', status: 'draft', assignable: false }] : [], { roles: ['manager'] });
  const root = await h.testing.renderManagerTesting({ id: did }, async () => {});
  assert.match(root.textContent, /Анна Иванова/);
  assert.ok(!root.textContent.includes('Черновой тест'));
  assert.ok(!root.textContent.includes(uuid));
  const assign = form(root, 'Назначить');
  const selects = all(assign, 'select');
  selects[0].value = uuid; selects[1].value = cid;
  assert.equal(all(assign, 'input')[0].attrs.required, '');
  for (const invalid of ['', 'bad', '2000-01-01T12:00']) {
    all(assign, 'input')[0].value = invalid;
    await fire(assign, 'submit');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
    assert.match(root.textContent, /Укажите срок/);
  }
  all(assign, 'input')[0].value = '2099-01-01T12:00';
  await fire(assign, 'submit');
  const payload = h.calls.at(-1).body;
  assert.equal(payload.user_id, uuid); assert.equal(payload.test_id, cid);
  assert.match(payload.due_at, /Z$/);
  assert.equal(payload.due_at, new Date('2099-01-01T12:00').toISOString());
});

test('all-unanswered attempt is sent only by explicit submit', async () => {
  const h = await harness(method => method === 'GET' ? { status: 'in_progress', competencies: [],
    questions: [{ id: uuid, type: 'single', body: 'Question', options: [{ id: cid, body: 'Answer' }] }] } : {},
    { hash: `#/testing?attempt=${uuid}` });
  const root = await h.testing.renderTesting();
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  await fire(form(root, 'Отправить ответы'), 'submit');
  assert.equal(JSON.stringify(h.calls.at(-1).body), JSON.stringify({ answers: { [uuid]: [] } }));
  assert.deepEqual(h.routes, ['#/testing']);
});

test('legacy manager assignment without due hides start but in-progress can continue', async () => {
  const h = await harness(() => { throw new Error('No automatic requests'); });
  const root = h.testing.resultCards([{ assignment_id: uuid, status: 'assigned', assignment_type: 'manager_assigned', due_at: null }], true);
  assert.equal(button(root, 'Начать тест'), undefined);
  assert.match(root.textContent, /Срок назначения не указан.*Обратитесь к руководителю/);
  const progress = h.testing.resultCards([{ assignment_id: uuid, status: 'in_progress', assignment_type: 'manager_assigned', due_at: null, attempt_id: cid }], true);
  assert.equal(all(progress, 'a')[0].attrs.href, `#/testing?attempt=${cid}`);
  assert.equal(h.calls.length, 0);
});

test('due_missing conflict has an understandable message without automatic retry', async () => {
  const h = await harness(() => { throw Object.assign(new Error('Assignment deadline missing; contact your manager'), { status: 409, code: 'due_missing' }); });
  const root = h.testing.resultCards([{ assignment_id: uuid, status: 'assigned', assignment_type: 'manager_assigned', due_at: '2090-01-01T00:00:00Z' }], true);
  await fire(form(root, 'Начать тест'), 'submit');
  assert.match(root.textContent, /Срок назначения не указан.*Обратитесь к руководителю/);
  assert.doesNotMatch(root.textContent, /Данные изменились/);
  assert.equal(h.calls.length, 1);
});

test('wiki history requires an additive allowed role and restore requires server write ACL', async () => {
  for (const roles of [['employee'], ['employee', 'kk_responsible'], ...['admin', 'moderator', 'manager', 'eol', 'EOL', 'god'].map(role => ['employee', 'kk_responsible', role])]) {
    for (const canEdit of [false, true]) {
      const h = await harness((_method, url) => url.endsWith('/history') ? [{ id: cid, version: 1, created_at: '2026-01-01T00:00:00Z' }] :
        { id: uuid, created_by: uuid, title: 'Wiki', status: 'published', can_edit: canEdit, content: 'Text' }, { roles });
      const root = await h.page.renderPage(uuid);
      const history = button(root, '🕘 История');
      const allowed = roles.length === 3;
      assert.equal(Boolean(history), allowed);
      assert.equal(h.calls.length, 1);
      if (allowed) {
        await fire(history, 'click');
        assert.equal(Boolean(button(h.modalRoot, 'Восстановить')), canEdit);
      }
      assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
    }
  }
});

test('wiki page and revision history display their own competency snapshots, restore copies on server without client override', async () => {
  const h = await harness((method, url) => url.endsWith('/history') ? [
    { id: 'old-revision', version: 1, created_at: '2026-01-01', competency_id: cid,
      competency: { id: cid, code: 'K1', name: 'Прежнее название' } },
    { id: 'empty-revision', version: 2, created_at: '2026-01-02', competency_id: null, competency: null }
  ] : method === 'GET' ? { id: uuid, title: 'Статья', content: 'Text', status: 'published', can_edit: true,
    competency_id: cid, competency: { id: cid, code: 'K1', name: 'Снимок текущей версии' } } : {}, { roles: ['moderator'] });
  const root = await h.page.renderPage(uuid);
  assert.match(root.textContent, /Основная компетенция: K1 — Снимок текущей версии/);
  assert.doesNotMatch(root.textContent, new RegExp(cid));
  await fire(button(root, '🕘 История'), 'click');
  assert.match(h.modalRoot.textContent, /Основная компетенция.*K1 — Прежнее название.*Не выбрана/);
  assert.doesNotMatch(h.modalRoot.textContent, new RegExp(cid));
  await fire(button(h.modalRoot, 'Восстановить'), 'click');
  const restore = h.calls.find(c => c.method === 'POST');
  assert.equal(restore.url, `/api/pages/${uuid}/restore/old-revision`);
  assert.equal(JSON.stringify(restore.body), '{}');
  assert.equal(h.renders, 1);
});

test('direct article moderation requires active competency, uses can_edit, and localizes authoritative competency conflict', async () => {
  for (const selected of [null, 'inactive', cid]) {
    const h = await harness((method, url) => {
      if (url === '/api/competencies/catalog') return { categories: [], competencies: [{ id: cid, code: 'K1', name: 'Название каталога' }] };
      if (method === 'POST') throw Object.assign(new Error('Article competency required'), { status: 409, code: 'article_competency_required' });
      return { id: uuid, title: 'Статья', content: 'Text', status: 'draft', can_edit: true,
        competency_id: selected, competency: selected ? { id: selected, code: 'K1', name: 'Название снимка' } : null };
    });
    const root = await h.page.renderPage(uuid);
    const submit = button(root, '📤 На модерацию');
    assert.equal(submit.attrs.disabled === '', selected !== cid);
    if (selected !== cid) {
      assert.match(root.textContent, /Для модерации выберите активную/);
      assert.ok(all(root, 'a').some(a => a.attrs.href === `#/edit/${uuid}`));
    }
    await fire(submit, 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, selected === cid ? 1 : 0);
    assert.match(h.alerts[0], /Для модерации выберите активную/);
  }
  const h = await harness(() => ({ id: uuid, created_by: uuid, title: 'Статья', content: 'Text', status: 'draft', can_edit: false }), { roles: ['admin'] });
  const root = await h.page.renderPage(uuid);
  assert.equal(button(root, '✏ Редактировать'), undefined);
  assert.equal(button(root, '📤 На модерацию'), undefined);
});

test('PDF-only page retains protected viewer and competency-aware moderation without flattening content', async () => {
  const h = await harness((method, url) => {
    if (url === '/api/competencies/catalog') return { categories: [], competencies: [{ id: cid }] };
    return { id: uuid, title: 'PDF only', content: `<div data-pdf-id="${did}"></div>`,
      status: 'draft', can_edit: true, competency_id: cid, competency: { id: cid, code: 'K1', name: 'PDF' } };
  });
  const root = await h.page.renderPage(uuid);
  const frames = all(root, 'iframe');
  assert.equal(frames.length, 1);
  assert.equal(frames[0].src, `/api/pdfs/${did}`);
  assert.equal(frames[0].attrs.referrerpolicy, 'same-origin');
  assert.ok(button(root, '📤 На модерацию'));
  assert.equal(button(root, '📤 На модерацию').attrs.disabled, 'null');
});

test('invalid PDF marker never becomes an iframe or makes an empty page submittable', async () => {
  const h = await harness(() => ({ id: uuid, title: 'Invalid marker',
    content: '<div data-pdf-id="invalid"></div>', status: 'draft', can_edit: true }));
  const root = await h.page.renderPage(uuid);
  assert.equal(all(root, 'iframe').length, 0);
  assert.equal(button(root, '📤 На модерацию'), undefined);
});

test('KK uses active-map names, validates test selection, shows correctness and both moderation decisions', async () => {
  let created;
  const h = await harness((method, url, body) => {
    if (method === 'POST' && url === '/api/testing/tests') { created = body; return { id: did }; }
    if (method !== 'GET') return {};
    if (url.includes('/questions?')) return url.includes('status=approved') ? [] : [{ id: uuid, competency_id: cid, body: 'Вопрос', moderation_status: 'pending' }];
    if (url.endsWith(`/questions/${uuid}`)) return { options: [{ body: 'Правильно', is_correct: true }, { body: 'Неправильно', is_correct: false }] };
    if (url.endsWith('/draft')) return { ...created, id: did, expected_token: 'saved', next_version: 1 };
    return [{ id: did, title: 'Новый тест', status: 'draft', has_draft: true, competencies: [{ id: cid, name: 'Аналитика' }] }];
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderResponsibleTesting([{ competency_id: cid, name: 'Аналитика' }, { competency_id: did, name: 'Общение' }], async () => {});
  assert.ok(!root.textContent.includes(uuid));
  assert.ok(button(root, 'Одобрить')); assert.ok(button(root, 'Отклонить'));
  await fire(form(root, 'Варианты и ключ'), 'submit');
  assert.match(root.textContent, /ПравильноВерный.*НеправильноНеверный/);
  const create = form(root, 'Создать тест');
  all(create, 'input')[0].value = 'Проверка';
  await fire(create, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  all(create, 'input')[1].value = 'Основной блок';
  await selectCompetency(create, 0, cid);
  await selectCompetency(create, 1, did);
  await fire(create, 'submit');
  assert.equal(JSON.stringify(created.blocks), JSON.stringify([{ title: 'Основной блок', competencies: [
    { competency_id: cid, question_ids: [] }, { competency_id: did, question_ids: [] }
  ] }]));
  await fire(button(create, 'Опубликовать'), 'click');
  assert.match(create.textContent, /минимум два утверждённых вопроса/);
  assert.equal(h.calls.some(c => c.url.endsWith('/publish')), false);
  await fire(form(root, 'Отклонить'), 'submit');
  assert.equal(h.calls.find(c => c.method === 'POST' && c.url.endsWith('/review')).body.decision, 'reject');
});

test('approval sends active ID/version; 409 blocks retry until explicit refresh', async () => {
  let activeVersion = 1;
  const h = await harness((method, url) => {
    if (method === 'POST') { const error = new Error('Active profile changed'); error.status = 409; throw error; }
    if (url.endsWith('/departments')) return [{ id: did, name: 'Отдел', manager_id: uuid }];
    if (url.endsWith('/profiles')) return [{ id: cid, name: 'Карта', version: 2, status: 'pending_approval', competencies: [] }];
    if (url.endsWith('/active')) return { id: uuid, version: activeVersion };
    return [];
  }, { roles: ['employee', 'manager', 'kk_responsible', 'admin'], hash: '#/competencies?tab=manager' });
  const root = await h.competencies.renderCompetencies();
  assert.equal(all(root, 'button').filter(b => b.attrs.role === 'tab').length, 4);
  await fire(form(root, 'Утвердить карту'), 'submit');
  const approval = h.calls.find(c => c.method === 'POST');
  assert.equal(approval.body.expected_active_id, uuid);
  assert.equal(approval.body.expected_active_version, 1);
  assert.equal(button(root, 'Утвердить карту').disabled, true);
  assert.match(root.textContent, /Данные изменились\. Обновите их/);
  assert.doesNotMatch(root.textContent, /Начать тест пока нельзя/);
  await fire(form(root, 'Утвердить карту'), 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  activeVersion = 2;
  await fire(button(root, 'Обновить данные'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  assert.equal(button(root, 'Утвердить карту').disabled, false);
  await fire(form(root, 'Утвердить карту'), 'submit');
  assert.equal(h.calls.at(-1).body.expected_active_version, 2);
});

test('employee tab does not call privileged APIs, even for multiple roles', async () => {
  const h = await harness(() => [], { roles: ['employee', 'manager', 'kk_responsible'] });
  const root = await h.competencies.renderCompetencies();
  assert.match(root.textContent, /Моя карта развития/);
  assert.deepEqual(h.calls.map(c => c.url), ['/api/competencies/mine', '/api/testing/results']);
});

test('manual question form validates the single-answer key before sending options', async () => {
  const h = await harness(method => method === 'GET' ? [] : {}, { roles: ['kk_responsible'] });
  const root = await h.testing.renderResponsibleTesting([{ competency_id: cid, name: 'Аналитика' }], async () => {});
  const create = form(root, 'Сохранить вопрос');
  all(create, 'select')[0].value = cid;
  all(create, 'textarea')[0].value = 'Как проверить гипотезу?';
  const texts = all(create, 'input').filter(n => !n.attrs.type);
  texts[0].value = 'Проверить данные'; texts[1].value = 'Угадать';
  const keys = all(create, 'input').filter(n => n.attrs.type === 'checkbox');
  await fire(create, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  keys.forEach(n => n.checked = true);
  await fire(create, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  keys[1].checked = false;
  await fire(create, 'submit');
  const payload = h.calls.find(c => c.method === 'POST' && c.url === '/api/testing/questions').body;
  assert.equal(payload.competency_id, cid);
  assert.equal(payload.type, 'single');
  assert.equal(JSON.stringify(payload.options), JSON.stringify([
    { body: 'Проверить данные', correct: true }, { body: 'Угадать', correct: false }
  ]));
});

test('returning a map requires a nonblank note and keeps the existing review contract', async () => {
  const h = await harness((method, url) => {
    if (method === 'POST') return {};
    if (url.endsWith('/departments')) return [{ id: did, name: 'Отдел', manager_id: uuid }];
    if (url.endsWith('/profiles')) return [{ id: cid, name: 'Карта', version: 2, status: 'pending_approval', competencies: [] }];
    if (url.endsWith('/active')) return { id: null, version: null };
    return [];
  }, { roles: ['manager'], hash: '#/competencies?tab=manager' });
  const root = await h.competencies.renderCompetencies();
  const review = form(root, 'Вернуть на доработку');
  all(review, 'textarea')[0].value = '   ';
  await fire(review, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  all(review, 'textarea')[0].value = ' Уточните целевые уровни ';
  await fire(review, 'submit');
  const call = h.calls.find(c => c.method === 'POST');
  assert.equal(call.url, `/api/competencies/profiles/${cid}/review`);
  assert.equal(JSON.stringify(call.body), JSON.stringify({ decision: 'return', note: 'Уточните целевые уровни' }));
});

test('module treats legacy 404 response values as failures', async () => {
  const h = await harness(() => ({ error: 'Not Found', status: 404 }));
  await assert.rejects(h.testing.request('POST', '/api/testing/questions', {}), /Данные не найдены/);
});

test('competency admin assigns through eligible named selects and can clear the manager', async () => {
  const h = await harness((method, url) => {
    if (method !== 'GET') return {};
    if (url.endsWith('/catalog')) return { categories: [], competencies: [] };
    if (url.endsWith('/users')) return [
      { id: uuid, full_name: 'Анна Иванова', login: 'anna', department_id: did, roles: ['manager', 'kk_responsible'], status: 'active' },
      { id: cid, full_name: 'Другой отдел', department_id: cid, roles: ['manager'], status: 'active' }
    ];
    if (url.endsWith('/departments')) return [{ id: did, name: 'Аналитика', is_active: true, manager_id: uuid, responsible_ids: [uuid] }];
    return [];
  }, { roles: ['admin'], hash: '#/competencies?tab=admin' });
  const root = await h.competencies.renderCompetencies();
  assert.match(root.textContent, /Анна Иванова/);
  assert.ok(!root.textContent.includes(uuid));
  assert.ok(!root.textContent.includes('Другой отдел'));
  const manager = form(root, 'Сохранить руководителя');
  all(manager, 'select')[0].value = '';
  await fire(manager, 'submit');
  const update = h.calls.find(c => c.method === 'PUT');
  assert.equal(update.body.manager_id, null);
  const responsible = form(root, 'Назначить ответственного');
  all(responsible, 'select')[0].value = uuid;
  await fire(responsible, 'submit');
  assert.equal(h.calls.find(c => c.method === 'POST').body.user_id, uuid);
});

test('module contains no prompt/alert and admin has no raw identifier fallback', async () => {
  for (const file of ['competencies.js', 'testing.js', 'admin.js']) {
    const source = await readFile(new URL(`../static/js/views/${file}`, import.meta.url), 'utf8');
    assert.doesNotMatch(source, /\b(?:prompt|alert|confirm)\s*\(/);
    assert.doesNotMatch(source, /['"]UUID:/);
    assert.doesNotMatch(source, /\|\|\s*uid\b/);
  }
});

test('shared transport preserves authenticated CSRF and exposes 409 without retry', async () => {
  const source = await readFile(new URL('../static/js/app.js', import.meta.url), 'utf8');
  const body = source.slice(source.indexOf('export async function api('), source.indexOf('export async function loadTree(')).replace('export ', '');
  const requests = [];
  const api = new Function('fetch', 'state', `${body}; return api;`)(async (url, options) => {
    requests.push({ url, options });
    return { status: 409, ok: false, json: async () => ({ error: 'Conflict' }) };
  }, { csrf: 'csrf-secret' });
  await assert.rejects(api('POST', '/api/example', {}), error => error.status === 409);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.credentials, 'same-origin');
  assert.equal(JSON.parse(requests[0].options.body).csrf, 'csrf-secret');
});

const activeCompetencies = [
  { competency_id: cid, name: 'Аналитика' }, { competency_id: did, name: 'Общение' },
  { competency_id: 'comp-three', name: 'Планирование' }, { competency_id: 'comp-four', name: 'Исследования' }
];
const questionSet = competencyId => [1, 2, 3].map(n => ({ id: `${competencyId}-q${n}`, body: `Вопрос ${n}`, moderation_status: 'approved' }));
const draftFixture = (overrides = {}) => ({ id: uuid, title: 'Проверка навыков', description: '', status: 'draft',
  expected_token: 'token-one', next_version: 1, latest_published_version: null, title_locked: false,
  blocks: [{ title: 'Первый блок', competencies: activeCompetencies.slice(0, 2).map(c => ({
    competency_id: c.competency_id, question_ids: questionSet(c.competency_id).slice(0, 2).map(q => q.id)
  })) }], ...overrides });
const questionReply = url => questionSet(new URL(url, 'https://test.invalid').searchParams.get('competency_id'));
const selectCompetency = async (root, index, id) => {
  await openCompetency(root, index);
  const node = all(root, 'select').find(n => n.attrs.name === 'test-competency');
  node.value = id; await fire(node, 'change');
};
const structureNodes = (root, kind) => all(root, 'button').filter(n => n.attrs['data-editor-kind'] === kind);
const openCompetency = (root, index) => fire(structureNodes(root, 'competency')[index], 'click');
const openBlock = (root, index) => fire(structureNodes(root, 'block')[index], 'click');
const selectedQuestions = root => all(root, 'ol').find(n => hasClass(n, 'cm-selected-questions'))?.children || [];
const hasClass = (node, className) => (node.attrs.class || '').split(' ').includes(className);
const competencyRows = root => all(root, 'fieldset').filter(n => hasClass(n, 'cm-test-competency'));
const testRows = root => all(root, 'a').filter(n => hasClass(n, 'kk-tests-row'));
const testEditors = root => all(root, 'form').filter(n => hasClass(n, 'cm-test-builder'));
const registryFixtures = () => [uuid, did, cid].map((id, i) => ({ id, title: `Тест ${i + 1}`, status: 'draft',
  has_draft: true, latest_published_version: i === 0 ? 1 : null, next_version: i === 0 ? 2 : 1,
  expected_token: `list-${i + 1}` }));
const testsHash = '#/competencies?tab=responsible&area=tests&task=review&import=old&item=old-item&page=3&bank_offset=40&keep=yes';
const copied = value => JSON.parse(JSON.stringify(value));
async function testsHarness(respond = () => undefined, hash = testsHash) {
  const rows = registryFixtures();
  const h = await harness(async (method, url, body) => {
    const override = await respond(method, url, body, rows);
    if (override !== undefined) return override;
    if (url === '/api/testing/tests') return copied(rows);
    if (url.endsWith('/draft') && method === 'GET') {
      const id = url.split('/')[4], t = rows.find(t => t.id === id);
      return draftFixture({ ...t, title_locked: Boolean(t.latest_published_version) });
    }
    if (url.includes('/questions?')) return questionReply(url);
    if (url.endsWith('/versions')) return [{ version: 1, block_count: 1, competency_count: 2, question_count: 4 }];
    throw Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'], hash });
  const root = await h.testing.renderResponsibleTesting(activeCompetencies, () => assert.fail('must not remount role tab'), { area: 'tests' });
  return { h, root, rows };
}

test('tests registry starts with zero editors/no POST; selects three tests and new with exactly one editor, repeat selection preserves edits', async () => {
  const { h, root } = await testsHarness();
  assert.equal(testEditors(root).length, 0);
  assert.equal(testRows(root).length, 3);
  assert.equal(h.calls.length, 1);
  for (const index of [0, 1, 2]) {
    await fire(testRows(root)[index], 'click');
    assert.equal(testEditors(root).length, 1);
  }
  const editor = testEditors(root)[0];
  all(editor, 'input')[0].value = 'Не терять';
  const before = h.calls.length;
  await fire(testRows(root)[2], 'click');
  assert.equal(h.calls.length, before);
  assert.equal(testEditors(root)[0], editor);
  await fire(button(root, 'Новый тест'), 'click');
  await fire(button(root, 'Остаться'), 'click');
  assert.equal(testEditors(root)[0], editor);
  await fire(button(root, 'Новый тест'), 'click');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(testEditors(root).length, 1);
  assert.ok(form(root, 'Создать тест'));
  assert.equal(h.calls.some(c => c.method !== 'GET'), false);
});

test('test deep links reload existing/new/unknown IDs without POST and preserve all question and foreign parameters', async () => {
  for (const selected of [uuid, 'new', 'unknown-test']) {
    const hash = `${testsHash}&test=${selected}`;
    const { h, root } = await testsHarness(undefined, hash);
    assert.equal(testEditors(root).length, selected === 'unknown-test' ? 0 : 1);
    assert.equal(h.location.hash, hash);
    assert.equal(h.calls.some(c => c.method !== 'GET'), false);
    if (selected === 'unknown-test') assert.match(root.textContent, /не найден в доступном реестре/);
    await fire(all(root, 'a').find(n => n.textContent === '← К реестру тестов'), 'click');
    assert.equal(h.location.hash, testsHash);
    assert.equal(testEditors(root).length, 0);
  }
});

test('65 tests are chunked into 20 registry rows without constructing editors; page URL survives reload', async () => {
  const list = Array.from({ length: 65 }, (_, n) => ({ id: `test-${n}`, title: `Тест ${n}`, status: 'archived' }));
  const { h, root } = await testsHarness((_m, url) => url === '/api/testing/tests' ? list : undefined);
  assert.equal(testRows(root).length, 20);
  await fire(all(root, 'a').find(n => n.textContent === 'Следующая страница тестов'), 'click');
  assert.equal(testRows(root)[0].textContent.startsWith('Тест 20'), true);
  assert.match(h.location.hash, /tests_page=2/);
  assert.equal(h.calls.length, 1);
  assert.equal(testEditors(root).length, 0);
  const again = await testsHarness((_m, url) => url === '/api/testing/tests' ? copied(list) : undefined, h.location.hash);
  assert.equal(testRows(again.root)[0].textContent.startsWith('Тест 20'), true);
});

test('registry displays published and draft versions together; archived tests never fetch drafts and only preview immutable snapshots', async () => {
  const rows = registryFixtures();
  rows[1] = { ...rows[1], status: 'archived', has_draft: true, latest_published_version: 1 };
  rows[2] = { ...rows[2], status: 'archived', has_draft: false };
  const { h, root } = await testsHarness((_m, url) => url === '/api/testing/tests' ? copied(rows) : undefined);
  assert.match(testRows(root)[0].textContent, /Опубликована версия 1 · Черновик версии 2/);
  await fire(testRows(root)[0], 'click');
  assert.equal(all(testEditors(root)[0], 'input')[0].disabled, true);
  await fire(testRows(root)[1], 'click');
  assert.equal(testEditors(root).length, 0);
  assert.equal(button(root, 'Архивировать тест'), undefined);
  assert.equal(button(root, 'Создать новую версию'), undefined);
  assert.equal(h.calls.some(c => c.url === `/api/testing/tests/${did}/draft`), false);
  await fire(button(root, 'Просмотреть опубликованные версии'), 'click');
  assert.ok(form(root, 'Открыть версию 1'));
  await fire(testRows(root)[2], 'click');
  assert.equal(button(root, 'Просмотреть опубликованные версии'), undefined);
  assert.equal(h.calls.some(c => c.method !== 'GET'), false);
});

test('choosing published test is GET-only; explicit new version posts fresh list token once and mounts returned draft', async () => {
  const { h, root } = await testsHarness((method, url, body, rows) => {
    if (url === '/api/testing/tests') return rows.map(t => ({ ...t, status: 'published', has_draft: false, latest_published_version: 1 }));
    if (method === 'POST' && url.endsWith('/draft')) return draftFixture({ latest_published_version: 1, next_version: 2, title_locked: true });
  });
  await fire(testRows(root)[0], 'click');
  assert.equal(testEditors(root).length, 0);
  assert.equal(h.calls.some(c => c.method !== 'GET'), false);
  await fire(button(root, 'Создать новую версию'), 'click');
  assert.equal(testEditors(root).length, 1);
  assert.equal(h.calls.find(c => c.method === 'POST').body.expected_token, 'list-1');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  assert.equal(button(root, 'Создать новую версию'), undefined);
});

test('saving keeps the current editor mounted, refreshes registry and sends the updated token only after archive confirmation', async () => {
  const { h, root } = await testsHarness((method, url, body, rows) => {
    if (method === 'PUT') {
      Object.assign(rows[0], { expected_token: 'saved-token' });
      return { ...draftFixture(), ...body, expected_token: 'saved-token', latest_published_version: 1, next_version: 2 };
    }
    if (url.endsWith('/archive')) return {};
  }, `${testsHash}&test=${uuid}`);
  const editor = testEditors(root)[0];
  all(editor, 'textarea')[0].value = 'Правки';
  await fire(editor, 'submit');
  assert.equal(testEditors(root)[0], editor);
  assert.equal(root.hasUnsavedChanges(), false);
  await fire(button(root, 'Архивировать тест'), 'click');
  assert.equal(h.calls.filter(c => c.url.endsWith('/archive')).length, 0);
  await fire(button(root, 'Подтвердить архивацию'), 'click');
  const archive = h.calls.find(c => c.url.endsWith('/archive'));
  assert.equal(archive.body.expected_token, 'saved-token');
  assert.equal(testEditors(root).length, 0);
  assert.match(root.textContent, /Тест в архиве/);
});

test('old test discard confirmation cannot bypass a delayed PUT for selection/new/back/refresh; a changed revision needs a new confirmation', async () => {
  const gate = deferred(), started = deferred();
  const { h, root } = await testsHarness(async (method, _url, body) => {
    if (method === 'PUT') { started.resolve(); await gate.promise; return { ...draftFixture({ id: did }), ...body, expected_token: 'saved' }; }
  }, `${testsHash}&test=${did}`);
  const editor = testEditors(root)[0];
  all(editor, 'input')[0].value = 'Несохранённый';
  await fire(testRows(root)[0], 'click');
  const oldDiscard = button(root, 'Сбросить правки и продолжить');
  const save = fire(editor, 'submit'); await started.promise;
  for (const target of [oldDiscard, testRows(root)[0], button(root, 'Новый тест'),
    button(root, 'Обновить список тестов'), all(root, 'a').find(n => n.textContent === '← К реестру тестов')]) {
    await fire(target, 'click');
    assert.equal(testEditors(root)[0], editor);
    assert.match(h.location.hash, new RegExp(`test=${did}`));
  }
  assert.equal(h.calls.filter(c => c.method === 'PUT').length, 1);
  gate.resolve(); await save;
  all(editor, 'input')[0].value = 'Следующие правки';
  await fire(testRows(root)[0], 'click');
  const confirmation = button(root, 'Сбросить правки и продолжить');
  all(editor, 'input')[0].value = 'Ещё новее';
  await fire(confirmation, 'click');
  assert.equal(testEditors(root)[0], editor);
  assert.notEqual(button(root, 'Сбросить правки и продолжить'), confirmation);
});

test('archive confirmation rechecks a newly pending PUT and changed draft before any archive POST', async () => {
  const gate = deferred(), started = deferred();
  const { h, root } = await testsHarness(async (method, _url, body) => {
    if (method === 'PUT') { started.resolve(); await gate.promise; return { ...draftFixture({ id: did }), ...body, expected_token: 'saved' }; }
  }, `${testsHash}&test=${did}`);
  await fire(button(root, 'Архивировать тест'), 'click');
  const oldConfirm = button(root, 'Подтвердить архивацию'), editor = testEditors(root)[0];
  all(editor, 'input')[0].value = 'Правки';
  const save = fire(editor, 'submit'); await started.promise;
  await fire(oldConfirm, 'click');
  assert.equal(h.calls.some(c => c.url.endsWith('/archive')), false);
  assert.equal(testEditors(root)[0], editor);
  gate.resolve(); await save;
  all(editor, 'input')[0].value = 'Ещё правки';
  await fire(oldConfirm, 'click');
  assert.equal(h.calls.some(c => c.url.endsWith('/archive')), false);
  assert.ok(button(root, 'Сбросить правки и продолжить'));
});

test('delayed archive synchronously locks builder fields and programmatic structure/save/publish actions until success', async () => {
  const gate = deferred(), started = deferred();
  const { h, root } = await testsHarness(async (method, url) => {
    if (method === 'POST' && url.endsWith('/archive')) { started.resolve(); return gate.promise; }
  }, `${testsHash}&test=${uuid}`);
  const editor = testEditors(root)[0], fields = all(editor, 'fieldset')[0];
  const blocks = all(editor, 'fieldset').length;
  await fire(button(root, 'Архивировать тест'), 'click');
  const pending = fire(button(root, 'Подтвердить архивацию'), 'click'); await started.promise;
  assert.equal(fields.disabled, true);
  assert.equal(button(editor, 'Сохранить черновик').disabled, true);
  assert.equal(button(editor, 'Опубликовать').disabled, true);
  assert.equal(root.hasPendingMutation(), true);
  await fire(button(editor, 'Добавить блок'), 'click');
  await fire(editor, 'submit'); await fire(button(editor, 'Опубликовать'), 'click');
  assert.equal(all(editor, 'fieldset').length, blocks);
  assert.equal(h.calls.filter(c => c.method !== 'GET').length, 1);
  gate.resolve({}); await pending;
  assert.equal(testEditors(root).length, 0);
  assert.equal(h.calls.filter(c => c.method !== 'GET').length, 1);
});

test('archive errors restore derived builder locks: 409/428 stay stale until manual GET, other errors preserve title and boundary disables', async () => {
  for (const status of [409, 428, 503]) {
    const gate = deferred(), started = deferred();
    const { h, root } = await testsHarness(async (method, url) => {
      if (method === 'POST' && url.endsWith('/archive')) { started.resolve(); return gate.promise; }
    }, `${testsHash}&test=${uuid}`);
    const editor = testEditors(root)[0], title = all(editor, 'input')[0], fields = all(editor, 'fieldset')[0];
    assert.equal(title.disabled, true);
    await fire(button(root, 'Архивировать тест'), 'click');
    const pending = fire(button(root, 'Подтвердить архивацию'), 'click'); await started.promise;
    await fire(editor, 'submit'); await fire(button(editor, 'Опубликовать'), 'click');
    assert.equal(h.calls.filter(c => c.method !== 'GET').length, 1);
    gate.reject(Object.assign(Error('Archive failed'), { status })); await pending;
    assert.equal(testEditors(root)[0], editor);
    assert.equal(root.hasPendingMutation(), false);
    assert.equal(title.disabled, true);
    assert.equal(button(editor, 'Удалить блок').disabled, true);
    await openCompetency(editor, 0);
    assert.equal(button(editor, 'Вопрос вверх').disabled, true);
    assert.equal(fields.disabled, status !== 503);
    assert.equal(button(editor, 'Сохранить черновик').disabled, status !== 503);
    if (status !== 503) {
      await fire(editor, 'submit'); await fire(button(editor, 'Опубликовать'), 'click');
      assert.equal(h.calls.filter(c => c.method !== 'GET').length, 1);
      await fire(button(root, 'Обновить данные'), 'click');
      assert.notEqual(testEditors(root)[0], editor);
      assert.equal(all(testEditors(root)[0], 'fieldset')[0].disabled, false);
      assert.equal(all(testEditors(root)[0], 'input')[0].disabled, true);
      assert.equal(h.calls.filter(c => c.method !== 'GET').length, 1);
    }
  }
});

test('test mutation 409/428 requires manual GET reload and never retries creating a version', async () => {
  for (const status of [409, 428]) {
    const { h, root } = await testsHarness((method, url, _body, rows) => {
      if (url === '/api/testing/tests') return rows.map(t => ({ ...t, status: 'published', has_draft: false }));
      if (method === 'POST') throw Object.assign(new Error('stale'), { status });
    }, `${testsHash}&test=${uuid}`);
    await fire(button(root, 'Создать новую версию'), 'click');
    await fire(button(root, 'Создать новую версию'), 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
    assert.ok(button(root, 'Обновить данные'));
    await fire(button(root, 'Обновить данные'), 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
    await fire(button(root, 'Создать новую версию'), 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 2);
  }
});

test('late draft selection cannot replace the latest editor or its URL', async () => {
  const gate = deferred(), started = deferred();
  const { h, root } = await testsHarness(async (_m, url) => {
    if (url === `/api/testing/tests/${uuid}/draft`) { started.resolve(); return gate.promise; }
  });
  const pending = fire(testRows(root)[0], 'click'); await started.promise;
  await fire(testRows(root)[1], 'click');
  const editor = testEditors(root)[0], currentHash = h.location.hash, calls = h.calls.length;
  gate.resolve(draftFixture()); await pending;
  assert.equal(testEditors(root)[0], editor);
  assert.equal(h.location.hash, currentHash);
  assert.equal(h.calls.length, calls);
});

test('disposed editor ignores late approved questions without pagination/detail follow-ups or rewriting another route', async () => {
  const gate = deferred(), started = deferred();
  const { h, root } = await testsHarness(async (_m, url) => {
    if (url.includes(`/questions?competency_id=${cid}`)) { started.resolve(); return gate.promise; }
  });
  const pending = fire(testRows(root)[0], 'click'); await started.promise;
  await fire(button(root, 'Новый тест'), 'click');
  const editor = testEditors(root)[0], calls = h.calls.length;
  h.location.hash = '#/competencies?tab=responsible&area=maps';
  gate.resolve(Array.from({ length: 100 }, (_, i) => ({ id: `late-${i}`, body: 'Старый вопрос' })));
  await pending;
  assert.equal(testEditors(root)[0], editor);
  assert.doesNotMatch(root.textContent, /Старый вопрос/);
  assert.equal(h.calls.length, calls);
  assert.equal(h.location.hash, '#/competencies?tab=responsible&area=maps');
});

test('disposed version list and snapshot callbacks never populate an obsolete test workspace', async () => {
  for (const delayed of ['versions', 'versions/1']) {
    const gate = deferred(), started = deferred();
    const { h, root } = await testsHarness(async (_m, url, _body, rows) => {
      if (url === '/api/testing/tests') return rows.map(t => ({ ...t, has_draft: false, status: 'published' }));
      if (url.endsWith(`/${delayed}`)) { started.resolve(); return gate.promise; }
    }, `${testsHash}&test=${uuid}`);
    let pending;
    if (delayed === 'versions/1') {
      await fire(button(root, 'Просмотреть опубликованные версии'), 'click');
      pending = fire(form(root, 'Открыть версию 1'), 'submit');
    } else pending = fire(button(root, 'Просмотреть опубликованные версии'), 'click');
    await started.promise;
    await fire(button(root, 'Новый тест'), 'click');
    const calls = h.calls.length, hash = h.location.hash;
    gate.resolve(delayed === 'versions' ? [{ version: 1 }] : { test_title: 'Запоздалый снимок', blocks: [] });
    await pending;
    assert.equal(h.calls.length, calls);
    assert.equal(h.location.hash, hash);
    assert.doesNotMatch(root.textContent, /Запоздалый снимок|Открыть версию 1/);
    assert.equal(testEditors(root).length, 1);
  }
});

test('stale conflict reload remains pending and ignores its late result after editor disposal, without onSaved/URL changes', async () => {
  const gate = deferred(), started = deferred();
  let saved = 0;
  const h = await harness(async (method, url) => {
    if (method === 'PUT') throw Object.assign(Error('conflict'), { status: 409 });
    if (url.endsWith('/draft')) { started.resolve(); return gate.promise; }
    if (url.includes('/questions?')) return questionReply(url);
  }, { roles: ['kk_responsible'], hash: testsHash });
  const editor = await h.testing.renderTestBuilder(activeCompetencies, draftFixture(), () => {}, () => { saved++; });
  await fire(editor, 'submit');
  const pending = fire(button(editor, 'Обновить данные'), 'click'); await started.promise;
  assert.equal(editor.hasPendingMutation(), true);
  editor.disposeController();
  h.location.hash = '#/competencies?tab=responsible&area=maps';
  const calls = h.calls.length, old = editor.textContent;
  gate.resolve(draftFixture({ title: 'Не принять' })); await pending;
  assert.equal(saved, 0);
  assert.equal(h.calls.length, calls);
  assert.equal(editor.textContent, old);
  assert.match(h.location.hash, /area=maps/);
});

test('disposed new-test POST ignores its late result before onCreated, draft GET and URL writes', async () => {
  const gate = deferred(), started = deferred();
  let created = 0;
  const h = await harness(async (method, url) => {
    if (method === 'POST') { started.resolve(); return gate.promise; }
    if (url.includes('/questions?')) return [];
    throw Error(`Unexpected ${url}`);
  }, { roles: ['kk_responsible'], hash: `${testsHash}&test=new` });
  const editor = await h.testing.renderTestBuilder(activeCompetencies, null, () => {}, () => {}, { onCreated: () => { created++; } });
  all(editor, 'input')[0].value = 'Новый'; all(editor, 'input')[1].value = 'Блок';
  await selectCompetency(editor, 0, cid); await selectCompetency(editor, 1, did);
  const pending = fire(editor, 'submit'); await started.promise;
  editor.disposeController();
  h.location.hash = '#/competencies?tab=responsible&area=maps';
  const calls = h.calls.length;
  gate.resolve({ id: uuid }); await pending;
  assert.equal(h.calls.length, calls);
  assert.equal(created, 0);
  assert.match(h.location.hash, /area=maps/);
});

test('disposed explicit version-creation POST never mounts returned draft or issues question GETs', async () => {
  const gate = deferred(), started = deferred();
  const { h, root } = await testsHarness(async (method, url, _body, rows) => {
    if (url === '/api/testing/tests') return rows.map(t => ({ ...t, has_draft: false, status: 'published' }));
    if (method === 'POST') { started.resolve(); return gate.promise; }
  }, `${testsHash}&test=${uuid}`);
  const pending = fire(button(root, 'Создать новую версию'), 'click'); await started.promise;
  root.disposeController();
  h.location.hash = '#/competencies?tab=responsible&area=maps';
  const calls = h.calls.length;
  gate.resolve(draftFixture()); await pending;
  assert.equal(testEditors(root).length, 0);
  assert.equal(h.calls.length, calls);
  assert.match(h.location.hash, /area=maps/);
});

test('failed GET after create retains created ID/deep URL, locks retries and manually recovers the same editor without a second POST', async () => {
  let created, reads = 0;
  const { h, root } = await testsHarness((method, url, body, rows) => {
    if (method === 'POST') { created = body; rows.push({ ...body, id: 'created-id', has_draft: true, status: 'draft' }); return { id: 'created-id' }; }
    if (url === '/api/testing/tests/created-id/draft') {
      if (++reads === 1) throw Error('Read unavailable');
      return { ...draftFixture(), ...created, id: 'created-id', expected_token: 'created-token' };
    }
  }, `${testsHash}&test=new`);
  const editor = testEditors(root)[0];
  all(editor, 'input')[0].value = 'Новый тест'; all(editor, 'input')[1].value = 'Блок';
  await selectCompetency(editor, 0, cid); await selectCompetency(editor, 1, did);
  await fire(editor, 'submit');
  assert.match(h.location.hash, /test=created-id/);
  await fire(editor, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  await fire(button(editor, 'Обновить данные'), 'click');
  assert.equal(testEditors(root)[0], editor);
  assert.ok(button(editor, 'Сохранить черновик'));
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('publish locks title and content immediately while list GET is delayed/fails; pending cannot be discarded', async () => {
  const gate = deferred(), started = deferred();
  let lists = 0;
  const { h, root } = await testsHarness(async (method, url, _body, rows) => {
    if (url === '/api/testing/tests') {
      if (++lists > 1) { started.resolve(); return gate.promise; }
      return copied(rows);
    }
    if (method === 'POST' && url.endsWith('/publish')) return { version: 1 };
  }, `${testsHash}&test=${did}`);
  const editor = testEditors(root)[0];
  const pending = fire(button(editor, 'Опубликовать'), 'click'); await started.promise;
  assert.equal(all(editor, 'input')[0].disabled, true);
  assert.equal(all(editor, 'fieldset')[0].disabled, true);
  assert.equal(root.hasPendingMutation(), true);
  await fire(button(root, 'Новый тест'), 'click');
  assert.equal(testEditors(root)[0], editor);
  gate.reject(Error('List unavailable')); await pending;
  assert.equal(button(editor, 'Опубликовать').disabled, true);
  await fire(button(editor, 'Опубликовать'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  assert.match(root.textContent, /реестр не обновлён/);
});

test('stage3 saved draft registry GET failure has a separate live warning; GET-only retry keeps editor and later unsaved edits', async () => {
  let lists = 0;
  const gate = deferred(), started = deferred();
  const { h, root } = await testsHarness(async (method, url, body, rows) => {
    if (method === 'PUT') return { ...draftFixture({ id: did }), ...body, expected_token: 'saved-token' };
    if (url === '/api/testing/tests') {
      lists++;
      if (lists === 2) throw Object.assign(Error('Registry unavailable'), { status: 503 });
      if (lists === 3) { started.resolve(); await gate.promise; }
      return copied(rows);
    }
  }, `${testsHash}&test=${did}`);
  const editor = testEditors(root)[0];
  await fire(editor, 'submit');
  assert.match(editor.textContent, /Черновик сохранён/);
  assert.equal(root.hasUnsavedChanges(), false);
  const warning = all(root).find(n => hasClass(n, 'kk-tests-registry-warning'));
  assert.equal(warning.parent, root);
  assert.equal(warning.attrs['aria-live'], 'polite');
  assert.equal(hasClass(warning, 'kk-tests-source'), false);
  assert.match(warning.textContent, /Изменение сохранено, но реестр не обновлён/);
  all(editor, 'textarea')[0].value = 'Новые правки после успешного сохранения';
  const retry = button(root, 'Повторить обновление реестра'), pending = fire(retry, 'click');
  await started.promise;
  await fire(retry, 'click');
  assert.equal(lists, 3, 'pending retry cannot issue duplicate GETs');
  assert.equal(testEditors(root)[0], editor);
  gate.resolve(); await pending;
  assert.equal(warning.textContent, '');
  assert.equal(testEditors(root)[0], editor);
  assert.equal(all(editor, 'textarea')[0].value, 'Новые правки после успешного сохранения');
  assert.equal(root.hasUnsavedChanges(), true);
  assert.equal(all(root).find(n => hasClass(n, 'kk-tests-registry')).hidden, true);
  assert.equal(h.calls.filter(c => c.method === 'PUT').length, 1);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
});

test('two visible departments with one responsible render one tests controller; two responsible departments fail closed without test API or merged options', async () => {
  for (const ambiguous of [false, true]) {
    const h = await harness((_m, url) => {
      if (url === '/api/competencies/departments') return [
        { id: did, name: 'Свой отдел', responsible: true }, { id: 'other', name: 'Другой отдел', responsible: ambiguous }
      ];
      if (url === '/api/competencies/catalog') return { categories: [], competencies: [{ id: cid, name: 'Своя компетенция' }, { id: 'foreign', name: 'Чужая компетенция' }] };
      if (url.endsWith(`${did}/profiles`)) return [{ is_active: true, competencies: [{ competency_id: cid }] }];
      if (url === '/api/testing/tests') return [];
      throw Error(`Unexpected ${url}`);
    }, { roles: ['kk_responsible'], hash: `${testsHash}&test=new` });
    const root = await h.competencies.renderCompetencies();
    assert.equal(all(root).filter(n => hasClass(n, 'kk-tests-workbench')).length, ambiguous ? 0 : 1);
    assert.equal(testEditors(root).length, ambiguous ? 0 : 1);
    if (ambiguous) {
      assert.match(root.textContent, /однозначно определить подразделение/);
      assert.equal(h.calls.some(c => c.url === '/api/testing/tests'), false);
    } else {
      await openCompetency(testEditors(root)[0], 0);
      assert.match(testEditors(root)[0].textContent, /Своя компетенция/);
      assert.doesNotMatch(testEditors(root)[0].textContent, /Чужая компетенция/);
    }
    assert.equal(h.calls.some(c => c.method !== 'GET'), false);
  }
});

test('old role and area discard callbacks recheck the current test PUT, cannot remount or change the URL, and never auto-resume', async () => {
  const gate = deferred(), started = deferred();
  const h = await harness(async (method, url, body) => {
    if (url === '/api/competencies/departments') return [{ id: did, name: 'Отдел', responsible: true }];
    if (url === '/api/competencies/catalog') return { categories: [], competencies: activeCompetencies.map(c => ({ id: c.competency_id, name: c.name })) };
    if (url.endsWith('/profiles')) return [{ is_active: true, competencies: activeCompetencies }];
    if (url === '/api/testing/tests') return copied(registryFixtures());
    if (method === 'PUT') { started.resolve(); await gate.promise; return { ...draftFixture({ id: did }), ...body, expected_token: 'saved' }; }
    if (url.endsWith('/draft')) return draftFixture({ id: did });
    if (url.includes('/questions?')) return questionReply(url);
    throw Error(`Unexpected ${url}`);
  }, { roles: ['kk_responsible'], hash: `${testsHash}&test=${did}` });
  const root = await h.competencies.renderCompetencies(), editor = testEditors(root)[0];
  all(editor, 'input')[0].value = 'Несохранённые правки';
  await fire(all(root, 'a').find(n => n.textContent === 'Карты'), 'click');
  const areaDiscard = button(root, 'Сбросить правки и продолжить');
  await fire(all(root, 'button').find(n => n.attrs.role === 'tab' && n.textContent === 'Мои компетенции'), 'click');
  const roleDiscard = button(root, 'Сбросить правки и продолжить');
  const save = fire(editor, 'submit'); await started.promise;
  const hash = h.location.hash, count = h.calls.length;
  await fire(areaDiscard, 'click'); await fire(roleDiscard, 'click');
  assert.equal(testEditors(root)[0], editor);
  assert.equal(h.location.hash, hash);
  assert.equal(h.calls.length, count);
  assert.equal(root.hasPendingMutation(), true);
  gate.resolve(); await save;
  assert.equal(testEditors(root)[0], editor);
  assert.equal(h.location.hash, hash);
  assert.equal(root.hasPendingMutation(), false);
});

test('a retired responsible role load cannot follow up with catalog/profile/test reads or rewrite the employee URL', async () => {
  const gate = deferred(), started = deferred();
  const h = await harness(async (_method, url) => {
    if (url === '/api/competencies/mine' || url === '/api/testing/results') return [];
    if (url === '/api/competencies/departments') { started.resolve(); return gate.promise; }
    throw Error(`No late follow-up allowed: ${url}`);
  }, { roles: ['kk_responsible'], hash: '#/competencies?tab=employee&area=tests&test=new&keep=yes' });
  const root = await h.competencies.renderCompetencies();
  const responsible = all(root, 'button').find(n => n.attrs.role === 'tab' && n.textContent === 'Ответственный за КК');
  const pending = fire(responsible, 'click'); await started.promise;
  await fire(all(root, 'button').find(n => n.attrs.role === 'tab' && n.textContent === 'Мои компетенции'), 'click');
  const hash = h.location.hash, count = h.calls.length;
  gate.resolve([{ id: did, responsible: true }]); await pending;
  assert.equal(h.calls.length, count);
  assert.equal(h.location.hash, hash);
  assert.match(hash, /tab=employee/);
  assert.equal(testEditors(root).length, 0);
});

test('three roles: only KK edits drafts; manager and KK preview safe published versions, employee cannot', async () => {
  for (const role of ['employee', 'manager', 'kk_responsible']) {
    const h = await harness((_method, url) => {
      if (url.endsWith('/versions')) return [{ version: 1, block_count: 1, competency_count: 2, question_count: 2 }];
      if (url.endsWith('/versions/1')) return { test_title: 'Снимок теста', test_version: 1, blocks: [
        { title: 'Пустой блок', competencies: [] },
        { title: 'Опубликованный блок', competencies: [{ competency_name: 'Аналитика', questions: [
          { id: uuid, body: 'Вопрос снимка', type: 'single', options: [{ id: cid, body: 'Вариант снимка', is_correct: true }] }
        ] }] }
      ] };
      return [];
    }, { roles: [role] });
    const builder = await h.testing.renderTestBuilder(activeCompetencies);
    assert.equal(Boolean(button(builder, 'Создать тест')), role === 'kk_responsible');
    if (role !== 'kk_responsible') {
      assert.match(builder.textContent, /Черновики доступны только/);
      await h.testing.renderResponsibleTesting(activeCompetencies);
      assert.equal(h.calls.length, 0);
    }
    const preview = await h.testing.renderTestVersions(uuid);
    if (role === 'employee') {
      assert.equal(h.calls.length, 0);
      assert.equal(all(preview, 'form').length, 0);
      continue;
    }
    await fire(form(preview, 'Открыть версию 1'), 'submit');
    assert.match(preview.textContent, /Снимок теста.*Опубликованный блок.*Аналитика.*Вопрос снимка.*Вариант снимка/);
    assert.doesNotMatch(preview.textContent, /Пустой блок|Верный|Неверный|ключ/);
    assert.ok(!preview.textContent.includes(uuid));
    assert.ok(!preview.textContent.includes(cid));
    assert.equal(all(preview, 'input').length, 0);
    assert.ok(h.calls.every(c => c.method === 'GET' && !c.url.includes('/questions') && !c.url.endsWith('/draft')));
  }
});

test('builder creates explicit ordered blocks and questions, prevents duplicate competencies and removes blocks', async () => {
  let savedBody;
  const h = await harness((method, url, body) => {
    if (url.includes('/questions?')) return questionReply(url);
    if (method === 'POST') { savedBody = body; return { id: uuid }; }
    if (url.endsWith('/draft')) return { ...draftFixture(), ...savedBody };
    throw new Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies);
  all(root, 'input')[0].value = 'Явный выбор';
  all(root, 'input')[1].value = 'Первый';
  await selectCompetency(root, 0, cid);
  // The selected competency is disabled in the other dropdown, and the event guard rejects duplicates.
  await openCompetency(root, 1);
  assert.equal(all(root, 'select')[0].children.find(n => n.value === cid).disabled, true);
  await selectCompetency(root, 1, cid);
  assert.equal(all(root, 'select')[0].value, '');
  await selectCompetency(root, 1, did);
  await openCompetency(root, 0);
  let row = competencyRows(root)[0];
  for (const id of [`${cid}-q3`, `${cid}-q1`]) {
    const checkbox = all(row, 'input').find(n => n.value === id); checkbox.checked = true; await fire(checkbox, 'change');
  }
  await fire(button(row, 'Вопрос вниз'), 'click');
  await fire(button(root, 'Добавить блок'), 'click');
  all(root, 'input')[1].value = 'Второй';
  await selectCompetency(root, 2, 'comp-three');
  await selectCompetency(root, 3, 'comp-four');
  // Reorder competency rows as well as whole blocks.
  await openCompetency(root, 2);
  await fire(button(root, 'Компетенция вниз'), 'click');
  await openBlock(root, 0);
  await fire(button(root, 'Блок вниз'), 'click');
  await fire(root, 'submit');
  assert.equal(savedBody.title, 'Явный выбор');
  assert.equal(JSON.stringify(savedBody.blocks.map(b => b.title)), JSON.stringify(['Второй', 'Первый']));
  assert.equal(JSON.stringify(savedBody.blocks[0].competencies.map(c => c.competency_id)), JSON.stringify(['comp-four', 'comp-three']));
  assert.equal(JSON.stringify(savedBody.blocks[1].competencies[0].question_ids), JSON.stringify([`${cid}-q1`, `${cid}-q3`]));
  assert.deepEqual(h.calls.filter(c => c.url === '/api/testing/tests').map(c => c.method), ['POST']);
  assert.ok(h.calls.some(c => c.method === 'GET' && c.url.endsWith('/draft')));
  assert.ok(!root.textContent.includes(cid));
  await openBlock(root, 0);
  await fire(button(root, 'Удалить блок'), 'click');
  await fire(button(root, 'Подтвердить удаление'), 'click');
  assert.equal(structureNodes(root, 'block').length, 1);
  assert.equal(button(root, 'Удалить блок').disabled, true);
});

test('draft save uses token, publish rejects unsaved edits and then uses the latest saved token', async () => {
  const h = await harness((method, url, body) => {
    if (url.includes('/questions?')) return questionReply(url);
    if (method === 'PUT') return { ...draftFixture(), ...body, expected_token: 'token-two' };
    if (url.endsWith('/publish')) return { id: uuid, version: 1 };
    throw new Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture());
  all(root, 'input')[0].value = 'Новое название';
  await fire(button(root, 'Опубликовать'), 'click');
  assert.match(root.textContent, /Сначала сохраните изменения/);
  assert.equal(h.calls.some(c => c.url.endsWith('/publish')), false);
  await fire(root, 'submit');
  const save = h.calls.find(c => c.method === 'PUT');
  assert.equal(save.body.expected_token, 'token-one');
  assert.equal(save.body.title, 'Новое название');
  assert.equal(h.calls.some(c => c.url.endsWith('/publish')), false);
  await fire(button(root, 'Опубликовать'), 'click');
  assert.equal(h.calls.at(-1).url, `/api/testing/tests/${uuid}/publish`);
  assert.equal(h.calls.at(-1).body.expected_token, 'token-two');
  assert.equal(button(root, 'Сохранить черновик').disabled, true);
});

test('409 and 428 lock editor mutations until an explicit refresh, without automatic retry', async () => {
  for (const status of [409, 428]) {
    let refreshed = false;
    const h = await harness((method, url, body) => {
      if (url.includes('/questions?')) return questionReply(url);
      if (method === 'PUT') {
        if (!refreshed) throw Object.assign(new Error('stale'), { status });
        return { ...draftFixture(), ...body, expected_token: 'new-token' };
      }
      if (url.endsWith('/draft')) { refreshed = true; return draftFixture({ expected_token: 'fresh-token' }); }
      throw new Error(`Unexpected ${method} ${url}`);
    }, { roles: ['kk_responsible'] });
    const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture());
    await fire(root, 'submit');
    assert.match(root.textContent, status === 409 ? /Данные изменились/ : /Не хватает данных для проверки актуальности/);
    assert.equal(button(root, 'Сохранить черновик').disabled, true);
    const count = h.calls.length;
    await fire(root, 'submit'); await fire(button(root, 'Опубликовать'), 'click');
    assert.equal(h.calls.length, count);
    await fire(button(root, 'Обновить данные'), 'click');
    assert.equal(button(root, 'Сохранить черновик').disabled, false);
    assert.equal(h.calls.filter(c => c.method === 'PUT').length, 1);
    await fire(root, 'submit');
    assert.equal(h.calls.filter(c => c.method === 'PUT').at(-1).body.expected_token, 'fresh-token');
  }
});

test('approved question loading paginates per competency beyond 200 and keeps unavailable selections explicit', async () => {
  const oldId = '41111111-2222-4333-8444-555555555555';
  const questions = Array.from({ length: 205 }, (_, n) => ({ id: `q-${n}`, body: `Доступный вопрос ${n}` }));
  const initial = draftFixture();
  initial.blocks[0].competencies[0].question_ids = ['q-204', oldId];
  const h = await harness((_method, url) => {
    if (url.includes('/questions?')) {
      const params = new URL(url, 'https://test.invalid').searchParams;
      assert.equal(params.get('status'), 'approved');
      assert.equal(params.get('limit'), '100');
      if (params.get('competency_id') !== cid) return questionReply(url);
      const offset = Number(params.get('offset')); return questions.slice(offset, offset + 100);
    }
    if (url.endsWith(`/questions/${oldId}`)) return { body: 'Старый снятый вопрос', options: [{ body: 'Ключ не показывать', is_correct: true }] };
    return {};
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, initial);
  await openCompetency(root, 0);
  assert.match(root.textContent, /Доступный вопрос 204.*Старый снятый вопрос.*Недоступен для публикации/s);
  assert.doesNotMatch(root.textContent, /Ключ не показывать/);
  assert.ok(!root.textContent.includes(oldId));
  assert.equal(h.calls.filter(c => c.url.includes(`competency_id=${cid}`)).length, 3);
  await fire(button(root, 'Опубликовать'), 'click');
  assert.match(root.textContent, /Уберите недоступные вопросы/);
  assert.equal(h.calls.some(c => c.method === 'POST'), false);
  const row = competencyRows(root)[0];
  await fire(all(row, 'button').find(b => b.attrs['aria-label'] === 'Убрать вопрос 2'), 'click');
  await fire(button(root, 'Подтвердить удаление'), 'click');
  assert.equal(selectedQuestions(root).some(li => li.textContent.includes('Старый снятый вопрос')), false);
});

test('inactive selected competency stays named generically and visible, never silently dropped', async () => {
  const initial = draftFixture();
  const h = await harness((_method, url) => url.includes('/questions?') ? questionReply(url) : {}, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies.slice(0, 1), initial);
  assert.match(root.textContent, /Ранее выбранная компетенция вне активной карты/);
  await openCompetency(root, 1);
  assert.equal(all(root, 'select')[0].value, did);
  assert.ok(!root.textContent.includes(did));
  await fire(button(root, 'Опубликовать'), 'click');
  assert.match(root.textContent, /замените компетенции вне активной карты/);
  assert.equal(h.calls.some(c => c.method === 'POST'), false);
});

test('builder displays hard block, competency and question limits instead of silently truncating', async () => {
  const questions = Array.from({ length: 51 }, (_, n) => ({ id: `choice-${n}`, body: `Вопрос ${n}` }));
  const h = await harness((_method, url) => url.includes('/questions?') ? questions : {}, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies);
  for (let n = 0; n < 9; n++) await fire(button(root, 'Добавить блок'), 'click');
  assert.match(root.textContent, /Блоков: 10\/10 · Компетенций: 20\/20/);
  await fire(button(root, 'Добавить блок'), 'click');
  assert.match(root.textContent, /В тесте может быть от 1 до 10 блоков/);
  await fire(button(root, 'Добавить компетенцию'), 'click');
  assert.match(root.textContent, /Не более 20 компетенций/);
  assert.equal(structureNodes(root, 'competency').length, 20);
  await selectCompetency(root, 0, cid);
  const row = competencyRows(root)[0];
  for (let n = 0; n < 51; n++) {
    const checkbox = all(row, 'input').find(node => node.value === `choice-${n}`); checkbox.checked = true; await fire(checkbox, 'change');
  }
  assert.match(row.textContent, /Выбрано вопросов: 50\/50/);
  assert.match(root.textContent, /Не более 50 вопросов на компетенцию/);
  assert.equal(selectedQuestions(root).length, 50);
  assert.equal(all(row, 'input').length, 1, 'selected questions are absent from available bank');
});

test('published v1 and editable draft v2 coexist; first publication locks title and archive sends current token', async () => {
  const initial = draftFixture({ latest_published_version: 1, next_version: 2, title_locked: true });
  const h = await harness((method, url) => {
    if (url === '/api/testing/tests') return [{ id: uuid, title: 'Проверка навыков', status: 'published', version: 1,
      latest_published_version: 1, next_version: 2, has_draft: true, assignable: true, expected_token: 'list-token' }];
    if (url.includes('/questions?')) return url.includes('status=approved') ? questionReply(url) : [];
    if (url.endsWith('/draft')) return initial;
    if (method === 'POST') return {};
    throw new Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderResponsibleTesting(activeCompetencies, async () => {});
  assert.match(root.textContent, /Опубликована версия 1 · Черновик версии 2/);
  await fire(form(root, 'Редактировать черновик'), 'submit');
  const editor = form(root, 'Сохранить черновик');
  assert.equal(all(editor, 'input')[0].disabled, true);
  assert.match(editor.textContent, /После первой публикации название теста изменить нельзя/);
  assert.equal(h.calls.some(c => c.method === 'POST'), false);
  await fire(form(root, 'Архивировать тест'), 'submit');
  assert.equal(h.calls.at(-1).body.expected_token, 'token-one');
});

test('begin new draft posts the list token and opens returned draft, without touching published version', async () => {
  const h = await harness((method, url) => {
    if (url === '/api/testing/tests') return [{ id: uuid, title: 'Проверка навыков', status: 'published', version: 1,
      latest_published_version: 1, has_draft: false, assignable: true, expected_token: 'list-token' }];
    if (url.includes('/questions?')) return url.includes('status=approved') ? questionReply(url) : [];
    if (method === 'POST' && url.endsWith('/draft')) return draftFixture({ latest_published_version: 1, next_version: 2, title_locked: true });
    throw new Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderResponsibleTesting(activeCompetencies, async () => {});
  await fire(form(root, 'Создать новую версию'), 'submit');
  const posts = h.calls.filter(c => c.method === 'POST');
  assert.equal(posts.length, 1);
  assert.equal(posts[0].url, `/api/testing/tests/${uuid}/draft`);
  assert.equal(posts[0].body.expected_token, 'list-token');
  assert.ok(form(root, 'Сохранить черновик'));
  assert.match(root.textContent, /Опубликована версия 1 · Черновик версии 2/);
});

test('manager can assign published version while a draft exists, chooses an explicit version or latest-at-assignment', async () => {
  const h = await harness((_method, url) => {
    if (url.endsWith('/members')) return [{ id: did, display_name: 'Сотрудник' }];
    if (url.endsWith('/tests')) return [
      { id: uuid, title: 'Тест с черновиком', status: 'draft', has_draft: true, assignable: true, latest_published_version: 2 },
      { id: cid, title: 'Недоступный тест', status: 'published', assignable: false, latest_published_version: 1 }
    ];
    if (url.endsWith('/versions')) return [{ version: 2 }, { version: 1 }];
    return {};
  }, { roles: ['manager'] });
  const root = await h.testing.renderManagerTesting({ id: cid }, async () => {});
  assert.match(root.textContent, /Тест с черновиком/);
  assert.doesNotMatch(root.textContent, /Недоступный тест|Черновик версии/);
  const assign = form(root, 'Назначить');
  const [employee, selectedTest, version] = all(assign, 'select');
  employee.value = did; selectedTest.value = uuid;
  await fire(selectedTest, 'change');
  assert.match(version.textContent, /Версия 2.*Версия 1/);
  version.value = '1'; all(assign, 'input')[0].value = '2099-01-01T12:00';
  await fire(assign, 'submit');
  assert.equal(h.calls.at(-1).body.test_version, 1);
  assert.equal(h.calls.at(-1).body.test_id, uuid);
  version.value = '';
  await fire(assign, 'submit');
  assert.equal(Object.hasOwn(h.calls.at(-1).body, 'test_version'), false);
  assert.ok(!root.textContent.includes(uuid));
  assert.equal(h.calls.some(c => c.url.endsWith('/draft')), false);
});

test('block attempts render ordered named headings, skip empty blocks and allow unanswered submission; completed hides questions', async () => {
  const view = { test_title: 'Замороженный тест', test_version: 2, status: 'in_progress',
    competencies: [{ competency_name: 'Общение', state: 'excluded', exclusion_reason: 'cooldown_30d', available_at: '2090-01-01T12:00:00Z' }],
    questions: [{ id: 'legacy-should-not-render', body: 'Лишний плоский вопрос', options: [] }],
    blocks: [
      { title: 'Пустой блок', competencies: [{ competency_name: 'Пустая компетенция', questions: [] }] },
      { title: 'Включённый блок', competencies: [{ competency_name: 'Аналитика', questions: [
        { id: uuid, type: 'multiple', body: 'Вопрос блока', options: [{ id: cid, body: 'Ответ блока', is_correct: true }] }
      ] }] }
    ] };
  const h = await harness(method => method === 'GET' ? view : {}, { hash: `#/testing?attempt=${uuid}` });
  let root = await h.testing.renderTesting();
  assert.match(root.textContent, /Замороженный тест.*Версия 2.*Общение.*Исключена: период ожидания.*Включённый блок.*Аналитика.*Вопрос блока/s);
  assert.doesNotMatch(root.textContent, /Пустой блок|Пустая компетенция|Лишний плоский вопрос|Верный/);
  assert.ok(!root.textContent.includes(uuid));
  await fire(form(root, 'Отправить ответы'), 'submit');
  assert.equal(JSON.stringify(h.calls.at(-1).body), JSON.stringify({ answers: { [uuid]: [] } }));
  view.status = 'completed'; h.location.hash = `#/testing?attempt=${uuid}`;
  root = await h.testing.renderTesting();
  assert.doesNotMatch(root.textContent, /Вопрос блока|Ответ блока|Включённый блок/);
  assert.equal(all(root, 'input').length, 0);
  const result = h.testing.resultCards([{ assignment_id: uuid, test_title: 'Результат', test_version: 2, status: 'completed' }]);
  assert.match(result.textContent, /Версия 2/);
});

test('bank remains filterable and paginated beyond the first page', async () => {
  const h = await harness((_method, url) => {
    if (url === '/api/testing/tests') return [];
    if (url.includes('/questions?')) {
      const query = new URL(url, 'https://test.invalid').searchParams;
      if (query.get('competency_id')) return [{ id: uuid, body: 'Отфильтрованный вопрос', moderation_status: 'approved' }];
      if (query.get('offset') === '0') return Array.from({ length: 100 }, (_, n) => ({ id: `q-${n}`, body: `Банк ${n}`, moderation_status: 'approved' }));
      return [{ id: uuid, body: 'Вторая страница', moderation_status: 'approved' }];
    }
    return {};
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderResponsibleTesting(activeCompetencies);
  assert.equal(button(root, 'Предыдущая страница вопросов').disabled, true);
  await fire(button(root, 'Следующая страница вопросов'), 'click');
  assert.match(root.textContent, /Вторая страница/);
  assert.match(h.calls.at(-1).url, /offset=100/);
  assert.equal(button(root, 'Следующая страница вопросов').disabled, true);
  const filter = form(root, 'Найти вопросы');
  all(filter, 'select')[0].value = cid; all(filter, 'select')[1].value = 'approved';
  await fire(filter, 'submit');
  assert.match(h.calls.at(-1).url, /offset=0.*competency_id=.*status=approved/);
  assert.match(root.textContent, /Отфильтрованный вопрос/);
  assert.doesNotMatch(root.textContent, /Вторая страница/);
});

test('dirty test builders block archive before POST; explicit discard archives once', async () => {
  let refreshes = 0;
  const h = await harness((method, url) => {
    if (url === '/api/testing/tests') return [{ id: uuid, title: 'Тест', status: 'draft', expected_token: 'list-v1' }];
    if (url.includes('/questions?') || url.includes('/imports?')) return [];
    if (method === 'POST' && url.endsWith('/archive')) return { id: uuid };
    throw Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderResponsibleTesting(activeCompetencies, async () => { refreshes++; });
  const builder = form(root, 'Создать тест');
  all(builder, 'input')[0].value = 'Несохранённый тест';
  await fire(form(root, 'Архивировать тест'), 'submit');
  assert.equal(h.calls.filter(call => call.method === 'POST').length, 0);
  assert.equal(refreshes, 0);
  assert.equal(form(root, 'Создать тест'), builder);
  assert.match(root.textContent, /Архивация отменена.*несохранённые изменения/);
  await fire(form(root, 'Сбросить правки и архивировать'), 'submit');
  assert.equal(h.calls.filter(call => call.method === 'POST').length, 1);
  assert.equal(h.calls.at(-1).body.expected_token, 'list-v1');
  assert.equal(refreshes, 1);
});

test('dirty responsible tab blocks role switching and direct tab refresh until explicit discard', async () => {
  const h = await harness((method, url) => {
    if (url === '/api/competencies/departments') return [{ id: did, name: 'Отдел', responsible: true }];
    if (url === '/api/competencies/catalog') return { categories: [], competencies: [] };
    if (url.endsWith('/profiles') || url === '/api/testing/tests' || url.includes('/questions?') || url.includes('/imports?')) return [];
    if (method === 'POST' && url.endsWith('/profiles')) return { id: cid };
    if (url === '/api/competencies/mine' || url === '/api/testing/results') return [];
    throw Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible', 'employee'], hash: '#/competencies?tab=responsible&area=tests' });
  const root = await h.competencies.renderCompetencies();
  await fire(button(root, 'Новый тест'), 'click');
  const builder = form(root, 'Создать тест');
  const title = all(builder, 'input')[0]; title.value = 'Несохранённый';
  const employee = all(root, 'button').find(n => n.attrs.role === 'tab' && n.textContent === 'Мои компетенции');
  await fire(employee, 'click');
  assert.equal(h.location.hash, '#/competencies?tab=responsible&area=tests&test=new');
  assert.equal(form(root, 'Создать тест'), builder);
  await fire(button(root, 'Остаться'), 'click');
  assert.equal(title.value, 'Несохранённый');
  await fire(button(root, 'Обновить список тестов'), 'click');
  assert.equal(form(root, 'Создать тест'), builder);
  assert.equal(h.location.hash, '#/competencies?tab=responsible&area=tests&test=new');
  await fire(employee, 'click');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(h.location.hash, '#/competencies?tab=employee&area=tests&test=new');
  assert.equal(form(root, 'Создать тест'), undefined);
});

test('inactive approved questions remain selected with a reason but cannot be published', async () => {
  const h = await harness((_method, url) => {
    if (url.includes('/questions?')) return questionReply(url).map((q, n) => ({ ...q, is_active: n !== 0 }));
    return { body: 'Неактивный вопрос' };
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture());
  await openCompetency(root, 0);
  assert.match(root.textContent, /Неактивный вопрос.*Недоступен для публикации/s);
  assert.match(root.textContent, /Выбрано вопросов: 2\/50/);
  await fire(button(root, 'Опубликовать'), 'click');
  assert.equal(h.calls.some(c => c.method === 'POST'), false);
  assert.match(root.textContent, /Уберите недоступные вопросы/);
});

test('failed read after create never creates twice; explicit refresh is retryable and obtains a token', async () => {
  let created, reads = 0;
  const h = await harness((method, url, body) => {
    if (url.includes('/questions?')) return [];
    if (method === 'POST') { created = body; return { id: uuid }; }
    if (url.endsWith('/draft')) {
      if (++reads <= 2) throw new Error('Временная ошибка чтения');
      return { ...draftFixture(), ...created };
    }
    return {};
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies);
  all(root, 'input')[0].value = 'Тест'; all(root, 'input')[1].value = 'Блок';
  await selectCompetency(root, 0, cid); await selectCompetency(root, 1, did);
  await fire(root, 'submit');
  assert.equal(button(root, 'Создать тест').disabled, true);
  await fire(root, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  await fire(button(root, 'Обновить данные'), 'click');
  assert.ok(button(root, 'Обновить данные'));
  await fire(button(root, 'Обновить данные'), 'click');
  assert.equal(button(root, 'Сохранить черновик').disabled, false);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('successful publication remains locked even if refreshing its list fails', async () => {
  const h = await harness((_method, url) => url.includes('/questions?') ? questionReply(url) : { id: uuid, version: 1 }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture(), async () => { throw new Error('Network'); });
  await fire(button(root, 'Опубликовать'), 'click');
  assert.match(root.textContent, /Версия 1 опубликована.*обновите страницу/);
  assert.equal(button(root, 'Опубликовать').disabled, true);
  await fire(button(root, 'Опубликовать'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('an explicitly empty blocks array never falls back to legacy flat questions', async () => {
  const h = await harness(() => ({ status: 'in_progress', competencies: [], blocks: [],
    questions: [{ id: uuid, body: 'Не показывать плоский вопрос', type: 'single', options: [] }] }), { hash: `#/testing?attempt=${uuid}` });
  const root = await h.testing.renderTesting();
  assert.doesNotMatch(root.textContent, /Не показывать плоский вопрос/);
  assert.equal(all(root, 'fieldset').length, 0);
});

// This refresh really replaces the mounted tab, matching competencies.js, rather than a noop.
async function mountResponsible(h) {
  const host = el('div');
  let refreshes = 0;
  const refresh = async () => {
    refreshes++;
    host.replaceChildren(await h.testing.renderResponsibleTesting(activeCompetencies, refresh));
  };
  host.append(await h.testing.renderResponsibleTesting(activeCompetencies, refresh));
  return { host, get refreshes() { return refreshes; }, get root() { return host.children[0]; } };
}

test('opening an existing or new draft keeps the editor mounted instead of calling tab refresh', async () => {
  for (const hasDraft of [true, false]) {
    const h = await harness((_method, url) => {
      if (url === '/api/testing/tests') return [{ id: uuid, title: 'Тест', status: 'published', latest_published_version: 1,
        has_draft: hasDraft, expected_token: 'list-token' }];
      if (url.endsWith('/draft')) return draftFixture({ latest_published_version: 1, next_version: 2, title_locked: true });
      if (url.includes('/questions?')) return url.includes('status=approved') ? questionReply(url) : [];
      throw new Error(`Unexpected ${url}`);
    }, { roles: ['kk_responsible'] });
    const mounted = await mountResponsible(h);
    const root = mounted.root;
    const open = form(root, hasDraft ? 'Редактировать черновик' : 'Создать новую версию');
    await fire(open, 'submit');
    assert.equal(mounted.refreshes, 0);
    assert.equal(mounted.root, root);
    const editor = form(mounted.root, 'Сохранить черновик');
    assert.ok(editor);
    all(editor, 'textarea')[0].value = 'Несохранённое описание';
    await fire(open, 'submit');
    assert.equal(form(mounted.root, 'Сохранить черновик'), editor);
    assert.equal(all(editor, 'textarea')[0].value, 'Несохранённое описание');
    assert.equal(h.calls.filter(c => c.url.endsWith('/draft')).length, 1);
    assert.equal(mounted.refreshes, 0);
  }
});

test('draft-open conflict retains explicit real tab refresh and never retries the mutation automatically', async () => {
  const h = await harness((_method, url) => {
    if (url === '/api/testing/tests') return [{ id: uuid, title: 'Тест', status: 'published', latest_published_version: 1,
      has_draft: false, expected_token: 'list-token' }];
    if (url.endsWith('/draft')) throw Object.assign(new Error('stale'), { status: 409 });
    if (url.includes('/questions?')) return [];
    throw new Error(`Unexpected ${url}`);
  }, { roles: ['kk_responsible'] });
  const mounted = await mountResponsible(h);
  const root = mounted.root;
  const open = form(root, 'Создать новую версию');
  await fire(open, 'submit');
  assert.equal(mounted.refreshes, 0);
  assert.match(open.textContent, /Данные изменились/);
  await fire(button(open, 'Обновить данные'), 'click');
  assert.equal(mounted.refreshes, 1);
  assert.notEqual(mounted.root, root);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('bank create, approve, reject and filtering preserve dirty new and existing editors while exposing newly approved questions', async () => {
  const retiredId = 'retired-selected';
  const pendingId = 'pending-new';
  const createdId = 'created-question';
  const initial = draftFixture({ latest_published_version: 1, next_version: 2, title_locked: true });
  initial.blocks[0].competencies[0].question_ids.push(retiredId);
  const bank = [{ id: pendingId, competency_id: cid, body: 'Вопрос на утверждение', moderation_status: 'pending' }];
  const h = await harness((method, url, body) => {
    if (url === '/api/testing/tests') return [{ id: uuid, title: 'Тест', status: 'published', latest_published_version: 1,
      has_draft: true, expected_token: 'list-token' }];
    if (url.endsWith('/draft')) return method === 'PUT' ? { ...initial, ...body, expected_token: 'saved-token' } : initial;
    if (url === '/api/testing/questions' && method === 'POST') {
      bank.push({ id: createdId, competency_id: body.competency_id, body: body.body, moderation_status: 'pending' });
      return { id: createdId };
    }
    if (url.endsWith('/review')) {
      const q = bank.find(q => url.endsWith(`/questions/${q.id}/review`));
      q.moderation_status = body.decision === 'approve' ? 'approved' : 'rejected';
      return {};
    }
    if (url.endsWith(`/questions/${retiredId}`)) return { body: 'Ранее выбранный снятый вопрос' };
    if (url.includes('/questions?')) {
      const params = new URL(url, 'https://test.invalid').searchParams;
      if (params.get('competency_id') && params.get('status') === 'approved') return [
        ...questionReply(url), ...bank.filter(q => q.competency_id === params.get('competency_id') && q.moderation_status === 'approved')
      ];
      return bank.map(q => ({ ...q }));
    }
    throw new Error(`Unexpected ${method} ${url}`);
  }, { roles: ['kk_responsible'] });
  const mounted = await mountResponsible(h);
  const root = mounted.root;
  const newEditor = form(root, 'Создать тест');
  all(newEditor, 'input')[0].value = 'Несохранённый новый тест';
  all(newEditor, 'input')[1].value = 'Несохранённый новый блок';
  all(newEditor, 'textarea')[0].value = 'Описание нового теста';
  await selectCompetency(newEditor, 0, cid); await selectCompetency(newEditor, 1, did);
  await openCompetency(newEditor, 0);
  for (const qid of [`${cid}-q2`, `${cid}-q1`]) {
    const checkbox = all(competencyRows(newEditor)[0], 'input').find(n => n.value === qid);
    checkbox.checked = true; await fire(checkbox, 'change');
  }
  await fire(button(newEditor, 'Добавить блок'), 'click');
  const extraBlock = all(newEditor, 'fieldset').find(n => hasClass(n, 'cm-test-block'));
  const extraTitle = all(extraBlock, 'input')[0];
  all(extraBlock, 'input')[0].value = 'Дополнительный блок';
  await selectCompetency(newEditor, 2, 'comp-three'); await selectCompetency(newEditor, 3, 'comp-four');
  await fire(form(root, 'Редактировать черновик'), 'submit');
  const editor = form(root, 'Сохранить черновик');
  all(editor, 'input')[1].value = 'Изменённый существующий блок';
  all(editor, 'textarea')[0].value = 'Несохранённое описание черновика';
  const assertPreserved = async () => {
    assert.equal(mounted.refreshes, 0);
    assert.equal(mounted.root, root);
    assert.equal(form(root, 'Создать тест'), newEditor);
    assert.equal(form(root, 'Сохранить черновик'), editor);
    assert.equal(all(newEditor, 'input')[0].value, 'Несохранённый новый тест');
    await openBlock(newEditor, 0);
    assert.equal(all(newEditor, 'input')[1].value, 'Несохранённый новый блок');
    assert.equal(all(newEditor, 'textarea')[0].value, 'Описание нового теста');
    assert.equal(extraTitle.value, 'Дополнительный блок');
    assert.equal(structureNodes(newEditor, 'competency').length, 4);
    await openBlock(editor, 0);
    assert.equal(all(editor, 'input')[1].value, 'Изменённый существующий блок');
    assert.equal(all(editor, 'textarea')[0].value, 'Несохранённое описание черновика');
    await openCompetency(editor, 0);
    await openCompetency(newEditor, 0);
    assert.match(editor.textContent, /Ранее выбранный снятый вопрос.*Недоступен для публикации/s);
    const selected = all(newEditor, 'ol').find(n => hasClass(n, 'cm-selected-questions'));
    assert.deepEqual(selected.children.map(li => all(li, 'p')[0].textContent), ['Вопрос 2', 'Вопрос 1']);
    assert.equal(selectedQuestions(newEditor).length, 2);
    assert.equal(h.calls.filter(c => c.method === 'GET' && c.url.endsWith('/draft')).length, 1);
  };
  const questionForm = form(root, 'Сохранить вопрос');
  all(questionForm, 'select')[0].value = cid;
  all(questionForm, 'textarea')[0].value = 'Новый вопрос из формы';
  const optionTexts = all(questionForm, 'input').filter(n => !n.attrs.type);
  optionTexts[0].value = 'Да'; optionTexts[1].value = 'Нет';
  all(questionForm, 'input').find(n => n.attrs.type === 'checkbox').checked = true;
  await fire(questionForm, 'submit');
  await assertPreserved();
  const questionCard = text => all(root, 'section').find(n => all(n, 'h3').some(h => h.textContent === text));
  await fire(form(questionCard('Вопрос на утверждение'), 'Одобрить'), 'submit');
  await assertPreserved();
  const newlyApproved = all(competencyRows(editor)[0], 'input').find(n => n.value === pendingId);
  assert.ok(newlyApproved);
  assert.equal(newlyApproved.checked, false); // Approval adds a choice, never implicitly changes the test.
  newlyApproved.checked = true; await fire(newlyApproved, 'change');
  await fire(form(questionCard('Новый вопрос из формы'), 'Отклонить'), 'submit');
  await assertPreserved();
  assert.equal(selectedQuestions(editor).length, 4);
  assert.equal(all(competencyRows(editor)[0], 'input').some(n => n.value === pendingId), false);
  const filter = form(root, 'Найти вопросы');
  all(filter, 'select')[0].value = cid; all(filter, 'select')[1].value = 'approved';
  await fire(filter, 'submit');
  await assertPreserved();
  await fire(button(root, 'Обновить список тестов'), 'click');
  assert.match(root.textContent, /Сначала сохраните изменения всех открытых тестов/);
  await assertPreserved();
  await fire(editor, 'submit');
  const saved = h.calls.find(c => c.method === 'PUT').body;
  assert.equal(saved.description, 'Несохранённое описание черновика');
  assert.equal(saved.blocks[0].title, 'Изменённый существующий блок');
  assert.equal(JSON.stringify(saved.blocks[0].competencies[0].question_ids), JSON.stringify([`${cid}-q1`, `${cid}-q2`, retiredId, pendingId]));
  assert.equal(mounted.refreshes, 0);
});

test('refreshing question choices keeps selected controls visible during loading and keeps dirty state on failure', async () => {
  const gate = deferred();
  let delayed = false;
  const h = await harness((_method, url) => {
    if (url.includes('/questions?')) return delayed ? gate.promise : questionReply(url);
    throw new Error(`Unexpected ${url}`);
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture());
  await openCompetency(root, 0);
  all(root, 'textarea')[0].value = 'Изменения остаются';
  delayed = true;
  const loading = root.refreshQuestionChoices();
  assert.match(root.textContent, /Выбор и порядок сохранены/);
  assert.equal(selectedQuestions(root).length, 2);
  assert.ok(all(competencyRows(root)[0], 'input').every(n => n.disabled));
  gate.reject(new Error('Ошибка загрузки банка'));
  await loading;
  assert.match(root.textContent, /Ошибка загрузки банка/);
  assert.equal(all(root, 'textarea')[0].value, 'Изменения остаются');
  assert.equal(root.hasUnsavedChanges(), true);
  assert.equal(selectedQuestions(root).length, 2);
});

test('local question-create conflict refresh unlocks retry without replacing a dirty tab or automatically posting', async () => {
  const h = await harness((method, url) => {
    if (method === 'POST') throw Object.assign(new Error('stale'), { status: 409 });
    if (url === '/api/testing/tests' || url.includes('/questions?')) return [];
    throw new Error(`Unexpected ${url}`);
  }, { roles: ['kk_responsible'] });
  const mounted = await mountResponsible(h);
  const root = mounted.root;
  all(form(root, 'Создать тест'), 'input')[0].value = 'Не терять';
  const create = form(root, 'Сохранить вопрос');
  all(create, 'select')[0].value = cid;
  all(create, 'textarea')[0].value = 'Вопрос';
  all(create, 'input').filter(n => !n.attrs.type).forEach((n, i) => n.value = `Вариант ${i + 1}`);
  all(create, 'input').find(n => n.attrs.type === 'checkbox').checked = true;
  await fire(create, 'submit');
  assert.equal(button(create, 'Сохранить вопрос').disabled, true);
  await fire(button(create, 'Обновить данные'), 'click');
  assert.equal(button(create, 'Сохранить вопрос').disabled, false);
  assert.equal(mounted.refreshes, 0);
  assert.equal(mounted.root, root);
  assert.equal(all(form(root, 'Создать тест'), 'input')[0].value, 'Не терять');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('new-test conflict can explicitly refresh its warned-about editor without a dirty-guard deadlock', async () => {
  const h = await harness(method => {
    if (method === 'POST') throw Object.assign(new Error('stale'), { status: 409 });
    return [];
  }, { roles: ['kk_responsible'] });
  const mounted = await mountResponsible(h);
  const root = mounted.root;
  const editor = form(root, 'Создать тест');
  all(editor, 'input')[0].value = 'Новый тест'; all(editor, 'input')[1].value = 'Блок';
  await selectCompetency(editor, 0, cid); await selectCompetency(editor, 1, did);
  await fire(editor, 'submit');
  assert.match(editor.textContent, /Несохранённые изменения будут заменены/);
  assert.equal(mounted.refreshes, 0);
  await fire(button(editor, 'Обновить данные'), 'click');
  assert.equal(mounted.refreshes, 1);
  assert.notEqual(mounted.root, root);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('stage3 mounts only the selected detail for 10 blocks / 20 model competencies; selection is clean and GET-only', async () => {
  const competencies = Array.from({ length: 20 }, (_, i) => ({ competency_id: `skill-${i}`, name: `Навык ${i}` }));
  const initial = draftFixture({ blocks: Array.from({ length: 10 }, (_, bi) => ({ title: `Блок ${bi + 1}`,
    competencies: competencies.slice(bi * 2, bi * 2 + 2).map(c => ({ competency_id: c.competency_id, question_ids: [] })) })) });
  const h = await harness(() => [], { roles: ['kk_responsible'], hash: `${testsHash}&test=${uuid}` });
  const root = await h.testing.renderTestBuilder(competencies, initial);
  assert.equal(competencyRows(root).length, 0);
  const stamp = root.getChangeStamp(), calls = h.calls.length;
  for (const index of [19, 0, 7, 3]) {
    await openCompetency(root, index);
    assert.equal(competencyRows(root).length, 1);
    assert.equal(all(root, 'select').length, 1);
    assert.equal(all(root, 'select')[0].value, competencies[index].competency_id);
  }
  assert.equal(structureNodes(root, 'competency').length, 20);
  assert.equal(root.getChangeStamp(), stamp);
  assert.equal(root.hasUnsavedChanges(), false);
  assert.equal(h.calls.length, calls);
  const params = new URLSearchParams(h.location.hash.split('?')[1]);
  for (const [key, value] of new URLSearchParams(testsHash.split('?')[1])) assert.equal(params.get(key), value);
  assert.equal(params.get('test'), uuid);
  assert.ok(params.get('test_ui_block')); assert.ok(params.get('test_ui_comp'));
});

test('stage3 model values and UI identity survive unmount/reorder/save; payload contains only the original API contract', async () => {
  const initial = draftFixture();
  const h = await harness((method, url, body) => url.includes('/questions?') ? questionReply(url) :
    method === 'PUT' ? { ...initial, ...body, expected_token: 'new-token' } : {}, { roles: ['kk_responsible'], hash: testsHash });
  const root = await h.testing.renderTestBuilder(activeCompetencies, initial);
  const originalKeys = structureNodes(root, 'competency').map(n => n.attrs['data-ui-key']);
  all(root, 'input')[1].value = 'Новое название блока';
  await openCompetency(root, 0);
  const chosen = all(root, 'input').find(n => n.value === `${cid}-q3`);
  chosen.checked = true; await fire(chosen, 'change');
  await fire(button(root, 'Компетенция вниз'), 'click');
  assert.equal(structureNodes(root, 'competency')[1].attrs['data-ui-key'], originalKeys[0]);
  await openCompetency(root, 0);
  await openCompetency(root, 1);
  assert.equal(selectedQuestions(root).length, 3);
  const url = h.location.hash;
  await fire(root, 'submit');
  assert.equal(root.hasUnsavedChanges(), false);
  assert.equal(h.location.hash, url);
  assert.equal(structureNodes(root, 'competency')[1].attrs['data-ui-key'], originalKeys[0]);
  assert.equal(competencyRows(root).length, 1);
  const sent = h.calls.find(c => c.method === 'PUT').body;
  assert.deepEqual(Object.keys(sent).sort(), ['blocks', 'description', 'expected_token', 'title']);
  assert.deepEqual(Object.keys(sent.blocks[0]).sort(), ['competencies', 'title']);
  assert.deepEqual(Object.keys(sent.blocks[0].competencies[0]).sort(), ['competency_id', 'question_ids']);
  assert.equal(sent.blocks[0].title, 'Новое название блока');
  assert.equal(sent.blocks[0].competencies[1].question_ids.at(-1), `${cid}-q3`);
});

test('stage3 stale node URLs explicitly fall back instead of pretending that client keys survive reload', async () => {
  const h = await harness((_m, url) => questionReply(url), { roles: ['kk_responsible'],
    hash: `${testsHash}&test=${uuid}&test_ui_block=old-instance&test_ui_comp=old-row` });
  const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture());
  assert.match(root.textContent, /Выбор элемента из прежнего редактора недоступен/);
  assert.equal(all(root, 'select').length, 0);
  assert.equal(h.location.hash, `${testsHash}&test=${uuid}&test_ui_block=old-instance&test_ui_comp=old-row`);
  await openCompetency(root, 0);
  assert.doesNotMatch(h.location.hash, /old-instance|old-row/);
  assert.equal(root.hasUnsavedChanges(), false);
});

test('stage3 off-panel validation opens first invalid block/competency without a POST or native hidden control', async () => {
  const initial = draftFixture();
  initial.blocks[0].competencies[1].question_ids = [];
  const h = await harness((_m, url) => questionReply(url), { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, initial);
  await openCompetency(root, 0);
  await fire(button(root, 'Опубликовать'), 'click');
  assert.equal(all(root, 'select')[0].value, did);
  assert.match(root.textContent, /минимум два утверждённых вопроса/);
  assert.equal(h.calls.some(c => c.method !== 'GET'), false);
  await openBlock(root, 0);
  all(root, 'input')[1].value = '';
  await openCompetency(root, 0);
  await fire(root, 'submit');
  assert.equal(all(root, 'select').length, 0);
  assert.equal(all(root, 'input')[1].attrs.name, 'block-title');
  assert.match(root.textContent, /Укажите название каждого блока/);
});

test('stage3 delayed competency A refresh updates only its model while selected B remains mounted', async () => {
  const gate = deferred(); let delayed = false;
  const h = await harness((_m, url) => delayed && url.includes(`competency_id=${cid}`) ? gate.promise : questionReply(url),
    { roles: ['kk_responsible'], hash: testsHash });
  const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture());
  await openCompetency(root, 0); delayed = true;
  const pending = root.refreshQuestionChoices();
  await openCompetency(root, 1);
  const row = competencyRows(root)[0], url = h.location.hash;
  gate.resolve(questionSet(cid).map(q => ({ ...q, body: 'Ответ запоздалого A' }))); await pending;
  assert.equal(competencyRows(root)[0], row);
  assert.equal(h.location.hash, url);
  assert.equal(all(root, 'select')[0].value, did);
  assert.doesNotMatch(row.textContent, /Ответ запоздалого A/);
  await openCompetency(root, 0);
  assert.match(root.textContent, /Ответ запоздалого A/);
  assert.equal(root.hasUnsavedChanges(), false);
});

test('stage3 deletion while question GET is pending retires that model identity and prevents pagination/detail followups', async () => {
  const gate = deferred(); let delayed = false;
  const initial = draftFixture();
  initial.blocks[0].competencies.push({ competency_id: 'comp-three', question_ids: ['removed-question'] });
  const h = await harness((_m, url) => {
    if (url.includes('competency_id=comp-three') && delayed) return gate.promise;
    if (url.includes('/questions?')) return questionReply(url);
    return { body: 'Недоступный вопрос' };
  }, { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, initial);
  delayed = true; const pending = root.refreshQuestionChoices();
  await openCompetency(root, 2);
  await fire(button(root, 'Удалить компетенцию'), 'click');
  await fire(button(root, 'Подтвердить удаление'), 'click');
  const selected = structureNodes(root, 'competency').find(n => n.attrs['aria-pressed'] === 'true').attrs['data-ui-key'];
  const calls = h.calls.length;
  gate.resolve(Array.from({ length: 100 }, (_, i) => ({ id: `late-${i}`, body: 'Запоздалый удалённый вопрос' })));
  await pending;
  assert.equal(h.calls.length, calls);
  assert.equal(structureNodes(root, 'competency').length, 2);
  assert.equal(structureNodes(root, 'competency').find(n => n.attrs['aria-pressed'] === 'true').attrs['data-ui-key'], selected);
  assert.doesNotMatch(root.textContent, /Запоздалый удалённый вопрос/);
});

test('stage3 detached competency selector cannot change the model after switching to another detail', async () => {
  const h = await harness((_m, url) => questionReply(url), { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, draftFixture());
  await openCompetency(root, 0);
  const oldSelect = all(root, 'select')[0];
  await openCompetency(root, 1);
  const stamp = root.getChangeStamp(), calls = h.calls.length;
  oldSelect.value = 'comp-three'; await fire(oldSelect, 'change');
  assert.equal(root.getChangeStamp(), stamp);
  assert.equal(h.calls.length, calls);
  assert.equal(all(root, 'select')[0].value, did);
});

test('stage3 block deletion cancellation and moved target confirmation use immutable UI identity', async () => {
  const initial = draftFixture();
  initial.blocks.push({ title: 'Другой блок', competencies: activeCompetencies.slice(2).map(c => ({ competency_id: c.competency_id, question_ids: [] })) });
  const h = await harness((_m, url) => questionReply(url), { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, initial);
  const original = structureNodes(root, 'block')[0].attrs['data-ui-key'], stamp = root.getChangeStamp();
  await fire(button(root, 'Удалить блок'), 'click');
  const cancelled = button(root, 'Подтвердить удаление');
  await fire(button(root, 'Отмена удаления'), 'click'); await fire(cancelled, 'click');
  assert.equal(root.getChangeStamp(), stamp);
  await fire(button(root, 'Удалить блок'), 'click');
  const confirm = button(root, 'Подтвердить удаление');
  await fire(button(root, 'Блок вниз'), 'click');
  await fire(confirm, 'click');
  assert.equal(structureNodes(root, 'block').length, 1);
  assert.notEqual(structureNodes(root, 'block')[0].attrs['data-ui-key'], original);
  assert.match(root.textContent, /Другой блок/);
});

test('stage3 old destructive callbacks cannot mutate during external archive lock, pending save, or after save reconciliation', async () => {
  for (const lock of ['external', 'save']) {
    const gate = deferred(), started = deferred(); let external = false;
    const initial = draftFixture();
    const h = await harness((method, url, body) => {
      if (url.includes('/questions?')) return questionReply(url);
      if (method === 'PUT') { started.resolve(); return gate.promise.then(() => ({ ...initial, ...body, expected_token: 'saved' })); }
    }, { roles: ['kk_responsible'] });
    const root = await h.testing.renderTestBuilder(activeCompetencies, initial, undefined, undefined, { externalLocked: () => external });
    await openCompetency(root, 0); await fire(button(root, 'Убрать вопрос'), 'click');
    const oldConfirm = button(root, 'Подтвердить удаление'), stamp = root.getChangeStamp();
    let pending;
    if (lock === 'external') { external = true; root.syncExternalLock(); }
    else { pending = fire(root, 'submit'); await started.promise; }
    await fire(oldConfirm, 'click');
    assert.equal(root.getChangeStamp(), stamp);
    assert.equal(selectedQuestions(root).length, 2);
    if (pending) { gate.resolve(); await pending; await fire(oldConfirm, 'click'); assert.equal(selectedQuestions(root).length, 2); }
    else { external = false; root.syncExternalLock(); await fire(oldConfirm, 'click'); assert.equal(selectedQuestions(root).length, 1); }
  }
});

test('stage3 competency and question deletion select a safe neighbor and preserve ordered selections until explicit confirm', async () => {
  const initial = draftFixture();
  initial.blocks[0].competencies.push({ competency_id: 'comp-three', question_ids: [] });
  const h = await harness((_m, url) => questionReply(url), { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder(activeCompetencies, initial);
  await openCompetency(root, 0);
  await fire(button(root, 'Убрать вопрос'), 'click');
  assert.equal(selectedQuestions(root).length, 2);
  await fire(button(root, 'Отмена удаления'), 'click');
  assert.equal(selectedQuestions(root).length, 2);
  await fire(button(root, 'Удалить компетенцию'), 'click');
  await fire(button(root, 'Компетенция вниз'), 'click');
  await fire(button(root, 'Подтвердить удаление'), 'click');
  assert.equal(structureNodes(root, 'competency').length, 2);
  assert.equal(all(root, 'select')[0].value, 'comp-three');
  assert.equal(button(root, 'Удалить компетенцию').disabled, true);
});

test('stage3 editor hides registry only for authoring, guarded back restores accepted registry with unrelated params', async () => {
  const { h, root } = await testsHarness(undefined, `${testsHash}&test=${uuid}`);
  const registry = all(root).find(n => hasClass(n, 'kk-tests-registry'));
  assert.equal(registry.hidden, true);
  assert.ok(hasClass(all(root).find(n => hasClass(n, 'kk-tests-layout')), 'kk-tests-editor-layout'));
  all(testEditors(root)[0], 'textarea')[0].value = 'Правки';
  await fire(all(root, 'a').find(n => n.textContent === '← К реестру тестов'), 'click');
  await fire(button(root, 'Остаться'), 'click');
  assert.equal(registry.hidden, true); assert.equal(testEditors(root).length, 1);
  await fire(all(root, 'a').find(n => n.textContent === '← К реестру тестов'), 'click');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(registry.hidden, false); assert.equal(testEditors(root).length, 0);
  assert.equal(h.location.hash, testsHash);
});

test('stage3 empty active map renders a human explanation and disabled competency controls without crashes', async () => {
  const h = await harness(() => [], { roles: ['kk_responsible'] });
  const root = await h.testing.renderTestBuilder([]);
  assert.match(root.textContent, /Нет компетенций активной утверждённой карты/);
  assert.equal(button(root, 'Добавить компетенцию').disabled, true);
  await openCompetency(root, 0);
  assert.equal(all(root, 'select')[0].disabled, true);
  await fire(root, 'submit');
  assert.equal(h.calls.length, 0);
});
