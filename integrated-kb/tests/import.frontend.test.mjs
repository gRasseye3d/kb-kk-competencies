// Run: node --experimental-vm-modules --test kb/tests/import.frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { TextDecoder, TextEncoder } from 'node:util';
import vm from 'node:vm';

class Node {
  constructor(tag, attrs = {}) {
    this.tag = tag; this.attrs = attrs; this.children = []; this.events = {};
    this.value = attrs.value || ''; this.checked = false; this.disabled = false;
    for (const [name, callback] of Object.entries(attrs)) if (name.startsWith('on')) this.addEventListener(name.slice(2), callback);
  }
  append(...nodes) { for (const n of nodes.flat()) if (n != null) { this.children.push(n); if (n instanceof Node) n.parent = this; } }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  setAttribute(name, value) { this.attrs[name] = value; }
  getAttribute(name) { return this.attrs[name] ?? null; }
  addEventListener(event, callback) { (this.events[event] ||= []).push(callback); }
  reportValidity() { return true; }
  focus() { this.focused = true; }
  get textContent() { return this.children.map(n => n instanceof Node ? n.textContent : String(n)).join(''); }
  set textContent(value) { this.replaceChildren(value); }
}
const el = (tag, attrs = {}, ...children) => { const n = new Node(tag, attrs); n.append(...children); return n; };
const all = (root, tag) => [root, ...root.children.filter(n => n instanceof Node).flatMap(n => all(n, tag))].filter(n => !tag || n.tag === tag);
const button = (root, text) => all(root, 'button').find(n => n.textContent === text);
const buttons = (root, text) => all(root, 'button').filter(n => n.textContent === text);
const form = (root, text) => all(root, 'form').find(n => button(n, text)?.attrs.type === 'submit');
const confirmSource = root => { all(form(root, 'Сохранить правки'), 'input').filter(n => n.attrs.type === 'checkbox').at(-1).checked = true; };
async function fire(node, event) {
  assert.ok(node, `missing ${event} target`);
  for (let target = node; target; target = ['input', 'change'].includes(event) ? target.parent : null) {
    for (const fn of target.events[event] || []) await fn({ target: node, preventDefault() {} });
  }
}
const file = (name, text) => ({ name, size: new TextEncoder().encode(text).length,
  arrayBuffer: async () => new TextEncoder().encode(text) });
const visible = node => {
  for (let current = node; current; current = current.parent) if (current.hidden) return false;
  return true;
};

const workbenchImport = '11111111-2222-4333-8444-555555555555';
const workbenchRows = (count = 50) => Array.from({ length: count }, (_, n) => ({
  id: `item-${n + 1}`, ordinal: n + 1, status: 'pending', expected_token: 'token-1', validation_errors: [],
  payload: { question: `Синтетический вопрос ${n + 1}`, competency_code: 'K1', type: 'single',
    options: [{ id: 'a', text: 'Первый', is_correct: true }, { id: 'b', text: 'Второй', is_correct: false }] }
}));
const workbenchMeta = rows => ({ id: workbenchImport, filename: 'synthetic.json', status: 'validated', total: rows.length,
  pending: rows.filter(r => r.status === 'pending').length, invalid: 0,
  approved: rows.filter(r => r.status === 'approved').length, rejected: rows.filter(r => r.status === 'rejected').length });
const workbenchReply = rows => (method, url, body) => {
  if (url.includes('/source-pages?')) return { items: [], total: 0 };
  if (url.startsWith('/api/testing/imports?')) return [workbenchMeta(rows)];
  const item = rows.find(row => url.includes(`/items/${row.id}`));
  if (method === 'PUT') return Object.assign(item, { edited_payload: body.edited_payload, expected_token: 'token-2' });
  if (method === 'POST') return Object.assign(item, { status: body.decision === 'approve' ? 'approved' : 'rejected', expected_token: 'token-3', rejection_reason: body.reason });
  return { ...workbenchMeta(rows), items: rows };
};
const itemButton = (root, ordinal) => all(root, 'button').find(n => n.attrs.class === 'kk-item' && n.textContent.startsWith(`Запись ${ordinal}На`));

test('workbench mounts exactly one editor for 50 items, uses deep selection/page and keeps unrelated URL parameters', async () => {
  const rows = workbenchRows();
  const h = await harness(workbenchReply(rows), ['kk_responsible'],
    `#/competencies?tab=responsible&import=${workbenchImport}&item=item-25&page=2&keep=yes`);
  const root = await h.testing.renderQuestionImports(() => {}, [{ code: 'K1', name: 'Компетенция' }], { workbench: true });
  assert.equal(all(root, 'form').filter(n => button(n, 'Сохранить правки')).length, 1);
  assert.equal(all(form(root, 'Сохранить правки'), 'textarea')[0].value, 'Синтетический вопрос 25');
  assert.equal(all(root, 'button').filter(n => n.attrs.class === 'kk-item').length, 50);
  assert.ok(h.calls.some(c => c.url.endsWith('limit=20&offset=20')));
  assert.match(h.location.hash, /item=item-25&page=2&keep=yes/);
  const json = all(root, 'details').find(n => n.textContent.startsWith('JSON:'));
  assert.ok(json); assert.equal(json.attrs.open, undefined);
  const calls = h.calls.length;
  await fire(button(root, 'Следующий вопрос'), 'click');
  assert.equal(h.calls.length, calls);
  assert.equal(all(form(root, 'Сохранить правки'), 'textarea')[0].value, 'Синтетический вопрос 26');
  assert.match(h.location.hash, /item=item-26/);
});

test('workbench dirty item/page/import cancellation makes no request; real discard callback replaces only the selected editor', async () => {
  const rows = workbenchRows(3);
  const h = await harness(workbenchReply(rows));
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки'), question = all(edit, 'textarea')[0];
  question.value = 'Несохранённый текст'; await fire(question, 'input');
  const calls = h.calls.length, first = itemButton(root, 1);
  await fire(itemButton(root, 2), 'click');
  await fire(button(root, 'Остаться в импорте'), 'click');
  assert.equal(h.calls.length, calls); assert.equal(form(root, 'Сохранить правки'), edit);
  assert.equal(question.value, 'Несохранённый текст');
  await fire(button(root, 'Обновить импорт'), 'click');
  await fire(button(root, 'Остаться в импорте'), 'click');
  assert.equal(h.calls.length, calls);
  await fire(itemButton(root, 2), 'click');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(h.calls.length, calls);
  assert.notEqual(form(root, 'Сохранить правки'), edit);
  assert.equal(itemButton(root, 1), first);
  assert.equal(all(form(root, 'Сохранить правки'), 'textarea')[0].value, 'Синтетический вопрос 2');
});

test('workbench save advances token, updates real counters and selected row, requires source confirmation; decisions remain readonly until explicit next', async () => {
  const rows = workbenchRows(2), h = await harness(workbenchReply(rows));
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const second = itemButton(root, 2);
  let edit = form(root, 'Сохранить правки');
  const question = all(edit, 'textarea')[0]; question.value = 'Изменённый'; await fire(question, 'input');
  await fire(edit, 'submit');
  assert.equal(h.calls.find(c => c.method === 'PUT').body.expected_token, 'token-1');
  assert.equal(itemButton(root, 2), second);
  edit = form(root, 'Сохранить правки'); confirmSource(root);
  await fire(button(edit, 'Одобрить запись'), 'click');
  assert.equal(h.calls.find(c => c.method === 'POST').body.expected_token, 'token-2');
  assert.match(root.textContent, /На проверке: 1.*Одобрено: 1/s);
  assert.equal(form(root, 'Сохранить правки'), undefined);
  assert.equal(button(root, 'Одобрить запись'), undefined);
  const count = h.calls.length;
  await fire(button(root, 'Следующий вопрос'), 'click');
  assert.equal(h.calls.length, count);
  assert.equal(all(form(root, 'Сохранить правки'), 'textarea')[0].value, 'Синтетический вопрос 2');
  all(form(root, 'Сохранить правки'), 'textarea').at(-1).value = 'Причина';
  await fire(button(root, 'Отклонить запись'), 'click');
  assert.equal(form(root, 'Сохранить правки'), undefined);
  assert.equal(button(root, 'Следующий вопрос').disabled, true);
});

test('workbench preserves edits typed during detail GET and executes deferred replacement only after explicit discard', async () => {
  const rows = workbenchRows(2), reply = workbenchReply(rows);
  let resolve, delayed = false;
  const h = await harness((method, url, body) => {
    if (delayed && method === 'GET' && url.includes(`/imports/${workbenchImport}?`)) {
      delayed = false; return new Promise(ok => { resolve = ok; });
    }
    return reply(method, url, body);
  });
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  let edit = form(root, 'Сохранить правки');
  delayed = true; const pending = fire(button(root, 'Обновить импорт'), 'click');
  all(edit, 'textarea')[0].value = 'Во время загрузки'; await fire(all(edit, 'textarea')[0], 'input');
  resolve({ ...workbenchMeta(rows), items: rows }); await pending;
  assert.equal(form(root, 'Сохранить правки'), edit);
  await fire(button(root, 'Остаться в импорте'), 'click');
  assert.equal(all(edit, 'textarea')[0].value, 'Во время загрузки');
  await fire(button(root, 'Обновить импорт'), 'click');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.notEqual(form(root, 'Сохранить правки'), edit);
});

test('workbench failed GET retains editor; empty pages keep backend counts without inventing a total', async () => {
  const rows = workbenchRows(1), reply = workbenchReply(rows);
  let fail = false;
  const h = await harness((method, url, body) => {
    if (fail && url.includes(`/imports/${workbenchImport}?`)) throw Error('Сеть недоступна');
    return reply(method, url, body);
  });
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки');
  fail = true; await fire(button(root, 'Обновить импорт'), 'click');
  assert.equal(form(root, 'Сохранить правки'), edit);
  assert.match(root.textContent, /Сеть недоступна/);
  const empty = await harness((method, url) => url.includes('/source-pages?') ? { items: [], total: 0 } :
    url.includes('/imports?') ? [{ ...workbenchMeta(rows), total: 25 }] : { ...workbenchMeta(rows), total: 25, items: [] });
  const e = await empty.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(e, 'Открыть импорт'), 'click');
  assert.match(e.textContent, /Всего: 25.*Записи: 0–0 из 25.*На этой странице записей нет/s);
  assert.equal(button(e, 'Сохранить правки'), undefined);
});

test('workbench page dirty cancellation performs no GET, explicit discard sends the next limit-20 page', async () => {
  const rows = workbenchRows(25);
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return { items: [], total: 0 };
    if (url.includes('/imports?')) return [workbenchMeta(rows)];
    const offset = Number(new URL(url, 'https://test.invalid').searchParams.get('offset'));
    return { ...workbenchMeta(rows), items: rows.slice(offset, offset + 20) };
  });
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const question = all(form(root, 'Сохранить правки'), 'textarea')[0];
  question.value = 'Правки'; await fire(question, 'input');
  const count = h.calls.length;
  await fire(button(root, 'Следующие записи'), 'click');
  await fire(button(root, 'Остаться в импорте'), 'click');
  assert.equal(h.calls.length, count);
  await fire(button(root, 'Следующие записи'), 'click');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(h.calls.length, count + 1);
  assert.match(h.calls.at(-1).url, /limit=20&offset=20/);
  assert.match(root.textContent, /Записи: 21–25 из 25/);
  assert.match(h.location.hash, /page=2/);
});

test('workbench in-flight save keeps later edits, locks automatic retries and guards an explicit refresh', async () => {
  const rows = workbenchRows(1), reply = workbenchReply(rows);
  let resolve;
  const h = await harness((method, url, body) => method === 'PUT' ? new Promise(ok => { resolve = () => ok(reply(method, url, body)); }) : reply(method, url, body));
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки'), question = all(edit, 'textarea')[0];
  question.value = 'Отправлено'; await fire(question, 'input');
  const pending = fire(edit, 'submit');
  assert.equal(root.hasPendingMutation(), true);
  await fire(button(root, 'Обновить импорт'), 'click');
  assert.match(root.textContent, /Дождитесь завершения/);
  question.value = 'Новые правки'; await fire(question, 'input');
  resolve(); await pending;
  assert.equal(root.hasPendingMutation(), false);
  assert.equal(form(root, 'Сохранить правки'), edit);
  assert.equal(question.value, 'Новые правки');
  assert.equal(button(edit, 'Сохранить правки').disabled, true);
  await fire(edit, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'PUT').length, 1);
  await fire(button(edit, 'Обновить импорт'), 'click');
  await fire(button(root, 'Остаться в импорте'), 'click');
  assert.equal(question.value, 'Новые правки');
});

test('workbench 409 locks decisions and requires manual refresh without silently discarding the editor', async () => {
  const rows = workbenchRows(1), reply = workbenchReply(rows);
  const h = await harness((method, url, body) => {
    if (method === 'POST') throw Object.assign(Error('Conflict'), { status: 409 });
    return reply(method, url, body);
  });
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки'); confirmSource(root);
  await fire(button(root, 'Одобрить запись'), 'click');
  assert.equal(form(root, 'Сохранить правки'), edit);
  assert.equal(button(root, 'Одобрить запись').disabled, true);
  const count = h.calls.length;
  await fire(button(root, 'Одобрить запись'), 'click');
  assert.equal(h.calls.length, count);
  await fire(button(edit, 'Обновить импорт'), 'click');
  assert.notEqual(form(root, 'Сохранить правки'), edit);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('responsible questions area does not load tests or keys; bank selection explicitly reveals and hides one key', async () => {
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return { items: [], total: 0 };
    if (url.includes('/imports?')) return [];
    if (url.includes('/questions?')) return [{ id: 'bank-1', body: 'Синтетический банк', competency_name: 'Навык', moderation_status: 'approved' }];
    if (url.endsWith('/questions/bank-1')) return { options: [{ body: 'Ответ', is_correct: true }] };
    throw Error(`Unexpected ${method} ${url}`);
  });
  const root = await h.testing.renderResponsibleTesting([{ competency_id: 'c1', code: 'K1', name: 'Навык' }], () => {}, { area: 'questions' });
  assert.equal(h.calls.some(c => c.url === '/api/testing/tests'), false);
  assert.ok(h.calls.some(c => c.url.includes('/questions?limit=20')));
  assert.equal(button(root, 'Создать тест'), undefined);
  const row = all(root, 'button').find(n => n.attrs.class === 'kk-item'); await fire(row, 'click');
  assert.equal(h.calls.some(c => c.url.endsWith('/questions/bank-1')), false);
  await fire(button(root, 'Показать варианты и ключ'), 'click');
  assert.equal(h.calls.filter(c => c.url.endsWith('/questions/bank-1')).length, 1);
  await fire(button(root, 'Скрыть варианты и ключ'), 'click');
  assert.equal(button(root, 'Показать варианты и ключ') != null, true);
  for (const roles of [['employee'], ['manager']]) {
    const denied = await harness(() => { throw Error('Privileged call'); }, roles);
    await denied.testing.renderResponsibleTesting([], () => {}, { area: 'questions' });
    assert.equal(denied.calls.length, 0);
  }
});

test('dirty confirmation stays visible in Generation and Bank; cancelling generate/open-import sends no request', async () => {
  const rows = workbenchRows(2), reply = workbenchReply(rows);
  const h = await harness((method, url, body) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.includes('/questions?')) return [];
    return reply(method, url, body);
  }, ['kk_responsible'], `#/competencies?tab=responsible&import=${workbenchImport}`);
  const root = await h.testing.renderResponsibleTesting([], () => {}, { area: 'questions' });
  const question = all(form(root, 'Сохранить правки'), 'textarea')[0];
  question.value = 'Не терять'; await fire(question, 'input');
  await fire(button(root, 'Генерация'), 'click');
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  const count = h.calls.length;
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.equal(visible(button(root, 'Остаться в импорте')), true);
  assert.equal(h.calls.length, count);
  await fire(button(root, 'Остаться в импорте'), 'click');
  await fire(button(root, 'Банк'), 'click');
  const imports = all(root).find(n => n.attrs.class === 'cm-stack kk-import-workbench');
  await imports.openImport('another-import');
  assert.equal(visible(button(root, 'Остаться в импорте')), true);
  await fire(button(root, 'Остаться в импорте'), 'click');
  assert.equal(h.calls.length, count);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  assert.equal(question.value, 'Не терять');
});

test('detached workbench ignores delayed generation success, makes no follow-up GET/POST and never rewrites the new route', async () => {
  let finish;
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.includes('/imports?')) return [];
    if (method === 'POST') return new Promise(resolve => { finish = resolve; });
    throw Error('Unexpected call after detach');
  });
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  root.isConnected = true; assert.equal(root.isControllerActive(), true);
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  const pending = fire(button(root, 'Сгенерировать'), 'click');
  while (!finish) await Promise.resolve();
  assert.equal(root.hasPendingMutation(), true);
  const count = h.calls.length, text = root.textContent;
  root.isConnected = false;
  h.location.hash = '#/profile?keep=outside';
  finish({ id: importId, total: 1 }); await pending;
  assert.equal(root.hasPendingMutation(), false);
  assert.equal(root.textContent, text);
  assert.equal(h.location.hash, '#/profile?keep=outside');
  assert.equal(h.calls.length, count);
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.equal(h.calls.length, count);
});

test('failed generation releases pending state and offers history recovery without an automatic retry', async () => {
  let fail;
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.includes('/imports?')) return [];
    if (method === 'POST') return new Promise((_resolve, reject) => { fail = reject; });
    throw Error('Unexpected recovery request');
  });
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  const pending = fire(button(root, 'Сгенерировать'), 'click');
  while (!fail) await Promise.resolve();
  assert.equal(root.hasPendingMutation(), true);
  fail(Object.assign(Error('Unavailable'), { status: 503 })); await pending;
  assert.equal(root.hasPendingMutation(), false);
  assert.ok(button(root, 'Обновить историю импортов'));
  assert.equal(button(root, 'Сгенерировать').disabled, false);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('task and namespaced bank filters/offset survive a real controller reload with old import page/item retained', async () => {
  const rows = workbenchRows(25);
  const respond = (method, url) => {
    if (url.includes('/source-pages?')) return { items: [], total: 0 };
    if (url.includes('/questions?')) {
      const offset = Number(new URL(url, 'https://test.invalid').searchParams.get('offset'));
      return Array.from({ length: offset ? 5 : 20 }, (_, n) => ({ id: `bank-${offset + n}`, body: 'Синтетический банк', moderation_status: 'pending' }));
    }
    if (url.includes('/imports?')) return [workbenchMeta(rows)];
    const offset = Number(new URL(url, 'https://test.invalid').searchParams.get('offset'));
    return { ...workbenchMeta(rows), items: rows.slice(offset, offset + 20) };
  };
  const competencies = [{ competency_id: 'comp-id', code: 'K1', name: 'Навык' }];
  const h = await harness(respond, ['kk_responsible'],
    `#/competencies?tab=responsible&task=bank&import=${workbenchImport}&item=item-21&page=2&keep=yes`);
  const root = await h.testing.renderResponsibleTesting(competencies, () => {}, { area: 'questions' });
  const filters = form(root, 'Найти вопросы');
  all(filters, 'select')[0].value = 'comp-id'; all(filters, 'select')[1].value = 'pending';
  await fire(filters, 'submit'); await fire(button(root, 'Следующая страница вопросов'), 'click');
  assert.match(h.location.hash, /bank_offset=20/);
  assert.match(h.location.hash, /bank_competency=comp-id/);
  assert.match(h.location.hash, /bank_status=pending/);
  const reloaded = await harness(respond, ['kk_responsible'], h.location.hash);
  const next = await reloaded.testing.renderResponsibleTesting(competencies, () => {}, { area: 'questions' });
  const query = reloaded.calls.find(c => c.url.includes('/questions?')).url;
  const params = new URL(query, 'https://test.invalid').searchParams;
  assert.equal(params.get('offset'), '20'); assert.equal(params.get('limit'), '20');
  assert.equal(params.get('status'), 'pending'); assert.equal(params.get('competency_id'), 'comp-id');
  assert.equal(button(next, 'Банк').attrs['aria-current'], 'page');
  assert.equal(all(next).find(n => n.attrs['aria-label'] === 'Проверка вопросов').hidden, true);
  assert.match(reloaded.location.hash, /item=item-21/); assert.match(reloaded.location.hash, /page=2/);
  assert.match(reloaded.location.hash, /keep=yes/);
  assert.match(next.textContent, /Показано вопросов: 5 · Записи 21–25/);
  await fire(button(next, 'Генерация'), 'click');
  const generation = await harness(respond, ['kk_responsible'], reloaded.location.hash);
  const gen = await generation.testing.renderResponsibleTesting(competencies, () => {}, { area: 'questions' });
  assert.equal(button(gen, 'Генерация').attrs['aria-current'], 'page');
  const legacy = await harness(respond, ['kk_responsible'], `#/competencies?tab=responsible&import=${workbenchImport}`);
  const old = await legacy.testing.renderResponsibleTesting(competencies, () => {}, { area: 'questions' });
  assert.equal(button(old, 'Проверка').attrs['aria-current'], 'page');
});

test('technical IDs are collapsed, preserve external-ID whitespace on save, and invalid ID errors open/focus technical controls', async () => {
  const rows = workbenchRows(1); rows[0].payload.external_id = ' original-id ';
  const h = await harness(workbenchReply(rows));
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const technical = all(root, 'details').find(n => n.textContent.startsWith('Технические идентификаторы'));
  assert.ok(technical); assert.equal(technical.open, undefined);
  assert.equal(all(technical, 'input').filter(n => n.attrs.name?.startsWith('option-id-')).length, 2);
  await fire(form(root, 'Сохранить правки'), 'submit');
  assert.equal(h.calls.find(c => c.method === 'PUT').body.edited_payload.external_id, ' original-id ');
  rows[0].status = 'invalid'; rows[0].validation_errors = ['external_id invalid'];
  await fire(button(root, 'Обновить импорт'), 'click');
  const opened = all(root, 'details').find(n => n.textContent.startsWith('Технические идентификаторы'));
  const external = all(opened, 'input').find(n => n.attrs.name === 'external-id');
  assert.equal(opened.open, true); assert.equal(external.attrs['aria-invalid'], 'true');
  assert.equal(external.focused, true);
  rows[0].validation_errors = ['option 2 id required (max 128)'];
  await fire(button(root, 'Обновить импорт'), 'click');
  const ids = all(root, 'input').filter(n => n.attrs.name?.startsWith('option-id-'));
  assert.equal(ids[0].attrs['aria-invalid'], undefined);
  assert.equal(ids[1].attrs['aria-invalid'], 'true');
  assert.equal(ids[1].focused, true);
});

test('manual question creation exposes a non-discardable pending mutation until its request settles', async () => {
  let finish;
  const h = await harness((method, url) => {
    if (method === 'POST') return new Promise(resolve => { finish = resolve; });
    if (url.includes('/source-pages?')) return { items: [], total: 0 };
    if (url.includes('/questions?') || url.includes('/imports?')) return [];
    throw Error(`Unexpected ${method} ${url}`);
  });
  const root = await h.testing.renderResponsibleTesting([{ competency_id: 'comp-id', name: 'Навык' }], () => {}, { area: 'questions' });
  const create = form(root, 'Сохранить вопрос');
  all(create, 'select')[0].value = 'comp-id';
  all(create, 'textarea')[0].value = 'Синтетический вопрос';
  all(create, 'input').find(n => n.attrs.type === 'checkbox').checked = true;
  const pending = fire(create, 'submit');
  while (!finish) await Promise.resolve();
  assert.equal(root.hasPendingMutation(), true);
  await fire(create, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  finish({ id: 'new-synthetic-question' }); await pending;
  assert.equal(root.hasPendingMutation(), false);
});

test('an old discard confirmation rechecks a newly pending PUT before replacing the tracked editor', async () => {
  const rows = workbenchRows(2), reply = workbenchReply(rows);
  let finish, delayed = true;
  const h = await harness((method, url, body) => {
    if (method === 'PUT' && delayed) {
      delayed = false;
      return new Promise(resolve => { finish = () => resolve(reply(method, url, body)); });
    }
    return reply(method, url, body);
  });
  const root = await h.testing.renderQuestionImports(() => {}, [], { workbench: true });
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки'), question = all(edit, 'textarea')[0];
  question.value = 'Сохраняемый первый вопрос'; await fire(question, 'input');
  await fire(itemButton(root, 2), 'click');
  const oldDiscard = button(root, 'Сбросить правки и продолжить');
  assert.ok(oldDiscard);
  const pending = fire(edit, 'submit');
  while (!finish) await Promise.resolve();
  const count = h.calls.length, hash = h.location.hash;
  await fire(oldDiscard, 'click');
  assert.equal(root.hasPendingMutation(), true);
  assert.equal(h.calls.length, count, 'no navigation GET or extra mutation while PUT is pending');
  assert.equal(h.location.hash, hash);
  assert.equal(form(root, 'Сохранить правки'), edit);
  assert.equal(question.value, 'Сохраняемый первый вопрос');
  assert.equal(itemButton(root, 1).attrs['aria-pressed'], 'true');
  assert.match(root.textContent, /Дождитесь завершения сохранения или решения/);
  assert.equal(button(root, 'Сбросить правки и продолжить'), undefined);
  finish(); await pending;
  assert.equal(root.hasPendingMutation(), false);
  assert.equal(h.location.hash, hash, 'old discard must not resume automatically after PUT');
  assert.equal(all(form(root, 'Сохранить правки'), 'textarea')[0].value, 'Сохраняемый первый вопрос');
  assert.equal(rows[1].edited_payload, undefined);
  const current = all(form(root, 'Сохранить правки'), 'textarea')[0];
  current.value = 'Новая несохранённая правка'; await fire(current, 'input');
  await fire(itemButton(root, 2), 'click');
  const newDiscard = button(root, 'Сбросить правки и продолжить');
  assert.notEqual(newDiscard, oldDiscard);
  await fire(newDiscard, 'click');
  assert.equal(all(form(root, 'Сохранить правки'), 'textarea')[0].value, 'Синтетический вопрос 2');
  await fire(itemButton(root, 1), 'click');
  await fire(form(root, 'Сохранить правки'), 'submit');
  const puts = h.calls.filter(c => c.method === 'PUT');
  assert.equal(puts.length, 2, 'second PUT is an explicit save after the new discard');
  assert.equal(puts[1].body.expected_token, 'token-2');
  assert.ok(puts.every(c => c.url.endsWith('/items/item-1')));
});

async function harness(respond, roles = ['kk_responsible'], hash = '#/competencies?tab=responsible') {
  const calls = [], state = { user: { roles } };
  const location = { hash };
  const history = { replaceState(_state, _title, next) { location.hash = next; } };
  const context = vm.createContext({ URLSearchParams, TextDecoder, TextEncoder, location, history });
  const app = new vm.SyntheticModule(['api', 'el', 'navigate', 'state'], function () {
    this.setExport('el', el); this.setExport('state', state); this.setExport('navigate', () => {});
    this.setExport('api', async (method, url, body) => { calls.push({ method, url, body }); return respond(method, url, body); });
  }, { context });
  const source = await readFile(new URL('../static/js/views/testing.js', import.meta.url), 'utf8');
  const module = new vm.SourceTextModule(source, { context });
  await module.link(() => app); await module.evaluate();
  return { testing: module.namespace, calls, location };
}

test('only KK can access imports; employee and manager never request or see answers', async () => {
  for (const roles of [['employee'], ['manager'], ['manager', 'employee']]) {
    const h = await harness(() => { throw Error('privileged API invoked'); }, roles);
    const result = await h.testing.renderQuestionImports();
    assert.match(result.textContent, /только ответственному/);
    assert.equal(h.calls.length, 0);
    assert.equal(button(result, 'Загрузить JSON'), undefined);
  }
});

test('upload checks extension, bytes and UTF-8 JSON before a single POST; shows history and totals', async () => {
  const h = await harness((method, url) => url === '/api/testing/imports' ? { id: 'import-1' } :
    url.startsWith('/api/testing/imports?') ? [{ id: 'import-1', filename: 'sample.json', status: 'pending', total: 1, pending: 1, invalid: 0, approved: 0, rejected: 0 }] :
      { filename: 'sample.json', status: 'pending', total: 1, pending: 1, invalid: 0, approved: 0, rejected: 0, items: [] });
  const root = await h.testing.renderQuestionImports();
  const upload = form(root, 'Загрузить JSON'), picker = all(upload, 'input')[0];
  assert.match(root.textContent, /512 КиБ/);
  assert.match(picker.attrs.accept, /\.json/);
  for (const f of [file('wrong.txt', '{}'), { ...file('big.json', '{}'), size: 524289 }, file('broken.json', '{'),
    { name: 'bad-utf8.json', size: 2, arrayBuffer: async () => Uint8Array.of(0xc3, 0x28) }]) {
    picker.files = [f]; await fire(upload, 'submit');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  }
  picker.files = [file('sample.json', '{"questions":[]}')]; await fire(picker, 'change');
  await fire(upload, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  assert.equal(JSON.stringify(h.calls.find(c => c.method === 'POST').body), JSON.stringify({ filename: 'sample.json', json_text: '{"questions":[]}' }));
  assert.match(root.textContent, /Всего: 1.*На проверке: 1.*Записи: 0–0 из 1/);
  await fire(upload, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('invalid and pending rows: edit structured fields, save token, approve only after validation, reject with reason', async () => {
  const records = [
    { id: 'one', ordinal: 1, status: 'invalid', expected_token: 'v1', validation_errors: ['Нужен код компетенции'],
      payload: { question: 'Исходный вопрос', type: 'single', options: [{ id: 'a', text: 'Да', is_correct: true }, { id: 'b', text: 'Нет', is_correct: false }], source_page_id: 'page-1' } },
    { id: 'two', ordinal: 2, status: 'pending', expected_token: 'v1', validation_errors: [],
      payload: { question: 'Другая запись', competency_code: 'K2', type: 'single', options: [{ text: 'Да', is_correct: true }, { text: 'Нет', is_correct: false }] } }
  ];
  const h = await harness((method, url, body) => {
    if (method === 'GET' && url.startsWith('/api/testing/imports?')) return [{ id: 'batch', filename: 'batch.json', status: 'pending', total: 2, pending: 1, invalid: 1, approved: 0, rejected: 0 }];
    if (method === 'GET') return { id: 'batch', filename: 'batch.json', status: 'pending', total: 2, pending: 1, invalid: 1, approved: 0, rejected: 0, items: records };
    const row = records.find(r => url.includes(`/items/${r.id}`));
    if (method === 'PUT') { Object.assign(row, { status: 'pending', validation_errors: [], edited_payload: body.edited_payload, expected_token: 'v2' }); return { ...row }; }
    if (body.decision === 'approve') { Object.assign(row, { status: 'approved', expected_token: 'v3' }); return { ...row }; }
    Object.assign(row, { status: 'rejected', rejection_reason: body.reason }); return { ...row };
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Открыть импорт'), 'click');
  assert.match(root.textContent, /Ошибки проверки.*Нужен код.*Исходная запись.*Сохранённые правки/s);
  let edit = form(root, 'Сохранить правки');
  assert.equal(button(edit, 'Одобрить запись').disabled, true);
  const inputs = all(edit, 'input');
   const code = all(edit, 'select')[0];
  code.value = 'K1';
  all(edit, 'textarea')[0].value = 'Исправленный вопрос';
  const answer = all(edit, 'input').find(n => n.attrs.type === 'checkbox' && n.checked);
  answer.checked = false; await fire(answer, 'change');
  const other = all(edit, 'input').filter(n => n.attrs.type === 'checkbox')[1]; other.checked = true; await fire(other, 'change');
  await fire(edit, 'submit');
  const update = h.calls.find(c => c.method === 'PUT');
  assert.equal(update.body.expected_token, 'v1');
  assert.equal(update.body.edited_payload.competency_code, 'K1');
  assert.equal(update.body.edited_payload.question, 'Исправленный вопрос');
  assert.equal(update.body.edited_payload.options[1].is_correct, true);
  assert.match(root.textContent, /Сохранённые правки.*Исправленный вопрос/s);
  edit = form(root, 'Сохранить правки');
  assert.equal(button(edit, 'Одобрить запись').disabled, false);
  await fire(button(edit, 'Одобрить запись'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  assert.match(edit.textContent, /Подтвердите источник/);
  const confirmed = all(edit, 'input').filter(n => n.attrs.type === 'checkbox').at(-1);
  confirmed.checked = true; await fire(button(edit, 'Одобрить запись'), 'click');
  const approval = h.calls.find(c => c.method === 'POST');
  assert.equal(JSON.stringify(approval.body), JSON.stringify({ expected_token: 'v2', decision: 'approve', source_confirmed: true }));
  assert.equal(all(root, 'form').filter(n => button(n, 'Одобрить запись')).length, 1);
  const second = form(root, 'Сохранить правки');
  await fire(button(second, 'Отклонить запись'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  all(second, 'textarea').at(-1).value = 'Не соответствует статье';
  await fire(button(second, 'Отклонить запись'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').at(-1).body.reason, 'Не соответствует статье');
  assert.match(root.textContent, /Причина отклонения: Не соответствует статье/);
  assert.equal(all(root, 'form').filter(n => button(n, 'Сохранить правки')).length, 0);
});

test('file change during pending upload cannot trigger a second POST and refresh failure remains visible', async () => {
  let finish;
  const gate = new Promise(resolve => { finish = resolve; });
  let detailFails = true;
  const h = await harness((method, url) => {
    if (method === 'POST') return gate;
    if (url.startsWith('/api/testing/imports?')) return [];
    if (detailFails) throw new Error('Сеть недоступна');
    return { filename: 'first.json', status: 'validated', total: 0, items: [] };
  });
  const root = await h.testing.renderQuestionImports();
  const upload = form(root, 'Загрузить JSON'), picker = all(upload, 'input')[0];
  picker.files = [file('first.json', '[]')];
  const pending = fire(upload, 'submit');
  while (!h.calls.some(call => call.method === 'POST')) await Promise.resolve();
  picker.files = [file('second.json', '[]')]; await fire(picker, 'change');
  await fire(upload, 'submit');
  assert.equal(h.calls.filter(call => call.method === 'POST').length, 1);
  finish({ id: 'created' }); await pending;
  assert.match(root.textContent, /Импорт создан, но список или записи не загрузились/);
  assert.equal(button(root, 'Загрузить JSON').disabled, true);
  detailFails = false;
  await fire(button(root, 'Обновить импорт'), 'click');
  assert.equal(h.calls.filter(call => call.method === 'POST').length, 1);
  picker.files = [file('second.json', '[]')]; await fire(picker, 'change');
  assert.equal(button(root, 'Загрузить JSON').disabled, false);
});

test('detail pagination and 409 require explicit GET; no duplicate POST or unrelated editor refresh', async () => {
  let fresh = false, attempts = 0, imported = 0;
  const h = await harness((method, url) => {
    if (method === 'POST') { attempts++; throw Object.assign(new Error('stale'), { status: 409 }); }
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'batch', filename: 'batch.json', status: 'pending', total: 51, pending: 51 }];
    const offset = Number(new URL(url, 'https://test.invalid').searchParams.get('offset'));
    if (fresh) imported++;
    const items = Array.from({ length: offset ? 1 : 50 }, (_, n) => ({ id: `row-${offset + n}`, ordinal: offset + n + 1,
      status: 'pending', expected_token: 'v1', validation_errors: [], payload: { question: `Вопрос ${offset + n + 1}`, type: 'single', options: [] } }));
    return { filename: 'batch.json', status: 'pending', total: 51, pending: 51, items };
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Открыть импорт'), 'click');
  assert.match(root.textContent, /Записи: 1–50 из 51/);
  await fire(button(root, 'Следующие записи'), 'click');
  assert.match(root.textContent, /Записи: 51–51 из 51.*Вопрос 51/s);
  assert.equal(button(root, 'Следующие записи').disabled, true);
  const approve = button(root, 'Одобрить запись');
  confirmSource(root);
  await fire(approve, 'click');
  assert.equal(attempts, 1);
  assert.equal(approve.disabled, true);
  await fire(approve, 'click'); assert.equal(attempts, 1);
  fresh = true;
  await fire(button(root, 'Обновить импорт'), 'click');
  assert.equal(imported, 1);
  assert.equal(attempts, 1);
});

test('import actions do not remount a dirty test builder in the KK tab', async () => {
  const h = await harness((method, url, body) => {
    if (url === '/api/testing/tests' || url.includes('/questions?')) return [];
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'batch', filename: 'batch.json', status: 'validated', total: 1, pending: 1, invalid: 0, approved: 0, rejected: 0 }];
    if (method === 'GET' && url.startsWith('/api/testing/imports/')) return { filename: 'batch.json', status: 'validated', total: 1,
      pending: 1, invalid: 0, approved: 0, rejected: 0, items: [{ id: 'one', ordinal: 0, status: 'pending', expected_token: 'v1',
        validation_errors: [], payload: { external_id: 'q1', question: 'Вопрос', competency_code: 'K1',
          type: 'single', options: [{ id: 'a', text: 'Да', is_correct: true }, { id: 'b', text: 'Нет', is_correct: false }] } }] };
    if (method === 'POST' && url.endsWith('/review')) return { id: 'one', ordinal: 0, status: 'approved', expected_token: 'v2' };
    throw Error(`Unexpected ${method} ${url} ${JSON.stringify(body)}`);
  });
  const root = await h.testing.renderResponsibleTesting([{ competency_id: 'cid', name: 'Аналитика' }]);
  const builder = form(root, 'Создать тест');
  const title = all(builder, 'input')[0]; title.value = 'Несохранённый тест';
  await fire(button(root, 'Открыть импорт'), 'click');
  confirmSource(root);
  await fire(button(root, 'Одобрить запись'), 'click');
  assert.equal(form(root, 'Создать тест'), builder);
  assert.equal(title.value, 'Несохранённый тест');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('dirty import item requires inline discard before opening another import, refreshing or paging; decline makes no request', async () => {
  for (const route of ['Открыть импорт', 'Обновить импорт', 'Следующие записи']) {
    const h = await harness((method, url) => {
      if (url.startsWith('/api/testing/imports?')) return ['first', 'second'].map(id => ({ id, filename: `${id}.json`, status: 'validated', total: 51 }));
      const id = url.includes('/second?') ? 'second' : 'first';
      const offset = Number(new URL(url, 'https://test.invalid').searchParams.get('offset'));
      const items = Array.from({ length: offset ? 1 : 50 }, (_, index) => ({ id: `${id}-${index + offset}`, ordinal: index + offset + 1,
        status: 'pending', expected_token: 'v1', validation_errors: [], payload: { question: 'Исходный вопрос', type: 'single', options: [] } }));
      return { id, filename: `${id}.json`, status: 'validated', total: 51, items };
    });
    const root = await h.testing.renderQuestionImports();
    await fire(buttons(root, 'Открыть импорт')[0], 'click');
    const edit = form(root, 'Сохранить правки'), question = all(edit, 'textarea')[0];
    question.value = 'Не сохранено'; await fire(question, 'input');
    const target = route === 'Открыть импорт' ? buttons(root, route)[1] : button(root, route);
    const before = h.calls.length;
    await fire(target, 'click');
    assert.equal(h.calls.length, before, `${route}: request before confirmation`);
    assert.equal(form(root, 'Сохранить правки'), edit);
    assert.equal(question.value, 'Не сохранено');
    assert.match(root.textContent, /несохранённые правки/);
    await fire(button(root, 'Остаться в импорте'), 'click');
    assert.equal(h.calls.length, before, `${route}: request after decline`);
    assert.equal(form(root, 'Сохранить правки'), edit);
    await fire(target, 'click');
    await fire(button(root, 'Сбросить правки и продолжить'), 'click');
    assert.equal(h.calls.length, before + 1, `${route}: request after explicit discard`);
    assert.equal(button(root, 'Сбросить правки и продолжить'), undefined);
    if (route === 'Открыть импорт') assert.match(root.textContent, /second\.json.*Записи: 1–50/s);
    if (route === 'Следующие записи') assert.match(root.textContent, /Записи: 51–51 из 51/);
  }
});

test('successful item Save resets dirty and refresh needs no discard', async () => {
  const row = { id: 'one', ordinal: 1, status: 'pending', expected_token: 'v1', validation_errors: [],
    payload: { question: 'Исходный вопрос', type: 'single', options: [] } };
  const h = await harness((method, url, body) => {
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'batch', filename: 'batch.json', status: 'validated', total: 1 }];
    if (method === 'PUT') { Object.assign(row, { edited_payload: body.edited_payload, expected_token: 'v2' }); return { ...row }; }
    return { filename: 'batch.json', status: 'validated', total: 1, items: [row] };
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки');
  const question = all(edit, 'textarea')[0]; question.value = 'Сохранённый вопрос'; await fire(question, 'input');
  await fire(edit, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'PUT').length, 1);
  const before = h.calls.length;
  await fire(button(root, 'Обновить импорт'), 'click');
  assert.equal(h.calls.length, before + 1);
  assert.equal(button(root, 'Сбросить правки и продолжить'), undefined);
  assert.match(root.textContent, /Сохранённый вопрос/);
});

test('saving one row does not discard a different dirty row', async () => {
  const items = [1, 2].map(n => ({ id: `row-${n}`, ordinal: n, status: 'pending', expected_token: 'v1', validation_errors: [],
    payload: { question: `Вопрос ${n}`, type: 'single', options: [] } }));
  const h = await harness((method, url, body) => {
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'batch', filename: 'batch.json', total: 2 }];
    if (method === 'PUT') {
      const row = items.find(item => url.includes(item.id));
      Object.assign(row, { edited_payload: body.edited_payload, expected_token: 'v2' });
      return { ...row };
    }
    return { filename: 'batch.json', total: 2, items };
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Открыть импорт'), 'click');
  const [first, second] = all(root, 'form').filter(n => button(n, 'Сохранить правки'));
  const other = all(second, 'textarea')[0]; other.value = 'Правки второй записи'; await fire(other, 'input');
  const changed = all(first, 'textarea')[0]; changed.value = 'Правки первой записи'; await fire(changed, 'input');
  await fire(first, 'submit');
  const before = h.calls.length;
  await fire(button(root, 'Обновить импорт'), 'click');
  assert.equal(h.calls.length, before);
  assert.equal(other.value, 'Правки второй записи');
  assert.equal(all(root, 'form').filter(n => button(n, 'Сохранить правки'))[1], second);
});

test('article picker searches protected pages with paging, displays title and space rather than IDs', async () => {
  const h = await harness((method, url) => {
    if (url.startsWith('/api/testing/imports/source-pages?')) {
      const query = new URL(url, 'https://local.invalid').searchParams;
      return { total: 21, items: [{ id: 'private-page-id', title: query.get('offset') === '0' ? 'Первая статья' : 'Другая статья',
        space_name: 'Наше пространство', current_revision_id: 'revision-1', competency_id: 'comp-id', competency_code: 'K1', competency_name: 'Аналитика' }] };
    }
    if (url.startsWith('/api/testing/imports?')) return [];
    throw new Error(`Unexpected ${method} ${url}`);
  });
  const root = await h.testing.renderQuestionImports();
  assert.match(root.textContent, /Первая статья — Аналитика · Наше пространство/);
  assert.doesNotMatch(root.textContent, /private-page-id|revision-1/);
  const search = all(root, 'input').find(n => n.placeholder === 'Название статьи');
  search.value = ' обучение & тест '; await fire(search, 'input');
  await fire(button(root, 'Найти статьи'), 'click');
  await fire(button(root, 'Следующие статьи'), 'click');
  const queries = h.calls.filter(c => c.url.includes('/source-pages?')).map(c => new URL(c.url, 'https://local.invalid').searchParams);
  assert.deepEqual(queries.map(q => [q.get('q'), q.get('limit'), q.get('offset')]),
    [['', '20', '0'], ['обучение & тест', '20', '0'], ['обучение & тест', '20', '20']]);
  assert.match(root.textContent, /Другая статья — Аналитика · Наше пространство/);
  assert.ok(h.calls.every(c => c.url.startsWith('/api/testing/imports')));
});

test('manual response submits selected article revision and exact correct_answer without calling external services', async () => {
  const h = await harness((method, url) => {
    if (url.startsWith('/api/testing/imports/source-pages?')) return { items: [{ id: 'page-1', title: 'Правила',
      space_name: 'КК', current_revision_id: 'revision-42', competency_id: 'comp-id', competency_code: 'K1', competency_name: 'Аналитика' }], total: 1 };
    if (url.startsWith('/api/testing/imports?')) return [];
    if (url === '/api/testing/imports/from-generated') return { id: 'generated-1' };
    if (url.startsWith('/api/testing/imports/generated-1?')) return { id: 'generated-1', filename: 'Ответ',
      payload: { kind: 'generated_response_v1', source: { page_id: 'page-1', revision_id: 'revision-42',
        competency: { id: 'comp-id', code: 'K1', name: 'Аналитика' } } },
      total: 1, pending: 1, items: [{ id: 'item-1', ordinal: 1, status: 'pending',
        expected_token: 'v1', validation_errors: [], payload: { question: 'Вопрос?',
          options: ['Да', 'Нет'], correct_answer: 0 }, edited_payload: { question: 'Вопрос?', competency_code: 'K1', type: 'single',
          options: [{ id: 'a', text: 'Да', is_correct: true }, { id: 'b', text: 'Нет', is_correct: false }] } }] };
    throw new Error(`Unexpected ${method} ${url}`);
  });
  const root = await h.testing.renderQuestionImports();
  assert.equal(button(root, 'Сгенерировать').disabled, false);
  assert.match(root.textContent, /Генерация доступна после настройки LLM на сервере/);
  assert.ok(all(root, 'details').some(n => n.textContent.includes('Ручной импорт JSON-ответа')));
  await fire(button(root, 'Правила — Аналитика · КК'), 'click');
  const generated = form(root, 'Импортировать JSON-ответ');
  const numbers = all(generated, 'input').filter(n => n.attrs.type === 'number');
  assert.deepEqual(numbers.map(n => n.value), ['5', '4']);
  numbers[0].value = '2'; numbers[1].value = '3';
  const [topics, response] = all(generated, 'textarea');
  topics.value = '  сервис  \nтестирование\n';
  response.value = '{"questions":[{"question":"Вопрос?","options":["Да","Нет"],"correct_answer":0}]}';
  await fire(generated, 'submit');
  const post = h.calls.filter(c => c.method === 'POST');
  assert.equal(post.length, 1);
  assert.equal(post[0].url, '/api/testing/imports/from-generated');
  assert.equal(JSON.stringify(post[0].body), JSON.stringify({ source_page_id: 'page-1', source_revision_id: 'revision-42',
    settings: { questions_count: 2, answers_count: 3, topics: ['сервис', 'тестирование'] },
    response: { questions: [{ question: 'Вопрос?', options: ['Да', 'Нет'], correct_answer: 0 }] } }));
  assert.match(root.textContent, /В ответе 1 вопросов, запрошено 2/);
  assert.match(root.textContent, /Записи: 1–1 из 1/);
  assert.match(root.textContent, /Источник выбран вручную, связь с LLM ещё не подтверждена/);
  assert.match(root.textContent, /Исходная компетенция статьи: K1 — Аналитика/);
  assert.equal(all(form(root, 'Сохранить правки'), 'select')[0].value, 'K1');
  assert.equal(button(root, 'Одобрить запись').disabled, false);
  assert.ok(h.calls.every(c => c.url.startsWith('/api/testing/imports')));
});

test('malformed and oversized responses and invalid settings never POST; optional response file works', async () => {
  const h = await harness((method, url) => url.includes('/source-pages?') ? { items: [{ id: 'p', title: 'Статья', space_name: 'Отдел', current_revision_id: 'r', competency_id: 'comp-id', competency_code: 'K1', competency_name: 'Аналитика' }], total: 1 } :
    url === '/api/testing/imports/from-generated' ? { id: 'created' } :
      url.startsWith('/api/testing/imports?') ? [] : { filename: 'Ответ', total: 0, items: [] });
  const root = await h.testing.renderQuestionImports();
  const generated = form(root, 'Импортировать JSON-ответ');
  const text = all(generated, 'textarea')[1], fileInput = all(generated, 'input').find(n => n.attrs.type === 'file');
  text.value = '{'; await fire(generated, 'submit');
  assert.match(root.textContent, /Выберите статью/);
  await fire(button(root, 'Статья — Аналитика · Отдел'), 'click');
  await fire(generated, 'submit');
  assert.match(root.textContent, /JSON-ответ некорректен/);
  text.value = JSON.stringify({ questions: [] }) + ' '.repeat(524288);
  await fire(generated, 'submit');
  assert.match(root.textContent, /512 КиБ/);
  text.value = '{"questions":[]}';
  const count = all(generated, 'input').find(n => n.attrs.type === 'number');
  count.value = '31'; await fire(generated, 'submit');
  assert.match(root.textContent, /Проверьте параметры/);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  count.value = '5'; fileInput.files = [file('reply.json', '{"questions":[]}')];
  await fire(generated, 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('generated import cannot discard dirty reviewer rows; KK builder remains mounted', async () => {
  const h = await harness((method, url) => {
    if (url === '/api/testing/tests' || url.startsWith('/api/testing/questions?')) return [];
    if (url.includes('/source-pages?')) return { items: [{ id: 'p', title: 'Статья', space_name: 'КК', current_revision_id: 'r', competency_id: 'comp-id', competency_code: 'K1', competency_name: 'Аналитика' }], total: 1 };
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'old', filename: 'old.json', total: 1 }];
    if (url === '/api/testing/imports/from-generated') return { id: 'new' };
    if (url.startsWith('/api/testing/imports/')) return { filename: 'old.json', total: 1, items: [{ id: 'row', status: 'pending',
      expected_token: 'v1', payload: { question: 'Старый', options: [] }, validation_errors: [] }] };
    throw new Error(`Unexpected ${method} ${url}`);
  });
  const root = await h.testing.renderResponsibleTesting([{ competency_id: 'c', code: 'K1', name: 'Компетенция' }]);
  const builder = form(root, 'Создать тест'), title = all(builder, 'input')[0]; title.value = 'Мой черновик';
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки'), question = all(edit, 'textarea')[0];
  question.value = 'Несохранённая правка'; await fire(question, 'input');
  assert.equal(root.hasUnsavedChanges(), true);
  assert.ok(all(edit, 'option').some(o => o.attrs.value === 'K1'));
  await fire(button(root, 'Статья — Аналитика · КК'), 'click');
  all(form(root, 'Импортировать JSON-ответ'), 'textarea')[1].value = '{"questions":[]}';
  await fire(form(root, 'Импортировать JSON-ответ'), 'submit');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  assert.equal(question.value, 'Несохранённая правка');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  assert.equal(form(root, 'Создать тест'), builder);
  assert.equal(title.value, 'Мой черновик');
});

test('generated source must be explicitly confirmed before approval, including after reload with pinned revision', async () => {
  const item = { id: 'row', status: 'pending', ordinal: 1, expected_token: 'v1', validation_errors: [],
    payload: { question: 'Raw response' }, edited_payload: { question: 'Сверенный вопрос', competency_code: 'K1', type: 'single',
      options: [{ id: '1', text: 'Верно', is_correct: true }, { id: '2', text: 'Неверно', is_correct: false }],
      source_page_id: 'page-1', source_revision_id: 'revision-1' } };
  const respond = (method, url, body) => {
    if (url.startsWith('/api/testing/imports/source-pages?')) return { items: [], total: 0 };
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'generated-import', filename: 'generated-response.json', total: 1 }];
    if (method === 'GET' && url.startsWith('/api/testing/imports/generated-import?')) return {
      filename: 'generated-response.json', status: 'validated', total: 1,
      payload: { kind: 'generated_response_v1', source: { page_id: 'page-1', revision_id: 'revision-1', provenance: 'selection_only' } },
      items: [item] };
    if (method === 'POST' && url.endsWith('/review')) {
      assert.equal(body.source_confirmed, true);
      item.status = 'approved';
      return { ...item };
    }
    throw new Error(`Unexpected ${method} ${url}`);
  };
  // Fresh render simulates reopening an existing import with no in-memory generated IDs.
  for (let open = 0; open < 2; open++) {
    item.status = 'pending';
    const h = await harness(respond);
    const root = await h.testing.renderQuestionImports();
    await fire(button(root, 'Открыть импорт'), 'click');
    assert.match(root.textContent, /Источник выбран вручную, связь с LLM ещё не подтверждена/);
    const edit = form(root, 'Сохранить правки');
    const approve = button(edit, 'Одобрить запись');
    const confirmed = all(edit, 'input').filter(n => n.attrs.type === 'checkbox').at(-1);
    assert.match(edit.textContent, /лично сверил\(а\) вопрос с выбранной статьёй/);
    assert.equal(confirmed.checked, false);
    assert.equal(approve.disabled, false);
    await fire(approve, 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
    assert.match(edit.textContent, /подтвердите источник вручную/);
    confirmed.checked = true; await fire(confirmed, 'change');
    assert.equal(approve.disabled, false, 'checking confirmation must not make question edits dirty');
    await fire(approve, 'click');
    const review = h.calls.filter(c => c.method === 'POST');
    assert.equal(review.length, 1);
    assert.equal(JSON.stringify(review[0].body), JSON.stringify({ expected_token: 'v1', decision: 'approve', source_confirmed: true }));
    assert.equal(review[0].url, '/api/testing/imports/generated-import/items/row/review');
  }
});

test('ordinary JSON file imports also require explicit source confirmation with a pinned revision', async () => {
  const item = { id: 'manual-row', status: 'pending', expected_token: 'v1', validation_errors: [],
    payload: { question: 'Вопрос', competency_code: 'K1', type: 'single',
      options: [{ id: 'a', text: 'Да', is_correct: true }, { id: 'b', text: 'Нет', is_correct: false }],
      source_page_id: 'manual-page', source_revision_id: 'manual-revision' } };
  const h = await harness((method, url, body) => {
    if (url.startsWith('/api/testing/imports/source-pages?')) return { items: [], total: 0 };
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'manual-import', filename: 'manual.json', total: 1 }];
    if (method === 'GET' && url.startsWith('/api/testing/imports/manual-import?')) return {
      filename: 'manual.json', status: 'validated', total: 1, payload: { questions: [item.payload] }, items: [item] };
    if (method === 'POST' && url.endsWith('/review')) { item.status = 'approved'; return { ...item }; }
    throw new Error(`Unexpected ${method} ${url} ${JSON.stringify(body)}`);
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки');
  assert.match(edit.textContent, /лично сверил.*источник и указанную версию/);
  await fire(button(edit, 'Одобрить запись'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  confirmSource(root);
  await fire(button(edit, 'Одобрить запись'), 'click');
  const review = h.calls.find(c => c.method === 'POST');
  assert.equal(JSON.stringify(review.body), JSON.stringify({ expected_token: 'v1', decision: 'approve', source_confirmed: true }));
  assert.doesNotMatch(root.textContent, /Источник выбран вручную, связь с LLM ещё не подтверждена/);
});

const pageId = '11111111-1111-4111-8111-111111111111';
const revisionId = '22222222-2222-4222-8222-222222222222';
const importId = '33333333-3333-4333-8333-333333333333';
const sourcePages = { total: 2, items: [
  { id: pageId, current_revision_id: revisionId, title: 'Выбранная статья', space_name: 'Знания', content: 'ARTICLE SECRET',
    competency_id: '55555555-5555-4555-8555-555555555555', competency_code: 'K1', competency_name: 'Аналитика' },
  { id: '44444444-4444-4444-8444-444444444444', current_revision_id: revisionId, title: 'Другая статья', space_name: 'Знания',
    competency_id: '55555555-5555-4555-8555-555555555555', competency_code: 'K1', competency_name: 'Аналитика' }
] };
const realPayload = { kind: 'generated_response_v1', source: { page_id: pageId, revision_id: revisionId,
  provenance: 'request_completed', competency: { id: '55555555-5555-4555-8555-555555555555', code: 'K1', name: 'Аналитика' } },
  generation: { content_verified: false, revision_pinned: false } };

test('real generation sends only UUID source and settings locally; shared busy prevents all duplicate import paths', async () => {
  let finish;
  const gate = new Promise(resolve => { finish = resolve; });
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.startsWith('/api/testing/imports?')) return [];
    if (url === '/api/testing/imports/generate') return gate;
    if (url.startsWith(`/api/testing/imports/${importId}?`)) return { filename: 'Вопросы по статье', total: 1, pending: 1,
      status: 'validated', payload: realPayload, items: [{ id: 'row', ordinal: 1, status: 'pending', expected_token: 'v1',
        validation_errors: [], payload: { question: 'Что проверить?', options: ['Да', 'Нет'], correct_answer: 0 },
        edited_payload: { question: 'Что проверить?', competency_code: 'K1', type: 'single',
          options: [{ id: 'a', text: 'Да', is_correct: true }, { id: 'b', text: 'Нет', is_correct: false }] } }] };
    throw Error(`Unexpected ${method} ${url}`);
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  const generated = form(root, 'Импортировать JSON-ответ');
  const [count, answers] = all(generated, 'input').filter(n => n.attrs.type === 'number');
  const [topics, response] = all(generated, 'textarea');
  count.value = '3'; answers.value = '2'; topics.value = '  Тема 1\n\nТема 2 ';
  response.value = 'MANUAL RESPONSE MUST NOT BE SENT';
  const pending = fire(button(root, 'Сгенерировать'), 'click');
  while (!h.calls.some(c => c.method === 'POST')) await Promise.resolve();
  assert.match(root.textContent, /Генерация….*45 секунд/);
  for (const control of [count, answers, topics, response, button(root, 'Сгенерировать'), button(root, 'Импортировать JSON-ответ'),
    button(root, 'Загрузить JSON'), button(root, 'Найти статьи'), button(root, 'Другая статья — Аналитика · Знания')])
    assert.equal(control.disabled, true);
  count.value = '30'; await fire(count, 'change');
  await fire(button(root, 'Другая статья — Аналитика · Знания'), 'click');
  await fire(button(root, 'Сгенерировать'), 'click');
  await fire(generated, 'submit');
  await fire(form(root, 'Загрузить JSON'), 'submit');
  const posts = h.calls.filter(c => c.method === 'POST');
  assert.equal(posts.length, 1);
  assert.equal(posts[0].url, '/api/testing/imports/generate');
  assert.equal(JSON.stringify(posts[0].body), JSON.stringify({ source_page_id: pageId, source_revision_id: revisionId,
    settings: { questions_count: 3, answers_count: 2, topics: ['Тема 1', 'Тема 2'] } }));
  assert.doesNotMatch(JSON.stringify(posts[0].body), /response|ARTICLE|MANUAL|csrf|https?:|content|text/);
  finish({ id: importId, status: 'validated', total: 1, warning: 'count mismatch' });
  await pending;
  assert.match(root.textContent, /Ответ получен от LLM\. Проверьте соответствие статье перед одобрением\./);
  assert.match(root.textContent, /В ответе 1 вопросов, запрошено 3/);
  assert.equal(button(root, 'Одобрить запись').disabled, false);
  assert.equal(all(form(root, 'Сохранить правки'), 'select')[0].value, 'K1');
  assert.equal(count.disabled, false);
  assert.equal(button(root, 'Сгенерировать').disabled, true);
  assert.ok(h.calls.every(c => c.url.startsWith('/api/testing/imports')));
  assert.doesNotMatch(root.textContent, /ARTICLE SECRET|LLM не подключена|точно соответствует/);
});

test('generation validates selected revision, question/answer limits and topics before POST', async () => {
  const h = await harness((method, url) => url.includes('/source-pages?') ? sourcePages : []);
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.match(root.textContent, /Выберите статью/);
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  const generated = form(root, 'Импортировать JSON-ответ');
  const [count, answers] = all(generated, 'input').filter(n => n.attrs.type === 'number');
  const topics = all(generated, 'textarea')[0];
  for (const [q, a, t] of [['0', '2', ''], ['31', '2', ''], ['1.5', '2', ''], ['1', '1', ''], ['1', '9', ''],
    ['1', '2', Array.from({ length: 11 }, () => 'Тема').join('\n')]]) {
    count.value = q; answers.value = a; topics.value = t;
    await fire(button(root, 'Сгенерировать'), 'click');
    assert.match(root.textContent, /Проверьте параметры/);
  }
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
});

test('generation errors are meaningful, never claim success, do not auto-retry and offer history recovery', async () => {
  for (const [status, code, expected, upstream = 422] of [
    [503, 'llm_not_configured', /не настроена на сервере/], [504, 'llm_timeout', /не ответил за 45 секунд/],
    [502, 'llm_request_rejected', /LLM отклонил запрос.*Код сервиса: 422/],
    [502, 'llm_request_rejected', /LLM отклонил запрос.*Код сервиса: 404/, 404],
    [502, 'llm_unavailable', /временно недоступен/], [502, 'llm_invalid_response', /некорректный ответ/],
    [422, undefined, /Сервис отклонил запрос/], [undefined, undefined, /Импорт мог быть создан: проверьте историю/]
  ]) {
    const h = await harness((method, url) => {
      if (url.includes('/source-pages?')) return sourcePages;
      if (url.startsWith('/api/testing/imports?')) return [];
      if (method === 'POST') throw Object.assign(Error('PRIVATE UPSTREAM TOKEN'), { status, code, details: { upstream_status: upstream } });
      throw Error('unexpected detail lookup after failed generation');
    });
    const root = await h.testing.renderQuestionImports();
    await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
    await fire(button(root, 'Сгенерировать'), 'click');
    assert.match(root.textContent, expected);
    assert.doesNotMatch(root.textContent, /Импорт создан|PRIVATE UPSTREAM TOKEN|Готово\./);
    assert.equal(button(root, 'Сгенерировать').disabled, false);
    await fire(button(root, 'Обновить историю импортов'), 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
    assert.equal(all(root, 'a').some(n => n.textContent.includes('Открыть импорт «')), false);
  }
});

test('successful generation followed by failed GET keeps title link and reload history, never reruns POST', async () => {
  let failDetail = true;
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.startsWith('/api/testing/imports?')) return [];
    if (method === 'POST') return { id: importId, status: 'invalid', total: 5 };
    if (failDetail) throw Error('Сеть недоступна');
    return { filename: 'Вопросы по статье', total: 0, payload: realPayload, items: [] };
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.match(root.textContent, /Импорт создан, но записи не открыты.*Повторять генерацию.*не нужно/);
  assert.doesNotMatch(root.textContent, new RegExp(`${pageId}|${revisionId}|${importId}`));
  const link = all(root, 'a').find(n => n.textContent === 'Открыть импорт «Выбранная статья»');
  assert.ok(link.attrs.href.includes(encodeURIComponent(importId)));
  await fire(button(root, 'Сгенерировать'), 'click');
  await fire(button(root, 'Обновить историю импортов'), 'click');
  failDetail = false;
  await fire(link, 'click');
  assert.match(root.textContent, /Ответ получен от LLM/);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
});

test('completed response provenance survives fresh renders and still needs explicit source confirmation with pinned revision', async () => {
  for (let open = 0; open < 2; open++) {
    const item = { id: 'row', status: 'pending', ordinal: 1, expected_token: 'v1', validation_errors: [],
      payload: { question: 'Сверенный вопрос', competency_code: 'K1', type: 'single', options: [],
        source_page_id: pageId, source_revision_id: revisionId } };
    const h = await harness((method, url, body) => {
      if (url.includes('/source-pages?')) return { total: 0, items: [] };
      if (url.startsWith('/api/testing/imports?')) return [{ id: importId, filename: 'Вопросы по статье', total: 1 }];
      if (method === 'GET') return { filename: 'Вопросы по статье', total: 1, payload: realPayload, items: [item] };
      assert.equal(body.source_confirmed, true);
      return { ...item, status: 'approved' };
    });
    const root = await h.testing.renderQuestionImports();
    await fire(button(root, 'Открыть импорт'), 'click');
    assert.match(root.textContent, /Ответ получен от LLM\. Проверьте соответствие статье перед одобрением\./);
    assert.doesNotMatch(root.textContent, /LLM не подключена|Источник выбран вручную, связь с LLM/);
    const edit = form(root, 'Сохранить правки');
    assert.match(edit.textContent, /лично сверил.*выбранной статьёй и указанной версией/);
    await fire(button(edit, 'Одобрить запись'), 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
    confirmSource(root);
    await fire(button(edit, 'Одобрить запись'), 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  }
});

test('generation cannot replace dirty import review or dirty test builder without explicit discard', async () => {
  let finish;
  const gate = new Promise(resolve => { finish = resolve; });
  const h = await harness((method, url) => {
    if (url === '/api/testing/tests' || url.includes('/questions?')) return [];
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.startsWith('/api/testing/imports?')) return [{ id: 'old', filename: 'Старый импорт', total: 1 }];
    if (url === '/api/testing/imports/generate') return gate;
    return { filename: url.includes('/old?') ? 'Старый импорт' : 'Новый импорт', total: 1, items: [{
      id: 'row', status: 'pending', expected_token: 'v1', validation_errors: [], payload: { question: 'Вопрос', options: [] }
    }] };
  });
  const root = await h.testing.renderResponsibleTesting([{ competency_id: 'c', name: 'КК' }]);
  const builder = form(root, 'Создать тест'), title = all(builder, 'input')[0]; title.value = 'Черновик теста';
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки'), question = all(edit, 'textarea')[0];
  question.value = 'Правка до запроса'; await fire(question, 'input');
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  await fire(button(root, 'Остаться в импорте'), 'click');
  assert.equal(form(root, 'Сохранить правки'), edit);
  await fire(button(root, 'Сгенерировать'), 'click');
  const pending = fire(button(root, 'Сбросить правки и продолжить'), 'click');
  while (!h.calls.some(c => c.method === 'POST')) await Promise.resolve();
  question.value = 'Новая правка во время генерации'; await fire(question, 'input');
  finish({ id: importId, status: 'invalid', total: 5 }); await pending;
  assert.equal(form(root, 'Сохранить правки'), edit);
  assert.equal(question.value, 'Новая правка во время генерации');
  assert.ok(button(root, 'Сбросить правки и продолжить'));
  assert.equal(form(root, 'Создать тест'), builder);
  assert.equal(title.value, 'Черновик теста');
  await fire(button(root, 'Сбросить правки и продолжить'), 'click');
  assert.match(root.textContent, /Новый импорт/);
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  assert.equal(form(root, 'Создать тест'), builder);
});

test('both manual import paths share the generation lock and ambiguous network failures direct to history', async () => {
  for (const mode of ['response', 'file']) {
    let finish;
    const gate = new Promise((resolve, reject) => { finish = () => reject(new TypeError('Failed to fetch')); });
    const h = await harness((method, url) => {
      if (url.includes('/source-pages?')) return sourcePages;
      if (url.startsWith('/api/testing/imports?')) return [];
      if (method === 'POST') return gate;
      throw Error('Unexpected detail read');
    });
    const root = await h.testing.renderQuestionImports();
    await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
    const generated = form(root, 'Импортировать JSON-ответ'), upload = form(root, 'Загрузить JSON');
    all(generated, 'textarea')[1].value = '{"questions":[]}';
    all(upload, 'input')[0].files = [file('questions.json', '{"questions":[]}')];
    const pending = fire(mode === 'response' ? generated : upload, 'submit');
    while (!h.calls.some(c => c.method === 'POST')) await Promise.resolve();
    await fire(button(root, 'Сгенерировать'), 'click');
    await fire(generated, 'submit');
    await fire(upload, 'submit');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
    finish(); await pending;
    assert.match(root.textContent, /[Пп]роверьте историю импортов перед повторной отправкой/);
    assert.doesNotMatch(root.textContent, /Импорт создан|Файл должен содержать корректный JSON/);
    await fire(button(root, 'Обновить историю импортов'), 'click');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
    assert.equal(button(root, 'Сгенерировать').disabled, false);
  }
});

test('blank optional topics send an empty list, not the source competency', async () => {
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.startsWith('/api/testing/imports?')) return [];
    if (method === 'POST') return { id: importId, total: 0 };
    return { total: 0, items: [], payload: realPayload };
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  const generated = form(root, 'Импортировать JSON-ответ');
  all(generated, 'textarea')[0].value = '  \n\n';
  await fire(button(root, 'Сгенерировать'), 'click');
  const outbound = h.calls.find(c => c.method === 'POST');
  assert.deepEqual(Array.from(outbound.body.settings.topics), []);
  assert.equal(outbound.body.source_page_id, pageId);
  assert.equal(outbound.body.source_revision_id, revisionId);
  assert.doesNotMatch(JSON.stringify(outbound.body.settings), /Аналитика|K1|55555555-5555/);
});

test('source competency is classification only; ten optional topics go unchanged without IDs or automatic prepending', async () => {
  const h = await harness((method, url) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.startsWith('/api/testing/imports?')) return [];
    if (method === 'POST') return { id: importId, total: 0 };
    return { total: 0, items: [], payload: realPayload };
  });
  const root = await h.testing.renderQuestionImports();
  await fire(button(root, 'Выбранная статья — Аналитика · Знания'), 'click');
  const generated = form(root, 'Импортировать JSON-ответ');
  assert.match(generated.textContent, /Основная компетенция: K1 — Аналитика/);
  assert.match(generated.textContent, /Дополнительные темы \(необязательно\), до 10/);
  assert.match(generated.textContent, /не добавляется в темы/);
  assert.doesNotMatch(generated.textContent, /первой темой/);
  assert.equal(all(generated, 'select').length, 0);
  assert.doesNotMatch(generated.textContent, /55555555-5555/);
  const topics = all(generated, 'textarea')[0];
  topics.value = Array.from({ length: 11 }, (_, i) => `Тема ${i}`).join('\n');
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  topics.value = Array.from({ length: 10 }, (_, i) => `Тема ${i}`).join('\n');
  await fire(button(root, 'Сгенерировать'), 'click');
  const outbound = h.calls.find(c => c.method === 'POST');
  assert.equal(outbound.body.settings.topics.length, 10);
  assert.deepEqual(Array.from(outbound.body.settings.topics), topics.value.split('\n'));
  assert.doesNotMatch(JSON.stringify(outbound.body.settings), /Аналитика|K1|55555555-5555/);
  assert.equal(outbound.body.source_page_id, pageId);
  assert.equal(outbound.body.source_revision_id, revisionId);
});

test('generated source snapshot survives manual competency override and save; explicit confirmation approves only once', async () => {
  const snapshot = { id: 'source-cid', code: 'K1', name: 'Историческое название статьи' };
  const envelope = { ...realPayload, source: { ...realPayload.source, competency: snapshot } };
  let item = { id: 'row', ordinal: 1, status: 'pending', expected_token: 'v1', validation_errors: [],
    payload: { question: 'Исходный ответ', options: ['Да', 'Нет'], correct_answer: 0 },
    edited_payload: { question: 'Вопрос', competency_code: 'K1', type: 'single',
      options: [{ id: 'a', text: 'Да', is_correct: true }, { id: 'b', text: 'Нет', is_correct: false }],
      source_page_id: pageId, source_revision_id: revisionId } };
  const h = await harness((method, url, body) => {
    if (url.includes('/source-pages?')) return sourcePages;
    if (url.startsWith('/api/testing/imports?')) return [{ id: importId, filename: 'Вопросы', total: 1 }];
    if (method === 'GET') return { filename: 'Вопросы', total: 1, payload: envelope, items: [item] };
    if (method === 'PUT') item = { ...item, edited_payload: body.edited_payload, expected_token: 'v2' };
    else item = { ...item, status: 'approved', expected_token: 'v3' };
    return { ...item };
  });
  const root = await h.testing.renderQuestionImports(() => {}, [
    { competency_id: 'source-cid', code: 'K1', name: 'Текущее название' },
    { competency_id: 'override-cid', code: 'K2', name: 'Другая компетенция' }
  ]);
  await fire(button(root, 'Открыть импорт'), 'click');
  assert.match(root.textContent, /Исходная компетенция статьи: K1 — Историческое название статьи/);
  let edit = form(root, 'Сохранить правки');
  const code = all(edit, 'select')[0];
  assert.equal(code.value, 'K1');
  assert.doesNotMatch(edit.textContent, /отличается от исходной/);
  assert.equal(button(edit, 'Одобрить запись').disabled, false);
  await fire(button(edit, 'Одобрить запись'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  code.value = 'K2'; await fire(code, 'change');
  assert.match(edit.textContent, /отличается от исходной компетенции статьи/);
  assert.equal(button(edit, 'Одобрить запись').disabled, true);
  await fire(edit, 'submit');
  const saved = h.calls.find(c => c.method === 'PUT').body.edited_payload;
  assert.equal(saved.competency_code, 'K2');
  assert.equal(saved.source_page_id, pageId);
  assert.equal(saved.source_revision_id, revisionId);
  assert.equal(envelope.source.competency, snapshot);
  assert.equal(snapshot.code, 'K1');
  assert.equal(item.payload.competency_code, undefined);
  edit = form(root, 'Сохранить правки');
  assert.match(edit.textContent, /отличается от исходной компетенции статьи/);
  const approve = button(edit, 'Одобрить запись');
  await fire(approve, 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
  confirmSource(root);
  await fire(approve, 'click');
  await fire(approve, 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 1);
  assert.equal(h.calls.find(c => c.method === 'POST').body.source_confirmed, true);
  assert.match(root.textContent, /Исходная компетенция статьи: K1 — Историческое название статьи/);
});

test('no eligible articles explains publication, competency and active KK requirements without unauthorized edit links', async () => {
  const h = await harness((_method, url) => url.includes('/source-pages?')
    ? { total: 1, items: [{ id: pageId, title: 'Без компетенции', current_revision_id: revisionId }] } : []);
  const root = await h.testing.renderQuestionImports();
  assert.match(root.textContent, /Нужна опубликованная статья с активной основной компетенцией из утверждённой активной карты КК/);
  assert.equal(all(root, 'a').some(a => a.attrs.href?.startsWith('#/edit/')), false);
  assert.equal(all(root, 'button').some(b => b.attrs.class?.includes('cm-source-choice')), false);
  await fire(button(root, 'Сгенерировать'), 'click');
  assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
});

test('renamed source code reused by another competency uses immutable IDs for live overrides, not historical labels', async () => {
  // The current code is optional here: complete active choices are enough to
  // distinguish A from B even when A's historical code now belongs to B.
  for (const includeCurrentCode of [true, false]) {
    const snapshot = { id: 'competency-A', code: 'OLD', name: 'Историческое название A' };
    const envelope = { ...realPayload, source: { ...realPayload.source, competency: snapshot,
      ...(includeCurrentCode ? { competency_current_code: 'NEW' } : {}) } };
    let item = { id: 'row', ordinal: 1, status: 'pending', expected_token: 'v1', validation_errors: [], competency_mismatch: false,
      payload: { question: 'Исходный ответ' }, edited_payload: { question: 'Вопрос', competency_code: 'NEW', type: 'single',
        options: [], source_page_id: pageId, source_revision_id: revisionId } };
    const h = await harness((method, url, body) => {
      if (url.includes('/source-pages?')) return { items: [], total: 0 };
      if (url.startsWith('/api/testing/imports?')) return [{ id: importId, filename: 'Вопросы', total: 1 }];
      if (method === 'GET') return { filename: 'Вопросы', total: 1, payload: envelope, items: [item] };
      assert.equal(method, 'PUT');
      item = { ...item, edited_payload: body.edited_payload, expected_token: 'v2',
        competency_mismatch: body.edited_payload.competency_code !== 'NEW' };
      return { ...item };
    });
    const root = await h.testing.renderQuestionImports(() => {}, [
      { competency_id: 'competency-A', code: 'NEW', name: 'Текущее название A' },
      { competency_id: 'competency-B', code: 'OLD', name: 'Другая компетенция B' }
    ]);
    await fire(button(root, 'Открыть импорт'), 'click');
    assert.match(root.textContent, /Исходная компетенция статьи: OLD — Историческое название A/);
    let edit = form(root, 'Сохранить правки');
    const code = all(edit, 'select')[0];
    assert.equal(code.value, 'NEW');
    assert.doesNotMatch(edit.textContent, /отличается от исходной/);
    assert.equal(button(edit, 'Одобрить запись').disabled, false);
    const question = all(edit, 'textarea')[0];
    question.value = 'Изменённый вопрос'; await fire(question, 'input');
    assert.doesNotMatch(edit.textContent, /отличается от исходной/);
    code.value = 'OLD'; await fire(code, 'change');
    assert.match(edit.textContent, /отличается от исходной/);
    assert.equal(button(edit, 'Одобрить запись').disabled, true);
    code.value = 'NEW'; await fire(code, 'change');
    assert.doesNotMatch(edit.textContent, /отличается от исходной/);
    code.value = 'OLD'; await fire(code, 'change');
    await fire(edit, 'submit');
    edit = form(root, 'Сохранить правки');
    assert.match(edit.textContent, /отличается от исходной/);
    assert.equal(all(edit, 'select')[0].value, 'OLD');
    assert.equal(item.competency_mismatch, true);
    assert.deepEqual(envelope.source.competency, snapshot);
    assert.equal(envelope.source.competency.code, 'OLD');
    assert.equal(h.calls.filter(c => c.method === 'POST').length, 0);
    await fire(button(root, 'Обновить импорт'), 'click');
    assert.match(form(root, 'Сохранить правки').textContent, /отличается от исходной/);
  }
});

test('review mismatch falls back to payload.source current code when choices lack IDs and server flag is absent', async () => {
  const envelope = { ...realPayload, source: { ...realPayload.source,
    competency: { id: 'competency-A', code: 'OLD', name: 'Снимок A' }, competency_current_code: 'NEW' } };
  const h = await harness((_method, url) => url.includes('/source-pages?') ? { total: 0, items: [] } :
    url.startsWith('/api/testing/imports?') ? [{ id: importId, filename: 'Вопросы', total: 1 }] :
      { filename: 'Вопросы', total: 1, payload: envelope, items: [{ id: 'row', status: 'pending', expected_token: 'v1',
        validation_errors: [], edited_payload: { question: 'Вопрос', competency_code: 'NEW', type: 'single', options: [] } }] });
  const root = await h.testing.renderQuestionImports(() => {}, [
    { code: 'NEW', name: 'Текущее название A' }, { code: 'OLD', name: 'Другая компетенция B' }
  ]);
  await fire(button(root, 'Открыть импорт'), 'click');
  const edit = form(root, 'Сохранить правки'), code = all(edit, 'select')[0];
  assert.doesNotMatch(edit.textContent, /отличается от исходной/);
  code.value = 'OLD'; await fire(code, 'change');
  assert.match(edit.textContent, /отличается от исходной/);
  code.value = 'NEW'; await fire(code, 'change');
  assert.doesNotMatch(edit.textContent, /отличается от исходной/);
});

test('unchanged reviewer forms prefer explicit server mismatch flags over browser-side inference', async () => {
  for (const mismatch of [false, true]) {
    const h = await harness((_method, url) => url.includes('/source-pages?') ? { total: 0, items: [] } :
      url.startsWith('/api/testing/imports?') ? [{ id: importId, filename: 'Вопросы', total: 1 }] :
        { filename: 'Вопросы', total: 1, payload: { ...realPayload, source: { ...realPayload.source,
          competency: { id: 'competency-A', code: 'OLD', name: 'Снимок A' }, competency_current_code: 'NEW' } },
        items: [{ id: 'row', status: 'pending', expected_token: 'v1', competency_mismatch: mismatch,
          validation_errors: [], edited_payload: { question: 'Вопрос', competency_code: 'NEW', type: 'single', options: [] } }] });
    const root = await h.testing.renderQuestionImports(() => {}, [{ competency_id: 'competency-A', code: 'NEW', name: 'Текущее A' }]);
    await fire(button(root, 'Открыть импорт'), 'click');
    const edit = form(root, 'Сохранить правки');
    assert.equal(edit.textContent.includes('отличается от исходной'), mismatch);
    // Source confirmation is not an edit and must not change the server warning.
    confirmSource(root);
    const confirmed = all(edit, 'input').filter(n => n.attrs.type === 'checkbox').at(-1);
    await fire(confirmed, 'change');
    assert.equal(edit.textContent.includes('отличается от исходной'), mismatch);
  }
});
