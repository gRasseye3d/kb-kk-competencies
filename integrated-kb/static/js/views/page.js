import { state, el, api, navigate } from '../app.js';

export async function renderPage(id) {
  const page = await api('GET', `/api/pages/${id}`);
  
  if (!page || page.error) {
    return el('div', { class: 'card', style: 'text-align: center; padding: 60px 20px;' },
      el('div', { style: 'font-size: 48px; margin-bottom: 16px;' }, '🔍'),
      el('h1', { style: 'margin-bottom: 12px;' }, 'Статья не найдена'),
      el('button', { class: 'btn', onclick: () => navigate('#/') }, 'Вернуться на главную')
    );
  }

  const roles = state.user?.roles || [];
  const canEdit = Boolean(state.user) && page.can_edit === true;
  const canDelete = canEdit;

  const body = el('div', { class: 'article-body' });
  body.innerHTML = page.content || '<p><em>Пусто</em></p>';

  // Convert server-approved PDF markers into protected PDF viewers.
  const pdfIdPattern =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

  body.querySelectorAll('div[data-pdf-id]').forEach(marker => {
    const pdfId = marker.getAttribute('data-pdf-id');

    if (!pdfId || !pdfIdPattern.test(pdfId)) {
      marker.textContent = 'Некорректная ссылка на PDF.';
      return;
    }

    const viewer = document.createElement('div');
    viewer.style.cssText =
      'margin:16px 0;border:1px solid #e5e7eb;' +
      'border-radius:8px;overflow:hidden;';

    const iframe = document.createElement('iframe');
    iframe.src = `/api/pdfs/${pdfId.toLowerCase()}`;
    iframe.title = 'Просмотр PDF-документа';
    iframe.loading = 'lazy';
    iframe.style.cssText =
      'display:block;width:100%;height:680px;border:0;';
    iframe.setAttribute('referrerpolicy', 'same-origin');

    const link = document.createElement('a');
    link.href = iframe.src;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = '📄 Открыть PDF в новой вкладке';
    link.style.cssText =
      'display:block;padding:12px 16px;' +
      'border-top:1px solid #e5e7eb;';

    viewer.append(iframe, link);
    marker.replaceWith(viewer);
  });

  const { highlightAllIn } = await import('../highlight.js');
  highlightAllIn(body);

  const labels = (page.labels || []).map(l => el('span', { class: 'label-chip' }, l));
  const actions = el('div', { style: 'display:flex;gap:8px;margin:12px 0;flex-wrap:wrap;' });
  
  const hasTextContent = Boolean(page.content && page.content.replace(/<[^>]+>/g, '').replace(/&nbsp;/g, ' ').trim().length > 0);
  const hasPDFContent = body.querySelector('iframe[src^="/api/pdfs/"]') !== null;
  const hasContent = hasTextContent || hasPDFContent;

  if (canEdit) {
    actions.append(el('button', { class: 'btn', onclick: () => navigate(`#/edit/${id}`) }, '✏ Редактировать'));
    
    if (['draft', 'rejected'].includes(page.status) && hasContent) {
      let activeSelection = page.saved_primary_can_submit;
      if (typeof activeSelection !== 'boolean') {
        // Compatibility with a page response from the previous backend.
        activeSelection = false;
        try {
          const catalog = await api('GET', '/api/competencies/catalog');
          activeSelection = Boolean(page.competency_id && page.competency &&
            (catalog.competencies || []).some(c => c.id === page.competency_id && (!c.category_id ||
              (catalog.categories || []).some(category => category.id === c.category_id))));
        } catch (_) { /* Saving a draft remains possible when the catalog is unavailable. */ }
      }
      const explanation = 'Для модерации выберите активную основную компетенцию в редакторе статьи.';
      actions.append(el('button', { class: 'btn secondary', disabled: activeSelection ? null : '',
        onclick: () => activeSelection ? submitModeration(id, page.current_version) : alert(explanation) }, '📤 На модерацию'));
      if (!activeSelection) actions.append(el('p', { role: 'status' }, explanation, ' ',
        el('a', { href: `#/edit/${id}` }, 'Редактировать статью')));
    }
  }

  // Legacy PDF and comments routes are unavailable with schema v4.
  
  if (roles.some(role => ['admin', 'moderator', 'manager', 'eol', 'EOL', 'god'].includes(role))) {
    actions.append(el('button', { class: 'btn secondary', onclick: () => showHistory(id, page.can_edit === true) }, '🕘 История'));
  }

  // КНОПКА УДАЛЕНИЯ
  if (canDelete) {
    actions.append(el('button', { 
      class: 'btn', 
      style: 'background: #fef2f2; color: #dc2626; border: 1px solid #fca5a5;',
      onclick: async () => {
        if (!confirm(`Скрыть статью "${page.title}"?`)) return;
        try {
          await api('DELETE', `/api/pages/${id}`, {});
          const { state } = await import('../app.js');
          state.cache.tree = null; // Сбрасываем кэш дерева
          navigate('#/');
        } catch (e) { alert('Ошибка удаления: ' + e.message); }
      }
    }, '🗑 Удалить'));
  }


  return el('div', { class: 'card' },
    el('h1', {}, page.title),
    el('div', { style: 'color:#6b7280;font-size:13px;margin-bottom:12px;' }, `Статус: ${statusLabel(page.status)}`),
    page.article_type_name ? el('p', {}, `Вид статьи: ${page.article_type_name}`) : null,
    page.competency ? el('p', {}, el('span', { class: 'label-chip' },
      `Основная компетенция: ${competencyLabel(page.competency)}`)) : null,
    page.additional_competencies?.length ? el('div', {},
      el('strong', {}, 'Дополнительные компетенции:'), competencyList(page.additional_competencies)) : null,
    labels.length ? el('div', { class: 'labels-chosen' }, ...labels) : null,
    actions,
    body
  );
}

async function submitModeration(id, version) {
  try {
    await api('POST', `/api/moderation/submit/${id}`,
      Number.isSafeInteger(version) && version > 0 ? { expected_version: version } : {});
    alert('Отправлено на модерацию');
    const { state, render } = await import('../app.js');
    state.cache.tree = null; // Сброс кэша
    render();
  } catch (e) { alert(e.code === 'article_competency_required'
    ? 'Для модерации выберите активную основную компетенцию в редакторе статьи.' : e.message); }
}

async function exportPdf(id) {
  const blob = await api('GET', `/api/pages/${id}/pdf`);
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = `article-${id}.pdf`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}

async function showHistory(id, canEdit) {
  const rows = await api('GET', `/api/pages/${id}/history`);
  const modal = el('div', { class: 'modal-backdrop' });
  const box = el('div', { class: 'modal' },
    el('button', { class: 'close', onclick: () => modal.remove() }, '×'),
    el('h2', {}, 'История версий'),
    el('table', { class: 'queue' },
      el('thead', {}, el('tr', {}, el('th', {}, 'Версия'), el('th', {}, 'Дата'), el('th', {}, 'Вид статьи'), el('th', {}, 'Основная компетенция'),
        el('th', {}, 'Дополнительные компетенции'), el('th', {}, 'Действие'))),
      el('tbody', {}, ...rows.map(r => el('tr', {},
        el('td', {}, r.version),
        el('td', {}, new Date(r.created_at).toLocaleString()),
        el('td', {}, r.article_type_name || 'Без вида'),
        el('td', {}, r.competency ? competencyLabel(r.competency) : 'Не выбрана'),
        el('td', {}, r.additional_competencies?.length ? competencyList(r.additional_competencies) : 'Нет'),
        el('td', {}, canEdit ? el('button', {
          class: 'btn secondary',
          onclick: async () => {
            await api('POST', `/api/pages/${id}/restore/${r.id}`, {});
            modal.remove();
            const { state, render } = await import('../app.js');
            state.cache.tree = null;
            render();
          }
        }, 'Восстановить') : null)
      )))
    )
  );
  modal.append(box);
  document.getElementById('modalRoot').append(modal);
}

function statusLabel(s) {
  return ({
    draft: 'Черновик', pending: 'На модерации', in_progress: 'В работе',
    published: 'Опубликована', rejected: 'Отклонена',
  })[s] || s;
}

function competencyLabel(competency) {
  return [competency.code, competency.name].filter(Boolean).join(' — ') || 'Компетенция';
}

function competencyList(competencies) {
  return el('ul', { class: 'article-competency-snapshots' }, ...competencies.map(c => el('li', {}, competencyLabel(c))));
}
