import { el, state } from '../app.js';
import { renderTesting, renderManagerTesting, renderResponsibleTesting, request, actionForm,
  badge, card, empty, field, input, select, notice, errorText,
  responsibleParams, responsibleHref, responsibleLocation, guardResponsibleUnload,
  responsibleLifecycle, pendingResponsibleChildren, guardResponsibleChange } from './testing.js';

async function employeeArea() {
  const mine = await request('GET', '/api/competencies/mine');
  const levels = el('div', { class: 'levels-grid' });
  for (const competency of mine) levels.append(card(competency.name,
    el('div', { class: 'level-number' }, competency.current_level == null ? 'Не оценено' : competency.current_level),
    el('p', { class: 'cm-muted' }, `Текущий уровень · цель ${competency.target_level}`),
    el('div', { class: 'cm-levels', 'aria-hidden': 'true' }, ...[0, 1, 2, 3].map(level =>
      el('span', { class: competency.current_level != null && level <= competency.current_level ? 'is-filled' : '' }, level)))));
  return el('div', { class: 'cm-stack' }, el('h2', {}, 'Моя карта развития'),
    mine.length ? levels : empty('Активной карты подразделения пока нет. После утверждения здесь появятся компетенции и целевые уровни.'),
    await renderTesting({ embedded: true }));
}

function profileCard(profile, { responsible, manager, active, catalog, refresh }) {
  const box = card(profile.name, el('div', { class: 'cm-actions' }, badge(profile.status),
    el('span', { class: 'cm-muted' }, `Версия ${profile.version}${profile.is_active ? ' · Активная карта' : ''}`)),
    profile.review_note ? notice(`Комментарий руководителя: ${profile.review_note}`) : null,
    profile.competencies.length ? el('ul', { class: 'cm-list' }, ...profile.competencies.map(c =>
      el('li', {}, el('strong', {}, c.name), ` — целевой уровень ${c.target_level}`))) : empty('В карте ещё нет компетенций.'));
  if (responsible && ['draft', 'returned'].includes(profile.status)) {
    const competency = select(catalog.competencies, 'Выберите компетенцию из каталога');
    const target = select([0, 1, 2, 3].map(n => ({ id: n, name: `Уровень ${n}` })));
    target.value = '1';
    competency.addEventListener('change', () => {
      const existing = profile.competencies.find(c => c.competency_id === competency.value);
      if (existing) target.value = String(existing.target_level);
    });
    box.append(actionForm('Сохранить компетенцию', [field('Компетенция', competency), field('Целевой уровень', target)],
      () => request('PUT', `/api/competencies/profiles/${profile.id}/competencies`,
        { competency_id: competency.value, target_level: Number(target.value) }), refresh),
    actionForm('На утверждение', [], () => request('POST', `/api/competencies/profiles/${profile.id}/submit`, {}), refresh));
  }
  if (manager && profile.status === 'pending_approval') {
    box.append(actionForm('Утвердить карту', [], () => request('POST', `/api/competencies/profiles/${profile.id}/review`,
      { decision: 'approve', expected_active_id: active.id, expected_active_version: active.version }), refresh));
    const note = el('textarea', { rows: 2, required: '', maxlength: 2000 });
    box.append(actionForm('Вернуть на доработку', [field('Причина возврата', note)], async () => {
      if (!note.value.trim()) throw new Error('Укажите причину возврата.');
      await request('POST', `/api/competencies/profiles/${profile.id}/review`, { decision: 'return', note: note.value.trim() });
    }, refresh));
  }
  return box;
}

function summaryTable(rows) {
  if (!rows.length) return empty('Нет активной карты или сотрудников подразделения.');
  return el('div', { class: 'cm-table-wrap' }, el('table', {},
    el('thead', {}, el('tr', {}, ...['Сотрудник', 'Компетенция', 'Текущий уровень', 'Цель'].map(text => el('th', { scope: 'col' }, text)))),
    el('tbody', {}, ...rows.map(row => el('tr', {},
      el('td', {}, row.display_name || 'Сотрудник'), el('td', {}, row.competency_name || 'Компетенция'),
      el('td', {}, row.current_level == null ? 'Не оценено' : row.current_level), el('td', {}, row.target_level))))));
}

// Profile projections contain identity/name/target, not catalog codes. Join by
// identity so import choices use current codes, without exposing other maps.
export function activeMapCompetencies(mapped, catalog) {
  return mapped.flatMap(item => {
    const current = catalog.competencies.find(c => c.id === item.competency_id &&
      (!c.category_id || catalog.categories.some(category => category.id === c.category_id)));
    return current ? [{ ...item, code: current.code, name: current.name }] : [];
  });
}

const mapStatuses = {
  draft: 'Черновик', pending_approval: 'На утверждении', returned: 'Возвращена',
  archived: 'В архиве', approved: 'Утверждена · не используется'
};
const isMapEditable = profile => profile && !profile.is_active && ['draft', 'returned'].includes(profile.status);
const isMapArchived = profile => profile && !profile.is_active && profile.status === 'archived';
const mapState = profile => profile.is_active ? 'Используется сейчас' :
  Object.hasOwn(mapStatuses, profile.status) ? mapStatuses[profile.status] : 'Неизвестный статус';
const ordinaryClick = event => !event.defaultPrevented && !event.metaKey && !event.ctrlKey &&
  !event.shiftKey && !event.altKey && !event.button;
const mapFacts = profile => `Версия ${profile.version} · Компетенции: ${profile.competencies.length}`;
const mapReview = profile => profile.status === 'returned' && profile.review_note
  ? el('p', { class: 'kk-maps-review' }, `Комментарий руководителя: ${profile.review_note}`) : null;
const mapField = (title, control) => el('div', { class: 'field' },
  el('label', { for: control.getAttribute('id') }, title), control);

function responsibleMaps(department, catalog, initialProfiles, isCurrent) {
  const profilesUrl = `/api/competencies/departments/${department.id}/profiles`;
  const root = el('section', { class: 'kk-maps-workbench', 'aria-label': 'Карты подразделения' });
  const alive = responsibleLifecycle(root);
  const guardMessage = notice(), status = el('div', { class: 'kk-maps-feedback', role: 'status', 'aria-live': 'polite' });
  const registry = el('div', { class: 'kk-maps-registry' });
  const detail = el('div', { class: 'kk-maps-detail' });
  const layout = el('div', { class: 'kk-maps-layout' }, registry, detail);
  const activeCategories = new Set(catalog.categories.map(c => c.id));
  const currentCatalog = new Map(catalog.competencies.filter(c => !c.category_id || activeCategories.has(c.category_id))
    .map(c => [c.id, c]));
  const params = responsibleParams();
  let selected = params.get('map_profile'), archiveOpen = params.get('map_archive') === '1';
  let profiles = initialProfiles, view, busy = false, revision = 0, confirmation, refreshNeeded;
  // A newly created version 1 may not make the server's top 100. Keep only
  // acknowledged writes as local fallback, never an unconfirmed mutation.
  const acknowledged = new Map();
  const blockedMessages = new Set();
  const capped = () => profiles.length === 100;
  const loaded = () => profiles.concat([...acknowledged.values()].filter(p => !profiles.some(row => row.id === p.id)));
  const chosen = () => profiles.find(p => p.id === selected) || acknowledged.get(selected);
  let route = location.hash;
  const active = () => alive() && isCurrent() && location.hash === route;
  root.isControllerActive = active;
  const dispose = root.disposeController;
  root.disposeController = () => { dispose(); confirmation = null; blockedMessages.clear(); revision++; };
  root.hasUnsavedChanges = () => Boolean(view?.dirty?.());
  root.hasPendingMutation = () => busy;
  root.getChangeStamp = () => revision;

  function invalidateConfirmation() {
    revision++;
    confirmation?.replaceChildren();
    confirmation = null;
  }
  function guardChange(message, action, origin) {
    if (!active()) return false;
    if (busy) {
      blockedMessages.add(message);
      return guardResponsibleChange(root, message, () => false);
    }
    invalidateConfirmation();
    const stamp = revision;
    const current = () => active() && stamp === revision && !busy;
    // The shared guard can re-enter with a newer stamp. A detached or superseded
    // confirmation must neither perform its old action nor replace a newer prompt.
    return guardResponsibleChange(root, { replaceChildren(...children) {
      if (!current()) return;
      message.replaceChildren(...children);
      if (children.length > 1) {
        confirmation = message;
        children[1].focus?.();
      } else if (children.length === 1 && confirmation === message) {
        revision++;
        (origin?.isConnected === false ? (rows.get(selected) || archiveButton) : origin)?.focus?.();
      }
    } }, () => {
      if (!current()) return false;
      invalidateConfirmation();
      return action();
    });
  }
  root.guardMapsChange = guardChange;
  function syncLocation() {
    responsibleLocation({ map_profile: selected, map_archive: archiveOpen ? '1' : null });
    route = location.hash;
  }
  const mapHref = id => responsibleHref({ map_profile: id, map_archive: archiveOpen ? '1' : null });
  function mapLink(id, label, className, ...children) {
    const link = el('a', { class: className, href: mapHref(id),
      'aria-current': id !== null && id === selected ? 'page' : null,
      'aria-disabled': busy ? 'true' : null,
      onclick: event => {
        if (!ordinaryClick(event)) return;
        event.preventDefault();
        const currentLink = id === 'new' ? newLink : id === null ? view?.back : rows.get(id);
        if (!active() || id === selected || currentLink !== link) return;
        return guardChange(guardMessage, () => choose(id), link);
      } }, label, ...children);
    return link;
  }
  const newLink = mapLink('new', 'Новый пустой проект', 'btn kk-maps-create');
  const rows = new Map();
  let archiveButton;
  function drawRegistry() {
    rows.clear();
    const records = loaded();
    const row = profile => {
      const link = mapLink(profile.id, el('strong', {}, profile.name), 'kk-maps-row',
        el('span', { class: 'kk-maps-state' }, mapState(profile)),
        el('span', { class: 'kk-maps-meta' }, mapFacts(profile)), mapReview(profile));
      rows.set(profile.id, link);
      return el('li', { class: 'kk-maps-entry' }, link);
    };
    const list = entries => el('ul', { class: 'kk-maps-list' }, ...entries.map(row));
    const project = p => ['draft', 'pending_approval', 'returned'].includes(p.status);
    const current = records.filter(p => p.is_active);
    const projects = records.filter(p => !p.is_active && project(p));
    const archive = records.filter(isMapArchived);
    const other = records.filter(p => !p.is_active && !project(p) && !isMapArchived(p));
    const toggle = el('button', { class: 'btn secondary kk-maps-archive-toggle', type: 'button',
      'aria-expanded': String(archiveOpen), 'aria-controls': 'kk-maps-archive',
      onclick: () => {
        if (!active() || busy || toggle !== archiveButton) return;
        archiveOpen = !archiveOpen;
        syncLocation();
        drawRegistry();
        syncLinks();
        archiveButton.focus?.();
      } }, `Архив (${archive.length})`);
    archiveButton = toggle;
    registry.replaceChildren(
      el('section', { class: 'kk-maps-group' }, el('h3', {}, 'Действующая карта'),
        current.length ? list(current) : empty(capped()
          ? 'В загруженных записях действующая карта не видна.'
          : 'У подразделения пока нет действующей карты.')),
      el('section', { class: 'kk-maps-group' }, el('h3', {}, 'Рабочие проекты'),
        projects.length ? list(projects) : empty('В списке нет рабочих проектов.')),
      ...(other.length ? [el('section', { class: 'kk-maps-group' }, el('h3', {}, 'Прочие карты'), list(other))] : []),
      el('section', { class: 'kk-maps-group' }, archiveButton,
        el('div', { id: 'kk-maps-archive', hidden: archiveOpen ? null : '' },
          archive.length && archiveOpen ? list(archive) : empty('В списке нет архивных карт.'))),
      ...(capped() ? [el('p', { class: 'kk-maps-meta' },
        'Сервер показывает до 100 карт в порядке убывания версии. Версии считаются отдельно для каждого названия.')] : []));
    archiveButton.disabled = busy;
  }

  function syncLinks() {
    newLink.setAttribute('href', mapHref('new'));
    newLink.setAttribute('aria-current', selected === 'new' ? 'page' : 'false');
    view.back?.setAttribute('href', mapHref(null));
  }
  function choose(id) {
    const previous = selected;
    selected = id;
    if (isMapArchived(chosen()) || (id === null && isMapArchived(loaded().find(p => p.id === previous)))) archiveOpen = true;
    syncLocation();
    if (!refreshNeeded) feedback('');
    drawRegistry();
    drawDetail();
    (id === null ? (rows.get(previous) || newLink) : view.heading).focus?.();
  }

  function drawDetail() {
    const profile = chosen();
    const mode = selected === 'new' ? 'create' : isMapEditable(profile) ? 'edit' : profile ? 'read' : 'empty';
    detail.hidden = selected === null;
    layout.className = `kk-maps-layout${selected === null ? '' : ' kk-maps-selected'}`;
    if (view?.id !== selected || view?.mode !== mode) {
      const heading = el('h3', { class: 'kk-maps-title', tabindex: '-1' },
        mode === 'create' ? 'Новый пустой проект' : profile?.name || 'Карта не найдена в списке');
      const summary = el('div', { class: 'kk-maps-summary' });
      const target = { id: selected, mode, heading, summary, back: mapLink(null, 'К списку карт', 'kk-maps-back') };
      view = target;
      const body = mode === 'create' ? createEditor(target) : mode === 'edit' ? mapEditor(target) : null;
      detail.replaceChildren(...(selected === null ? [] : [el('section', { class: 'cm-card kk-maps-panel' },
        target.back, heading, summary, body)]));
    }
    syncLinks();
    view.update?.();
    if (selected === null || mode === 'create') return;
    if (!profile) {
      view.summary.replaceChildren(empty('Эта карта не видна в загруженных записях. Выберите карту из списка.'));
      return;
    }
    view.heading.textContent = profile.name;
    view.summary.replaceChildren(
      el('p', { class: 'kk-maps-state' }, mapState(profile)),
      el('p', { class: 'kk-maps-meta' }, mapFacts(profile)), ...[mapReview(profile)].filter(Boolean),
      ...(mode === 'read' ? [el('p', { class: 'kk-maps-meta' }, 'Только чтение')] : []),
      el('h4', {}, 'Сохранённый состав'),
      profile.competencies.length ? el('ul', { class: 'kk-maps-list kk-maps-composition' },
        ...profile.competencies.map(c => el('li', { class: 'kk-maps-entry' },
          el('strong', {}, c.name), el('span', { class: 'kk-maps-meta' }, `Целевой уровень ${c.target_level}`)))) :
        empty('В карте пока нет компетенций.'));
  }

  const liveView = target => active() && !busy && target === view;
  function createEditor(target) {
    const name = el('input', { id: 'kk-maps-name', name: 'map_name', required: '', maxlength: 200, autocomplete: 'off' });
    const create = el('button', { type: 'submit', class: 'btn' }, 'Создать проект');
    const panel = el('form', { class: 'cm-form', onsubmit: event => {
      event.preventDefault();
      const value = name.value.trim();
      if (!liveView(target) || refreshNeeded?.conflict) return;
      if (!value) name.setCustomValidity?.('Введите название карты.');
      if (!panel.reportValidity() || !value) return;
      return mutate(target, 'POST', profilesUrl, { name: value }, 'Проект создан.', result => {
        acknowledge({ id: result.id, name: value, version: result.version, status: 'draft',
          is_active: false, competencies: [] });
        choose(result.id);
      });
    } }, el('p', { class: 'kk-maps-meta' }, 'Компетенции из других карт не копируются. Добавьте их после создания.'),
    mapField('Название карты', name), el('div', { class: 'cm-actions' }, create));
    target.dirty = () => Boolean(name.value.trim());
    target.update = () => { name.disabled = busy; create.disabled = busy || Boolean(refreshNeeded?.conflict); };
    name.addEventListener('input', () => {
      if (!liveView(target)) return;
      name.setCustomValidity?.('');
      invalidateConfirmation();
    });
    return panel;
  }
  function mapEditor(target) {
    const search = el('input', { id: 'kk-maps-search', type: 'search', name: 'map_catalog_search', autocomplete: 'off', spellcheck: 'false' });
    const matches = el('p', { class: 'kk-maps-meta', 'aria-live': 'polite' });
    const competency = el('select', { id: 'kk-maps-competency', name: 'competency_id', required: '' });
    const level = el('select', { id: 'kk-maps-level', name: 'target_level' }, ...[0, 1, 2, 3].map(n =>
      el('option', { value: n }, `Уровень ${n}`)));
    const save = el('button', { type: 'submit', class: 'btn' }, 'Сохранить компетенцию');
    const send = el('button', { type: 'button', class: 'btn secondary' }, 'Отправить на утверждение');
    const readiness = el('p', { class: 'kk-maps-meta', 'aria-live': 'polite' });
    const editGuard = notice();
    let picked = '', goal = '1';
    const existing = () => chosen()?.competencies.find(c => c.competency_id === picked);
    target.dirty = () => Boolean(picked) && String(existing()?.target_level) !== goal;
    target.syncStored = () => {
      if (picked && existing()) goal = level.value = String(existing().target_level);
    };
    const editable = () => liveView(target) && !refreshNeeded?.conflict && isMapEditable(chosen());
    const options = () => {
      const query = search.value.trim().toLocaleLowerCase('ru');
      const results = [...currentCatalog.values()].filter(c =>
        [c.name, c.code || ''].some(text => text.toLocaleLowerCase('ru').includes(query)));
      const visible = results.slice(0, 50);
      const pinned = picked && !visible.some(c => c.id === picked) ? currentCatalog.get(picked) : null;
      competency.replaceChildren(el('option', { value: '' }, 'Выберите из каталога…'),
        ...[...(pinned ? [pinned] : []), ...visible].map(c => el('option', { value: c.id },
          [c.name, c.code].filter(Boolean).join(' · '))));
      competency.value = picked;
      matches.textContent = results.length > visible.length ? `Показано ${visible.length} из ${results.length}. Уточните поиск.` :
        results.length ? `Найдено: ${results.length}` : 'Подходящих компетенций в каталоге нет.';
      if (pinned) matches.textContent += ' Выбранная компетенция оставлена в списке.';
    };
    target.update = () => {
      const dirty = target.dirty(), stored = Boolean(chosen()?.competencies.length);
      search.disabled = competency.disabled = busy;
      level.disabled = busy || !picked;
      save.disabled = busy || Boolean(refreshNeeded?.conflict) || !dirty;
      send.disabled = busy || Boolean(refreshNeeded?.conflict) || dirty || !stored;
      readiness.textContent = dirty ? 'Сохраните правки перед отправкой.' : stored
        ? 'После отправки карта будет доступна только для чтения.'
        : 'Для отправки сохраните хотя бы одну компетенцию.';
    };
    const changed = () => { invalidateConfirmation(); target.update(); };
    search.addEventListener('input', () => { if (liveView(target)) options(); });
    search.addEventListener('keydown', event => {
      if (event.key === 'Enter' && !event.isComposing) event.preventDefault();
    });
    competency.addEventListener('change', () => {
      if (!liveView(target) || competency.value === picked) return;
      const next = competency.value;
      // The browser selects the option before dispatching change. Keep the
      // control aligned with the actual edit until the user accepts the switch.
      competency.value = picked;
      if (next && !currentCatalog.has(next)) return;
      return guardChange(editGuard, () => {
        if (!liveView(target)) return;
        picked = next;
        goal = level.value = String(existing()?.target_level ?? 1);
        options();
        target.update();
        competency.focus?.();
      }, competency);
    });
    level.addEventListener('change', () => {
      if (!liveView(target) || !picked || !['0', '1', '2', '3'].includes(level.value) || goal === level.value) return;
      goal = level.value;
      changed();
    });
    send.addEventListener('click', () => {
      const profile = chosen();
      if (!editable() || target.dirty() || !profile.competencies.length) return;
      return mutate(target, 'POST', `/api/competencies/profiles/${profile.id}/submit`, {}, 'Карта отправлена на утверждение.', () => {
        acknowledge({ ...profile, status: 'pending_approval', review_note: null });
        drawRegistry();
        drawDetail();
        view.heading.focus?.();
      });
    });
    options();
    level.value = goal;
    target.focusAfterSave = competency;
    const form = el('form', { class: 'cm-form', onsubmit: event => {
      event.preventDefault();
      if (!editable() || !target.dirty() || !form.reportValidity()) return;
      const profile = chosen(), item = currentCatalog.get(picked);
      const targetLevel = Number(goal);
      return mutate(target, 'PUT', `/api/competencies/profiles/${profile.id}/competencies`,
        { competency_id: item.id, target_level: targetLevel }, 'Компетенция сохранена.', () => {
          const composition = profile.competencies.filter(c => c.competency_id !== item.id);
          composition.push({ competency_id: item.id, name: item.name, target_level: targetLevel });
          composition.sort((a, b) => a.name.localeCompare(b.name, 'ru'));
          acknowledge({ ...profile, competencies: composition });
          drawRegistry();
          drawDetail();
        });
    } }, el('h4', {}, 'Добавить компетенцию или изменить цель'),
    el('div', { class: 'kk-maps-fields' }, mapField('Поиск по названию или коду', search), matches,
      mapField('Компетенция из каталога', competency), mapField('Целевой уровень', level)),
    editGuard, el('div', { class: 'cm-actions' }, save, send), readiness);
    return form;
  }

  function acknowledge(profile) {
    profiles = profiles.map(p => p.id === profile.id ? profile : p);
    acknowledged.set(profile.id, profile);
  }
  function setBusy(value) {
    busy = value;
    for (const link of [newLink, view.back, ...rows.values()]) link.setAttribute('aria-disabled', String(value));
    archiveButton.disabled = value;
    view.update?.();
    if (!value) {
      for (const message of blockedMessages) message.replaceChildren();
      blockedMessages.clear();
    }
  }
  function feedback(text, error = false) {
    status.className = `kk-maps-feedback${error ? ' kk-maps-error' : ''}`;
    status.replaceChildren(...(text ? [text] : []), ...(refreshNeeded ? [el('button', { type: 'button', class: 'btn secondary',
      onclick: async event => {
        if (!active() || busy || !refreshNeeded || event.currentTarget !== status.querySelector('button')) return;
        const retry = refreshNeeded;
        invalidateConfirmation();
        setBusy(true);
        status.replaceChildren('Обновление списка…');
        try { await reloadList(retry); } finally {
          if (active()) {
            setBusy(false);
            (status.querySelector('button') || (selected === null ? newLink : view.heading)).focus?.();
          }
        }
      } }, 'Обновить список')] : []));
  }
  async function reloadList(retry) {
    const { success, conflictedId } = retry;
    let next;
    try { next = await request('GET', profilesUrl); } catch {
      if (!active()) return;
      refreshNeeded = retry;
      feedback(success ? `${success} Сохранено, список не обновился. Обновите только список.` :
        'Не удалось обновить список. Повторите загрузку перед сохранением.', true);
      return;
    }
    if (!active()) return;
    const dirty = root.hasUnsavedChanges();
    profiles = next;
    for (const id of acknowledged.keys()) {
      if (!capped() || id === conflictedId || profiles.some(p => p.id === id)) acknowledged.delete(id);
    }
    refreshNeeded = null;
    if (!dirty) view.syncStored?.();
    if (isMapArchived(chosen()) && !archiveOpen) {
      archiveOpen = true;
      syncLocation();
    }
    drawRegistry();
    drawDetail();
    feedback(success || 'Список обновлён. Проверьте данные перед повторным действием.');
  }
  async function mutate(target, method, url, body, success, apply) {
    if (!liveView(target) || refreshNeeded?.conflict) return;
    invalidateConfirmation();
    setBusy(true);
    const previousRetry = refreshNeeded;
    refreshNeeded = null;
    feedback('Сохранение…');
    try {
      let result;
      try { result = await request(method, url, body); } catch (error) {
        if (!active()) return;
        const conflict = error.status === 409 || error.status === 428 || error.message === 'Profile is not editable';
        refreshNeeded = conflict ? { conflict, conflictedId: target.id } : previousRetry;
        feedback(conflict ? 'Данные изменились. Обновите список и проверьте данные перед повторным действием.' :
          errorText(error), true);
        return;
      }
      if (!active()) return;
      apply(result);
      if (!active()) return;
      feedback(`${success} Обновление списка…`);
      await reloadList({ success });
    } finally {
      if (active()) {
        setBusy(false);
        if (target === view && document.activeElement === document.body) {
          (target.focusAfterSave || view.heading).focus?.();
        }
      }
    }
  }

  root.append(el('header', { class: 'kk-maps-header' }, el('div', {}, el('h2', {}, 'Карты'),
    el('p', { class: 'kk-maps-meta' }, department.name)), newLink), guardMessage, status, layout);
  if (isMapArchived(chosen())) archiveOpen = true;
  drawRegistry();
  drawDetail();
  return root;
}

async function departmentArea(kind, refresh, area = 'all', isCurrent = () => true) {
  const mapsRoute = kind === 'responsible' && area === 'maps' ? location.hash : null;
  const stillLoading = () => isCurrent() && (mapsRoute === null || location.hash === mapsRoute);
  const departments = await request('GET', '/api/competencies/departments');
  if (!stillLoading()) return empty('Загрузка отменена.');
  const manager = kind === 'manager';
  const available = departments.filter(d => manager ? d.manager_id === state.user.id : d.responsible);
  if (!available.length) return empty(manager ? 'Вы пока не назначены руководителем подразделения.' : 'Вы пока не назначены ответственным за карту компетенций подразделения.');
  const catalog = manager ? null : await request('GET', '/api/competencies/catalog');
  if (!stillLoading()) return empty('Загрузка отменена.');
  if (!manager && area === 'maps') {
    // The assignment API ties a responsible user to their own department.
    if (available.length !== 1) return notice('Не удалось однозначно определить подразделение для карт. Обратитесь к администратору.', true);
    const department = available[0];
    const profiles = await request('GET', `/api/competencies/departments/${department.id}/profiles`);
    if (!stillLoading()) return empty('Загрузка отменена.');
    return responsibleMaps(department, catalog, profiles, isCurrent);
  }
  if (!manager && area === 'tests') {
    // Testing endpoints use users.department_id, not an arbitrary department
    // selector. Never union maps or duplicate editors across visible departments.
    if (available.length !== 1) return notice('Не удалось однозначно определить подразделение для тестов. Обратитесь к администратору.', true);
    const department = available[0];
    const profiles = await request('GET', `/api/competencies/departments/${department.id}/profiles`);
    if (!isCurrent()) return empty('Загрузка отменена.');
    const testing = await renderResponsibleTesting(
      activeMapCompetencies(profiles.find(p => p.is_active)?.competencies || [], catalog), refresh, { area, isCurrent });
    if (!isCurrent()) { testing.disposeController?.(); return empty('Загрузка отменена.'); }
    const section = el('section', { class: 'cm-stack' }, el('div', { class: 'section-heading' },
      el('h2', {}, department.name), el('span', { class: 'status-badge' }, 'Ответственный за КК')), testing);
    responsibleLifecycle(section);
    const dispose = section.disposeController;
    section.disposeController = () => { dispose(); testing.disposeController?.(); };
    section.hasUnsavedChanges = () => Boolean(testing.hasUnsavedChanges?.());
    section.hasPendingMutation = () => Boolean(testing.hasPendingMutation?.());
    section.getChangeStamp = () => testing.getChangeStamp?.();
    return section;
  }
  const root = el('div', { class: 'cm-stack' });
  const editors = [];
  for (const department of available) {
    const profiles = await request('GET', `/api/competencies/departments/${department.id}/profiles`);
    const active = manager ? await request('GET', `/api/competencies/departments/${department.id}/active`) : null;
    const section = el('section', { class: 'cm-stack' }, el('div', { class: 'section-heading' },
      el('h2', {}, department.name), el('span', { class: 'status-badge' }, manager ? 'Руководитель' : 'Ответственный за КК')));
    if (!manager && area === 'all') {
      const name = input();
      section.append(card('Новый проект карты', actionForm('Создать проект', [field('Название карты', name)],
        () => request('POST', `/api/competencies/departments/${department.id}/profiles`, { name: name.value.trim() }), refresh)));
    }
    if (manager || area === 'all') section.append(el('h3', {}, manager ? 'Карты и согласование' : 'Проекты карт'),
      profiles.length ? el('div', { class: 'evaluation-grid' }, ...profiles.map(profile => profileCard(profile,
        { responsible: !manager, manager, active, catalog, refresh }))) : empty('Карты пока не созданы.'));
    if (manager) {
      const rows = await request('GET', `/api/competencies/departments/${department.id}/summary`);
      section.append(card('Сводка подразделения', summaryTable(rows)));
    }
    // A failed test API must not hide maps or the department summary.
    try {
      const testing = manager ? await renderManagerTesting(department, refresh) :
        await renderResponsibleTesting(activeMapCompetencies(profiles.find(p => p.is_active)?.competencies || [], catalog), refresh, { area });
      if (!manager) editors.push(testing);
      section.append(testing);
    } catch (error) { section.append(notice(errorText(error), true)); }
    root.append(section);
  }
  root.hasUnsavedChanges = () => editors.some(editor => editor.hasUnsavedChanges?.());
  root.hasPendingMutation = () => pendingResponsibleChildren(root);
  root.getChangeStamp = () => `0:${editors.map(editor => editor.getChangeStamp?.() || '').join('|')}`;
  return root;
}

async function responsibleArea(refresh, isCurrent = () => true) {
  const root = el('section', { class: 'kk-workbench cm-stack', 'aria-label': 'Рабочее место ответственного' });
  const alive = responsibleLifecycle(root);
  const active = () => alive() && isCurrent();
  root.isControllerActive = active;
  const nav = el('nav', { class: 'kk-subnav', 'aria-label': 'Разделы ответственного за КК' });
  const message = notice(), panel = el('div', { class: 'kk-area' });
  const areas = [{ key: 'questions', label: 'Вопросы' }, { key: 'tests', label: 'Тесты' }, { key: 'maps', label: 'Карты' }];
  let area = areas.some(a => a.key === responsibleParams().get('area')) ? responsibleParams().get('area') : 'questions';
  let mounted = null, loading = false, generation = 0;
  const dispose = root.disposeController;
  root.disposeController = () => { dispose(); generation++; mounted?.disposeController?.(); };
  root.hasUnsavedChanges = () => loading || Boolean(mounted?.hasUnsavedChanges?.());
  root.hasPendingMutation = () => Boolean(mounted?.hasPendingMutation?.());
  root.getChangeStamp = () => mounted?.getChangeStamp?.() ?? mounted;
  Object.defineProperty(root, 'guardCurrentMaps', { get: () => mounted?.guardMapsChange });
  const blocked = () => {
    if (!root.hasPendingMutation()) return false;
    message.replaceChildren('Дождитесь завершения текущего запроса. Переход пока недоступен.');
    return true;
  };
  const load = async next => {
    if (!active() || loading || blocked()) return;
    message.replaceChildren();
    loading = true;
    const ticket = ++generation;
    mounted?.disposeController?.();
    mounted = null;
    area = next;
    responsibleLocation({ area });
    links.forEach((link, index) => link.setAttribute('aria-current', areas[index].key === area ? 'page' : 'false'));
    panel.replaceChildren(notice('Загрузка раздела…'));
    panel.setAttribute('aria-busy', 'true');
    try {
      const nextPanel = await departmentArea('responsible', refresh, area, () => active() && ticket === generation);
      if (!active() || ticket !== generation) { nextPanel.disposeController?.(); return; }
      mounted = nextPanel;
      panel.replaceChildren(nextPanel);
    } catch (error) {
      if (!active() || ticket !== generation) return;
      mounted = null;
      const retry = el('button', { type: 'button', class: 'btn secondary', onclick: () => {
        if (!active() || ticket !== generation || !Array.from(panel.children).includes(retry) ||
            root.hasUnsavedChanges() || root.hasPendingMutation()) return;
        return load(next);
      } }, 'Повторить загрузку');
      panel.replaceChildren(notice(errorText(error), true), retry);
    } finally { if (ticket === generation) { loading = false; if (active()) panel.setAttribute('aria-busy', 'false'); } }
  };
  const links = areas.map(item => el('a', { class: 'cm-tab', href: responsibleHref({ area: item.key }),
    onclick: async event => {
      if ((area === 'maps' || item.key === 'maps') && !ordinaryClick(event)) return;
      event.preventDefault();
      if (!active() || loading || item.key === area || (!root.guardCurrentMaps && blocked())) return;
      return root.guardCurrentMaps
        ? root.guardCurrentMaps(message, () => load(item.key), event.currentTarget)
        : guardResponsibleChange(root, message, () => load(item.key));
    } }, item.label));
  nav.append(...links);
  root.append(nav, message, panel);
  await load(area);
  return root;
}

async function adminArea(refresh) {
  const [catalog, users, departments] = await Promise.all([
    request('GET', '/api/competencies/catalog'), request('GET', '/api/admin/users'), request('GET', '/api/admin/departments')
  ]);
  const categoryCode = input(50), categoryName = input();
  const category = select(catalog.categories, 'Выберите категорию');
  const code = input(80), name = input(255);
  const departmentCode = input(50), departmentName = input();
  const root = el('div', { class: 'cm-stack' }, card('Подразделения и назначения',
    el('p', { class: 'cm-muted' }, 'Для назначения сотрудник должен состоять в отделе и иметь соответствующую роль. Пользователи и роли настраиваются в панели управления.'),
    el('a', { class: 'btn secondary', href: '#/admin' }, 'Открыть управление пользователями')),
    el('div', { class: 'manager-grid' },
      card('Новая категория', actionForm('Создать категорию', [field('Код (латиница, цифры, _ или -)', categoryCode), field('Название', categoryName)],
        () => request('POST', '/api/competencies/categories', { code: categoryCode.value.trim(), name: categoryName.value.trim() }), refresh)),
      card('Новая компетенция', actionForm('Создать компетенцию', [field('Категория', category), field('Код (латиница, цифры, _ или -)', code), field('Название', name)],
        () => request('POST', '/api/competencies/catalog', { category_id: category.value, code: code.value.trim(), name: name.value.trim() }), refresh))));
  root.append(card('Новый отдел', actionForm('Создать отдел', [field('Код отдела (латиница, цифры, _ или -)', departmentCode), field('Название отдела', departmentName)],
    () => request('POST', '/api/competencies/departments', { code: departmentCode.value.trim(), name: departmentName.value.trim() }), refresh)));
  const appointments = el('div', { class: 'evaluation-grid' });
  const personName = user => user.full_name ? `${user.full_name}${user.login ? ' · ' + user.login : ''}` : user.login || 'Сотрудник';
  for (const department of departments.filter(d => d.is_active)) {
    const eligible = role => users.filter(u => u.status === 'active' && u.department_id === department.id && u.roles.includes(role));
    const manager = el('select', {}, el('option', { value: '' }, 'Без руководителя'),
      ...eligible('manager').map(u => el('option', { value: u.id }, personName(u))));
    manager.value = department.manager_id || '';
    const responsible = select(eligible('kk_responsible').map(u => ({ id: u.id, name: personName(u) })), 'Выберите ответственного');
    const appointed = (department.responsible_ids || []).map(id => users.find(u => u.id === id)).filter(Boolean);
    appointments.append(card(department.name,
      actionForm('Сохранить руководителя', [field('Руководитель', manager)],
        () => request('PUT', `/api/competencies/departments/${department.id}/manager`, { manager_id: manager.value || null }), refresh),
      actionForm('Назначить ответственного', [field('Ответственный за КК', responsible)],
        () => request('POST', `/api/competencies/departments/${department.id}/responsibles`, { user_id: responsible.value }), refresh),
      el('p', { class: 'cm-muted' }, `Назначены ответственные: ${appointed.length ? appointed.map(personName).join(', ') : 'нет'}`)));
  }
  root.append(appointments);
  root.append(el('h2', {}, 'Каталог компетенций'));
  if (!catalog.categories.length) root.append(empty('Добавьте первую категорию.'));
  const groups = el('div', { class: 'evaluation-grid' });
  for (const group of catalog.categories) {
    const competencies = catalog.competencies.filter(c => c.category_id === group.id);
    groups.append(card(group.name, competencies.length ? el('ul', { class: 'cm-list' }, ...competencies.map(c => el('li', {}, c.name))) : empty('Компетенций пока нет.')));
  }
  root.append(groups);
  return root;
}

export async function renderCompetencies() {
  const root = el('div', { class: 'competency-module' }, el('header', { class: 'cm-hero' },
    el('span', { class: 'eyebrow' }, 'Развитие команды'), el('h1', {}, 'Карта компетенций'),
    el('p', {}, 'Навыки, цели и тестирование — в одном рабочем пространстве.')));
  const active = responsibleLifecycle(root);
  const roles = state.user.roles || [];
  const tabs = [{ key: 'employee', title: 'Мои компетенции', render: employeeArea }];
  if (roles.includes('manager')) tabs.push({ key: 'manager', title: 'Руководитель', render: refresh => departmentArea('manager', refresh) });
  if (roles.includes('kk_responsible')) tabs.push({ key: 'responsible', title: 'Ответственный за КК', render: responsibleArea });
  if (roles.includes('admin')) tabs.push({ key: 'admin', title: 'Каталог и назначения', render: adminArea });
  const tabbar = el('div', { class: 'cm-tabs', role: 'tablist', 'aria-label': 'Рабочие области' });
  const content = el('div', { role: 'tabpanel', id: 'competency-panel' });
  const discardNotice = notice();
  let generation = 0;
  let current = tabs.find(t => t.key === new URLSearchParams(location.hash.split('?')[1] || '').get('tab')) || tabs[0];
  let mounted = null;
  root.getChangeStamp = () => mounted?.getChangeStamp?.() ?? mounted;
  const load = async (message = '', discard = false) => {
    if (!active()) return false;
    if (mounted?.hasPendingMutation?.()) {
      discardNotice.replaceChildren('Дождитесь завершения текущего запроса. Переход пока недоступен.');
      return false;
    }
    if (!discard) return mounted?.guardCurrentMaps
      ? mounted.guardCurrentMaps(discardNotice, () => load(message, true))
      : guardResponsibleChange(root, discardNotice, () => load(message, true));
    discardNotice.replaceChildren();
    const ticket = ++generation;
    mounted?.disposeController?.();
    mounted = null;
    content.replaceChildren(notice('Загрузка…'));
    try {
      const area = await current.render(load, () => active() && ticket === generation);
      if (active() && ticket === generation) { mounted = area; content.replaceChildren(notice(message), area); }
      else area.disposeController?.();
    } catch (error) {
      if (active() && ticket === generation) content.replaceChildren(notice(errorText(error), true),
        el('button', { class: 'btn secondary', onclick: () => load() }, 'Повторить загрузку'));
    }
  };
  const buttons = tabs.map(tab => el('button', { class: 'cm-tab', type: 'button', role: 'tab',
     id: `competency-tab-${tab.key}`, 'aria-controls': 'competency-panel', onclick: async event => {
        if (!active() || tab === current) return;
        const switchTab = async () => {
          if (!active() || root.hasPendingMutation()) return false;
         current = tab;
         const params = new URLSearchParams(location.hash.split('?')[1] || '');
         params.set('tab', tab.key);
         history.replaceState(null, '', `#/competencies?${params}`);
         updateTabs();
         await load('', true);
       };
         return mounted?.guardCurrentMaps
           ? mounted.guardCurrentMaps(discardNotice, switchTab, event.currentTarget)
           : guardResponsibleChange(root, discardNotice, switchTab);
    } }, tab.title));
  function updateTabs() {
    buttons.forEach((button, index) => button.setAttribute('aria-selected', String(tabs[index] === current)));
    content.setAttribute('aria-labelledby', `competency-tab-${current.key}`);
  }
  updateTabs();
  tabbar.append(...buttons);
  root.append(tabbar, discardNotice, content);
  root.hasUnsavedChanges = () => Boolean(mounted?.hasUnsavedChanges?.());
  root.hasPendingMutation = () => Boolean(mounted?.hasPendingMutation?.());
  guardResponsibleUnload(root);
  await load();
  return root;
}
