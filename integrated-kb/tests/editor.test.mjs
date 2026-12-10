// Run: node --experimental-vm-modules --test tests/*.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

class Node {
  constructor(tag, attrs = {}) {
    this.tag = tag; this.children = []; this.events = {}; this.style = {};
    this.attrs = attrs; this.value = attrs.value || ''; this.disabled = attrs.disabled != null;
    for (const [key, value] of Object.entries(attrs)) {
      if (key.startsWith('on')) this.addEventListener(key.slice(2), value);
    }
  }
  append(...children) { this.children.push(...children.flat().filter(c => c != null && c !== false)); }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  add(child) { this.append(child); }
  addEventListener(type, fn) { (this.events[type] ||= []).push(fn); }
  dispatchEvent(event) { for (const fn of this.events[event.type] || []) fn(event); }
  focus() { this.focused = true; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  get textContent() { return this.children.map(c => c instanceof Node ? c.textContent : String(c)).join(''); }
  set textContent(value) { this.replaceChildren(value); }
}
const el = (tag, attrs, ...children) => { const node = new Node(tag, attrs); node.append(...children); return node; };
const all = (root, tag) => [root, ...root.children.filter(c => c instanceof Node).flatMap(c => all(c, tag))]
  .filter(n => !tag || n.tag === tag);
const button = (root, label) => all(root, 'button').find(n => n.textContent === label);
const fire = async (node, event = 'click') => {
  assert.ok(node);
  // Intentionally exercise handlers even for disabled controls: they must guard POST too.
  for (const fn of node.events[event] || []) await fn();
};

const comp = { id: 'comp', code: 'K1', name: 'Аналитика' };
const extra = { id: 'extra', code: 'K2', name: 'Общение' };
const third = { id: 'third', code: 'K3', name: 'Оценка' };
const choices = (competencies = [comp], rest = {}) => ({ competencies, reason: null, additional_limit: 50, ...rest });

async function harness({ spaces = [], tree = [], existing = null, error = null, respond = null,
  content = '<p>Не потерять</p>',
  options = choices(), viewPage = false, types = [] } = {}) {
  if (existing) existing = { current_version: 1, ...existing };
  const calls = [], alerts = [], routes = [], editorPages = [];
  const main = el('div'), modal = el('div');
  const location = { hash: '#/editor' };
  const context = vm.createContext({ location, Event, alert: text => alerts.push(text), history: { back() {} },
    document: { getElementById: () => modal } });
  const state = { cache: {}, csrf: 'stub-csrf', user: { roles: ['admin'] } };
  let pdfDialog;
  const modules = {
    '../app.js': { state, $, el, api, navigate: hash => routes.push(hash), loadTree: async () => {} },
    '../editor.js': { createEditor: (_html, pageId) => {
      editorPages.push(pageId);
      const root = el('div');
      root.isConnected = true;
      return { toolbar: el('div'), root, getHTML: () => content, setHTML: html => { content = html; } };
    } },
    '../pdf_import.js': {
      createPDFImportClient: () => ({}), openPDFImport: config => { pdfDialog = config; return config; },
      collectPendingRevisions: (html, pending, space) => Object.fromEntries([...pending]
        .filter(([id, token]) => token.space_id === space && html.includes(`data-pdf-id="${id}"`))
        .map(([id, token]) => [id, token.revision]))
    },
    '../labels.js': { renderLabelsField: () => ({ node: el('div'), getLabels: () => [] }) },
    '../highlight.js': { highlightAllIn() {} }
  };
  function $(selector) { assert.equal(selector, '#main'); return main; }
  async function api(method, url, body) {
    calls.push({ method, url, body });
    if (method === 'GET' && url === '/api/admin/spaces') return spaces;
    if (method === 'GET' && url === '/api/tree') return tree;
    if (method === 'GET' && url === '/api/article-types') return types;
    if (method === 'GET' && url.endsWith('/article-competency-options')) return typeof options === 'function' ? options(url) : options;
    if (respond) return respond(method, url, body);
    if (error) throw typeof error === 'string' ? new Error(error) : error;
    if (url.startsWith('/api/moderation/submit/')) return { request_id: 'approval' };
    return { ok: true, id: 'created', current_version: method === 'PUT' ? (existing?.current_version || 1) + 1 : 1 };
  }
  const cache = new Map();
  async function load(spec) {
    if (!cache.has(spec)) {
      assert.ok(modules[spec], spec);
      const exports = modules[spec];
      const mod = new vm.SyntheticModule(Object.keys(exports), function () {
        for (const [key, value] of Object.entries(exports)) this.setExport(key, value);
      }, { context });
      await mod.link(() => {}); await mod.evaluate(); cache.set(spec, mod);
    }
    return cache.get(spec);
  }
  const source = await readFile(new URL(`../static/js/views/${viewPage ? 'page' : 'editor'}.js`, import.meta.url), 'utf8');
  const mod = new vm.SourceTextModule(source, { context, importModuleDynamically: load });
  await mod.link(load); await mod.evaluate();
  if (viewPage) return { root: await mod.namespace.renderPage('page'), modal, calls };
  const root = await mod.namespace.renderEditor(existing);
  await fire(button(root, '⚙️ Настройки'));
  const [space, parent] = all(modal, 'select');
  return { root, space, parent, calls, alerts, routes, editorPages, location, pdfDialog: () => pdfDialog,
    articleType: all(root, 'select').find(n => n.attrs.id === 'article-type'),
    competency: all(root, 'select').find(n => n.attrs.id === 'article-competency'),
    additional: all(root, 'select').find(n => n.attrs.id === 'article-additional-competency') };
}

test('new editor offers only explicitly writable spaces, preserves create then moderation', async () => {
  const h = await harness({ spaces: [
    { id: 'read', name: 'Чтение', can_create: false },
    { id: 'unknown', name: 'Без признака' },
    { id: 'edit', name: 'Редактор', can_create: true }
  ] });
  assert.deepEqual(h.space.children.map(n => n.value), ['edit']);
  assert.equal(h.space.value, 'edit');
  assert.equal(h.space.disabled, false);
  assert.equal(button(h.root, 'Сохранить').disabled, false);
  assert.ok(h.calls.some(c => c.url === '/api/spaces/edit/article-competency-options'));
  h.competency.value = 'comp';
  await fire(button(h.root, '📤 На модерацию'));
  const writes = h.calls.filter(c => c.method === 'POST');
  assert.deepEqual(writes.map(c => c.url), ['/api/pages', '/api/moderation/submit/created']);
  assert.equal(writes[0].body.space_id, 'edit');
  assert.equal(writes[0].body.parent_id, null);
  assert.equal(writes[0].body.competency_id, 'comp');
  assert.deepEqual(h.routes, ['#/page/created']);
});

test('empty or read-only spaces explain permissions, disable both actions and never POST', async () => {
  for (const spaces of [[], [{ id: 'read', name: 'Чтение', can_create: false }], [{ id: 'old', name: 'Без признака' }]]) {
    const h = await harness({ spaces });
    assert.match(h.root.textContent, /Нет пространств.*права редактора/);
    for (const label of ['Сохранить', '📤 На модерацию']) {
      assert.equal(button(h.root, label).disabled, true);
      await fire(button(h.root, label));
    }
    assert.equal(h.calls.filter(c => c.method !== 'GET').length, 0);
    assert.ok(!h.calls.some(c => c.url.endsWith('/article-competency-options')));
  }
});

test('changing space resets parent to root and replaces options before save', async () => {
  const h = await harness({ spaces: ['a', 'b'].map(id => ({ id, name: id, can_create: true })),
    tree: [{ id: 'pa', space_id: 'a', title: 'A' }, { id: 'pb', space_id: 'b', title: 'B' }] });
  assert.deepEqual(h.parent.children.map(n => n.value), ['', 'pa']);
  h.parent.value = 'pa'; h.space.value = 'b'; await fire(h.space, 'change');
  assert.equal(h.parent.value, '');
  assert.deepEqual(h.parent.children.map(n => n.value), ['', 'pb']);
  await fire(button(h.root, 'Сохранить'));
  const write = h.calls.find(c => c.method === 'POST');
  assert.equal(write.body.space_id, 'b'); assert.equal(write.body.parent_id, null);
});

test('existing article keeps its space fixed, excludes itself from parents and enforces can_edit', async () => {
  for (const can_edit of [true, false, undefined]) {
    const h = await harness({ spaces: [
      { id: 'a', name: 'A', can_create: true }, { id: 'b', name: 'B', can_create: true }],
      existing: { id: 'page', space_id: 'b', parent_id: 'parent', can_edit },
      tree: [{ id: 'page', space_id: 'b', title: 'Self' }, { id: 'parent', space_id: 'b', title: 'Parent' }] });
    assert.equal(h.space.disabled, true); assert.equal(h.space.value, 'b');
    assert.deepEqual(h.space.children.map(n => n.value), ['b']);
    assert.deepEqual(h.parent.children.map(n => n.value), ['', 'parent']);
    assert.equal(h.parent.value, 'parent');
    assert.equal(button(h.root, 'Сохранить').disabled, can_edit !== true);
    // Even a programmatic select change must not attempt a move.
    h.space.value = 'a';
    await fire(button(h.root, 'Сохранить'));
    const writes = h.calls.filter(c => c.method !== 'GET');
    if (can_edit === true) {
      assert.equal(writes.length, 1); assert.equal(writes[0].method, 'PUT');
      assert.equal(writes[0].body.space_id, 'b');
      assert.ok(h.calls.some(c => c.url === '/api/pages/page/article-competency-options'));
    } else {
      assert.equal(writes.length, 0); assert.match(h.root.textContent, /Нет прав на редактирование/);
    }
  }
});

test('revoked write permission is explained in Russian, leaves content open and never submits', async () => {
  for (const error of ['Space access denied', 'Page access denied']) {
    const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }], error });
    h.competency.value = 'comp';
    await fire(button(h.root, '📤 На модерацию'));
    assert.match(h.alerts[0], /Нет прав на сохранение.*Скопируйте введённый текст/);
    assert.doesNotMatch(h.alerts[0], /access denied/);
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
    assert.equal(h.calls.some(c => c.url.startsWith('/api/moderation/')), false);
    assert.deepEqual(h.routes, []);
  }
});

test('draft competency is optional, but moderation validates before creating or updating any article', async () => {
  const spaces = [{ id: 'a', name: 'A', can_create: true }];
  for (const existing of [null, { id: 'page', space_id: 'a', can_edit: true }]) {
    const h = await harness({ spaces, existing });
    assert.match(h.root.textContent, /Основная компетенция.*Не выбрана \(только черновик\)/);
    await fire(button(h.root, '📤 На модерацию'));
    assert.equal(h.calls.filter(c => c.method !== 'GET').length, 0);
    assert.match(h.alerts[0], /выберите активную основную компетенцию/);
    await fire(button(h.root, 'Сохранить'));
    const body = h.calls.find(c => c.method !== 'GET').body;
    if (existing) assert.ok(!('competency_id' in body));
    else assert.equal(body.competency_id, null);
  }
});

test('inactive historical selection is readable, preserved on save and reload, but cannot go to moderation', async () => {
  const h = await harness({ spaces: [{ id: 'a', name: 'A' }], existing: { id: 'page', space_id: 'a', can_edit: true,
    competency_id: 'old-id', competency: { id: 'old-id', code: 'OLD', name: 'Историческая компетенция' } } });
  assert.equal(h.competency.value, 'old-id');
  assert.match(h.competency.textContent, /Историческая компетенция — Вне действующей КК/);
  assert.doesNotMatch(h.competency.textContent, /old-id/);
  assert.equal(h.competency.children.at(-1).disabled, true);
  await fire(button(h.root, 'Обновить варианты'));
  assert.equal(h.competency.value, 'old-id');
  await fire(button(h.root, '📤 На модерацию'));
  assert.equal(h.calls.filter(c => c.method !== 'GET').length, 0);
  await fire(button(h.root, 'Сохранить'));
  const body = h.calls.find(c => c.method === 'PUT').body;
  assert.ok(!('competency_id' in body) && !('additional_competency_ids' in body) && !('expected_version' in body));
});

test('options reload does not silently erase a newly unavailable selection or permit invalid draft save', async () => {
  let active = true;
  const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }],
    options: () => choices(active ? [comp] : [], { reason: active ? null : 'empty_pool' }) });
  h.competency.value = 'comp'; active = false;
  await fire(button(h.root, 'Обновить варианты'));
  assert.equal(h.competency.value, 'comp');
  assert.match(h.competency.textContent, /Аналитика — Вне действующей КК/);
  await fire(button(h.root, 'Сохранить'));
  assert.equal(h.calls.filter(c => c.method !== 'GET').length, 0);
  h.competency.value = ''; await fire(button(h.root, 'Сохранить'));
  assert.equal(h.calls.find(c => c.method === 'POST').body.competency_id, null);
});

test('authoritative moderation competency conflict is localized without dropping the editor content', async () => {
  const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }],
    error: Object.assign(new Error('Article competency required'), { code: 'article_competency_required', status: 409 }) });
  h.competency.value = 'comp';
  await fire(button(h.root, '📤 На модерацию'));
  assert.match(h.alerts[0], /Для модерации выберите активную основную компетенцию/);
  assert.doesNotMatch(h.alerts[0], /Черновик сохранён/);
  assert.deepEqual(h.routes, []);
});

test('created draft survives moderation 409: changed competency updates the same article and bound video before retry', async () => {
  let attempts = 0;
  const content = '<p>Не потерять</p><video controls src="/api/videos/11111111-1111-4111-8111-111111111111"></video>';
  const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }, { id: 'b', name: 'B', can_create: true }],
    content, options: choices([comp, { id: 'new-comp', code: 'K2', name: 'Новая компетенция' }]),
    respond: (method, url) => {
      if (url.startsWith('/api/moderation/submit/')) {
        if (++attempts === 1) throw Object.assign(new Error('Article competency required'), { status: 409, code: 'article_competency_required' });
        return { request_id: 'approval' };
      }
      assert.ok((method === 'POST' && url === '/api/pages') || (method === 'PUT' && url === '/api/pages/created'));
      return { ok: true, id: 'created', current_version: method === 'PUT' ? 2 : 1 };
    } });
  h.competency.value = 'comp';
  await fire(button(h.root, '📤 На модерацию'));
  assert.match(h.alerts[0], /Черновик сохранён, но не отправлен на модерацию: Для модерации выберите активную/);
  assert.deepEqual(h.routes, []);
  assert.equal(h.space.disabled, true);
  assert.equal(button(h.root, 'Сохранить').disabled, false);
  assert.equal(button(h.root, '📤 На модерацию').disabled, false);
  h.competency.value = 'new-comp';
  // A created article cannot accidentally move spaces on retry, even programmatically.
  h.space.value = 'b';
  await fire(button(h.root, '📤 На модерацию'));
  const writes = h.calls.filter(c => c.method !== 'GET');
  assert.deepEqual(writes.map(c => [c.method, c.url]), [
    ['POST', '/api/pages'], ['POST', '/api/moderation/submit/created'],
    ['PUT', '/api/pages/created'], ['POST', '/api/moderation/submit/created']
  ]);
  assert.equal(writes[2].body.competency_id, 'new-comp');
  assert.equal(writes[2].body.expected_version, 1);
  assert.ok(!('additional_competency_ids' in writes[2].body));
  assert.equal(writes[3].body.expected_version, 2);
  assert.equal(writes[2].body.space_id, 'a');
  assert.equal(writes[0].body.content, content);
  assert.equal(writes[2].body.content, content);
  assert.deepEqual(h.editorPages, [null], 'keep the mounted video editor; no identity setter exists in the current helper');
  assert.equal(h.alerts[1], 'Статья отправлена на модерацию!');
  assert.deepEqual(h.routes, ['#/page/created']);
});

test('Save after successful creation and failed moderation PUTs the existing draft without submitting again', async () => {
  const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }], respond: (method, url) => {
    if (url.startsWith('/api/moderation/submit/')) throw Object.assign(new Error('stale'), { status: 409 });
    return { ok: true, id: 'created', current_version: method === 'PUT' ? 2 : 1 };
  } });
  h.competency.value = 'comp';
  await fire(button(h.root, '📤 На модерацию'));
  assert.match(h.alerts[0], /Черновик сохранён, но не отправлен на модерацию/);
  assert.deepEqual(h.routes, []);
  h.competency.value = '';
  await fire(button(h.root, 'Сохранить'));
  const writes = h.calls.filter(c => c.method !== 'GET');
  assert.deepEqual(writes.map(c => [c.method, c.url]), [
    ['POST', '/api/pages'], ['POST', '/api/moderation/submit/created'], ['PUT', '/api/pages/created']
  ]);
  assert.equal(writes[2].body.competency_id, null);
  assert.equal(writes[2].body.expected_version, 1);
  assert.deepEqual(h.routes, ['#/page/created']);
});

test('save actions share a busy guard while the new article POST is pending', async () => {
  let finish;
  const gate = new Promise(resolve => { finish = resolve; });
  const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }], respond: () => gate });
  h.competency.value = 'comp';
  const saving = fire(button(h.root, 'Сохранить'));
  await fire(button(h.root, 'Сохранить'));
  await fire(button(h.root, '📤 На модерацию'));
  assert.equal(h.calls.filter(c => c.method !== 'GET').length, 1);
  finish({ id: 'created', current_version: 1 });
  await saving;
  assert.deepEqual(h.routes, ['#/page/created']);
});

const space = [{ id: 'a', name: 'A', can_create: true }];
const change = async (control, value) => { control.value = value; await fire(control, 'change'); };
const add = async (h, id) => {
  await change(h.additional, id);
  await fire(button(h.root, 'Добавить'));
};
const remove = (h, name) => fire(all(h.root, 'button').find(n => n.attrs['aria-label']?.includes(name)));
const writes = h => h.calls.filter(c => c.method !== 'GET');

test('labeled native controls prevent duplicate choices and allow an atomic role swap', async () => {
  const h = await harness({ spaces: space, options: choices([comp, extra, third]), existing: {
    id: 'page', space_id: 'a', can_edit: true, competency_id: comp.id, competency: comp, additional_competencies: [extra]
  } });
  assert.equal(all(h.root, 'label').filter(n => n.attrs.for === h.additional.attrs.id).length, 1);
  assert.ok(!h.competency.children.some(n => n.value === extra.id));
  assert.ok(!h.additional.children.some(n => n.value === comp.id));
  await add(h, third.id);
  await add(h, third.id); // Programmatic duplicate is ignored as well.
  await remove(h, extra.name);
  await change(h.competency, extra.id);
  await add(h, comp.id);
  await fire(button(h.root, 'Сохранить'));
  assert.equal(writes(h).length, 1);
  assert.equal(writes(h)[0].body.competency_id, extra.id);
  assert.equal(writes(h)[0].body.expected_version, 1);
  assert.equal(JSON.stringify(writes(h)[0].body.additional_competency_ids), JSON.stringify([third.id, comp.id]));
  assert.ok(!('additional_competencies' in writes(h)[0].body));
  assert.ok(!h.calls.some(c => c.url === '/api/competencies/catalog'));
});

test('saved selection stays readable on connection error and active saved primary submits outside its map', async () => {
  for (const reason of ['no_author_department', 'no_active_map', 'empty_pool', 'network']) {
    const h = await harness({ spaces: space, options: () => {
      if (reason === 'network') throw new Error('unavailable');
      return choices([], { reason, saved_primary_id: comp.id, saved_primary_can_submit: true });
    }, existing: {
      id: 'page', space_id: 'a', can_edit: true, competency_id: comp.id, competency: comp,
      saved_primary_can_submit: true, additional_competencies: [extra]
    } });
    const message = {
      no_author_department: /нет действующего отдела/, no_active_map: /нет действующей КК/,
      empty_pool: /нет активных компетенций/, network: /Не удалось загрузить варианты/
    }[reason];
    assert.match(h.root.textContent, message);
    assert.match(h.root.textContent, reason === 'network' ? /Общение — не удалось проверить по КК/ : /Общение — Вне действующей КК/);
    await fire(button(h.root, '📤 На модерацию'));
    assert.deepEqual(writes(h).map(w => w.url), ['/api/pages/page', '/api/moderation/submit/page']);
    assert.ok(!('competency_id' in writes(h)[0].body));
    assert.ok(!('additional_competency_ids' in writes(h)[0].body));
    assert.equal(writes(h)[0].body.expected_version, 1);
    assert.equal(writes(h)[1].body.expected_version, 2);
  }
});

test('stale map conflict keeps title, parent, content and selected additions until explicit refresh and correction', async () => {
  let stale = false;
  const h = await harness({ spaces: space, tree: [{ id: 'parent', title: 'Parent', space_id: 'a' }],
    options: () => choices(stale ? [comp] : [comp, extra]), respond: () => {
      if (!stale) {
        stale = true;
        throw Object.assign(new Error('stale map'), { code: 'article_competency_options_changed' });
      }
      return { id: 'created', current_version: 1 };
    } });
  const title = all(h.root, 'input').find(n => n.attrs.class === 'editor-title-input');
  title.value = 'Не терять заголовок';
  h.parent.value = 'parent';
  await change(h.competency, comp.id);
  await add(h, extra.id);
  await fire(button(h.root, 'Сохранить'));
  assert.match(h.root.textContent, /введённые данные остались/);
  assert.deepEqual(h.routes, []);
  assert.equal(writes(h).length, 1);
  assert.equal(h.calls.filter(c => c.url.endsWith('/article-competency-options')).length, 1);
  await fire(button(h.root, 'Обновить варианты'));
  assert.match(h.root.textContent, /Общение — Вне действующей КК/);
  await fire(button(h.root, 'Сохранить'));
  assert.equal(writes(h).length, 1);
  await remove(h, extra.name);
  await fire(button(h.root, 'Сохранить'));
  assert.deepEqual(writes(h).map(w => [w.body.title, w.body.parent_id, w.body.content, w.body.competency_id]),
    Array(2).fill(['Не терять заголовок', 'parent', '<p>Не потерять</p>', comp.id]));
  assert.equal(JSON.stringify(writes(h)[1].body.additional_competency_ids), '[]');
});

test('page and history show separate snapshot text and direct submit needs no catalog on the scoped contract', async () => {
  const h = await harness({ viewPage: true, respond: (method, url) => {
    assert.equal(method, 'GET');
    if (url === '/api/pages/page') return { title: 'Article', content: '<p>Test</p>', status: 'draft',
      can_edit: true, competency: comp, saved_primary_can_submit: true,
      additional_competencies: [{ ...extra, name: '<img>Текущая' }] };
    assert.equal(url, '/api/pages/page/history');
    return [{ id: 'r1', version: 1, created_at: '2026-01-01', competency: comp,
      additional_competencies: [{ ...extra, name: '<script>Историческая' }] }];
  } });
  assert.equal(button(h.root, '📤 На модерацию').disabled, false);
  assert.match(h.root.textContent, /Основная компетенция: K1 — Аналитика/);
  assert.match(h.root.textContent, /Дополнительные компетенции:K2 — <img>Текущая/);
  assert.equal(all(h.root, 'img').length, 0);
  await fire(button(h.root, '🕘 История'));
  assert.match(h.modal.textContent, /<script>Историческая/);
  assert.equal(all(h.modal, 'script').length, 0);
});

test('lost submit response after a commit repeats only the same versioned submit, never PUT or a second page POST', async () => {
  let pending = null, approvals = 0;
  const h = await harness({ spaces: space, respond: (method, url, body) => {
    if (url === '/api/pages' && method === 'POST') return { id: 'created', current_version: 1 };
    assert.equal(url, '/api/moderation/submit/created');
    assert.equal(body.expected_version, 1);
    if (!pending) {
      approvals++;
      pending = { request_id: 'first-approval' };
      throw new TypeError('network disconnected after submit commit');
    }
    return pending;
  } });
  await change(h.competency, comp.id);
  await fire(button(h.root, '📤 На модерацию'));
  assert.match(h.alerts[0], /отправка не подтверждена/);
  const title = all(h.root, 'input').find(n => n.attrs.class === 'editor-title-input');
  title.value = 'Новая локальная правка при неизвестном статусе';
  await fire(button(h.root, '📤 На модерацию'));
  await fire(button(h.root, 'Сохранить'));
  assert.equal(writes(h).length, 2);
  assert.match(h.root.textContent, /Не удалось подтвердить отправку сохранённой версии/);
  assert.equal(title.value, 'Новая локальная правка при неизвестном статусе');
  title.value = '';
  await fire(button(h.root, '📤 На модерацию'));
  assert.deepEqual(writes(h).map(w => [w.method, w.url]), [
    ['POST', '/api/pages'], ['POST', '/api/moderation/submit/created'], ['POST', '/api/moderation/submit/created']
  ]);
  assert.equal(approvals, 1);
  assert.deepEqual(h.routes, ['#/page/created']);
});

test('changing text after a definitive submit failure saves only text and submits the new version', async () => {
  let version = 0, submissions = 0;
  const h = await harness({ spaces: space, respond: (_method, url, body) => {
    if (url.startsWith('/api/moderation/submit/')) {
      assert.equal(body.expected_version, version);
      if (++submissions === 1) throw Object.assign(new Error('Rejected before submit'), { status: 409 });
      return { request_id: 'approval' };
    }
    return { ok: true, id: 'created', current_version: ++version };
  } });
  await change(h.competency, comp.id);
  await fire(button(h.root, '📤 На модерацию'));
  const title = all(h.root, 'input').find(n => n.attrs.class === 'editor-title-input');
  title.value = 'После подтверждённого отказа';
  await fire(button(h.root, '📤 На модерацию'));
  assert.deepEqual(writes(h).map(w => w.method), ['POST', 'POST', 'PUT', 'POST']);
  const write = writes(h)[2].body;
  assert.equal(write.title, title.value);
  for (const key of ['competency_id', 'additional_competency_ids']) assert.ok(!(key in write));
  assert.equal(write.expected_version, 1);
  assert.equal(writes(h)[3].body.expected_version, 2);
});

test('stale version conflict retains local fields and refreshing options never implicitly rebases touched roles', async () => {
  const h = await harness({ spaces: space, existing: { id: 'page', can_edit: true, space_id: 'a',
    competency_id: comp.id, competency: comp, current_version: 6 },
    options: choices([comp, extra], { saved_primary_id: comp.id, saved_primary_can_submit: true }),
    respond: () => { throw Object.assign(new Error('stale'), { code: 'article_revision_conflict', status: 409 }); } });
  const title = all(h.root, 'input').find(n => n.attrs.class === 'editor-title-input');
  title.value = 'Локальные правки';
  await add(h, extra.id);
  await fire(button(h.root, 'Сохранить'));
  assert.match(h.root.textContent, /Скопируйте изменения, заново откройте статью/);
  await fire(button(h.root, 'Обновить варианты'));
  await fire(button(h.root, 'Сохранить'));
  assert.equal(writes(h).length, 1);
  assert.equal(writes(h)[0].body.expected_version, 6);
  assert.ok(!('competency_id' in writes(h)[0].body));
  assert.equal(title.value, 'Локальные правки');
  assert.match(h.root.textContent, /Общение/);
});

test('a save response with an unexpected version jump does not submit or rebase the local role baseline', async () => {
  const h = await harness({ spaces: space, existing: { id: 'page', can_edit: true, space_id: 'a',
    competency_id: comp.id, competency: comp, current_version: 6 },
    options: choices([comp, extra], { saved_primary_id: comp.id, saved_primary_can_submit: true }),
    respond: () => ({ ok: true, current_version: 8 }) });
  await fire(button(h.root, '📤 На модерацию'));
  assert.match(h.root.textContent, /Текст сохранён, но статья не отправлена/);
  assert.equal(writes(h).length, 1);
  for (const key of ['competency_id', 'additional_competency_ids']) assert.ok(!(key in writes(h)[0].body));
  assert.equal(writes(h)[0].body.expected_version, 6);
  await change(h.competency, extra.id);
  await fire(button(h.root, 'Сохранить'));
  assert.equal(writes(h).length, 1);
  assert.deepEqual(h.routes, []);
});

test('stale admin text-only moderation is guarded before PUT can overwrite the author revision', async () => {
  const authorRevision = { version: 2, content: '<p>Свежий текст автора</p>' };
  let server = authorRevision;
  const content = '<p>Локальный текст администратора</p>';
  const h = await harness({ spaces: space, content, existing: { id: 'page', can_edit: true, space_id: 'a',
    competency_id: comp.id, competency: comp, current_version: 1 },
    options: choices([comp], { saved_primary_id: comp.id, saved_primary_can_submit: true }),
    respond: (method, url, body) => {
      assert.equal(method, 'PUT');
      assert.equal(url, '/api/pages/page');
      if (body.expected_version !== undefined && body.expected_version !== server.version) {
        throw Object.assign(new Error('stale'), { code: 'article_revision_conflict', status: 409 });
      }
      server = { version: server.version + 1, content: body.content };
      return { ok: true, current_version: server.version };
    } });
  const title = all(h.root, 'input').find(n => n.attrs.class === 'editor-title-input');
  title.value = 'Локальный заголовок';
  await fire(button(h.root, '📤 На модерацию'));
  const [{ body }] = writes(h);
  assert.equal(body.expected_version, 1);
  assert.equal(body.content, content);
  assert.ok(!('competency_id' in body) && !('additional_competency_ids' in body));
  assert.equal(server, authorRevision);
  assert.equal(title.value, 'Локальный заголовок');
  assert.match(h.root.textContent, /Введённые данные остались здесь/);
  await fire(button(h.root, '📤 На модерацию'));
  assert.deepEqual(writes(h).map(w => w.method), ['PUT']);
  assert.deepEqual(h.routes, []);
});

test('editor rejects unconfirmed PUT responses before attempting moderation', async () => {
  for (const response of [null, {}, { id: 'page' }, { ok: false }, { ok: true },
    { ok: false, current_version: 2 }, { error: 'Not Found', status: 404 }]) {
    const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }],
      existing: { id: 'page', space_id: 'a', can_edit: true }, respond: () => response });
    h.competency.value = 'comp';
    await fire(button(h.root, '📤 На модерацию'));
    assert.equal(h.calls.filter(c => c.method === 'PUT').length, 1);
    assert.equal(h.calls.some(c => c.url.startsWith('/api/moderation/')), false);
    assert.deepEqual(h.routes, []);
    assert.match(h.alerts[0], /Не удалось подтвердить сохранённую версию/);
  }
});

test('editor rejects unconfirmed create responses and never submits a missing or invalid ID', async () => {
  for (const response of [null, {}, { ok: true }, { id: '' }, { id: 123 },
    { id: 'created' }, { error: 'Not Found', status: 404 }]) {
    const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }], respond: () => response });
    h.competency.value = 'comp';
    await fire(button(h.root, '📤 На модерацию'));
    assert.equal(h.calls.filter(c => c.method === 'POST' && c.url === '/api/pages').length, 1);
    assert.equal(h.calls.some(c => c.url.startsWith('/api/moderation/')), false);
    assert.deepEqual(h.routes, []);
    assert.match(h.alerts[0], /Не удалось подтвердить сохранённую версию/);
  }
});

test('PDF token and article version stay independent through type/role save and submit-only retry', async () => {
  let submissions = 0;
  const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }],
    existing: { id: 'page', space_id: 'a', can_edit: true, current_version: 6 },
    options: choices([comp, extra]), types: [{ id: 'type-a', name: 'Инструкция' }],
    content: '<p>Исходный текст</p><div data-pdf-id="old"></div>',
    respond(method, url) {
      if (method === 'PUT') return { ok: true, current_version: 7 };
      if (url === '/api/moderation/submit/page' && ++submissions === 1) throw new Error('Соединение прервано');
      return { request_id: 'approval' };
    } });
  h.competency.value = comp.id;
  await fire(h.competency, 'change');
  h.additional.value = extra.id;
  await fire(h.additional, 'change');
  await fire(button(h.root, 'Добавить'));
  h.articleType.value = 'type-a';
  await fire(button(h.root, '📑 Импортировать статью из PDF'));
  const dialog = h.pdfDialog();
  const preview = { html: '<div data-pdf-id="new"></div>', title: 'Документ' };
  assert.throws(() => dialog.onApply(preview, { id: 'new', revision: 3, space_id: 'other' }), /Пространство/);
  h.location.hash = '#/elsewhere';
  assert.equal(dialog.onApply(preview, { id: 'new', revision: 3, space_id: 'a' }), false);
  h.location.hash = '#/editor';
  assert.equal(dialog.onApply(preview, { id: 'new', revision: 3, space_id: 'a' }), true);
  await fire(button(h.root, 'Сохранить'));
  assert.equal(h.calls.filter(c => c.method === 'PUT').length, 0);
  dialog.onClose();
  await fire(button(h.root, '📤 На модерацию'));
  await fire(button(h.root, '📤 На модерацию'));
  const [save, first, last] = h.calls.filter(c => c.method !== 'GET');
  assert.equal(h.calls.filter(c => c.method !== 'GET').length, 3);
  assert.equal(save.method, 'PUT');
  const body = JSON.parse(JSON.stringify(save.body));
  assert.equal(body.expected_version, 6);
  assert.deepEqual(body.pdf_import_revisions, { new: 3 });
  assert.equal(body.article_type_id, 'type-a');
  assert.equal(body.competency_id, comp.id);
  assert.deepEqual(body.additional_competency_ids, [extra.id]);
  assert.match(body.content, /Исходный текст.*data-pdf-id="old".*data-pdf-id="new"/);
  assert.equal(first.url, '/api/moderation/submit/page');
  assert.equal(last.url, first.url);
  assert.deepEqual(JSON.parse(JSON.stringify(first.body)), { expected_version: 7 });
  assert.deepEqual(JSON.parse(JSON.stringify(last.body)), { expected_version: 7 });
});

test('ordinary PDF draft cannot overwrite a newer tab without touching roles or type', async () => {
  const server = { version: 2, title: 'Второе окно' };
  const h = await harness({ spaces: [{ id: 'a', name: 'A', can_create: true }],
    existing: { id: 'page', space_id: 'a', can_edit: true, current_version: 1, title: 'Мой черновик' },
    respond(method, url, payload) {
      assert.equal(method, 'PUT');
      assert.equal(url, '/api/pages/page');
      if (payload.expected_version !== server.version) {
        throw Object.assign(new Error('Устаревшая версия'), { status: 409, code: 'article_revision_conflict' });
      }
      server.title = payload.title;
      return { ok: true, current_version: ++server.version };
    } });
  await fire(button(h.root, '📑 Импортировать статью из PDF'));
  const dialog = h.pdfDialog();
  assert.equal(dialog.onApply({ html: '<div data-pdf-id="new"></div>' },
    { id: 'new', revision: 3, space_id: 'a' }), true);
  dialog.onClose();
  await fire(button(h.root, 'Сохранить'));
  await fire(button(h.root, 'Сохранить'));
  const [request] = h.calls.filter(c => c.method === 'PUT');
  assert.equal(h.calls.filter(c => c.method === 'PUT').length, 1);
  assert.equal(request.body.expected_version, 1);
  assert.equal(request.body.pdf_import_revisions.new, 3);
  for (const field of ['competency_id', 'additional_competency_ids', 'article_type_id']) {
    assert.equal(field in request.body, false);
  }
  assert.deepEqual(server, { version: 2, title: 'Второе окно' });
  assert.match(h.root.textContent, /Статья изменилась в другом окне/);
  assert.deepEqual(h.routes, []);
});
