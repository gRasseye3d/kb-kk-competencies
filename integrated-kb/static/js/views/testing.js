import { api, el, navigate, state } from '../app.js';

// Shared module components. Identifiers stay in values, requests and routes only.
export const empty = text => el('p', { class: 'empty-state' }, text);
export const field = (title, input) => el('label', { class: 'field' }, title, input);
export const card = (title, ...children) => el('section', { class: 'cm-card' }, el('h3', {}, title), ...children);
export const input = (maxLength = 200) => el('input', { required: '', maxlength: maxLength });
export function select(items, placeholder = 'Выберите…') {
  return el('select', { required: '' }, el('option', { value: '' }, placeholder),
    ...items.map(item => el('option', { value: item.id }, item.name || 'Без названия')));
}
const statuses = { draft: 'Черновик', returned: 'Возвращена', pending_approval: 'На утверждении',
  approved: 'Утверждено', archived: 'Архив', pending: 'На проверке', rejected: 'Отклонён',
  invalid: 'Ошибки проверки', validated: 'Ожидает проверки', processed: 'Проверен',
  published: 'Опубликован', assigned: 'Назначен', in_progress: 'В процессе', completed: 'Завершён', graded: 'Оценён' };
export const badge = status => el('span', { class: `status-badge status-${status}` }, statuses[status] || 'Статус неизвестен');
export const dateLabel = value => value && !Number.isNaN(new Date(value).getTime())
  ? new Date(value).toLocaleString('ru-RU', { dateStyle: 'short', timeStyle: 'short' }) : 'Не указан';
export function errorText(error) {
  if (error.status === 428) return 'Не хватает данных для проверки актуальности. Обновите данные перед сохранением.';
  if (error.code === 'due_missing') return 'Срок назначения не указан. Начать тест нельзя. Обратитесь к руководителю.';
  if (error.code === 'article_competency_required') return 'Выберите опубликованную статью с активной основной компетенцией из утверждённой карты КК.';
  if (error.code === 'assessment_unavailable') {
    const competencies = error.details?.competencies || [];
    return 'Начать тест пока нельзя. ' + competencies.map(c => {
      const reason = c.reason === 'reserved_active'
        ? 'есть другая незавершённая попытка. Завершите её перед повторным стартом.'
        : `период ожидания 30 дней${c.available_at ? '. Повторная оценка доступна с ' + dateLabel(c.available_at) : ''}.`;
      return `${c.competency_name || 'Компетенция'} — ${reason}`;
    }).join(' ');
  }
  const messages = {
    'Two approved questions per competency required': 'Для каждой компетенции нужны минимум два одобренных вопроса.',
    'No competencies currently available': 'Компетенции пока недоступны: действует период ожидания или есть незавершённая попытка.',
    'Deadline passed': 'Срок выполнения теста истёк.',
    'Deadline must be in the future': 'Укажите срок в будущем.',
    'Deadline required': 'Укажите срок выполнения теста.',
    'Deadline must be future ISO 8601 with timezone': 'Укажите корректный срок выполнения с часовым поясом.',
    'Department required': 'Сначала необходимо назначить подразделение.',
    'Not department responsible': 'Вы не назначены ответственным за это подразделение.',
    'Not department manager': 'Вы не назначены руководителем этого подразделения.',
    'Role required': 'Недостаточно прав для этого действия.',
    'Empty profile': 'Добавьте хотя бы одну компетенцию в карту.'
  };
  return messages[error.message] || (error.message || 'Не удалось выполнить запрос.').replace(
    /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi, 'объект');
}
export async function request(method, url, body) {
  const result = await api(method, url, body);
  // app.api intentionally returns a value for wiki 404s; module operations must fail.
  if (result?.status === 404 && result.error) throw new Error('Данные не найдены. Обновите страницу.');
  return result;
}
export function notice(text = '', error = false) {
  return el('p', { class: `cm-notice${error ? ' is-error' : ''}`, role: 'status', 'aria-live': 'polite' }, text);
}

// Local navigation must not dispatch hashchange: the global wiki router would
// destroy mounted editors. Keep unrelated parameters (including legacy links).
export function responsibleParams() {
  return new URLSearchParams(typeof location === 'undefined' ? '' : location.hash.split('?')[1] || '');
}
export function responsibleHref(changes) {
  const params = responsibleParams();
  params.set('tab', 'responsible');
  for (const [key, value] of Object.entries(changes)) {
    if (value == null) params.delete(key);
    else params.set(key, String(value));
  }
  return `#/competencies?${params}`;
}
export function responsibleLocation(changes) {
  if (typeof history !== 'undefined') history.replaceState(null, '', responsibleHref(changes));
}
export function responsibleLifecycle(root) {
  let mounted = Boolean(root.isConnected), disposed = false, observer = null;
  root.disposeController = () => { disposed = true; observer?.disconnect(); };
  const active = () => {
    if (root.isConnected) mounted = true;
    else if (mounted) disposed = true;
    return !disposed;
  };
  root.isControllerActive = active;
  if (typeof MutationObserver !== 'undefined') {
    observer = new MutationObserver(() => { if (!active()) observer.disconnect(); });
    observer.observe(document.body, { childList: true, subtree: true });
  }
  return active;
}
export function pendingResponsibleChildren(root) {
  return Array.from(root.children || []).some(child =>
    Boolean(child.hasPendingMutation?.()) || pendingResponsibleChildren(child));
}
function controllerActive(node) {
  for (let current = node; current; current = current.parentElement || current.parent) {
    if (current.isControllerActive && !current.isControllerActive()) return false;
  }
  return true;
}
// Every confirmation rechecks the live controller, pending request and editor
// revision. A previously opened confirmation cannot discard a newer editor.
export function guardResponsibleChange(root, message, action, confirmedStamp) {
  if (!controllerActive(root)) return false;
  if (root.hasPendingMutation?.()) {
    message.replaceChildren('Дождитесь завершения текущего запроса. Переход пока недоступен.');
    return false;
  }
  const stamp = root.getChangeStamp?.() ?? root;
  if (root.hasUnsavedChanges?.() && confirmedStamp !== stamp) {
    message.replaceChildren('Есть несохранённые изменения. Сохраните их или подтвердите сброс.',
      el('button', { type: 'button', class: 'btn secondary', onclick: () => {
        if (controllerActive(root)) message.replaceChildren('Переход отменён. Изменения оставлены в редакторе.');
      } }, 'Остаться'),
      el('button', { type: 'button', class: 'btn secondary', onclick: () =>
        guardResponsibleChange(root, message, action, stamp) }, 'Сбросить правки и продолжить'));
    return false;
  }
  message.replaceChildren();
  return action();
}
export function guardResponsibleUnload(root) {
  if (typeof window === 'undefined' || typeof MutationObserver === 'undefined') return;
  const warn = event => {
    if (!root.isConnected || !(root.hasPendingMutation?.() || root.hasUnsavedChanges?.())) return;
    event.preventDefault();
    event.returnValue = '';
  };
  window.addEventListener('beforeunload', warn);
  let connected = root.isConnected;
  const observer = new MutationObserver(() => {
    if (root.isConnected) connected = true;
    else if (connected) {
      window.removeEventListener('beforeunload', warn);
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });
}
export function actionForm(label, children, action, refresh) {
  const status = notice();
  const submit = el('button', { class: 'btn', type: 'submit' }, label);
  const form = el('form', { class: 'cm-form' }, ...children, el('div', { class: 'cm-actions' }, submit), status);
  let busy = false, pending = false;
  form.hasPendingMutation = () => pending;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!controllerActive(form) || busy || submit.disabled || !form.reportValidity()) return;
    busy = pending = true;
    submit.disabled = true;
    status.className = 'cm-notice';
    status.replaceChildren('Сохранение…');
    let conflict = false;
    try {
      const result = await action();
      pending = false;
      if (!controllerActive(form)) return;
      status.replaceChildren('Готово.');
      if (refresh && result !== false) await refresh('Изменения сохранены.');
    } catch (error) {
      pending = false;
      if (!controllerActive(form)) return;
      conflict = (error.status === 409 && !['assessment_unavailable', 'due_missing'].includes(error.code)) || error.status === 428;
      status.className = 'cm-notice is-error';
      status.replaceChildren(error.status === 428 ? errorText(error) : conflict ? 'Данные изменились. Обновите их и проверьте перед повторным действием.' : errorText(error));
      if (conflict && refresh) {
        const reload = el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
          if (!controllerActive(form) || busy) return;
          busy = true;
          try {
            if (await refresh('Данные обновлены. Проверьте актуальное состояние.') !== false && controllerActive(form)) {
              submit.disabled = false;
              status.className = 'cm-notice';
              status.replaceChildren('Данные обновлены. Проверьте актуальное состояние.');
            }
          } catch (loadError) { status.replaceChildren(errorText(loadError), reload); }
          finally { busy = false; }
        } }, 'Обновить данные');
        status.append(reload);
      }
    } finally {
      busy = pending = false;
      if (controllerActive(form)) submit.disabled = conflict;
    }
  });
  return form;
}

export function resultCards(rows, own = false) {
  const grid = el('div', { class: 'evaluation-grid' });
  const groups = new Map();
  for (const row of rows) {
    if (!groups.has(row.assignment_id)) groups.set(row.assignment_id, []);
    groups.get(row.assignment_id).push(row);
  }
  for (const results of groups.values()) {
    const row = results[0];
    const box = card(row.test_title || 'Назначенный тест', badge(row.status),
      ...(row.test_version ? [el('p', { class: 'cm-muted' }, `Версия ${row.test_version}`)] : []),
      el('p', { class: 'cm-muted' }, `Назначен: ${dateLabel(row.assigned_at)} · Срок: ${dateLabel(row.due_at)}`));
    for (const result of results.filter(r => r.competency_id)) box.append(el('div', { class: 'cm-result' },
      el('strong', {}, result.competency_name || 'Компетенция'),
      el('span', {}, `Уровень ${result.level} · верно ${result.correct_count} из ${result.total_count}`)));
    if (own && state.user.roles.includes('employee')) {
      const dueMissing = row.assignment_type === 'manager_assigned' && !row.due_at;
      if (row.status === 'assigned' && dueMissing) box.append(notice(errorText({ code: 'due_missing' }), true));
      if (row.status === 'assigned' && !dueMissing) box.append(actionForm('Начать тест', [], async () => {
        const attempt = await request('POST', `/api/testing/assignments/${row.assignment_id}/start`, {});
        navigate(`#/testing?attempt=${encodeURIComponent(attempt.id)}`);
        return false;
      }, () => navigate('#/testing')));
      if (row.status === 'in_progress' && row.attempt_id) box.append(el('a', { class: 'btn',
        href: `#/testing?attempt=${encodeURIComponent(row.attempt_id)}` }, 'Продолжить тест'));
    }
    grid.append(box);
  }
  if (!rows.length) grid.append(empty('Назначенных тестов пока нет.'));
  return grid;
}

async function attemptCard(attempt) {
  const view = await request('GET', `/api/testing/attempts/${encodeURIComponent(attempt)}`);
  const box = card(view.test_title || 'Прохождение теста', badge(view.status));
  if (view.test_version) box.append(el('p', { class: 'cm-muted' }, `Версия ${view.test_version}`));
  box.append(el('ul', { class: 'cm-list' }, ...(view.competencies || []).map(c => el('li', {},
    el('strong', {}, c.competency_name || 'Компетенция'), ' — ', c.state === 'included' ? 'Включена в тест' :
      c.exclusion_reason === 'reserved_active' ? 'Исключена: другая незавершённая попытка' :
        `Исключена: период ожидания${c.available_at ? ' до ' + dateLabel(c.available_at) : ''}`))));
  if (view.status !== 'in_progress') {
    box.append(el('a', { href: '#/testing', class: 'btn secondary' }, 'К результатам'));
    return box;
  }
  const answers = {};
  let index = 0;
  const questionView = q => {
    const controls = (q.options || []).map(o => {
      const control = el('input', { type: q.type === 'single' ? 'radio' : 'checkbox', name: q.id, value: o.id });
      return { id: o.id, control, label: el('label', { class: 'cm-choice' }, control, o.body) };
    });
    answers[q.id] = controls;
    return el('fieldset', {}, el('legend', {}, `${++index}. ${q.body}`),
      el('p', { class: 'cm-muted' }, q.type === 'single' ? 'Выберите один ответ' : 'Выберите все верные ответы'),
      ...controls.map(c => c.label));
  };
  // Presence of blocks, including an empty array, is authoritative. Old attempts stay readable.
  const questions = Array.isArray(view.blocks) ? view.blocks.flatMap(block => {
    const included = (block.competencies || []).filter(c => (c.questions || []).length);
    return included.length ? [el('section', { class: 'cm-test-block' }, el('h3', {}, block.title || 'Блок'),
      ...included.map(c => el('section', {}, el('h4', {}, c.competency_name || 'Компетенция'),
        ...c.questions.map(questionView))))] : [];
  }) : (view.questions || []).map(questionView);
  box.append(el('p', { class: 'cm-muted' }, 'Ответы сохраняются при отправке. До отправки не закрывайте страницу. Вопросы без ответа считаются неверными. Повторная отправка невозможна.'),
    actionForm('Отправить ответы', questions, async () => {
      const payload = Object.fromEntries(Object.entries(answers).map(([qid, controls]) =>
        [qid, controls.filter(c => c.control.checked).map(c => c.id)]));
      await request('POST', `/api/testing/attempts/${encodeURIComponent(attempt)}/submit`, { answers: payload });
      navigate('#/testing');
      return false;
    }, () => navigate('#/testing')));
  return box;
}

// Default route and employee tab share the same cards; authoring lives in its role tab.
export async function renderTesting({ embedded = false } = {}) {
  const box = el('section', { class: embedded ? 'cm-testing' : 'competency-module' });
  if (!embedded) box.append(el('a', { href: '#/competencies' }, '← Карта компетенций'));
  box.append(el('h2', {}, 'Мои тесты и результаты'));
  try {
    const attempt = new URLSearchParams(location.hash.split('?')[1] || '').get('attempt');
    if (attempt) box.append(await attemptCard(attempt));
    else box.append(resultCards(await request('GET', '/api/testing/results'), true));
  } catch (error) { box.append(notice(errorText(error), true)); }
  return box;
}

export async function renderManagerTesting(department, refresh) {
  if (!state.user.roles.includes('manager')) return notice('Недостаточно прав для назначения тестов.', true);
  const [members, tests] = await Promise.all([
    request('GET', `/api/competencies/departments/${department.id}/members`),
    request('GET', '/api/testing/tests')
  ]);
  const people = members.map(m => ({ id: m.id, name: `${m.display_name || m.login || 'Сотрудник'}${m.login && m.display_name ? ' · ' + m.login : ''}` }));
  const employee = select(people, 'Выберите сотрудника');
  const assignable = tests.filter(t => t.assignable);
  const test = select(assignable.map(t => ({ id: t.id, name: `${t.title || 'Тест'} · опубликована версия ${t.latest_published_version || t.version}` })), 'Выберите опубликованный тест');
  const version = el('select', {}, el('option', { value: '' }, 'Последняя опубликованная на момент назначения'));
  const preview = el('div');
  const versionStatus = notice();
  let versionLoading = false;
  let versionRequest = 0;
  test.addEventListener('change', async () => {
    const generation = ++versionRequest;
    version.value = '';
    version.replaceChildren(el('option', { value: '' }, 'Последняя опубликованная на момент назначения'));
    preview.replaceChildren();
    versionStatus.replaceChildren();
    version.disabled = versionLoading = Boolean(test.value);
    if (!test.value) return;
    try {
      const versions = await request('GET', `/api/testing/tests/${encodeURIComponent(test.value)}/versions`);
      if (generation !== versionRequest) return;
      version.append(...versions.map(v => el('option', { value: v.version }, `Версия ${v.version} · ${dateLabel(v.published_at)}`)));
    } catch (error) {
      if (generation === versionRequest) versionStatus.replaceChildren(errorText(error));
    } finally {
      if (generation === versionRequest) version.disabled = versionLoading = false;
    }
  });
  const deadline = el('input', { type: 'datetime-local', required: '' });
  const assignment = card('Назначить тест', actionForm('Назначить', [field('Сотрудник', employee), field('Тест', test),
    field('Опубликованная версия', version), versionStatus,
    field('Срок выполнения (обязательно, местное время)', deadline)], async () => {
    if (versionLoading) throw new Error('Дождитесь загрузки версий.');
    if (!employee.value || !assignable.some(t => t.id === test.value)) throw new Error('Выберите сотрудника и опубликованный тест.');
    if (!deadline.value) throw new Error('Укажите срок выполнения теста.');
    const due = new Date(deadline.value);
    if (Number.isNaN(due.getTime()) || due <= new Date()) throw new Error('Укажите срок в будущем.');
    await request('POST', '/api/testing/assignments', { user_id: employee.value, test_id: test.value,
      ...(version.value ? { test_version: Number(version.value) } : {}), due_at: due.toISOString() });
  }, refresh));
  assignment.append(actionForm('Просмотреть опубликованные версии', [], async () => {
    if (!test.value) throw new Error('Выберите тест.');
    preview.replaceChildren(await renderTestVersions(test.value));
  }), preview);
  if (!members.length || !assignable.length) assignment.append(empty('Для назначения нужны сотрудники отдела и опубликованный тест.'));
  const target = select(people, 'Выберите сотрудника');
  const results = el('div');
  const history = card('Результаты сотрудника', actionForm('Показать результаты', [field('Сотрудник', target)], async () => {
    const rows = await request('GET', `/api/testing/results?user_id=${encodeURIComponent(target.value)}`);
    results.replaceChildren(resultCards(rows));
  }), results);
  return el('div', { class: 'cm-stack' }, assignment, history);
}

export async function renderResponsibleTesting(competencies, refresh, { area = 'all', isCurrent } = {}) {
  if (!state.user.roles.includes('kk_responsible')) return notice('Черновики доступны только ответственному за карту компетенций.', true);
  if (area === 'tests') return renderTestsWorkbench(competencies, { isCurrent });
  const compact = area === 'questions';
  const tests = compact ? [] : await request('GET', '/api/testing/tests');
  const root = el('div', { class: compact ? 'cm-stack kk-workbench' : 'cm-stack' });
  const active = responsibleLifecycle(root);
  const builders = new Set();
  const bankBusy = new Set();
  let imports, questionDirty = false, questionBusy = false, questionVersion = 0;
  const questionChanged = () => { questionDirty = true; questionVersion++; };
  root.hasUnsavedChanges = () => questionDirty || questionBusy || bankBusy.size > 0 ||
    [...builders].some(builder => builder.hasUnsavedChanges()) || Boolean(imports?.hasUnsavedChanges());
  root.hasPendingMutation = () => questionBusy || bankBusy.size > 0 || pendingResponsibleChildren(root);
  root.getChangeStamp = () => `${questionVersion}:${[...builders].map(builder => builder.getChangeStamp?.() || '').join('|')}`;
  const refreshNotice = notice();
  const refreshTab = async (message, explicitlyDiscardedBuilder = null, discardAll = false) => {
    if (!active()) return false;
    if (!discardAll && [...builders].some(builder => builder !== explicitlyDiscardedBuilder && builder.hasUnsavedChanges())) {
      refreshNotice.replaceChildren('Сначала сохраните изменения всех открытых тестов. Обновление вкладки не выполнено: несохранённые изменения остаются в редакторах.');
      return false;
    }
    refreshNotice.replaceChildren();
    if (refresh) await refresh(message, discardAll);
  };
  // Bank actions must not replace this tab: it can contain several unsaved editors.
  const refreshQuestions = async () => {
    if (!active()) return false;
    await Promise.all([loadBank(), ...[...builders].map(builder => builder.refreshQuestionChoices())]);
  };
  root.append(refreshNotice);
  if (!competencies.length) root.append(empty('Для создания вопросов и тестов нужна утверждённая активная карта отдела.'));
  const available = competencies.map(c => ({ id: c.competency_id, name: c.name }));
  const competency = select(available, 'Выберите компетенцию');
  const body = el('textarea', { required: '', maxlength: 5000, rows: 3 });
  const type = select([{ id: 'single', name: 'Один верный ответ' }, { id: 'multiple', name: 'Несколько верных ответов' }]);
  type.value = 'single';
  const options = [];
  const optionsBox = el('div', { class: 'cm-stack' });
  const addOption = (changed = false) => {
    if (options.length >= 20) return;
    const text = input(1000);
    const correct = el('input', { type: 'checkbox' });
    const option = { text, correct };
    const row = el('div', { class: 'cm-option-row' }, field('Вариант ответа', text),
      el('label', { class: 'cm-choice' }, correct, 'Верный'), el('button', { class: 'btn secondary', type: 'button', onclick: () => {
        if (options.length <= 2) return;
        questionChanged();
        options.splice(options.indexOf(option), 1);
        row.remove();
      } }, 'Удалить'));
    options.push(option);
    optionsBox.append(row);
    if (changed) questionChanged();
  };
  addOption(); addOption();
  const questionForm = actionForm('Сохранить вопрос', [field('Компетенция активной карты', competency), field('Текст вопроса', body),
    field('Тип вопроса', type), optionsBox, el('button', { type: 'button', class: 'btn secondary', onclick: addOption }, 'Добавить вариант')], async () => {
    const correctCount = options.filter(o => o.correct.checked).length;
    if (!correctCount || (type.value === 'single' && correctCount !== 1)) throw new Error('Отметьте верные ответы: для одиночного выбора — ровно один.');
    questionBusy = true;
    const version = questionVersion;
    try {
      await request('POST', '/api/testing/questions', { competency_id: competency.value, body: body.value.trim(), type: type.value,
        options: options.map(o => ({ body: o.text.value.trim(), correct: o.correct.checked })) });
      if (!active()) return;
      questionDirty = version !== questionVersion;
    } finally { questionBusy = false; }
  }, refreshQuestions);
  questionForm.addEventListener('input', questionChanged);
  questionForm.addEventListener('change', questionChanged);
  if (!compact) {
    const newBuilder = await renderTestBuilder(competencies, null, refreshTab);
    builders.add(newBuilder);
    if (area === 'all') root.append(card('Новый вопрос', questionForm));
    root.append(card('Новый тест', newBuilder));
    const testList = el('div', { class: 'cm-stack' });
    for (const t of tests) {
      const metadata = el('p', { class: 'cm-muted' }, testMetadata(t));
      const editor = el('div');
      let openedBuilder = null;
      const preview = el('div');
      const box = card(t.title || 'Тест', badge(t.status), metadata,
        el('ul', { class: 'cm-list' }, ...(t.competencies || []).map(c => el('li', {}, c.name || 'Компетенция'))));
      if (t.status !== 'archived') box.append(actionForm(t.has_draft ? 'Редактировать черновик' : 'Создать новую версию', [], async () => {
        // Reopening the same card must not replace a dirty editor either.
        if (openedBuilder) return false;
        const draft = await request(t.has_draft ? 'GET' : 'POST', `/api/testing/tests/${encodeURIComponent(t.id)}/draft`,
          t.has_draft ? undefined : { expected_token: t.expected_token });
        if (!active()) return false;
        Object.assign(t, draft, { has_draft: true });
        metadata.replaceChildren(testMetadata(t));
        openedBuilder = await renderTestBuilder(competencies, draft, refreshTab, saved => {
          Object.assign(t, saved, { has_draft: true });
          metadata.replaceChildren(testMetadata(t));
        });
        builders.add(openedBuilder);
        editor.replaceChildren(openedBuilder);
        return false;
      }, refreshTab));
      if (t.latest_published_version || t.version) box.append(actionForm('Просмотреть опубликованные версии', [], async () => {
        preview.replaceChildren(await renderTestVersions(t.id));
      }));
      if (t.status !== 'archived') {
        const warning = notice();
        const archive = () => request('POST', `/api/testing/tests/${encodeURIComponent(t.id)}/archive`,
          { expected_token: t.expected_token });
        box.append(actionForm('Архивировать тест', [], () => {
          if (root.hasUnsavedChanges()) {
            warning.className = 'cm-notice is-error';
            warning.replaceChildren('Есть несохранённые изменения тестов. Сначала сохраните их или явно подтвердите сброс перед архивацией.',
              actionForm('Сбросить правки и архивировать', [], archive, message => refreshTab(message, null, true)));
            throw new Error('Архивация отменена: есть несохранённые изменения.');
          }
          return archive();
        }, refreshTab), warning);
      }
      box.append(editor, preview);
      testList.append(box);
    }
    root.append(el('h2', {}, 'Тесты подразделения'), tests.length ? testList : empty('Тесты ещё не созданы.'),
      el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
        try { await refreshTab('Список тестов обновлён.'); }
        catch (error) { refreshNotice.replaceChildren(errorText(error)); }
      } }, 'Обновить список тестов'),
      ...(area === 'all' ? [el('h2', {}, 'Банк вопросов')] : []));
  }
  if (area === 'tests') return root;
  const bankPanel = compact ? el('section', { class: 'cm-stack', 'aria-label': 'Банк вопросов' }, el('h2', {}, 'Банк вопросов'),
    el('details', {}, el('summary', {}, 'Создать вопрос'), questionForm)) : root;
  const bankList = el('div', { class: compact ? 'kk-item-list' : 'evaluation-grid', 'aria-label': 'Список вопросов банка' });
  const bankDetail = el('section', { class: 'kk-detail', 'aria-label': 'Просмотр вопроса' }, empty('Выберите вопрос слева.'));
  let bankSelected = null, bankDetailGeneration = 0;
  const bankCompetency = select(available, 'Все компетенции');
  bankCompetency.required = false;
  const bankStatus = select([{ id: 'approved', name: 'Утверждённые' }, { id: 'pending', name: 'На проверке' },
    { id: 'rejected', name: 'Отклонённые' }], 'Все статусы');
  bankStatus.required = false;
  if (compact) {
    bankCompetency.setAttribute('aria-label', 'Компетенция банка');
    bankStatus.setAttribute('aria-label', 'Статус вопроса');
  }
  const params = responsibleParams();
  if (compact && available.some(c => c.id === params.get('bank_competency'))) bankCompetency.value = params.get('bank_competency');
  if (compact && ['approved', 'pending', 'rejected'].includes(params.get('bank_status'))) bankStatus.value = params.get('bank_status');
  const restoredOffset = Number(params.get('bank_offset'));
  let offset = compact && Number.isSafeInteger(restoredOffset) && restoredOffset >= 0 ? restoredOffset : 0;
  let bankRequest = 0;
  const pageStatus = notice();
  const previous = el('button', { type: 'button', class: 'btn secondary' }, 'Предыдущая страница вопросов');
  const next = el('button', { type: 'button', class: 'btn secondary' }, 'Следующая страница вопросов');
  const loadBank = async () => {
    if (!active()) return false;
    if (compact) responsibleLocation({ bank_competency: bankCompetency.value || null,
      bank_status: bankStatus.value || null, bank_offset: offset });
    const generation = ++bankRequest;
    previous.disabled = next.disabled = true;
    try {
      const query = new URLSearchParams({ limit: compact ? '20' : '100', offset: String(offset) });
      if (bankCompetency.value) query.set('competency_id', bankCompetency.value);
      if (bankStatus.value) query.set('status', bankStatus.value);
      const bank = await request('GET', `/api/testing/questions?${query}`);
      if (!active() || generation !== bankRequest) return;
      bankList.replaceChildren();
      bankButtons.length = 0;
      pageStatus.replaceChildren(`Показано вопросов: ${bank.length} · Записи ${offset + (bank.length ? 1 : 0)}–${offset + bank.length}`);
      for (const q of bank) {
        const name = q.competency_name || available.find(c => c.id === q.competency_id)?.name || 'Компетенция';
        if (compact) {
          const row = el('button', { type: 'button', class: 'kk-item', 'aria-pressed': String(bankSelected === q.id),
            onclick: () => {
              bankSelected = q.id;
              const ticket = ++bankDetailGeneration;
              bankButtons.forEach(b => b.setAttribute('aria-pressed', String(b === row)));
              const key = el('div', { class: 'kk-answer-key' }), status = notice();
              let shown = false, keyBusy = false, decisionSaved = false;
              const reviewBank = async decision => {
                if (!active() || bankBusy.has(q.id)) return false;
                bankBusy.add(q.id);
                try {
                  const result = await request('POST', `/api/testing/questions/${q.id}/review`, { decision });
                  decisionSaved = true;
                  return result;
                } finally { bankBusy.delete(q.id); }
              };
              const reviewed = async () => {
                if (!active()) return;
                if (bankSelected === q.id) bankDetail.replaceChildren(notice(decisionSaved
                  ? 'Решение сохранено. Выберите вопрос.' : 'Данные обновлены. Выберите вопрос.'));
                await refreshQuestions();
              };
              const reveal = el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
                if (keyBusy) return;
                if (shown) { key.replaceChildren(); shown = false; reveal.textContent = 'Показать варианты и ключ'; return; }
                keyBusy = true; reveal.disabled = true; status.replaceChildren('Загрузка вариантов…');
                try {
                  const data = await request('GET', `/api/testing/questions/${q.id}`);
                  if (!active() || ticket !== bankDetailGeneration) return;
                  key.replaceChildren(...(data.import_id ? [el('p', {}, 'Источник: ',
                    el('a', { href: responsibleHref({ area: 'questions', import: data.import_id, item: null, page: null }),
                      onclick: async event => { event.preventDefault(); await imports?.openImport?.(data.import_id); }
                    }, 'Импорт-источник'))] : []),
                  ...(data.source_page_id ? [el('a', { href: `#/page/${encodeURIComponent(data.source_page_id)}`,
                    target: '_blank', rel: 'noopener' }, 'Открыть статью-источник в новой вкладке')] : []),
                  el('ul', { class: 'cm-list' }, ...data.options.map(o => el('li', {}, o.body, badge(o.is_correct ? 'approved' : 'rejected'),
                    o.is_correct ? 'Верный' : 'Неверный'))));
                  shown = true; reveal.textContent = 'Скрыть варианты и ключ'; status.replaceChildren();
                } catch (error) { if (active()) status.replaceChildren(errorText(error)); }
                finally { keyBusy = false; if (active()) reveal.disabled = false; }
              } }, 'Показать варианты и ключ');
              bankDetail.replaceChildren(el('h3', {}, q.body), el('p', { class: 'cm-muted' }, name), badge(q.moderation_status), reveal, status, key);
              if (q.moderation_status === 'pending') bankDetail.append(el('div', { class: 'cm-actions' },
                actionForm('Одобрить', [], () => reviewBank('approve'), reviewed),
                actionForm('Отклонить', [], () => reviewBank('reject'), reviewed)));
            } }, el('span', { class: 'kk-excerpt' }, q.body), el('span', { class: 'cm-muted' }, name), badge(q.moderation_status));
          bankButtons.push(row); bankList.append(row);
          continue;
        }
        const detail = el('div');
        const box = card(q.body, el('p', { class: 'cm-muted' }, name), badge(q.moderation_status));
        box.append(actionForm('Варианты и ключ', [], async () => {
          const data = await request('GET', `/api/testing/questions/${q.id}`);
          if (!active()) return false;
          detail.replaceChildren(...(data.import_id ? [el('p', { class: 'cm-muted' }, 'Источник: ',
            el('a', { href: `#/competencies?tab=responsible&import=${encodeURIComponent(data.import_id)}` }, 'Запись импорта'),
            ` · ${data.import_item_id}`)] : []),
          ...(data.source_page_id ? [el('p', { class: 'cm-muted' }, 'Статья-источник: ',
            el('a', { href: `#/page/${encodeURIComponent(data.source_page_id)}` }, 'Открыть статью'))] : []),
          el('ul', { class: 'cm-list' }, ...data.options.map(o => el('li', {},
            o.body, el('span', { class: `status-badge${o.is_correct ? ' status-approved' : ''}` }, o.is_correct ? 'Верный' : 'Неверный')))));
        }), detail);
        if (q.moderation_status === 'pending') box.append(el('div', { class: 'cm-actions' },
          actionForm('Одобрить', [], () => request('POST', `/api/testing/questions/${q.id}/review`, { decision: 'approve' }), refreshQuestions),
          actionForm('Отклонить', [], () => request('POST', `/api/testing/questions/${q.id}/review`, { decision: 'reject' }), refreshQuestions)));
        bankList.append(box);
      }
      if (!bank.length) bankList.append(empty('По этим фильтрам вопросов нет.'));
      previous.disabled = offset === 0;
      next.disabled = bank.length < (compact ? 20 : 100);
      if (compact && bankSelected && !bank.some(q => q.id === bankSelected)) {
        ++bankDetailGeneration; bankSelected = null; bankDetail.replaceChildren(empty('Выберите вопрос слева.'));
      }
    } catch (error) { if (active() && generation === bankRequest) pageStatus.replaceChildren(errorText(error)); }
  };
  const bankButtons = [];
  previous.addEventListener('click', async () => { if (!previous.disabled) { offset = Math.max(0, offset - (compact ? 20 : 100)); await loadBank(); } });
  next.addEventListener('click', async () => { if (!next.disabled) { offset += compact ? 20 : 100; await loadBank(); } });
  bankPanel.append(actionForm('Найти вопросы', [field('Компетенция банка', bankCompetency), field('Статус вопроса', bankStatus)], async () => {
    offset = 0; await loadBank();
  }), compact ? el('div', { class: 'kk-split' }, bankList, bankDetail) : bankList, el('div', { class: 'cm-actions' }, previous, next), pageStatus);
  await loadBank();
  let task = ['generation', 'review', 'bank'].includes(params.get('task')) ? params.get('task') :
    params.has('import') ? 'review' : 'generation';
  const taskLinks = [];
  const showTask = next => {
    if (!active()) return;
    task = next;
    if (compact) responsibleLocation({ task });
    imports?.showTask?.(task);
    bankPanel.hidden = task !== 'bank';
    taskLinks.forEach((link, index) => link.setAttribute('aria-current', ['generation', 'review', 'bank'][index] === task ? 'page' : 'false'));
  };
  imports = await renderQuestionImports(refreshQuestions, competencies, { workbench: compact, onReview: () => {
    // Initial deep-link loading must not override an explicit Bank/Generation task.
    if (imports) showTask('review');
  } });
  if (compact) {
    const nav = el('nav', { class: 'kk-subnav', 'aria-label': 'Задачи с вопросами' });
    for (const [key, label] of [['generation', 'Генерация'], ['review', 'Проверка'], ['bank', 'Банк']]) {
      const link = el('button', { type: 'button', class: 'cm-tab', onclick: () => showTask(key) }, label);
      taskLinks.push(link); nav.append(link);
    }
    root.append(nav, imports, bankPanel);
    showTask(task);
  } else root.append(imports);
  return root;
}

// This controller owns its own DOM: refreshing an import must never replace test builders.
export async function renderQuestionImports(onApproved = () => {}, competencies = [], { workbench = false, onReview = () => {} } = {}) {
  if (!state.user.roles.includes('kk_responsible')) return notice('Импорт доступен только ответственному за карту компетенций.', true);
  const result = workbench ? el('div', { class: 'cm-stack kk-import-workbench' }) : card('Генерация и импорт вопросов');
  const active = responsibleLifecycle(result);
  const listSize = 20, itemSize = workbench ? 20 : 50, maxBytes = 512 * 1024;
  const fileInput = el('input', { type: 'file', accept: '.json,application/json', 'aria-label': 'Файл JSON (UTF-8, до 512 КиБ)' });
  const uploadMessage = notice();
  const uploadButton = el('button', { type: 'submit', class: 'btn' }, 'Загрузить JSON');
  const upload = el('form', { class: 'cm-form cm-import-upload' }, field('Файл JSON (UTF-8, до 512 КиБ)', fileInput),
    el('div', { class: 'cm-actions' }, uploadButton), uploadMessage);
  const list = el('div', { class: workbench ? 'kk-history-list' : 'cm-stack' }), listMessage = notice(), detail = el('div');
  const detailLoading = notice();
  const navigationNotice = el('div', { class: 'cm-notice', role: 'alert' });
  const visibleEdits = new Map();
  const confirmReplace = action => {
    if (!active()) return false;
    if (workbench && [...visibleEdits.values()].some(editor => editor.isBusy?.())) {
      navigationNotice.replaceChildren('Дождитесь завершения сохранения или решения.');
      return false;
    }
    if (![...visibleEdits.values()].some(editor => editor.hasUnsavedChanges())) {
      navigationNotice.replaceChildren();
      return action();
    }
    navigationNotice.replaceChildren('Есть несохранённые правки записей импорта. Сохраните их или явно подтвердите сброс.',
      el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
        if (!active()) return;
        if (result.hasPendingMutation?.()) {
          navigationNotice.replaceChildren('Дождитесь завершения сохранения или решения.');
          return;
        }
        navigationNotice.replaceChildren();
        await action();
      } }, 'Сбросить правки и продолжить'),
      el('button', { type: 'button', class: 'btn secondary', onclick: () => {
        if (workbench && displayedImport) {
          selected = displayedImport; itemOffset = displayedOffset;
          selectedItem = responsibleParams().get('item');
        }
        navigationNotice.replaceChildren();
      } }, 'Остаться в импорте'));
    return false;
  };
  // A discard confirmation covers only the edits present at that instant, not new edits
  // made while a long generation request is running. Keep dirty tracking until replacement.
  const acceptedReplacement = () => {
    const versions = new Map([...visibleEdits.values()].map(editor => [editor, editor.version()]));
    return action => [...visibleEdits.values()].some(editor => editor.hasUnsavedChanges() && versions.get(editor) !== editor.version())
      ? confirmReplace(action) : action();
  };
  const listPrevious = el('button', { type: 'button', class: 'btn secondary' }, 'Предыдущие импорты');
  const listNext = el('button', { type: 'button', class: 'btn secondary' }, 'Следующие импорты');
  const deepPage = Number(responsibleParams().get('page'));
  let listOffset = 0, itemOffset = workbench && Number.isSafeInteger(deepPage) && deepPage > 0 ? (deepPage - 1) * itemSize : 0;
  let selected = null, listGeneration = 0, detailGeneration = 0, uploaded = false, uploadBusy = false;
  let selectedItem = workbench ? responsibleParams().get('item') : null, itemRows = [], itemButtons = new Map();
  let displayedImport = null, displayedOffset = 0, detailBusy = false;
  let selectItem = () => {}, generationDirty = false, uploadDirty = false;
  let importBusy = false;
  let detailSummary = null, detailRange = null, detailNext = null, detailStatus = null;
  const counts = data => `Всего: ${data.total ?? '—'} · На проверке: ${data.pending ?? '—'} · Ошибки: ${data.invalid ?? '—'} · Одобрено: ${data.approved ?? '—'} · Отклонено: ${data.rejected ?? '—'}`;
  const failure = (target, error, reload) => {
    const conflict = error.status === 409 || error.status === 428;
    target.className = 'cm-notice is-error';
    target.replaceChildren(conflict ? 'Данные изменились. Обновите импорт и проверьте запись перед повторным действием.' : errorText(error));
    if (conflict) target.append(el('button', { type: 'button', class: 'btn secondary', onclick: reload }, 'Обновить импорт'));
    return conflict;
  };
  const loadList = async () => {
    if (!active()) return false;
    const generation = ++listGeneration;
    listPrevious.disabled = listNext.disabled = true;
    try {
      const rows = await request('GET', `/api/testing/imports?limit=${listSize}&offset=${listOffset}`);
      if (!active() || generation !== listGeneration) return;
      list.replaceChildren(...rows.map(row => card(row.filename || 'Файл без названия', badge(row.status),
        el('p', { class: 'cm-muted' }, `${dateLabel(row.created_at)} · ${counts(row)}`),
        el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
          await confirmReplace(() => { selected = row.id; itemOffset = 0; selectedItem = null; return fetchDetail(); });
        } }, 'Открыть импорт'))));
      if (!rows.length) list.append(empty('Импортов на этой странице нет.'));
      listMessage.className = 'cm-notice';
      listMessage.replaceChildren(`Импорты: ${listOffset + (rows.length ? 1 : 0)}–${listOffset + rows.length}${rows.length === listSize ? ' · Возможны следующие страницы' : ''}`);
      listPrevious.disabled = listOffset === 0;
      listNext.disabled = rows.length < listSize;
      return true;
    } catch (error) { if (active() && generation === listGeneration) failure(listMessage, error, loadList); return false; }
  };
  const showErrors = errors => el('ul', { class: 'cm-list' }, ...errors.map(error => el('li', {},
    typeof error === 'string' ? error : JSON.stringify(error))));
  const drawItem = (item, container, generatedSource = false, sourceCompetency = null, sourceCurrentCode = null) => {
    const original = item.payload && typeof item.payload === 'object' && !Array.isArray(item.payload) ? item.payload : {};
    let current = item.edited_payload && typeof item.edited_payload === 'object' && !Array.isArray(item.edited_payload)
      ? item.edited_payload : original;
    const data = JSON.parse(JSON.stringify(current));
    const questionKey = Object.hasOwn(data, 'body') && !Object.hasOwn(data, 'question') ? 'body' : 'question';
    const external = input(128); external.required = false; external.value = data.external_id || item.external_id || '';
    const question = el('textarea', { rows: 3, maxlength: 5000, name: 'question', autocomplete: 'off' }); question.value = data[questionKey] || '';
    const code = select(competencies.filter(c => c.code).map(c => ({ id: c.code,
      name: `${c.code} — ${c.name || c.competency_name || 'Компетенция'}` })), 'Выберите компетенцию активной карты');
    code.required = false;
    const savedCode = data.competency_code || data.code || '';
    if (savedCode && !competencies.some(c => c.code === savedCode)) {
      code.append(el('option', { value: savedCode, disabled: '' },
        `${sourceCurrentCode === savedCode ? 'Компетенция статьи' : 'Ранее выбранная компетенция'} (недоступна в активной карте)`));
    }
    code.value = savedCode;
    const competencyWarning = notice();
    const updateCompetencyWarning = () => {
      let mismatch = false;
      if (sourceCompetency) {
        // A historical code may now belong to a different competency. Trust the
        // saved server decision; live changes use identity, not snapshot labels.
        if (JSON.stringify(edited()) === initialForm && typeof item.competency_mismatch === 'boolean') {
          mismatch = item.competency_mismatch;
        } else {
          const selected = competencies.find(c => c.code === code.value);
          const selectedId = selected?.competency_id || selected?.id;
          if (sourceCompetency.id && selectedId) mismatch = selectedId !== sourceCompetency.id;
          else if (sourceCurrentCode) mismatch = code.value !== sourceCurrentCode;
          else if (!code.value && sourceCompetency.id) mismatch = true;
        }
      }
      competencyWarning.className = 'cm-notice is-error';
      competencyWarning.replaceChildren(mismatch
        ? 'Выбранная компетенция вопроса отличается от исходной компетенции статьи. Проверьте ручное переопределение перед одобрением.' : '');
    };
    const type = select([{ id: 'single', name: 'Один ответ' }, { id: 'multiple', name: 'Несколько ответов' }]);
    type.value = data.type || '';
    const explanation = el('textarea', { rows: 2, maxlength: 5000 }); explanation.value = data.explanation || '';
    const source = input(200); source.required = false; source.value = data.source_page_id || '';
    const revision = input(200); revision.required = false; revision.value = data.source_revision_id || '';
    const confirmed = el('input', { type: 'checkbox' });
    const options = Array.isArray(data.options) ? data.options.map(o => o && typeof o === 'object' && !Array.isArray(o) ? { ...o } : {}) : [];
    const optionsBox = el('div', { class: 'cm-stack' });
    const optionIds = el('div', { class: 'cm-stack' });
    let idControls = [];
    const drawOptions = () => {
      const ids = []; idControls = [];
      optionsBox.replaceChildren(...options.map((option, index) => {
        const textKey = Object.hasOwn(option, 'text') ? 'text' : Object.hasOwn(option, 'body') ? 'body' : 'text';
        const correctKey = Object.hasOwn(option, 'is_correct') ? 'is_correct' : Object.hasOwn(option, 'correct') ? 'correct' : 'is_correct';
        const optionId = input(128); optionId.required = false; optionId.value = option.id || '';
        optionId.setAttribute('name', `option-id-${index + 1}`); optionId.setAttribute('autocomplete', 'off');
        idControls.push(optionId);
        ids.push(field(`ID варианта ${index + 1}`, optionId));
        const text = input(1000); text.required = false; text.value = option[textKey] || '';
        text.setAttribute('name', `option-${index + 1}`); text.setAttribute('autocomplete', 'off');
        const correct = el('input', { type: 'checkbox' }); correct.checked = Boolean(option[correctKey]);
        optionId.addEventListener('input', () => { option.id = optionId.value; });
        text.addEventListener('input', () => { option[textKey] = text.value; });
        correct.addEventListener('change', () => { option[correctKey] = correct.checked; });
        return el('div', { class: 'cm-option-row' }, ...(!workbench ? [field('ID варианта', optionId)] : []), field(`Вариант ${index + 1}`, text),
          el('label', { class: 'cm-choice' }, correct, 'Верный'),
          el('button', { type: 'button', class: 'btn secondary', onclick: () => { options.splice(index, 1); drawOptions(); fieldChanged(); } }, 'Удалить вариант'));
      }));
      if (workbench) optionIds.replaceChildren(...ids);
    };
    drawOptions();
    const edited = () => {
      const clean = { ...data, external_id: workbench ? external.value : external.value.trim(), [questionKey]: question.value.trim(),
        competency_code: code.value.trim(), type: type.value,
        options: options.map(option => {
          const result = { ...option };
          if (Object.hasOwn(result, 'text')) delete result.body;
          if (Object.hasOwn(result, 'is_correct')) delete result.correct;
          return result;
        }), explanation: explanation.value.trim(), source_page_id: source.value.trim() || null,
        source_revision_id: revision.value.trim() || null };
      delete clean.code;
      if (questionKey === 'question') delete clean.body;
      return clean;
    };
    const initialForm = JSON.stringify(edited());
    updateCompetencyWarning();
    const errors = Array.isArray(item.validation_errors) ? item.validation_errors : [];
    const message = notice();
    const save = el('button', { type: 'submit', class: 'btn secondary' }, 'Сохранить правки');
    const approve = el('button', { type: 'button', class: 'btn' }, 'Одобрить запись');
    const reject = el('button', { type: 'button', class: 'btn secondary' }, 'Отклонить запись');
    const reason = el('textarea', { rows: 2, 'aria-label': 'Причина отклонения' });
    if (workbench) for (const [control, name] of [[external, 'external-id'], [code, 'competency-code'],
      [type, 'question-type'], [explanation, 'explanation'], [source, 'source-page-id'],
      [revision, 'source-revision-id'], [confirmed, 'source-confirmed'], [reason, 'rejection-reason']]) {
      control.setAttribute('name', name);
      control.setAttribute('autocomplete', 'off');
    }
    const technical = workbench ? el('details', {}, el('summary', {}, 'Технические идентификаторы источника'),
      field('Внешний ID записи', external), field('Статья-источник (source_page_id)', source),
      field('Версия статьи (source_revision_id)', revision), optionIds) : null;
    const fields = el('form', { class: 'cm-form' }, ...(workbench ? [] : [field('Внешний ID записи', external)]), field('Вопрос', question),
      field('Компетенция вопроса (активная карта, можно изменить вручную)', code), competencyWarning,
      field('Тип вопроса', type), optionsBox,
      el('button', { type: 'button', class: 'btn secondary', onclick: () => {
        if (options.length >= 20) { message.replaceChildren('Не более 20 вариантов ответа.'); return; }
        let index = 1;
        while (options.some(option => option.id === `option-${index}`)) index++;
        options.push({ id: `option-${index}`, text: '', is_correct: false }); drawOptions(); fieldChanged();
      } }, 'Добавить вариант'),
      field('Пояснение', explanation), ...(workbench ? [technical] : [field('Статья-источник (source_page_id)', source),
      field('Версия статьи (source_revision_id)', revision)]),
      el('label', { class: 'cm-choice' }, confirmed, generatedSource
        ? 'Подтверждаю, что лично сверил(а) вопрос с выбранной статьёй и указанной версией'
        : 'Подтверждаю, что лично сверил(а) источник и указанную версию (если есть)'),
      el('div', { class: 'cm-actions' }, save, approve), field('Причина отклонения (обязательно)', reason), reject, message);
    const raw = el('pre', { class: 'cm-import-json' }, JSON.stringify(original, null, 2));
    const revised = el('pre', { class: 'cm-import-json' }, JSON.stringify(current, null, 2));
    const diff = el('div', { class: 'cm-import-diff' }, el('div', {}, el('h5', {}, 'Исходная запись'), raw),
      el('div', {}, el('h5', {}, 'Сохранённые правки'), revised));
    let busy = false, stale = false, dirty = false, editVersion = 0;
    visibleEdits.set(container, { hasUnsavedChanges: () => dirty || busy, version: () => editVersion, isBusy: () => busy });
    const updateButtons = () => {
      save.disabled = reject.disabled = busy || stale;
      approve.disabled = busy || stale || errors.length > 0 || JSON.stringify(edited()) !== initialForm;
    };
    const fieldChanged = () => { dirty = true; editVersion++; updateButtons(); updateCompetencyWarning(); };
    // Explicit source confirmation is a review decision, not an edited question payload.
    fields.addEventListener('input', event => { fieldChanged(); });
    fields.addEventListener('change', event => { fieldChanged(); });
    fields.addEventListener('invalid', event => {
      if (!workbench || !technical) return;
      const parent = event.target.closest?.('details');
      if (parent) parent.open = true;
      event.target.focus?.();
    }, true);
    const run = async (method, url, body) => {
      if (!active() || busy || stale) return;
      busy = true; updateButtons();
      try {
        const version = editVersion;
        const result = await request(method, url, body);
        if (!active()) return;
        // Never silently replace text entered while a save is in flight.
        if (workbench && version !== editVersion) {
          stale = true;
          message.replaceChildren('Ответ сохранён, но появились новые правки. Они оставлены на экране. Скопируйте их перед обновлением.',
            el('button', { type: 'button', class: 'btn secondary', onclick: loadDetail }, 'Обновить импорт'));
          return;
        }
        current = result.edited_payload && typeof result.edited_payload === 'object' ? result.edited_payload : edited();
        Object.assign(item, result);
        stale = true; // Retired controls must not repeat a saved decision after replacement.
        // Replace only this row; other in-progress edits and all test builders stay mounted.
        drawItem(item, container, generatedSource, sourceCompetency, sourceCurrentCode);
        if (workbench) {
          const row = itemButtons.get(item.id);
          if (row) row.replaceChildren(itemLabel(item));
        }
        try {
          await loadList();
          if (!active()) return;
          const latest = await request('GET', `/api/testing/imports/${encodeURIComponent(selected)}?limit=${itemSize}&offset=${itemOffset}`);
          if (!active()) return;
          if (detailStatus) detailStatus.replaceChildren(badge(latest.status));
          if (detailSummary) detailSummary.replaceChildren(counts(latest));
          if (detailRange) detailRange.replaceChildren(`Записи: ${itemOffset + (latest.items?.length ? 1 : 0)}–${itemOffset + (latest.items?.length || 0)} из ${latest.total}`);
          if (detailNext) detailNext.disabled = itemOffset + (latest.items?.length || 0) >= latest.total;
        } catch (_) {
          const persistent = notice('Решение сохранено, но обновить счётчики не удалось. Обновите импорт.', true);
          container.append(persistent);
        }
        if (method === 'POST' && body.decision === 'approve') {
          try { await onApproved(); } catch (_) { /* Import decision has already been recorded. */ }
        }
      } catch (error) {
        if (active()) stale = failure(message, error, loadDetail);
      } finally { busy = false; if (active()) updateButtons(); }
    };
    const url = `/api/testing/imports/${encodeURIComponent(selected)}/items/${encodeURIComponent(item.id)}`;
    fields.addEventListener('submit', async event => {
      event.preventDefault();
      if (save.disabled) return;
      await run('PUT', url, { expected_token: item.expected_token, edited_payload: edited() });
    });
    approve.addEventListener('click', async () => {
      if (approve.disabled) return;
      if (!confirmed.checked) {
        message.className = 'cm-notice is-error';
        message.replaceChildren('Подтвердите источник: сверьте вопрос со статьёй и подтвердите источник вручную перед одобрением.');
        confirmed.setAttribute('aria-invalid', 'true');
        confirmed.focus?.();
        return;
      }
      await run('POST', `${url}/review`, { expected_token: item.expected_token, decision: 'approve',
        source_confirmed: true });
    });
    reject.addEventListener('click', async () => {
      if (reject.disabled) return;
      if (!reason.value.trim()) {
        message.className = 'cm-notice is-error'; message.replaceChildren('Укажите причину отклонения.');
        reason.setAttribute('aria-invalid', 'true'); reason.focus?.(); return;
      }
      await run('POST', `${url}/review`, { expected_token: item.expected_token, decision: 'reject', reason: reason.value.trim() });
    });
    updateButtons();
    if (!['pending', 'invalid'].includes(item.status)) visibleEdits.delete(container);
    const errorId = `kk-item-errors-${item.id}`;
    message.setAttribute('id', `${errorId}-action`);
    confirmed.setAttribute('aria-describedby', `${errorId}-action`);
    reason.setAttribute('aria-describedby', `${errorId}-action`);
    if (errors.length) {
      question.setAttribute('aria-invalid', 'true');
      question.setAttribute('aria-describedby', errorId);
    }
    let invalidTechnicalControl = null;
    if (workbench && technical) {
      const technicalErrors = errors.map(error => typeof error === 'string' ? error : JSON.stringify(error)).join(' ');
      let invalidId = null;
      for (const [control, pattern] of [[external, /external_id/], [source, /source_page_id/],
        [revision, /source_revision_id/], ...idControls.map((control, index) =>
          [control, new RegExp(`option ${index + 1} id\\b|options\\[${index}\\]\\.id|Duplicate option id`)])]) {
        if (!pattern.test(technicalErrors)) continue;
        control.setAttribute('aria-invalid', 'true');
        control.setAttribute('aria-describedby', errorId);
        invalidId ||= control;
      }
      if (invalidId) { technical.open = true; invalidTechnicalControl = invalidId; }
    }
    const readOnly = !['pending', 'invalid'].includes(item.status);
    container.replaceChildren(card(`Запись ${item.ordinal ?? '—'}${!workbench && item.external_id ? ` · ${item.external_id}` : ''}`,
      badge(item.status), ...(item.rejection_reason ? [notice(`Причина отклонения: ${item.rejection_reason}`, true)] : []),
      ...(sourceCompetency ? [el('p', { class: 'cm-source-badge' },
        `Исходная компетенция статьи: ${[sourceCompetency.code, sourceCompetency.name].filter(Boolean).join(' — ') || 'Компетенция'}`)] : []),
      ...(errors.length ? [el('div', { id: errorId, role: 'alert' }, el('h5', {}, 'Ошибки проверки'), showErrors(errors))] : []),
      ...(item.reviewed_at ? [el('p', { class: 'cm-muted' }, `Рассмотрено: ${dateLabel(item.reviewed_at)}`)] : []),
      ...(workbench && readOnly ? [el('h4', {}, current[questionKey] || 'Вопрос'),
        el('ul', { class: 'cm-list kk-answer-key' }, ...options.map(o => el('li', {}, o.text || o.body || '',
          el('span', { class: 'status-badge' }, (o.is_correct ?? o.correct) ? 'Верный' : 'Неверный')))),
        notice('Запись рассмотрена. Изменение и повторное решение недоступны.')] : []),
      ...(!workbench ? [diff] : []),
      ...(!readOnly ? [fields] : []),
      ...(workbench ? [el('details', {}, el('summary', {}, 'JSON: исходная запись и сохранённые правки'), diff)] : [])));
    invalidTechnicalControl?.focus?.();
  };
  const itemLabel = item => {
    const payload = item.edited_payload ?? item.payload ?? {};
    return el('span', {}, el('strong', {}, `Запись ${item.ordinal ?? '—'}`), badge(item.status),
      el('span', { class: 'kk-excerpt' }, String(payload.question || payload.body || 'Нет текста вопроса').slice(0, 180)));
  };
  const loadDetail = () => confirmReplace(() => fetchDetail());
  const fetchDetail = async () => {
    if (!active()) return false;
    const generation = ++detailGeneration, id = selected, offset = itemOffset;
    let failed = false;
    const versions = new Map([...visibleEdits.values()].map(editor => [editor, editor.version()]));
    if (workbench) { detailBusy = true; detailLoading.replaceChildren('Загрузка записей…'); }
    else { detail.replaceChildren(notice('Загрузка записей…')); visibleEdits.clear(); }
    try {
      const data = await request('GET', `/api/testing/imports/${encodeURIComponent(id)}?limit=${itemSize}&offset=${offset}`);
      if (!active() || generation !== detailGeneration || id !== selected) return;
      const commit = () => {
      if (!active() || generation !== detailGeneration) return false;
      selected = id; itemOffset = offset;
      visibleEdits.clear();
      // Provenance is persisted by the backend, not inferred from this browser session.
      const provenance = data.payload?.source?.provenance;
      const generatedSource = Boolean(data.payload?.source) && (data.payload.kind === 'generated_response_v1' ||
        ['request_completed', 'selection_only'].includes(provenance));
      const sourceCompetency = generatedSource ? data.payload?.source?.competency : null;
      const sourceCurrentCode = generatedSource ? data.payload?.source?.competency_current_code : null;
      const rows = el('div', { class: 'cm-stack' });
      if (!workbench) for (const item of data.items || []) {
        const row = el('div'); rows.append(row); drawItem(item, row, generatedSource, sourceCompetency, sourceCurrentCode);
      }
      let work;
      if (workbench) {
        displayedImport = id; displayedOffset = offset;
        itemRows = data.items || []; itemButtons = new Map();
        const items = el('div', { class: 'kk-item-list', 'aria-label': 'Записи текущей страницы импорта' });
        const editor = el('section', { class: 'kk-detail', 'aria-label': 'Редактор выбранного вопроса' });
        const sourceLabel = el('p', { class: 'cm-muted' });
        const sourceId = data.payload?.source?.page_id;
        if (sourceId) {
          sourceLabel.append(el('a', { href: `#/page/${encodeURIComponent(sourceId)}`, target: '_blank', rel: 'noopener' }, 'Статья-источник (новая вкладка)'),
            ' · Сохранённая версия источника. Сверьте её перед одобрением.');
          // Page history is not available to KK. Do not invent the number of a
          // pinned revision from the article's current version.
          request('GET', `/api/pages/${encodeURIComponent(sourceId)}`).then(page => {
            if (!active() || generation !== detailGeneration) return;
            sourceLabel.replaceChildren(el('a', { href: `#/page/${encodeURIComponent(sourceId)}`, target: '_blank', rel: 'noopener' },
              `${page.title || 'Статья-источник'} (новая вкладка)`),
              ' · Сохранённая версия источника; текущая версия статьи: ', page.current_version ?? 'не указана');
          }).catch(() => {});
        }
        selectItem = item => confirmReplace(() => {
          if (!active()) return false;
          selectedItem = item.id;
          visibleEdits.clear();
          drawItem(item, editor, generatedSource, sourceCompetency, sourceCurrentCode);
          editor.scrollTop = 0;
          itemButtons.forEach((button, key) => button.setAttribute('aria-pressed', String(key === item.id)));
          responsibleLocation({ area: 'questions', import: id, item: item.id, page: Math.floor(offset / itemSize) + 1 });
          nextItem.disabled = itemRows.indexOf(item) >= itemRows.length - 1;
          return true;
        });
        for (const item of itemRows) {
          const button = el('button', { type: 'button', class: 'kk-item', onclick: () => selectItem(item) }, itemLabel(item));
          itemButtons.set(item.id, button); items.append(button);
        }
        const nextItem = el('button', { type: 'button', class: 'btn secondary', onclick: () => {
          const index = itemRows.findIndex(item => item.id === selectedItem);
          if (index >= 0 && index + 1 < itemRows.length) return selectItem(itemRows[index + 1]);
        } }, 'Следующий вопрос');
        const first = itemRows.find(item => item.id === selectedItem) || itemRows[0];
        if (first) selectItem(first);
        else {
          editor.append(empty('На этой странице записей нет. Перейдите на предыдущую страницу или выберите другой импорт.'));
          nextItem.disabled = true;
          responsibleLocation({ area: 'questions', import: id, item: null, page: Math.floor(offset / itemSize) + 1 });
        }
        work = el('div', { class: 'cm-stack' }, sourceLabel, el('div', { class: 'kk-split' }, items, editor), nextItem);
        onReview();
      }
      const prev = el('button', { type: 'button', class: 'btn secondary' }, 'Предыдущие записи');
      const next = el('button', { type: 'button', class: 'btn secondary' }, 'Следующие записи');
      detailSummary = el('p', { class: 'cm-muted' }, counts(data));
      detailRange = el('p', { class: 'cm-muted' }, `Записи: ${offset + ((data.items || []).length ? 1 : 0)}–${offset + (data.items || []).length} из ${data.total}`);
      detailStatus = el('span', {}, badge(data.status));
      detailNext = next;
      prev.disabled = offset === 0; next.disabled = offset + (data.items || []).length >= data.total;
      prev.addEventListener('click', async () => { await confirmReplace(() => { itemOffset = Math.max(0, itemOffset - itemSize); return fetchDetail(); }); });
      next.addEventListener('click', async () => { await confirmReplace(() => { itemOffset += itemSize; return fetchDetail(); }); });
      detail.replaceChildren(card(data.filename || 'Импорт', detailStatus,
        ...(generatedSource ? [el('span', { class: 'cm-source-badge' }, provenance === 'request_completed'
          ? 'Ответ получен от LLM. Проверьте соответствие статье перед одобрением.'
          : 'Источник выбран вручную, связь с LLM ещё не подтверждена')] : []),
        detailSummary, detailRange,
        el('div', { class: 'cm-actions' }, prev, next), workbench ? work : rows,
        el('button', { type: 'button', class: 'btn secondary', onclick: loadDetail }, 'Обновить импорт')));
      return true;
      };
      if (workbench && [...visibleEdits.values()].some(editor => editor.version() !== versions.get(editor))) {
        return confirmReplace(commit);
      }
      return commit();
    } catch (error) {
      if (active() && generation === detailGeneration) {
        failed = true;
        const target = workbench ? detailLoading : detail;
        target.replaceChildren(notice(errorText(error), true),
          el('button', { type: 'button', class: 'btn secondary', onclick: loadDetail }, 'Повторить загрузку импорта'));
        if (workbench && displayedImport) { selected = displayedImport; itemOffset = displayedOffset; }
      }
      return false;
    } finally {
      if (generation === detailGeneration) { detailBusy = false; if (active() && !failed) detailLoading.replaceChildren(); }
    }
  };
  listPrevious.addEventListener('click', async () => { listOffset = Math.max(0, listOffset - listSize); await loadList(); });
  listNext.addEventListener('click', async () => { listOffset += listSize; await loadList(); });
  upload.addEventListener('submit', async event => {
    event.preventDefault();
    if (!active() || importBusy || uploadBusy || uploaded || uploadButton.disabled) return;
    await confirmReplace(async () => {
      if (importBusy || uploaded) return;
      const file = fileInput.files?.[0];
      if (!file) { uploadMessage.replaceChildren('Выберите файл JSON.'); return; }
      if (!file.name.toLowerCase().endsWith('.json') || file.size > maxBytes || !file.size) {
        uploadMessage.className = 'cm-notice is-error';
        uploadMessage.replaceChildren('Нужен непустой файл .json размером не более 512 КиБ.'); return;
      }
      uploadBusy = true; setImportBusy(true);
      const replaceAccepted = acceptedReplacement();
      let posted = false, openCreated = loadDetail;
      try {
        const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
        JSON.parse(text);
        if (!active()) return;
        posted = true;
        const result = await request('POST', '/api/testing/imports', { filename: file.name, json_text: text });
        if (!active()) return;
        uploaded = true; uploadMessage.className = 'cm-notice';
        uploadDirty = false;
        uploadMessage.replaceChildren('Файл загружен. Для нового файла выберите его заново.');
        listOffset = 0;
        openCreated = () => confirmReplace(() => { selected = result.id; itemOffset = 0; return fetchDetail(); });
        const opened = await replaceAccepted(() => { selected = result.id; itemOffset = 0; return fetchDetail(); });
        if ((await loadList()) === false || opened === false) {
          uploadMessage.className = 'cm-notice is-error';
          uploadMessage.replaceChildren('Импорт создан, но список или записи не загрузились. Обновите импорт; повторно отправлять файл не нужно.',
            el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
              if ((await Promise.all([loadList(), openCreated()])).every(Boolean)) {
                uploadMessage.className = 'cm-notice'; uploadMessage.replaceChildren('Импорт загружен.');
              }
            } }, 'Обновить импорт'));
        }
      } catch (error) {
        if (!active()) return;
        uploadMessage.className = 'cm-notice is-error';
        uploadMessage.replaceChildren(uploaded ? 'Импорт создан, но не удалось обновить список. Обновите импорт; не отправляйте файл повторно.' :
          posted && !error.status ? 'Не удалось подтвердить импорт. Импорт мог быть создан: проверьте историю импортов перед повторной отправкой файла.' :
            !posted && (error instanceof SyntaxError || error.name === 'TypeError') ? 'Файл должен содержать корректный JSON в UTF-8.' : errorText(error));
        if (uploaded) uploadMessage.append(el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
          await Promise.all([loadList(), openCreated()]);
        } }, 'Обновить импорт'));
        else if (posted) uploadMessage.append(reloadHistory());
      } finally { uploadBusy = false; setImportBusy(false); }
    });
  });
  fileInput.addEventListener('change', () => {
    if (importBusy) return;
    uploadDirty = true;
    uploaded = false; uploadButton.disabled = false; uploadMessage.replaceChildren();
  });
  // Both workflows use only the local API. Only the backend contacts the configured LLM.
  const sourceSearch = input(100); sourceSearch.required = false; sourceSearch.placeholder = 'Название статьи';
  const sourceList = el('div', { class: 'cm-source-list' });
  const sourceMessage = notice();
  const sourcePrevious = el('button', { type: 'button', class: 'btn secondary' }, 'Предыдущие статьи');
  const sourceNext = el('button', { type: 'button', class: 'btn secondary' }, 'Следующие статьи');
  const selectedSource = el('p', { class: 'cm-muted' }, 'Статья не выбрана.');
  let sourceOffset = 0, sourceGeneration = 0, sourcePage = null;
  let sourceChoices = [];
  const loadSources = async () => {
    if (!active()) return;
    const generation = ++sourceGeneration;
    sourcePrevious.disabled = sourceNext.disabled = true;
    try {
      const query = new URLSearchParams({ q: sourceSearch.value.trim(), limit: '20', offset: String(sourceOffset) });
      const data = await request('GET', `/api/testing/imports/source-pages?${query}`);
      if (!active() || generation !== sourceGeneration) return;
      const items = Array.isArray(data.items) ? data.items.filter(page => page.competency_id && page.competency_name) : [];
      sourceChoices = items.map(page => el('button', { type: 'button', class: 'btn secondary cm-source-choice', onclick: () => {
        if (importBusy) return;
        sourcePage = { id: page.id, current_revision_id: page.current_revision_id, title: page.title || 'Без названия' };
        generationDirty = true;
        generatedCreated = false; submitGenerated.disabled = generate.disabled = false;
        selectedSource.replaceChildren(`Выбрана статья: ${page.title || 'Без названия'} · ${page.space_name || 'Пространство не указано'}. Версия зафиксирована при выборе.`,
          el('span', { class: 'cm-source-badge' }, `Основная компетенция: ${[page.competency_code, page.competency_name].filter(Boolean).join(' — ')}`),
          el('span', { class: 'cm-source-badge' }, 'Выбор версии не подтверждает соответствие ответа содержимому статьи.'));
      } }, `${page.title || 'Без названия'} — ${page.competency_name} · ${page.space_name || 'Пространство не указано'}`));
      sourceList.replaceChildren(...sourceChoices);
      if (!items.length) sourceList.append(empty('Доступных статей нет. Нужна опубликованная статья с активной основной компетенцией из утверждённой активной карты КК. Уточните поиск; редактор статьи может выбрать компетенцию в настройках статьи.'));
      sourceMessage.className = 'cm-notice';
      sourceMessage.replaceChildren(`Статьи: ${sourceOffset + (items.length ? 1 : 0)}–${sourceOffset + items.length} из ${data.total ?? 0}`);
      sourcePrevious.disabled = sourceOffset === 0;
      sourceNext.disabled = sourceOffset + items.length >= data.total;
      if (importBusy) for (const control of [...sourceChoices, sourcePrevious, sourceNext]) {
        lockedControls.set(control, control.disabled); control.disabled = true;
      }
    } catch (error) {
      if (active() && generation === sourceGeneration) { sourceMessage.className = 'cm-notice is-error'; sourceMessage.replaceChildren(errorText(error)); }
    }
  };
  sourceSearch.addEventListener('input', () => {
    if (importBusy) return;
    ++sourceGeneration; sourcePage = null;
    sourceList.replaceChildren(); sourcePrevious.disabled = sourceNext.disabled = true;
    sourceMessage.replaceChildren('Нажмите «Найти статьи» для поиска.');
    selectedSource.replaceChildren('Статья не выбрана.');
  });
  const searchButton = el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
    if (importBusy) return;
    sourceOffset = 0; await loadSources();
  } }, 'Найти статьи');
  const searchSources = el('div', { class: 'cm-form' }, field('Поиск статьи по названию', sourceSearch),
    el('div', { class: 'cm-actions' }, searchButton));
  sourcePrevious.addEventListener('click', async () => { if (!importBusy && !sourcePrevious.disabled) { sourceOffset -= 20; await loadSources(); } });
  sourceNext.addEventListener('click', async () => { if (!importBusy && !sourceNext.disabled) { sourceOffset += 20; await loadSources(); } });
  const countInput = el('input', { type: 'number', name: 'questions-count', required: '', min: 1, max: 30, value: '5' });
  const answersInput = el('input', { type: 'number', name: 'answers-count', required: '', min: 2, max: 8, value: '4' });
  const topicsInput = el('textarea', { rows: 3, name: 'topics', autocomplete: 'off', placeholder: 'Необязательно: одна тема на строку, не более 10 тем' });
  const responseInput = el('textarea', { rows: 7, 'aria-label': 'JSON-ответ с вопросами',
    placeholder: '{"questions":[{"question":"...","options":["..."],"correct_answer":0}]}' });
  const responseFile = el('input', { type: 'file', accept: '.json,application/json', 'aria-label': 'Файл JSON-ответа (необязательно)' });
  const generatedMessage = notice(), countWarning = notice();
  const generate = el('button', { class: 'btn', type: 'button' }, 'Сгенерировать');
  const submitGenerated = el('button', { class: 'btn', type: 'submit' }, 'Импортировать JSON-ответ');
  const generated = el('form', { class: 'cm-form cm-generated-import' },
    el('p', { class: 'cm-notice' }, 'Генерация доступна после настройки LLM на сервере. Выберите статью и параметры. В браузере текст статьи не передаётся; запрос к LLM выполняет только сервер.'),
    searchSources, sourceList, el('div', { class: 'cm-actions' }, sourcePrevious, sourceNext), sourceMessage, selectedSource,
    field('Количество вопросов (1–30)', countInput), field('Количество вариантов ответа (2–8)', answersInput),
    field('Дополнительные темы (необязательно), до 10', topicsInput),
    el('p', { class: 'cm-muted' }, 'Компетенция статьи используется для классификации вопросов и не добавляется в темы. Без дополнительных тем отправляется пустой список. Сервис принимает темы до 80 символов и 6 слов каждая.'),
    el('div', { class: 'cm-actions' }, generate),
    el('details', {}, el('summary', {}, 'Ручной импорт JSON-ответа (необязательно, без запроса к LLM)'),
      field('JSON-ответ (вставьте вручную)', responseInput), field('Или загрузите файл ответа .json (до 512 КиБ)', responseFile),
      el('div', { class: 'cm-actions' }, submitGenerated)), countWarning, generatedMessage);
  let generatedCreated = false;
  let lockedControls = new Map();
  const setImportBusy = busy => {
    importBusy = busy;
    if (!active()) { lockedControls.clear(); return; }
    if (busy) {
      lockedControls = new Map([fileInput, uploadButton, sourceSearch, searchButton, sourcePrevious, sourceNext,
        ...sourceChoices, countInput, answersInput, topicsInput, responseInput, responseFile, generate, submitGenerated]
        .map(control => [control, control.disabled]));
      for (const control of lockedControls.keys()) control.disabled = true;
    } else {
      for (const [control, disabled] of lockedControls) control.disabled = disabled;
      lockedControls.clear();
      uploadButton.disabled = uploaded;
      generate.disabled = submitGenerated.disabled = generatedCreated;
    }
  };
  const reloadHistory = () => el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
    listOffset = 0; await loadList();
  } }, 'Обновить историю импортов');
  const generationError = error => {
    const messages = {
      llm_not_configured: 'Генерация не настроена на сервере. Обратитесь к администратору или используйте ручной импорт.',
      llm_timeout: 'Сервис LLM не ответил за 45 секунд. Проверьте историю импортов перед повторной генерацией.',
      llm_request_rejected: 'Сервис LLM отклонил запрос. Проверьте выбранную статью и параметры; обратитесь к администратору.',
      llm_unavailable: 'Сервис LLM временно недоступен. Проверьте историю импортов перед повторной генерацией.',
      llm_invalid_response: 'Сервис LLM вернул некорректный ответ. Импорт не подтверждён; проверьте историю перед повтором.'
    };
    if (messages[error.code]) {
      const upstream = error.details?.upstream_status;
      return messages[error.code] + (error.code === 'llm_request_rejected' && Number.isInteger(upstream) && upstream >= 400 && upstream <= 599
        ? ` Код сервиса: ${upstream}.` : '');
    }
    if (error.status === 422) return 'Сервис отклонил запрос. Проверьте выбранную статью и параметры; генерация не подтверждена.';
    if (!error.status || error.status >= 500) return 'Не удалось подтвердить результат генерации. Импорт мог быть создан: проверьте историю импортов перед повтором.';
    return errorText(error);
  };
  const submitArticle = async realGeneration => {
    if (!active() || importBusy || generatedCreated) return;
    generatedMessage.className = 'cm-notice is-error';
    if (!sourcePage?.id || !sourcePage.current_revision_id) {
      generatedMessage.replaceChildren('Выберите статью с текущей версией из списка.'); return;
    }
    const questionsCount = Number(countInput.value), answersCount = Number(answersInput.value);
    const topics = topicsInput.value.split(/\r?\n/).map(t => t.trim()).filter(Boolean);
    if (!Number.isInteger(questionsCount) || questionsCount < 1 || questionsCount > 30 ||
      !Number.isInteger(answersCount) || answersCount < 2 || answersCount > 8 || topics.length > 10) {
      generatedMessage.replaceChildren('Проверьте параметры: 1–30 вопросов, 2–8 ответов, не более 10 дополнительных тем.'); return;
    }
    // Snapshot before the first await, including before any explicit discard confirmation.
    const source = { ...sourcePage };
    const body = { source_page_id: source.id, source_revision_id: source.current_revision_id,
      settings: { questions_count: questionsCount, answers_count: answersCount, topics } };
    const file = responseFile.files?.[0], pasted = responseInput.value;
    await confirmReplace(async () => {
      if (importBusy || generatedCreated) return;
      setImportBusy(true);
      const replaceAccepted = acceptedReplacement();
      generatedMessage.className = 'cm-notice';
      generatedMessage.replaceChildren(realGeneration ? 'Генерация… Ожидание ответа до 45 секунд.' : 'Импорт JSON-ответа…');
      countWarning.replaceChildren();
      let posted = false;
      try {
        if (!realGeneration) {
          if (file && (!file.name.toLowerCase().endsWith('.json') || !file.size || file.size > maxBytes))
            throw new Error('Нужен непустой файл .json размером не более 512 КиБ.');
          const text = file ? new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()) : pasted;
          if (!text.trim() || new TextEncoder().encode(text).length > maxBytes)
            throw new Error('Вставьте JSON-ответ размером не более 512 КиБ.');
          try { body.response = JSON.parse(text); } catch (_) { throw new Error('JSON-ответ некорректен. Проверьте синтаксис.'); }
          if (!body.response || !Array.isArray(body.response.questions)) throw new Error('JSON-ответ должен содержать массив questions.');
          countWarning.replaceChildren(body.response.questions.length !== questionsCount
            ? `В ответе ${body.response.questions.length} вопросов, запрошено ${questionsCount}. Проверьте записи перед одобрением.` : '');
        }
        if (!active()) return;
        posted = true;
        const result = await request('POST', realGeneration ? '/api/testing/imports/generate' : '/api/testing/imports/from-generated', body);
        if (!active()) return;
         generatedCreated = true;
         generationDirty = false;
        const openCreated = () => confirmReplace(() => { selected = result.id; itemOffset = 0; return fetchDetail(); });
        const createdLink = el('a', { href: `#/competencies?tab=responsible&import=${encodeURIComponent(result.id)}`,
          onclick: async event => { event.preventDefault(); await openCreated(); }
        }, `Открыть импорт «${source.title}»`);
        generatedMessage.replaceChildren('Импорт создан. Компетенция назначена по статье. Проверьте вопросы и источник перед ручным одобрением; при необходимости измените компетенцию вопроса. ',
          createdLink, reloadHistory());
        if (realGeneration && Number.isInteger(result.total) && result.total !== questionsCount)
          countWarning.replaceChildren(`В ответе ${result.total} вопросов, запрошено ${questionsCount}. Проверьте записи перед одобрением.`);
        else if (result.warning) countWarning.replaceChildren('Ответ получен с предупреждением. Проверьте количество и содержание вопросов перед одобрением.');
        listOffset = 0;
        const opened = await replaceAccepted(() => { selected = result.id; itemOffset = 0; return fetchDetail(); });
        const listed = await loadList();
        if (opened === false || listed === false) {
          generatedMessage.className = 'cm-notice is-error';
          generatedMessage.replaceChildren('Импорт создан, но записи не открыты или история не загрузилась. Повторять генерацию или отправлять JSON не нужно. ',
            createdLink, reloadHistory());
        }
      } catch (error) {
        if (!active()) return;
        generatedMessage.className = 'cm-notice is-error';
        generatedMessage.replaceChildren(realGeneration ? generationError(error) :
          !posted && error.name === 'TypeError' ? 'Файл должен содержать корректный JSON в UTF-8.' :
            posted && !error.status ? 'Не удалось подтвердить импорт. Проверьте историю импортов перед повторной отправкой JSON.' : errorText(error),
        ...(posted ? [reloadHistory()] : []));
      } finally { setImportBusy(false); }
    });
  };
  generate.addEventListener('click', () => submitArticle(true));
  generated.addEventListener('submit', async event => {
    event.preventDefault();
    await submitArticle(false);
  });
  for (const control of [sourceSearch, countInput, answersInput, topicsInput, responseInput, responseFile])
    control.addEventListener('change', () => { if (!importBusy) { generatedCreated = false; submitGenerated.disabled = generate.disabled = false; } });
  generated.addEventListener('input', () => { generationDirty = true; });
  generated.addEventListener('change', () => { generationDirty = true; });
  await loadList();
  await loadSources();
  const linkedImport = new URLSearchParams((typeof location === 'undefined' ? '' : location.hash).split('?')[1] || '').get('import');
  if (linkedImport && /^[0-9a-f-]{36}$/i.test(linkedImport)) {
    selected = linkedImport;
    await fetchDetail();
  }
  const generationPanel = el('section', { 'aria-label': 'Генерация вопросов' },
    el('h3', {}, 'Генерация вопросов по выбранной статье'), generated,
    el('details', {}, el('summary', {}, 'Загрузить готовый файл вопросов JSON (ручной импорт)'), upload));
  const historyPanel = el('details', {}, el('summary', {}, 'История импортов'), list,
    el('div', { class: 'cm-actions' }, listPrevious, listNext), listMessage);
  const reviewPanel = el('section', { 'aria-label': 'Проверка вопросов' }, el('h3', {}, 'Проверка вопросов'),
    historyPanel, detailLoading, detail);
  if (workbench && !selected) {
    historyPanel.open = true;
    detail.append(empty('Выберите импорт в истории. Записи не попадут в банк без ручного одобрения.'));
  }
  if (workbench) result.append(navigationNotice, generationPanel, reviewPanel);
  else result.append(el('p', { class: 'cm-muted' },
    'Только для ответственного за КК. Записи не попадут в банк без ручного одобрения. Файлы JSON: UTF-8 до 512 КиБ.'),
  el('details', {}, el('summary', {}, 'Загрузить готовый файл вопросов JSON (ручной импорт)'), upload),
  el('h4', {}, 'Генерация вопросов по выбранной статье'), generated,
  el('h4', {}, 'История импортов'), list, el('div', { class: 'cm-actions' }, listPrevious, listNext), listMessage, navigationNotice, detail);
  result.showTask = task => {
    generationPanel.hidden = task !== 'generation';
    reviewPanel.hidden = task !== 'review';
  };
  result.openImport = (id, item = null) => confirmReplace(() => {
    selected = id; itemOffset = 0; selectedItem = item;
    return fetchDetail();
  });
  result.hasPendingMutation = () => importBusy || uploadBusy || [...visibleEdits.values()].some(editor => editor.isBusy());
  result.hasUnsavedChanges = () => (workbench && (generationDirty || uploadDirty || detailBusy)) ||
    [...visibleEdits.values()].some(editor => editor.hasUnsavedChanges());
  return result;
}

// Department-scoped API: one registry and at most one mounted editor.
// Choosing a published test is a read; starting its next draft is explicit.
export async function renderTestsWorkbench(competencies, { isCurrent = () => true } = {}) {
  const root = el('section', { class: 'kk-tests-workbench', 'aria-label': 'Тесты подразделения' });
  const alive = responsibleLifecycle(root);
  const active = () => alive() && isCurrent() && controllerActive(root);
  const message = notice(), source = el('p', { class: 'kk-tests-source', role: 'status', 'aria-live': 'polite' });
  const registryWarning = notice();
  registryWarning.setAttribute('class', 'cm-notice kk-tests-registry-warning');
  const registry = el('div', { class: 'kk-tests-registry' });
  const workspace = el('section', { class: 'kk-tests-workspace', 'aria-label': 'Выбранный тест', hidden: '' });
  const layout = el('div', { class: 'kk-tests-layout' }, registry, workspace);
  let tests = [], selected = null, editor = null, versions = null, generation = 0, listGeneration = 0;
  let mutationBusy = false, mutationStale = false, heading, metadata, body, actions, preview;
  const current = ticket => active() && ticket === generation;
  root.hasPendingMutation = () => mutationBusy || Boolean(editor?.hasPendingMutation?.());
  root.hasUnsavedChanges = () => Boolean(editor?.hasUnsavedChanges?.());
  root.getChangeStamp = () => `${generation}:${selected}:${editor?.getChangeStamp?.() || ''}`;
  const transition = action => guardResponsibleChange(root, message, action);
  const disposeSelection = () => {
    editor?.disposeController?.(); versions?.disposeController?.();
    editor = versions = null;
  };
  const dispose = root.disposeController;
  root.disposeController = () => { dispose(); generation++; listGeneration++; disposeSelection(); };
  const record = () => tests.find(t => t.id === selected);
  const syncHeader = () => {
    if (!heading) return;
    const t = record();
    heading.replaceChildren(selected === 'new' ? 'Новый тест' : t?.title || 'Тест недоступен');
    metadata.replaceChildren(t ? testMetadata(t) : selected === 'new' ? 'Новый черновик · ещё не сохранён' : 'Выберите тест из реестра.');
  };
  const pageSize = 20;
  const drawRegistry = () => {
    if (!active()) return;
    const pages = Math.max(1, Math.ceil(tests.length / pageSize));
    const rawPage = Number(responsibleParams().get('tests_page'));
    const page = Number.isInteger(rawPage) && rawPage > 0 ? Math.min(rawPage, pages) : 1;
    const list = el('ul', { class: 'kk-tests-list' });
    for (const t of tests.slice((page - 1) * pageSize, page * pageSize)) {
      const link = el('a', { class: 'kk-tests-row', href: responsibleHref({ test: t.id }),
        'aria-current': selected === t.id ? 'page' : 'false', onclick: event => {
          if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          if (selected === t.id) return;
          return transition(() => choose(t.id, { focus: true }));
        } }, el('strong', {}, t.title || 'Тест'),
      el('span', { class: 'kk-tests-state' }, testMetadata(t)),
      ...(t.status === 'archived' ? [badge('archived')] : []));
      list.append(el('li', {}, link));
    }
    const paging = el('nav', { class: 'kk-tests-paging', 'aria-label': 'Страницы реестра тестов' },
      el('span', {}, `Страница ${page} из ${pages} · Всего тестов: ${tests.length}`));
    for (const [label, next] of [['Предыдущая страница тестов', page - 1], ['Следующая страница тестов', page + 1]]) {
      if (next < 1 || next > pages) continue;
      paging.append(el('a', { href: responsibleHref({ tests_page: next }), onclick: event => {
        event.preventDefault();
        if (!active()) return;
        responsibleLocation({ tests_page: next }); drawRegistry();
      } }, label));
    }
    registry.replaceChildren(el('h3', { tabindex: '-1' }, 'Реестр тестов'),
      tests.length ? list : empty('Тестов пока нет. Создайте первый черновик.'), paging);
  };
  const readRegistry = async ticket => {
    const listTicket = ++listGeneration;
    const rows = await request('GET', '/api/testing/tests');
    if (!current(ticket) || listTicket !== listGeneration) return false;
    tests = rows;
    drawRegistry(); syncHeader();
    source.replaceChildren('Данные реестра получены с сервера. Публикация — отдельное действие.');
    registryWarning.replaceChildren();
    return true;
  };
  const refreshAfterSave = async ticket => {
    const listTicket = listGeneration + 1;
    try { await readRegistry(ticket); }
    catch (error) {
      if (!current(ticket) || listTicket !== listGeneration) return;
      const retry = el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
        if (!current(ticket) || retry.disabled) return;
        retry.disabled = true;
        await refreshAfterSave(ticket);
        if (current(ticket)) retry.disabled = false;
      } }, 'Повторить обновление реестра');
      registryWarning.replaceChildren('Изменение сохранено, но реестр не обновлён: список может быть устаревшим. Редактор оставлен открытым. Повторите чтение реестра без сброса правок.', retry);
      registryWarning.scrollIntoView?.({ block: 'nearest' });
    }
  };
  const syncSaved = saved => {
    let t = tests.find(t => t.id === saved.id);
    if (!t) { t = { id: saved.id }; tests.push(t); }
    Object.assign(t, saved, { has_draft: true });
    selected = saved.id;
    responsibleLocation({ test: selected });
    drawRegistry(); syncHeader();
    if (!actions.children.length) addActions(t, generation, preview);
  };
  const mountBuilder = async (draft, ticket) => {
    registry.hidden = true;
    layout.setAttribute('class', 'kk-tests-layout is-selected kk-tests-editor-layout');
    workspace.setAttribute('class', 'kk-tests-workspace kk-tests-editor-workspace');
    root.setAttribute('class', 'kk-tests-workbench kk-tests-editor-mode');
    const built = await renderTestBuilder(competencies, draft, async () => {
      if (!current(ticket)) return false;
      // Publication has already locked the editor before this read starts.
      const t = record();
      if (t) Object.assign(t, { status: 'published', has_draft: false,
        latest_published_version: draft?.next_version || t.next_version || 1 });
      drawRegistry(); syncHeader();
      await refreshAfterSave(ticket);
      if (!current(ticket)) return false;
      mutationStale = true;
      actions.replaceChildren(el('button', { type: 'button', class: 'btn secondary',
        onclick: () => transition(() => choose(selected, { force: true, reloadList: true, focus: true })) }, 'Открыть актуальное состояние'));
      return false;
    }, async saved => {
      if (!current(ticket)) return;
      syncSaved(saved);
      await refreshAfterSave(ticket);
    }, { isCurrent: () => current(ticket), externalLocked: () => mutationBusy || mutationStale, onCreated: created => {
      if (current(ticket)) syncSaved(created);
    } });
    if (!current(ticket)) { built.disposeController?.(); return; }
    editor = built;
    body.replaceChildren(built);
  };
  const showMutationError = (error, ticket) => {
    if (!current(ticket)) return;
    mutationStale = [409, 428].includes(error.status);
    message.replaceChildren(error.status === 409 ? 'Данные изменились. Обновите их перед повторным действием.' : errorText(error),
      ...(mutationStale ? [el('button', { type: 'button', class: 'btn secondary',
        onclick: () => transition(() => choose(selected, { force: true, reloadList: true, focus: true })) }, 'Обновить данные')] : []));
  };
  const mutate = async (ticket, action) => {
    if (!current(ticket) || root.hasPendingMutation() || mutationStale) return;
    mutationBusy = true;
    editor?.syncExternalLock?.();
    message.replaceChildren('Сохранение…');
    try {
      await action();
      if (current(ticket)) message.replaceChildren();
    } catch (error) { showMutationError(error, ticket); }
    finally {
      mutationBusy = false;
      if (current(ticket)) editor?.syncExternalLock?.();
    }
  };
  const requestArchive = ticket => {
    if (!current(ticket)) return;
    return transition(() => {
      const stamp = root.getChangeStamp();
      message.replaceChildren('Архивировать тест? Новые назначения станут недоступны. Опубликованные версии сохранятся.',
        el('button', { type: 'button', class: 'btn secondary', onclick: () => {
          if (current(ticket)) message.replaceChildren('Архивация отменена.');
        } }, 'Отмена'),
        el('button', { type: 'button', class: 'btn secondary', onclick: () => {
          if (!current(ticket)) return;
          // Recheck both mutation and draft revision at the destructive boundary.
          if (root.hasPendingMutation() || root.getChangeStamp() !== stamp) return requestArchive(ticket);
          return mutate(ticket, async () => {
            const t = record();
            if (!t?.expected_token) throw new Error('Сначала обновите данные теста.');
            await request('POST', `/api/testing/tests/${encodeURIComponent(t.id)}/archive`, { expected_token: t.expected_token });
            if (!current(ticket)) return;
            Object.assign(t, { status: 'archived', has_draft: false });
            await choose(t.id, { force: true });
          });
        } }, 'Подтвердить архивацию'));
    });
  };
  async function choose(id, { force = false, reloadList = false, focus = false } = {}) {
    if (!active() || (!force && selected === id)) return;
    const ticket = ++generation;
    disposeSelection();
    mutationStale = false;
    selected = id;
    message.replaceChildren();
    responsibleLocation({ test: id, ...(id !== responsibleParams().get('test') ?
      { test_ui_block: null, test_ui_comp: null } : {}) });
    registry.hidden = false;
    workspace.setAttribute('class', 'kk-tests-workspace');
    root.setAttribute('class', 'kk-tests-workbench');
    workspace.hidden = !id;
    layout.setAttribute('class', `kk-tests-layout${id ? ' is-selected' : ''}`);
    heading = el('h3', { tabindex: '-1', class: 'kk-tests-title' });
    metadata = el('p', { class: 'kk-tests-state' });
    actions = el('div', { class: 'kk-tests-actions' });
    body = el('div', { class: 'kk-tests-editor' });
    preview = el('div', { class: 'kk-tests-preview' });
    workspace.replaceChildren(el('header', { class: 'kk-tests-header' },
      el('a', { href: responsibleHref({ test: null }), onclick: event => {
        event.preventDefault(); return transition(() => choose(null, { focus: true }));
      } }, '← К реестру тестов'), heading, metadata, actions), body, preview);
    drawRegistry(); syncHeader();
    try {
      if (reloadList && !await readRegistry(ticket)) return;
      if (!current(ticket)) return;
      if (!id) {
        if (focus) registry.querySelector?.('h3')?.focus?.();
        return;
      }
      if (id === 'new') await mountBuilder(null, ticket);
      else {
        const t = record();
        if (!t) {
          body.replaceChildren(notice('Этот тест не найден в доступном реестре. Выберите другой тест или обновите список.', true));
          if (focus) heading.focus?.();
          return;
        }
        if (t.status !== 'archived' && t.has_draft) {
          body.replaceChildren(notice('Загрузка черновика…'));
          const draft = await request('GET', `/api/testing/tests/${encodeURIComponent(t.id)}/draft`);
          if (!current(ticket)) return;
          Object.assign(t, draft, { has_draft: true });
          syncHeader();
          await mountBuilder(draft, ticket);
          if (!current(ticket)) return;
        } else {
          body.replaceChildren(notice(t.status === 'archived' ? 'Тест в архиве. Доступен только просмотр опубликованных версий.' :
            'Опубликованная версия неизменяема. Для редактирования создайте новую версию.'));
          if (t.status !== 'archived') actions.append(el('button', { type: 'button', class: 'btn',
            onclick: () => mutate(ticket, async () => {
              const draft = await request('POST', `/api/testing/tests/${encodeURIComponent(t.id)}/draft`, { expected_token: t.expected_token });
              if (!current(ticket)) return;
              Object.assign(t, draft, { has_draft: true });
              actions.replaceChildren();
              addActions(t, ticket, preview);
              drawRegistry(); syncHeader();
              await mountBuilder(draft, ticket);
            }) }, 'Создать новую версию'));
        }
        if (current(ticket)) addActions(t, ticket, preview);
      }
      if (current(ticket) && focus) {
        heading.focus?.();
        workspace.scrollIntoView?.({ block: 'start' });
      }
    } catch (error) {
      if (current(ticket)) body.replaceChildren(notice(errorText(error), true),
        el('button', { type: 'button', class: 'btn secondary', onclick: () =>
          transition(() => choose(selected, { force: true, reloadList: true })) }, 'Повторить загрузку теста'));
    }
  }
  function addActions(t, ticket, preview) {
    if (t.latest_published_version || t.version) actions.append(el('button', { type: 'button', class: 'btn secondary',
      onclick: async () => {
        if (!current(ticket)) return;
        const versionTicket = (preview.versionTicket || 0) + 1;
        preview.versionTicket = versionTicket;
        const valid = () => current(ticket) && preview.versionTicket === versionTicket;
        preview.replaceChildren(notice('Загрузка версий…'));
        try {
          const view = await renderTestVersions(t.id, { isCurrent: valid });
          if (!valid()) { view.disposeController?.(); return; }
          versions?.disposeController?.(); versions = view;
          preview.replaceChildren(view);
        } catch (error) { if (valid()) preview.replaceChildren(notice(errorText(error), true)); }
      } }, 'Просмотреть опубликованные версии'));
    if (t.status !== 'archived') actions.append(el('button', { type: 'button', class: 'btn secondary',
      onclick: () => requestArchive(ticket) }, 'Архивировать тест'));
  }
  root.append(el('header', { class: 'kk-tests-toolbar' }, el('h2', {}, 'Тесты подразделения'),
    el('div', { class: 'kk-tests-actions' },
      el('button', { type: 'button', class: 'btn', onclick: () => {
        if (selected === 'new') return;
        return transition(() => choose('new', { focus: true }));
      } }, 'Новый тест'),
      el('button', { type: 'button', class: 'btn secondary', onclick: () =>
        transition(() => choose(selected, { force: true, reloadList: true, focus: true })) }, 'Обновить список тестов'))),
    source, registryWarning, message, layout);
  if (await readRegistry(generation) && active()) {
    const initial = responsibleParams().get('test');
    if (initial) await choose(initial);
    else drawRegistry();
  }
  return root;
}

function testMetadata(test) {
  const published = test.latest_published_version || test.version;
  return `${published ? `Опубликована версия ${published}` : 'Публикаций пока нет'}${test.has_draft ?
    ` · Черновик версии ${test.next_version || (Number(published || 0) + 1)}` : ''}`;
}

// Only safe published snapshots are used here, never the question-bank detail/answer key.
export async function renderTestVersions(testId, { isCurrent = () => true } = {}) {
  if (!state.user.roles.some(r => ['kk_responsible', 'manager'].includes(r))) {
    return notice('Просмотр опубликованных версий доступен руководителю и ответственному за карту.', true);
  }
  const root = card('Опубликованные версии', el('p', { class: 'cm-muted' }, 'Только просмотр. Опубликованные версии неизменяемы.'));
  const alive = responsibleLifecycle(root);
  const active = () => alive() && isCurrent() && controllerActive(root);
  const versions = await request('GET', `/api/testing/tests/${encodeURIComponent(testId)}/versions`);
  if (!active()) return root;
  const detail = el('div');
  let generation = 0;
  for (const version of versions) {
    const open = actionForm(`Открыть версию ${version.version}`, [], async () => {
      const ticket = ++generation;
      const snapshot = await request('GET', `/api/testing/tests/${encodeURIComponent(testId)}/versions/${version.version}`);
      if (!active() || ticket !== generation) return false;
      detail.replaceChildren(el('h3', {}, `${snapshot.test_title || 'Тест'} · версия ${snapshot.test_version}`),
        ...(snapshot.blocks || []).flatMap(block => {
          const rows = (block.competencies || []).filter(c => (c.questions || []).length);
          const competencyViews = rows.map(c => {
            const questions = c.questions.map(q => el('div', { class: 'cm-preview-question' },
              el('p', {}, q.body), el('p', { class: 'cm-muted' }, q.type === 'single' ? 'Один ответ' : 'Несколько ответов'),
              el('ul', {}, ...(q.options || []).map(o => el('li', {}, o.body)))));
            return el('section', {}, el('h4', {}, c.competency_name || 'Компетенция'), ...questions);
          });
          return rows.length ? [card(block.title || 'Блок', ...competencyViews)] : [];
        }));
      return false;
    });
    open.hasPendingMutation = () => false; // Read-only snapshots may be left while loading.
    root.append(card(`Версия ${version.version}`, el('p', { class: 'cm-muted' },
    `${dateLabel(version.published_at)} · Блоков: ${version.block_count} · Компетенций: ${version.competency_count} · Вопросов: ${version.question_count}`),
      open));
  }
  if (!versions.length) root.append(empty('Опубликованных версий пока нет.'));
  root.append(detail);
  return root;
}

// Each competency loads the entire approved set, not a shared truncated bank page.
async function approvedQuestions(competencyId, active = () => true) {
  const result = [];
  for (let offset = 0; ; offset += 100) {
    const query = new URLSearchParams({ competency_id: competencyId, status: 'approved', limit: '100', offset: String(offset) });
    const page = await request('GET', `/api/testing/questions?${query}`);
    if (!active()) return [];
    result.push(...page);
    if (page.length < 100) return result;
  }
}

let testBuilderSerial = 0;
export async function renderTestBuilder(competencies, initialDraft = null, refresh, onSaved = () => {},
  { isCurrent = () => true, onCreated = () => {}, externalLocked = () => false } = {}) {
  if (!state.user.roles.includes('kk_responsible')) return notice('Черновики доступны только ответственному за карту компетенций.', true);
  const available = competencies.map(c => ({ id: c.competency_id, name: c.name || c.competency_name || 'Компетенция' }));
  const title = input(250);
  title.setAttribute('name', 'test-title'); title.setAttribute('autocomplete', 'off');
  const description = el('textarea', { maxlength: 5000, rows: 2, name: 'test-description', autocomplete: 'off' });
  const titleNote = notice();
  const status = notice();
  const tree = el('nav', { class: 'kk-tests-editor-tree', 'aria-label': 'Структура теста' });
  const detail = el('section', { class: 'kk-tests-editor-detail', 'aria-label': 'Настройки выбранного элемента' });
  const counts = el('p', { class: 'kk-tests-editor-counts' });
  const versionNote = el('p', { class: 'kk-tests-editor-version' });
  const readiness = el('p', { class: 'kk-tests-editor-readiness', role: 'status', 'aria-live': 'polite' });
  const confirmation = notice();
  const selectionNote = notice();
  const save = el('button', { type: 'submit', class: 'btn' }, initialDraft ? 'Сохранить черновик' : 'Создать тест');
  const publish = el('button', { type: 'button', class: 'btn secondary' }, 'Опубликовать');
  let draft = initialDraft, blocks = [], savedSnapshot = null, baselineSnapshot = null, busy = false, stale = false;
  let disposed = false, reload = null, selection = null, pendingDeletion = null;
  const instanceKey = `builder-${Date.now().toString(36)}-${++testBuilderSerial}`;
  let nextKey = 0;
  const keyed = value => Object.defineProperty(value, 'uiKey', { value: `${instanceKey}-${++nextKey}`, enumerable: false });
  const active = () => !disposed && isCurrent() && controllerActive(form);
  const locked = () => busy || stale || externalLocked();
  const newCompetency = (value = {}) => keyed({ competency_id: value.competency_id || '',
    question_ids: [...(value.question_ids || [])], approved: [], unavailable: new Map(), loading: false, error: '', generation: 0,
    bankOpen: false });
  const newBlock = (value = {}) => {
    const blockTitle = input(250);
    blockTitle.setAttribute('name', 'block-title'); blockTitle.setAttribute('autocomplete', 'off');
    blockTitle.value = value.title || '';
    blockTitle.addEventListener('input', () => { if (active()) drawTree(); });
    return keyed({ title: blockTitle, competencies: value.competencies ? value.competencies.map(newCompetency) : [newCompetency(), newCompetency()] });
  };
  const totalCompetencies = () => blocks.reduce((sum, b) => sum + b.competencies.length, 0);
  const payload = () => ({ title: title.value.trim(), description: description.value.trim(), blocks: blocks.map(b => ({
    title: b.title.value.trim(), competencies: b.competencies.map(c => ({ competency_id: c.competency_id, question_ids: [...c.question_ids] }))
  })) });
  const message = text => { status.className = 'cm-notice is-error'; status.replaceChildren(text); };
  const move = (items, index, direction) => {
    const target = index + direction;
    if (index < 0 || index >= items.length || target < 0 || target >= items.length) return;
    [items[index], items[target]] = [items[target], items[index]];
  };
  const control = (label, action, disabled = false, focusKey = '', accessible = label) => {
    const button = el('button', { type: 'button', class: 'btn secondary', onclick: () => {
      if (active() && !locked() && !button.disabled) return action();
    } }, label);
    button.setAttribute('aria-label', accessible);
    if (focusKey) button.setAttribute('data-editor-focus', focusKey);
    button.disabled = disabled;
    return button;
  };
  const findBlock = key => blocks.find(b => b.uiKey === key);
  const owner = c => blocks.find(b => b.competencies.includes(c));
  const currentBlock = () => findBlock(selection?.blockKey);
  const currentCompetency = () => selection?.kind === 'competency' ?
    currentBlock()?.competencies.find(c => c.uiKey === selection.competencyKey) : null;
  const competencyName = c => available.find(a => a.id === c.competency_id)?.name ||
    (c.competency_id ? 'Ранее выбранная компетенция вне активной карты' : 'Выберите компетенцию');
  const focusControl = key => {
    const node = form.querySelector?.(`[data-editor-focus="${key}"]`);
    if (node?.disabled) {
      const sibling = form.querySelector?.(`[data-editor-focus="${key.replace(/:(up|down)$/, (_, direction) => direction === 'up' ? ':down' : ':up')}"]`);
      if (sibling && !sibling.disabled) sibling.focus?.();
      else form.querySelector?.(`[data-editor-focus="${key.split(':')[0]}:tree"]`)?.focus?.();
    }
    else node?.focus?.();
  };
  const rememberFocus = () => typeof document === 'undefined' ? '' :
    document.activeElement?.getAttribute?.('data-editor-focus');
  const syncLocation = () => responsibleLocation({ test_ui_block: selection?.blockKey || null,
    test_ui_comp: selection?.kind === 'competency' ? selection.competencyKey : null });
  const chooseNode = (block, c = null, focus = false) => {
    if (!active() || !blocks.includes(block) || c && !block.competencies.includes(c)) return;
    selection = { kind: c ? 'competency' : 'block', blockKey: block.uiKey, competencyKey: c?.uiKey };
    selectionNote.replaceChildren();
    syncLocation(); draw();
    if (focus) detail.querySelector?.('h4')?.focus?.();
  };
  const competencyProblem = c => !c.competency_id ? 'Не выбрана компетенция' :
    !available.some(a => a.id === c.competency_id) ? 'Вне активной карты' :
    blocks.flatMap(b => b.competencies).filter(other => other.competency_id === c.competency_id).length > 1 ? 'Повтор компетенции' :
    c.loading ? 'Загрузка вопросов' : c.error ? 'Ошибка загрузки' :
    c.question_ids.length < 2 ? 'Нужно минимум 2 вопроса' :
    c.question_ids.length > 50 ? 'Больше 50 вопросов' :
    c.question_ids.some(id => !c.approved.some(q => q.id === id)) ? 'Есть недоступные вопросы' : '';
  const blockProblem = b => !b.title.value.trim() ? 'Нет названия блока' :
    b.competencies.length < 2 ? 'Нужно минимум 2 компетенции' :
    b.competencies.some(c => competencyProblem(c)) ? 'Требует проверки' : '';
  const drawTree = () => {
    const focus = rememberFocus();
    const list = el('ol', { class: 'kk-tests-editor-nodes' });
    blocks.forEach((block, index) => {
      const children = el('ol');
      block.competencies.forEach((c, ci) => {
        const problem = competencyProblem(c);
        children.append(el('li', {}, el('button', { type: 'button', class: 'kk-tests-editor-node',
          'data-editor-kind': 'competency', 'data-ui-key': c.uiKey, 'data-editor-focus': `${c.uiKey}:tree`,
          'aria-pressed': String(currentCompetency() === c), onclick: () => chooseNode(block, c) },
        el('span', {}, `${ci + 1}. ${competencyName(c)}`),
        el('small', { class: problem ? 'kk-tests-editor-warning' : '' },
          `${c.question_ids.length} вопросов · ${problem || 'Готово к публикации'}`))));
      });
      const problem = blockProblem(block);
      list.append(el('li', {}, el('button', { type: 'button', class: 'kk-tests-editor-node',
        'data-editor-kind': 'block', 'data-ui-key': block.uiKey, 'data-editor-focus': `${block.uiKey}:tree`,
        'aria-pressed': String(selection?.kind === 'block' && currentBlock() === block), onclick: () => chooseNode(block) },
      el('strong', {}, `${index + 1}. ${block.title.value.trim() || 'Новый блок'}`),
      el('small', { class: problem ? 'kk-tests-editor-warning' : '' },
        `${block.competencies.length} компетенции · ${block.competencies.reduce((n, c) => n + c.question_ids.length, 0)} вопросов · ${problem || 'Готов к публикации'}`)), children));
    });
    tree.replaceChildren(el('h4', {}, 'Структура'), counts, list, addBlock);
    counts.replaceChildren(`Блоков: ${blocks.length}/10 · Компетенций: ${totalCompetencies()}/20`);
    const problems = blocks.filter(b => blockProblem(b)).length;
    readiness.replaceChildren(!title.value.trim() ? 'Для публикации: укажите название теста.' :
      problems ? `Не готов к публикации · Проверьте блоки: ${problems}` : 'Структура готова к публикации · Сначала сохраните черновик');
    if (focus?.endsWith(':tree')) focusControl(focus);
  };
  const cancelDeletion = () => { pendingDeletion = null; confirmation.replaceChildren(); };
  const confirmDelete = (text, exists, action, focusKey) => {
    const target = { exists, action };
    pendingDeletion = target;
    confirmation.replaceChildren(text,
      control('Отмена удаления', () => { cancelDeletion(); focusControl(focusKey); }),
      control('Подтвердить удаление', () => {
        if (pendingDeletion !== target || !target.exists()) return;
        cancelDeletion(); target.action();
      }));
  };
  const drawQuestions = c => {
    if (!active() || currentCompetency() !== c || !owner(c)) return;
    const box = c.questionsBox;
    if (!box) return;
    const focused = typeof document === 'undefined' ? null : [...(c.questionFocus || [])]
      .map(([id, buttons]) => [id, buttons.indexOf(document.activeElement)]).find(([, index]) => index >= 0);
    if (!c.competency_id) { box.replaceChildren(empty('Сначала выберите компетенцию.')); return; }
    const selected = el('ol', { class: 'cm-selected-questions kk-tests-editor-questions' });
    c.questionFocus = new Map();
    c.question_ids.forEach((id, index) => {
      const question = c.approved.find(q => q.id === id);
      const unavailable = c.unavailable.get(id);
      const text = question?.body || unavailable?.body || 'Ранее выбранный вопрос';
      const questionText = text.length > 240 ? el('details', { class: 'kk-tests-editor-question-text' },
        el('summary', {}, text.slice(0, 180) + '… · Полный текст'), el('p', {}, text)) : el('p', {}, text);
      const moveQuestion = direction => {
        if (!owner(c) || !c.question_ids.includes(id)) return;
        move(c.question_ids, c.question_ids.indexOf(id), direction);
        drawQuestions(c); drawTree();
        // Resolve focus by question identity, not the old position in the list.
        const target = c.questionFocus.get(id)?.[direction < 0 ? 0 : 1];
        (target?.disabled ? c.questionFocus.get(id)?.[2] : target)?.focus?.();
      };
      const up = control('↑', () => moveQuestion(-1), c.loading || index === 0, '', `Вопрос ${index + 1} вверх`);
      const down = control('↓', () => moveQuestion(1), c.loading || index === c.question_ids.length - 1, '', `Вопрос ${index + 1} вниз`);
      const remove = control('Убрать', () => confirmDelete('Убрать выбранный вопрос из теста? В банке он сохранится.',
        () => Boolean(owner(c)) && c.question_ids.includes(id), () => {
          c.question_ids = c.question_ids.filter(qid => qid !== id);
          drawQuestions(c); drawTree(); detail.querySelector?.('h4')?.focus?.();
        }, `${c.uiKey}:heading`), c.loading, '', `Убрать вопрос ${index + 1}`);
      c.questionFocus.set(id, [up, down, remove]);
      selected.append(el('li', {}, questionText,
        ...(!question && !c.loading ? [notice('Недоступен для публикации: вопрос больше не утверждён, неактивен или отсутствует. Удалите его из выбора.', true)] : []),
        el('div', { class: 'kk-tests-editor-order' }, up, down, remove)));
    });
    const choices = el('div', { class: 'cm-question-choices kk-tests-editor-choices' });
    const remaining = c.approved.filter(q => !c.question_ids.includes(q.id));
    for (const q of remaining) {
      const checkbox = el('input', { type: 'checkbox', value: q.id });
      checkbox.disabled = c.loading;
      checkbox.addEventListener('change', () => {
        if (!active() || locked() || c.loading || !owner(c)) return;
        if (checkbox.checked && !c.question_ids.includes(q.id)) {
          if (c.question_ids.length >= 50) { checkbox.checked = false; message('Не более 50 вопросов на компетенцию. Сначала уберите лишний вопрос.'); return; }
          c.question_ids.push(q.id);
        }
        drawQuestions(c); drawTree();
        c.questionFocus.get(q.id)?.[2]?.focus?.();
      });
      choices.append(el('label', { class: 'cm-choice' }, checkbox, q.body));
    }
    const bank = el('details', { class: 'kk-tests-editor-bank' }, el('summary', {}, `Добавить из банка · Доступно: ${remaining.length}`),
      remaining.length ? choices : empty('Все доступные вопросы уже выбраны или утверждённых вопросов нет.'));
    c.bank = bank;
    bank.open = c.bankOpen;
    bank.addEventListener('toggle', () => { if (c.bank === bank) c.bankOpen = bank.open; });
    box.replaceChildren(el('p', { class: 'cm-muted' }, `Выбрано вопросов: ${c.question_ids.length}/50. В черновике можно 0, для публикации — минимум 2.`),
      ...(c.loading ? [notice('Загрузка утверждённых вопросов… Выбор и порядок сохранены.')] : []),
      ...(c.error ? [notice(c.error, true), control('Повторить загрузку вопросов', () => loadQuestions(c))] : []),
      el('h5', {}, 'Выбранные вопросы — порядок в тесте'), c.question_ids.length ? selected : empty('Вопросы ещё не выбраны.'), bank);
    if (focused) {
      const buttons = c.questionFocus.get(focused[0]), target = buttons?.[focused[1]];
      (target?.disabled ? buttons?.[2] : target)?.focus?.();
    }
  };
  const loadQuestions = async c => {
    if (!active() || !owner(c)) return;
    const generation = ++c.generation;
    const id = c.competency_id;
    const current = () => active() && Boolean(owner(c)) && generation === c.generation && id === c.competency_id;
    c.loading = true; c.error = '';
    drawQuestions(c); drawTree();
    try {
      const approved = (id ? await approvedQuestions(id, current) : []).filter(q => q.is_active !== false && q.is_active !== 0 &&
        (!q.moderation_status || q.moderation_status === 'approved'));
      if (!current()) return;
      c.approved = approved;
      await Promise.all(c.question_ids.filter(qid => !approved.some(q => q.id === qid)).map(async qid => {
        if (!current()) return;
        try {
          const detail = await request('GET', `/api/testing/questions/${encodeURIComponent(qid)}`);
          // Intentionally do not retain or render answer keys in the builder.
          if (current()) c.unavailable.set(qid, { body: detail.body });
        } catch (_) { /* Retain the selection with an explicit unavailable explanation. */ }
      }));
    } catch (error) { if (current()) c.error = errorText(error); }
    finally { if (current()) { c.loading = false; drawQuestions(c); drawTree(); } }
  };
  const updateChoices = () => {
    const selected = new Set(blocks.flatMap(b => b.competencies.map(c => c.competency_id)).filter(Boolean));
    for (const block of blocks) for (const c of block.competencies) {
      if (currentCompetency() !== c || !c.select) continue;
      for (const option of c.select.children) option.disabled = Boolean(option.value && option.value !== c.competency_id && selected.has(option.value));
    }
  };
  const draw = () => {
    const focus = rememberFocus();
    if (!currentBlock()) selection = blocks.length ? { kind: 'block', blockKey: blocks[0].uiKey } : null;
    const block = currentBlock(), c = currentCompetency();
    drawTree();
    detail.replaceChildren();
    if (!block) { detail.append(empty('Добавьте блок, чтобы начать работу со структурой.')); return; }
    const blockIndex = blocks.indexOf(block);
    if (c) {
      const index = block.competencies.indexOf(c);
      const options = [...available];
      const inactive = c.competency_id && !available.some(a => a.id === c.competency_id);
      if (inactive) options.push({ id: c.competency_id, name: 'Ранее выбранная компетенция вне активной карты' });
      c.select = select(options, 'Выберите компетенцию активной карты');
      c.select.setAttribute('name', 'test-competency');
      c.select.setAttribute('data-editor-focus', `${c.uiKey}:select`);
      c.select.value = c.competency_id;
      c.questionsBox = el('div');
      const dropdown = c.select;
      c.select.addEventListener('change', async () => {
        const next = dropdown.value;
        if (!active() || !owner(c) || currentCompetency() !== c || c.select !== dropdown) return;
        if (locked()) { c.select.value = c.competency_id; return; }
        if (blocks.some(b => b.competencies.some(other => other !== c && other.competency_id && other.competency_id === next))) {
          c.select.value = c.competency_id; message('Компетенция может встречаться в тесте только один раз.'); return;
        }
        c.competency_id = next; c.question_ids = []; c.approved = []; c.unavailable = new Map();
        draw();
        await loadQuestions(c);
      });
      c.select.disabled = !available.length && !c.competency_id;
      detail.append(el('fieldset', { class: 'cm-test-competency kk-tests-editor-competency' }, el('legend', {}, `Блок ${blockIndex + 1} · Компетенция ${index + 1}`),
        el('h4', { tabindex: '-1', 'data-editor-focus': `${c.uiKey}:heading` }, competencyName(c)),
        field('Компетенция активной карты', c.select),
        ...(inactive ? [notice('Эта компетенция больше не входит в активную карту. Для публикации замените или удалите её.', true)] : []),
        el('div', { class: 'cm-actions' },
          control('↑', () => { move(block.competencies, block.competencies.indexOf(c), -1); draw(); focusControl(`${c.uiKey}:up`); },
            index === 0, `${c.uiKey}:up`, 'Компетенция вверх'),
          control('↓', () => { move(block.competencies, block.competencies.indexOf(c), 1); draw(); focusControl(`${c.uiKey}:down`); },
            index === block.competencies.length - 1, `${c.uiKey}:down`, 'Компетенция вниз'),
          control('Удалить компетенцию', () => confirmDelete('Удалить компетенцию и её выбор вопросов из блока?',
            () => Boolean(owner(c)) && owner(c).competencies.length > 2, () => {
              const parent = owner(c), index = parent.competencies.indexOf(c);
              parent.competencies.splice(index, 1);
              chooseNode(parent, parent.competencies[Math.min(index, parent.competencies.length - 1)], true);
            }, `${c.uiKey}:remove`), block.competencies.length <= 2, `${c.uiKey}:remove`)), c.questionsBox));
      drawQuestions(c);
    } else {
      detail.append(el('fieldset', { class: 'cm-test-block kk-tests-editor-block' }, el('legend', {}, `Блок ${blockIndex + 1}`),
        el('h4', { tabindex: '-1' }, 'Настройки блока'), field('Название блока', block.title),
        el('p', { class: 'cm-muted' }, `${block.competencies.length} компетенции · Выберите компетенцию слева, чтобы настроить вопросы.`),
        el('div', { class: 'cm-actions' },
          control('↑', () => { move(blocks, blocks.indexOf(block), -1); draw(); focusControl(`${block.uiKey}:up`); },
            blockIndex === 0, `${block.uiKey}:up`, 'Блок вверх'),
          control('↓', () => { move(blocks, blocks.indexOf(block), 1); draw(); focusControl(`${block.uiKey}:down`); },
            blockIndex === blocks.length - 1, `${block.uiKey}:down`, 'Блок вниз'),
          control('Удалить блок', () => confirmDelete('Удалить блок со всеми компетенциями и выбором вопросов?',
            () => blocks.includes(block) && blocks.length > 1, () => {
              const index = blocks.indexOf(block); blocks.splice(index, 1);
              chooseNode(blocks[Math.min(index, blocks.length - 1)], null, true);
            }, `${block.uiKey}:remove`), blocks.length <= 1, `${block.uiKey}:remove`)),
        control('Добавить компетенцию', () => {
          if (totalCompetencies() >= 20) { message('Не более 20 компетенций во всём тесте.'); return; }
          const added = newCompetency(); block.competencies.push(added); chooseNode(block, added, true);
        }, !available.length)));
    }
    if (!available.length) detail.append(empty('Нет компетенций активной утверждённой карты. Обратитесь к ответственному за карту отдела.'));
    updateChoices();
    if (focus) focusControl(focus);
  };
  const addBlock = control('Добавить блок', () => {
    if (blocks.length >= 10) { message('В тесте может быть от 1 до 10 блоков.'); return; }
    if (totalCompetencies() + 2 > 20) { message('Новый блок требует минимум две компетенции. Всего в тесте — не более 20.'); return; }
    const block = newBlock(); blocks.push(block); chooseNode(block, null, true);
  });
  const settings = el('details', { class: 'kk-tests-editor-settings' }, el('summary', {}, 'Описание и правила структуры'),
    field('Описание теста', description), titleNote,
    el('p', { class: 'cm-muted' }, 'От 1 до 10 блоков, минимум 2 компетенции в каждом, всего не более 20. Компетенции не повторяются. Выбирайте вопросы явно: 0–50 в черновике, 2–50 при публикации. Порядок задаётся кнопками.'));
  const content = el('fieldset', { class: 'cm-builder-fields kk-tests-editor-fields' }, el('legend', {}, 'Конструктор теста'),
    el('header', { class: 'kk-tests-editor-top' }, field('Название теста', title), versionNote, readiness),
    settings, el('div', { class: 'kk-tests-editor-split' }, tree, detail));
  const form = el('form', { class: 'cm-form cm-test-builder kk-tests-editor-form', novalidate: '' },
    el('div', { class: 'kk-tests-editor-bar' }, el('div', { class: 'cm-actions' }, save, publish), status, selectionNote, confirmation), content);
  title.addEventListener('input', () => { if (active()) drawTree(); });
  const alive = responsibleLifecycle(form);
  form.isControllerActive = () => alive() && !disposed && isCurrent();
  const dispose = form.disposeController;
  form.disposeController = () => { disposed = true; dispose(); };
  // Disable the containing fieldset, not its descendants: title locks,
  // unavailable choices and boundary buttons retain their own disabled state.
  const syncDisabled = () => {
    save.disabled = publish.disabled = content.disabled = busy || stale || externalLocked();
    for (const node of confirmation.children) if (node.tagName === 'BUTTON') node.disabled = locked();
    if (reload) reload.disabled = busy || externalLocked();
  };
  form.syncExternalLock = syncDisabled;
  // Local controllers deliberately update only question choices, never adopt a server draft.
  form.refreshQuestionChoices = () => Promise.all(blocks.flatMap(b => b.competencies).filter(c => c.competency_id).map(loadQuestions));
  form.getChangeStamp = () => JSON.stringify(payload());
  form.hasUnsavedChanges = () => busy || JSON.stringify(payload()) !== baselineSnapshot;
  form.hasPendingMutation = () => busy;
  const adopt = async (value, sent = null) => {
    if (!active()) return;
    const preserve = sent && JSON.stringify(value?.blocks) === JSON.stringify(sent.blocks) &&
      JSON.stringify(payload().blocks) === JSON.stringify(sent.blocks);
    const params = responsibleParams();
    const hadNodeLink = params.has('test_ui_block') || params.has('test_ui_comp');
    cancelDeletion();
    draft = value;
    title.value = value?.title || '';
    description.value = value?.description || '';
    title.disabled = Boolean(value?.title_locked || value?.latest_published_version);
    titleNote.replaceChildren(title.disabled ? 'После первой публикации название теста изменить нельзя.' : 'Название будет зафиксировано при первой публикации.');
    versionNote.replaceChildren(value ? testMetadata({ ...value, has_draft: true }) +
      (title.disabled ? ' · Название закреплено' : '') : 'Новый черновик');
    if (!preserve) {
      blocks = value ? value.blocks.map(newBlock) : [newBlock()];
      selection = blocks.length ? { kind: 'block', blockKey: blocks[0].uiKey } : null;
      if (hadNodeLink) {
        // Keys belong to this editor instance, never a claim of reload-stable IDs.
        // Do not normalize the URL during the initial async route load: the
        // global wiki router would remount it and erase this explanation.
        // The next explicit selection replaces both namespaced parameters.
        selectionNote.replaceChildren('Выбор элемента из прежнего редактора недоступен. Открыты настройки первого блока; выберите нужный элемент в структуре.');
      }
    }
    baselineSnapshot = JSON.stringify(payload());
    savedSnapshot = value ? baselineSnapshot : null;
    save.replaceChildren(value ? 'Сохранить черновик' : 'Создать тест');
    draw();
    syncDisabled();
    await Promise.all(blocks.flatMap(b => b.competencies).filter(c => c.competency_id).map(loadQuestions));
  };
  const invalid = (text, control, block = null, c = null) => {
    if (block) chooseNode(block, c);
    const error = new Error(text);
    error.control = c ? c.select : control || detail.querySelector?.('h4');
    throw error;
  };
  const validate = publishing => {
    const data = payload();
    if (!data.title) invalid('Укажите название теста.', title);
    if (!data.blocks.length || data.blocks.length > 10) throw new Error('В тесте должно быть от 1 до 10 блоков.');
    if (totalCompetencies() > 20) throw new Error('В тесте должно быть не более 20 компетенций.');
    const seen = new Set();
    for (const block of blocks) {
      if (!block.title.value.trim()) invalid('Укажите название каждого блока.', block.title, block);
      if (block.competencies.length < 2) invalid('В каждом блоке нужны минимум две компетенции.', null, block);
      for (const c of block.competencies) {
        if (!c.competency_id) invalid('Выберите компетенцию в каждой строке.', null, block, c);
        if (seen.has(c.competency_id)) invalid('Компетенция может встречаться в тесте только один раз.', null, block, c);
        seen.add(c.competency_id);
        if (c.question_ids.length > 50) invalid('Не более 50 вопросов на компетенцию.', null, block, c);
        if (publishing) {
          if (c.loading || c.error) invalid('Дождитесь успешной загрузки вопросов всех компетенций.', null, block, c);
          if (!available.some(a => a.id === c.competency_id)) invalid('Для публикации замените компетенции вне активной карты.', null, block, c);
          if (c.question_ids.length < 2) invalid('Для каждой компетенции выберите минимум два утверждённых вопроса.', null, block, c);
          if (c.question_ids.some(id => !c.approved.some(q => q.id === id))) invalid('Уберите недоступные вопросы перед публикацией.', null, block, c);
        }
      }
    }
    return data;
  };
  const run = async (action, publishing = false) => {
    if (!active() || locked()) return;
    try {
      // Validate the entire model before native validity: off-panel required
      // fields must first be mounted and enabled so the browser can focus them.
      const data = validate(publishing);
      if (!form.reportValidity()) return;
      cancelDeletion();
      busy = true; syncDisabled();
      status.className = 'cm-notice'; status.replaceChildren('Сохранение…');
      await action(data);
    } catch (error) {
      if (!active()) return;
      stale = [409, 428].includes(error.status) || Boolean(draft?.id && draft.expected_token == null);
      message(error.status === 409 ? 'Данные изменились. Обновите их и проверьте перед повторным действием. Несохранённые изменения будут заменены.' : errorText(error));
      busy = false; syncDisabled();
      error.control?.focus?.();
      error.control?.reportValidity?.();
      if (stale) {
        reload = el('button', { type: 'button', class: 'btn secondary', onclick: async () => {
          if (!active() || busy || externalLocked()) return;
          busy = true;
          syncDisabled();
          try {
            if (draft?.id) {
              const value = await request('GET', `/api/testing/tests/${encodeURIComponent(draft.id)}/draft`);
              if (!active()) return;
              await adopt(value);
              if (!active()) return;
              await onSaved(draft);
              if (!active()) return;
            } else if (refresh) {
              // The conflict notice explicitly warns about replacing this editor, not other open drafts.
              await refresh('Данные обновлены.', form); return;
            }
            if (!active()) return;
            stale = false;
            status.replaceChildren('Данные обновлены. Проверьте структуру перед сохранением.');
          } catch (loadError) { if (active()) { message(errorText(loadError)); status.append(reload); } }
          finally { busy = false; if (active()) syncDisabled(); }
        } }, 'Обновить данные');
        status.append(reload);
      }
    } finally {
      busy = false;
      if (active()) syncDisabled();
    }
  };
  form.addEventListener('submit', async event => {
    event.preventDefault();
    await run(async data => {
      let saved;
      if (draft?.id) saved = await request('PUT', `/api/testing/tests/${encodeURIComponent(draft.id)}/draft`, { ...data, expected_token: draft.expected_token });
      else {
        const created = await request('POST', '/api/testing/tests', data);
        if (!active()) return;
        // Remember the ID before GET so a failed read cannot create a second test on retry.
        draft = { ...data, id: created.id };
        onCreated({ ...draft, status: 'draft', has_draft: true, next_version: 1 });
        if (!active()) return;
        saved = await request('GET', `/api/testing/tests/${encodeURIComponent(created.id)}/draft`);
      }
      if (!active()) return;
      await adopt(saved, data);
      if (!active()) return;
      await onSaved(saved);
      if (!active()) return;
      status.replaceChildren('Черновик сохранён. Публикация — отдельное действие.');
    });
  });
  publish.addEventListener('click', async () => {
    await run(async data => {
      if (!draft?.id || JSON.stringify(data) !== savedSnapshot) throw new Error('Сначала сохраните изменения черновика, затем опубликуйте сохранённую версию.');
      const result = await request('POST', `/api/testing/tests/${encodeURIComponent(draft.id)}/publish`, { expected_token: draft.expected_token });
      if (!active()) return;
      title.disabled = true;
      titleNote.replaceChildren('После первой публикации название теста изменить нельзя.');
      versionNote.replaceChildren(`Опубликована версия ${result.version} · Название закреплено`);
      status.replaceChildren(`Опубликована версия ${result.version}.`);
      stale = true; // Published snapshots cannot be modified through this editor.
      content.disabled = save.disabled = publish.disabled = true;
      baselineSnapshot = JSON.stringify(payload());
      if (refresh) {
        try { await refresh(`Опубликована версия ${result.version}.`); }
        catch (_) { if (active()) status.replaceChildren(`Версия ${result.version} опубликована. Не удалось обновить список — обновите страницу.`); }
      }
    }, true);
  });
  await adopt(initialDraft);
  return form;
}
