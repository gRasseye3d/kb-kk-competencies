import { state, $, el, api, navigate } from '../app.js';

export async function renderEditor(existing) {
  const { createEditor } = await import('../editor.js');
  const { renderLabelsField } = await import('../labels.js');
  
  const spaces = await api('GET', '/api/admin/spaces');
  const tree = await api('GET', '/api/tree');
  const availableSpaces = spaces.filter(s => existing ? s.id === existing.space_id : s.can_create === true);
  const canSave = existing ? existing.can_edit === true && availableSpaces.length > 0 : availableSpaces.length > 0;
  const accessMessage = existing
    ? 'Нет прав на редактирование этой статьи. Обратитесь к администратору пространства.'
    : 'Нет пространств, в которых вы можете создавать статьи. Для сохранения и отправки на модерацию попросите администратора выдать права редактора нужного пространства.';

  const labelsField = renderLabelsField(existing?.labels || []);
  const editor = createEditor(existing?.content || '', existing?.id || null);
  // Creation and moderation are separate requests. Keep the created draft's
  // identity even when submission fails, including for already-bound videos.
  let pageId = existing?.id || null, savedSpaceId = existing?.space_id || null, saving = false;
  const pendingPDFImports = new Map();
  let pdfImportDialog = null, pdfImportOpening = false, pdfImportModule = null;
  const editorRoute = location.hash;
  const isEditorActive = () => editor.root.isConnected && location.hash === editorRoute;
  const syncPDFSpaceLock = () => {
    spacePathInput.disabled = !canSave || Boolean(savedSpaceId || pdfImportDialog) ||
      pdfImportOpening || pendingPDFImports.size > 0;
  };

  const main = $('#main');
  main.style.padding = '0';
  main.style.background = '#fff';

  // --- НАСТРОЙКИ ---
  const spacePathInput = el('select', { id: 'editor-space', name: 'space_id', style: 'margin-bottom: 10px;' },
    ...availableSpaces.map(s => el('option', { value: s.id }, s.name)));
  spacePathInput.value = existing?.space_id || availableSpaces[0]?.id || '';

  const competencySelect = el('select', { id: 'article-competency', name: 'competency_id',
    autocomplete: 'off', 'aria-describedby': 'article-competency-detail article-competency-status' });
  const primaryDetail = el('p', { id: 'article-competency-detail', class: 'cm-muted' });
  const competencyMessage = el('p', { id: 'article-competency-status', role: 'status', class: 'cm-muted' });
  const competencyError = el('p', { role: 'alert', class: 'article-competency-error' });
  const revisionNotice = el('p', { role: 'alert', tabindex: '-1', class: 'article-competency-error' });
  const additionalSelect = el('select', { id: 'article-additional-competency', name: 'additional_competency',
    autocomplete: 'off', 'aria-describedby': 'article-competency-status' });
  const additionalList = el('ul', { 'aria-label': 'Выбранные дополнительные компетенции' });
  let savedPrimaryId = existing?.competency_id || null;
  let savedPrimary = existing?.competency;
  let savedPrimaryCanSubmit = existing?.saved_primary_can_submit === true;
  let savedAdditional = new Map((existing?.additional_competencies || []).map(c => [c.id, c]));
  // The role baseline is not rebased by a content-only save over another edit.
  let selectionVersion = existing?.current_version, revisionStale = false;
  // Kept separately from the role baseline, for retrying the exact saved form.
  let lastSave = null, submitUnconfirmed = false;
  const additionalIds = new Set(savedAdditional.keys());
  const known = new Map();
  let pool = new Map(), optionState = null, loadId = 0, additionalLimit = Infinity;
  const label = c => [c?.code, c?.name].filter(Boolean).join(' — ') || 'Ранее выбранная компетенция';
  const primarySnapshot = id => id === savedPrimaryId ? savedPrimary : known.get(id);
  const additionalSnapshot = id => savedAdditional.get(id) || known.get(id);
  const availability = id => {
    if (pool.has(id)) return '';
    if (optionState === 'error') return ' — не удалось проверить по КК';
    if (optionState === 'stale') return ' — обновите варианты для проверки';
    if (optionState === 'loading' || !canSave) return '';
    return ' — Вне действующей КК';
  };
  const refreshChoices = () => {
    const primary = competencySelect.value;
    const entries = [...pool].filter(([id]) => !additionalIds.has(id));
    competencySelect.replaceChildren(el('option', { value: '' }, 'Не выбрана (только черновик)'),
      ...entries.map(([id, c]) => el('option', { value: id }, label(primarySnapshot(id) || c))));
    if (primary && !entries.some(([id]) => id === primary)) {
      competencySelect.append(el('option', { value: primary, disabled: '' },
        label(primarySnapshot(primary)) + availability(primary)));
    }
    competencySelect.value = primary;
    competencySelect.disabled = !canSave;
    primaryDetail.textContent = primary ? label(primarySnapshot(primary) || known.get(primary)) + availability(primary) : '';

    const choices = [...pool].filter(([id]) => id !== primary && !additionalIds.has(id));
    const pick = additionalSelect.value;
    additionalSelect.replaceChildren(el('option', { value: '' }, 'Выберите компетенцию'),
      ...choices.map(([id, c]) => el('option', { value: id }, label(c))));
    additionalSelect.value = choices.some(([id]) => id === pick) ? pick : '';
    additionalSelect.disabled = !canSave || !choices.length || additionalIds.size >= additionalLimit;
    addButton.disabled = additionalSelect.disabled || !additionalSelect.value;
    additionalList.replaceChildren(...[...additionalIds].map(id => {
      const name = label(additionalSnapshot(id));
      return el('li', {}, el('span', {}, name + availability(id)), canSave && el('button', {
        type: 'button', class: 'btn secondary', 'aria-label': `Убрать: ${name}`, onclick: () => {
          additionalIds.delete(id);
          competencyError.textContent = '';
          refreshChoices();
          (additionalSelect.disabled ? competencySelect : additionalSelect).focus();
        }
      }, 'Убрать'));
    }));
    const reason = {
      loading: 'Загрузка вариантов…',
      error: 'Не удалось загрузить варианты. Обновите варианты; сохранённый выбор можно оставить или снять.',
      stale: 'Варианты устарели. Обновите их и проверьте выбор.',
      no_author_department: 'У автора нет действующего отдела.',
      no_active_map: 'У отдела автора нет действующей КК.',
      empty_pool: 'В действующей КК нет активных компетенций.'
    }[optionState];
    competencyMessage.textContent = [reason, additionalIds.size >= additionalLimit
      ? `Достигнут предел: ${additionalLimit} дополнительных компетенций.` : ''].filter(Boolean).join(' ');
  };
  const addButton = el('button', { type: 'button', class: 'btn secondary', onclick: () => {
    const id = additionalSelect.value;
    if (!canSave || additionalIds.size >= additionalLimit || !pool.has(id) || id === competencySelect.value || additionalIds.has(id)) return;
    additionalIds.add(id);
    competencyError.textContent = '';
    refreshChoices();
    (additionalSelect.disabled ? competencySelect : additionalSelect).focus();
  } }, 'Добавить');
  additionalSelect.addEventListener('change', () => { addButton.disabled = additionalSelect.disabled || !additionalSelect.value; });
  competencySelect.addEventListener('change', () => {
    competencyError.textContent = '';
    refreshChoices();
  });
  const loadCompetencies = async () => {
    if (!canSave) return;
    const request = ++loadId;
    const optionPageId = pageId;
    pool = new Map();
    optionState = 'loading';
    refreshChoices();
    try {
      const path = optionPageId ? `/api/pages/${optionPageId}` : `/api/spaces/${spacePathInput.value}`;
      const result = await api('GET', `${path}/article-competency-options`);
      if (request !== loadId) return;
      if (!Array.isArray(result?.competencies)) throw new Error('Варианты недоступны');
      pool = new Map(result.competencies.map(c => [c.id, c]));
      for (const [id, c] of pool) known.set(id, c);
      additionalLimit = result.additional_limit;
      optionState = result.reason;
      if (optionPageId) {
        savedPrimaryCanSubmit = result.saved_primary_id === savedPrimaryId && result.saved_primary_can_submit === true;
      }
      competencyError.textContent = '';
    } catch (_) {
      if (request !== loadId) return;
      optionState = 'error';
    }
    refreshChoices();
  };
  const refreshButton = el('button', { type: 'button', class: 'btn secondary', onclick: loadCompetencies }, 'Обновить варианты');
  // A native select can only retain a value if that option exists before setting it.
  if (savedPrimaryId) competencySelect.append(el('option', { value: savedPrimaryId }, label(savedPrimary)));
  competencySelect.value = savedPrimaryId || '';
  if (canSave) await loadCompetencies();
  else refreshChoices();

  const articleTypeSelect = el('select', { id: 'article-type', name: 'article_type_id',
    autocomplete: 'off', 'aria-describedby': 'article-type-status' },
    el('option', { value: '' }, 'Без вида'));
  const articleTypeMessage = el('p', { id: 'article-type-status', role: 'status', class: 'cm-muted' });
  let savedTypeId = existing?.article_type_id || null;
  let articleTypesLoaded = false;
  const availableTypeIds = new Set();
  if (canSave) {
    try {
      const types = await api('GET', '/api/article-types');
      if (!Array.isArray(types)) throw new Error('Виды статей недоступны');
      for (const type of types) {
        availableTypeIds.add(type.id);
        articleTypeSelect.append(el('option', { value: type.id }, type.name));
      }
      articleTypesLoaded = true;
    } catch (_) {
      articleTypeMessage.textContent = 'Каталог видов недоступен. Прежний вид будет сохранён.';
    }
  }
  if (savedTypeId && !availableTypeIds.has(savedTypeId)) {
    articleTypeSelect.append(el('option', { value: savedTypeId, disabled: '' },
      existing.article_type_name || 'Ранее выбранный вид'));
  }
  articleTypeSelect.value = savedTypeId || '';
  articleTypeSelect.disabled = !canSave || !articleTypesLoaded;

  // Synchronize available parents with the selected space.
  const parentSelect = el('select', {
    id: 'editor-parent', name: 'parent_id',
    style: 'margin-bottom: 10px;'
  });

  const refreshParents = (preferredParent = null) => {
    const spaceId = spacePathInput.value;

    const availableParents = tree.filter(p =>
      p.space_id === spaceId &&
      p.id !== pageId
    );

    parentSelect.replaceChildren(
      el('option', { value: '' }, '— Корень пространства —'),
      ...availableParents.map(p =>
        el('option', { value: p.id }, p.title)
      )
    );

    if (preferredParent &&
        availableParents.some(p => p.id === preferredParent)) {
      parentSelect.value = preferredParent;
    } else {
      parentSelect.value = '';
    }
  };

  refreshParents(existing?.parent_id || null);

  // Do not silently remove an existing parent that is not in the tree.
  if (existing?.parent_id &&
      !tree.some(p =>
        p.id === existing.parent_id &&
        p.space_id === existing.space_id
      )) {
    parentSelect.add(
      el('option', {
        value: existing.parent_id
      }, 'Текущий родитель (недоступен в списке)')
    );
    parentSelect.value = existing.parent_id;
  }

  syncPDFSpaceLock();
  if (!existing) {
    spacePathInput.addEventListener('change', () => {
      refreshParents();
      return loadCompetencies();
    });
  }

  const openPDFArticleImport = async () => {
    if (!canSave) return alert(accessMessage);
    if (saving || pdfImportDialog || pdfImportOpening) return;
    const spaceId = savedSpaceId || spacePathInput.value;
    if (!spaceId) return alert('Сначала выберите пространство статьи.');
    if (!availableSpaces.some(space => space.id === spaceId)) return alert(accessMessage);
    if (!state.csrf) return alert('Сессия недоступна. Войдите в систему повторно.');

    pdfImportOpening = true;
    syncPDFSpaceLock();
    try {
      pdfImportModule = await import('../pdf_import.js');
      if (!isEditorActive()) return;
      const client = pdfImportModule.createPDFImportClient({ getCSRF: () => state.csrf });
      pdfImportDialog = pdfImportModule.openPDFImport({
        client, spaceId, isActive: isEditorActive,
        onClose: () => {
          pdfImportDialog = null;
          syncPDFSpaceLock();
        },
        onApply: (preview, pending) => {
          if (!isEditorActive() || saving) return false;
          if (pending.space_id !== spaceId || (savedSpaceId || spacePathInput.value) !== spaceId) {
            throw new Error('Пространство статьи изменилось.');
          }
          if (pendingPDFImports.has(pending.id)) throw new Error('Этот PDF уже добавлен в редактор.');
          const previousHTML = editor.getHTML();
          const previousTitle = titleInput.value;
          const combinedHTML = previousHTML + preview.html + '<p><br></p>';
          if (Array.from(combinedHTML).length > 500000) {
            throw new Error('После импорта статья превысит допустимый размер.');
          }
          try {
            editor.setHTML(combinedHTML);
            if (!previousTitle.trim() && typeof preview.title === 'string') {
              titleInput.value = Array.from(preview.title.trim()).slice(0, 500).join('');
            }
            pendingPDFImports.set(pending.id, pending);
            const revisions = pdfImportModule.collectPendingRevisions(editor.getHTML(), pendingPDFImports, spaceId);
            if (revisions[pending.id] !== pending.revision) {
              throw new Error('Не удалось сохранить материалы импорта в редакторе.');
            }
          } catch (error) {
            pendingPDFImports.delete(pending.id);
            editor.setHTML(previousHTML);
            titleInput.value = previousTitle;
            throw error;
          }
          syncPDFSpaceLock();
          editor.root.dispatchEvent(new Event('input', { bubbles: true }));
          return true;
        },
      });
    } catch (error) {
      if (isEditorActive()) alert('Ошибка импорта PDF: ' + error.message);
    } finally {
      pdfImportOpening = false;
      syncPDFSpaceLock();
    }
  };

  // --- ЛОГИКА СОХРАНЕНИЯ ---
  const showRevisionNotice = message => {
    revisionNotice.textContent = message;
    revisionNotice.focus();
  };
  const staleNotice = 'Статья изменилась в другом окне. Введённые данные остались здесь. Скопируйте изменения, заново откройте статью и проверьте её компетенции.';
  const isVersion = version => Number.isSafeInteger(version) && version > 0;
  const save = async (isModeration = false) => {
    if (saving) return;
    if (!canSave) return alert(accessMessage);
    if (pdfImportDialog || pdfImportOpening) return alert('Завершите или отмените текущий импорт PDF.');
    const spaceId = savedSpaceId || spacePathInput.value;
    if (!spaceId) return alert('Выберите пространство');
    if (!existing && !availableSpaces.some(s => s.id === spaceId)) return alert(accessMessage);
    const competencyId = competencySelect.value || null;
    const additions = [...additionalIds];
    const primaryChanged = competencyId !== savedPrimaryId;
    const additionsChanged = JSON.stringify(additions) !== JSON.stringify([...savedAdditional.keys()]);
    const typeId = articleTypeSelect.value || null;
    const typeChanged = articleTypesLoaded && typeId !== savedTypeId;
    const versionedUpdate = pageId && (isModeration || primaryChanged || additionsChanged || typeChanged);
    const selectedParent = parentSelect.value || null;
    const fields = {
      title: titleInput.value,
      content: editor.getHTML(),
      space_id: spaceId,
      parent_id: selectedParent,
      labels: labelsField.getLabels(),
    };
    // The transport token is consumed on save, not part of the form fingerprint.
    const signature = JSON.stringify([fields, competencyId, additions, typeId]);
    const retrySubmit = isModeration && lastSave?.pageId === pageId && lastSave?.signature === signature && !revisionStale;
    if (submitUnconfirmed && !retrySubmit) {
      showRevisionNotice('Не удалось подтвердить отправку сохранённой версии. Скопируйте новые изменения и заново откройте статью, чтобы проверить её статус. Не изменяя форму, можно повторить только отправку.');
      return;
    }
    if (revisionStale && isModeration) {
      showRevisionNotice(staleNotice);
      return;
    }
    if (!retrySubmit && versionedUpdate && (revisionStale || !isVersion(selectionVersion))) {
      showRevisionNotice(staleNotice);
      return;
    }
    const activeSelection = competencyId && (competencyId === savedPrimaryId ? savedPrimaryCanSubmit : pool.has(competencyId));
    if (!retrySubmit && ((primaryChanged && competencyId && !pool.has(competencyId)) ||
        additions.some(id => !savedAdditional.has(id) && !pool.has(id)))) {
      competencyError.textContent = 'Новый выбор недоступен. Обновите варианты либо снимите недоступный выбор.';
      refreshButton.focus();
      return;
    }
    if (!retrySubmit && isModeration && !activeSelection) {
      return alert('Для отправки на модерацию выберите активную основную компетенцию статьи.');
    }

    if (!retrySubmit && selectedParent &&
        selectedParent !== existing?.parent_id &&
        !tree.some(p =>
          p.id === selectedParent &&
          p.space_id === spaceId &&
          p.id !== pageId
        )) {
      return alert(
        'Выбранная родительская статья не принадлежит этому пространству. ' +
        'Выберите родителя заново.'
      );
    }

    saving = true;
    draftButton.disabled = moderationButton.disabled = true;
    revisionNotice.textContent = '';
    let draftSaved = retrySubmit, submitting = false, submitted = false;
    try {
      if (!retrySubmit) {
        const updating = Boolean(pageId);
        const payload = { ...fields };
        if (!updating || primaryChanged) payload.competency_id = competencyId;
        if (!updating || additionsChanged) payload.additional_competency_ids = additions;
        if (articleTypesLoaded && (!updating || typeChanged)) payload.article_type_id = typeId;
        if (pendingPDFImports.size) {
          const revisions = pdfImportModule.collectPendingRevisions(fields.content, pendingPDFImports, spaceId);
          if (Object.keys(revisions).length) payload.pdf_import_revisions = revisions;
        }
        if (versionedUpdate || (updating && payload.pdf_import_revisions)) {
          if (revisionStale || !isVersion(selectionVersion)) {
            showRevisionNotice(staleNotice);
            return;
          }
          payload.expected_version = selectionVersion;
        }
        const res = await (updating ? api('PUT', `/api/pages/${pageId}`, payload) : api('POST', '/api/pages', payload));
        if (!updating && typeof res?.id === 'string' && res.id) {
          pageId = res.id;
          savedSpaceId = spaceId;
          syncPDFSpaceLock();
        }
        if (!res || res.error || !pageId || (updating && res.ok !== true) || !isVersion(res.current_version)) {
          throw new Error('Не удалось подтвердить сохранённую версию. Проверьте статью перед повтором.');
        }
        draftSaved = true;
        for (const importId of Object.keys(payload.pdf_import_revisions || {})) pendingPDFImports.delete(importId);
        syncPDFSpaceLock();
        lastSave = { pageId, version: res.current_version, signature };
        if (!updating || res.current_version === selectionVersion + 1) {
          savedPrimary = primarySnapshot(competencyId);
          savedPrimaryId = competencyId;
          savedPrimaryCanSubmit = Boolean(activeSelection);
          savedAdditional = new Map(additions.map(id => [id, additionalSnapshot(id)]));
          savedTypeId = typeId;
          selectionVersion = res.current_version;
        } else {
          // A version jump is only expected after an unversioned draft save.
          // Never rebase roles or submit if the response doesn't match the form.
          revisionStale = true;
          if (isModeration) {
            showRevisionNotice(`Текст сохранён, но статья не отправлена. ${staleNotice}`);
            return;
          }
        }
      }

      if (isModeration) {
        submitting = submitUnconfirmed = true;
        const result = await api('POST', `/api/moderation/submit/${lastSave.pageId}`, { expected_version: lastSave.version });
        if (!result?.request_id) throw Object.assign(new Error(result?.error || 'Отправка не подтверждена'), { status: result?.status });
        submitted = true;
        alert('Статья отправлена на модерацию!');
      }

      // Обновляем дерево и переходим на страницу
      state.cache.tree = null;
      state.cache.spaces = null;
      const { loadTree } = await import('../app.js');
      await loadTree();
      navigate(`#/page/${pageId}`);
      
    } catch (e) {
      if (submitting && !submitted) {
        submitUnconfirmed = !(e.status >= 400 && e.status < 500 && e.status !== 408);
      }
      if (e.code === 'article_revision_conflict') {
        revisionStale = true;
        showRevisionNotice(staleNotice);
        return;
      }
      if (e.code === 'pdf_import_conflict') {
        showRevisionNotice('PDF-импорт изменился или больше недоступен. Введённый текст остался в редакторе. Проверьте импортированные материалы перед повторным сохранением.');
        return;
      }
      if (e.code === 'article_competency_options_changed' && !draftSaved) {
        ++loadId; // Do not accept an options response started before the conflict.
        pool = new Map();
        optionState = 'stale';
        refreshChoices();
        competencyError.textContent = 'Черновик не изменён. Обновите варианты и проверьте выбор; введённые данные остались в редакторе.';
        refreshButton.focus();
        return;
      }
      if (e.code === 'article_competency_required' && draftSaved) savedPrimaryCanSubmit = false;
      const message = e.code === 'article_competency_required'
        ? 'Для модерации выберите активную основную компетенцию статьи. Обновите варианты и проверьте выбор.'
        : ['Space access denied', 'Page access denied'].includes(e.message)
        ? 'Нет прав на сохранение статьи в этом пространстве. Возможно, доступ изменился. Скопируйте введённый текст перед обновлением страницы и обратитесь к администратору пространства.'
        : e.message;
      const prefix = submitted ? 'Статья отправлена, но не удалось открыть страницу: '
        : submitting && submitUnconfirmed ? 'Черновик сохранён, но отправка не подтверждена. Повторите отправку без изменения формы: '
        : draftSaved && isModeration ? 'Черновик сохранён, но не отправлен на модерацию: ' : 'Ошибка сохранения: ';
      alert(prefix + message);
    } finally {
      saving = false;
      draftButton.disabled = moderationButton.disabled = false;
    }
  };

  // --- ЭЛЕМЕНТЫ ---
  const titleInput = el('input', {
    class: 'editor-title-input',
    name: 'title', 'aria-label': 'Название статьи', autocomplete: 'off',
    value: existing?.title || '',
    placeholder: 'Название статьи…',
  });

  // Модальное окно настроек
  const openSettings = () => {
    const modal = el('div', { class: 'modal-backdrop' });
    const box = el('div', { class: 'modal', style: 'max-width: 500px;' },
      el('button', { class: 'close', 'aria-label': 'Закрыть настройки', onclick: () => modal.remove() }, '×'),
      el('h2', {}, 'Настройки статьи'),
      el('label', { for: 'editor-space' }, 'Пространство:'), spacePathInput,
      el('label', { for: 'editor-parent' }, 'Вложить в папку:'), parentSelect,
      el('label', {}, 'Метки:'), labelsField.node
    );
    modal.append(box);
    document.getElementById('modalRoot').append(modal);
  };

  // --- ВЕРХНЯЯ ПАНЕЛЬ ---
  const moderationButton = el('button', { class: 'btn', style: 'background:#10b981;',
    disabled: canSave ? null : '', onclick: () => save(true) }, '📤 На модерацию');
  const draftButton = el('button', { class: 'btn', disabled: canSave ? null : '', onclick: () => save(false) }, 'Сохранить');
  const topbar = el('div', { class: 'editor-topbar' },
    el('div', { style: 'display:flex; align-items:center; gap:16px;' },
      el('button', { class: 'btn secondary', 'aria-label': 'Назад', onclick: () => history.back(), style: 'padding: 6px 12px;' }, '←'),
      el('span', { style: 'color:#6b7280; font-size:14px;' }, existing ? 'Редактирование' : 'Новая статья')
    ),
    el('div', { style: 'display:flex; align-items:center; gap:16px;' },
      el('span', { style: 'color:#10b981; font-size:13px; display:flex; align-items:center; gap:4px;' }, 
        el('span', { style: 'width:8px; height:8px; background:#10b981; border-radius:50%; display:inline-block;' }), 
        'Автосохранение'
      ),
      el('button', { class: 'btn secondary', onclick: openSettings }, '⚙️ Настройки'),
      moderationButton, draftButton
    )
  );

  // --- ОСНОВНАЯ ЧАСТЬ ---
  const editorMain = el('div', { class: 'editor-main' },
    editor.toolbar,
    titleInput,
    editor.root
  );

  // --- ПРАВАЯ ПАНЕЛЬ ---
  const countWords = () => {
    const text = editor.root.innerText || '';
    return text.trim() ? text.trim().split(/\s+/).length : 0;
  };

  const wordCountDisplay = el('div', { style: 'font-size:32px; font-weight:700; color:var(--text-main);' }, countWords());
  const wordLabel = el('div', { style: 'color:var(--text-muted); font-size:13px;' }, 'слов');

  editor.root.addEventListener('input', () => {
    wordCountDisplay.textContent = countWords();
  });

  const sidebar = el('div', { class: 'editor-sidebar' },
    el('div', { class: 'card' },
      el('label', { for: 'article-type' }, 'Вид статьи'), articleTypeSelect, articleTypeMessage
    ),
    el('div', { class: 'card article-competency-editor' },
      el('p', { class: 'cm-muted' }, 'Из действующей КК отдела автора. Для модерации нужна основная компетенция.'),
      el('label', { for: 'article-competency' }, 'Основная компетенция'), competencySelect, primaryDetail,
      el('label', { for: 'article-additional-competency' }, 'Дополнительные компетенции (необязательно)'),
      additionalList, additionalSelect, canSave && addButton, competencyMessage, competencyError,
      canSave && refreshButton, revisionNotice
    ),
    el('div', { class: 'card' },
      el('div', { class: 'sidebar-section-title' }, '📊 Статистика'),
      el('div', { style: 'display:flex; align-items:baseline; gap:8px;' }, wordCountDisplay, wordLabel)
    ),
    el('div', { class: 'card' },
      el('div', { class: 'sidebar-section-title' }, '⚡ Быстрые действия'),
      el('button', { type: 'button', class: 'quick-action-btn', onclick: () => editor.insertTable() }, '📊 Вставить таблицу'),
      el('button', { type: 'button', class: 'quick-action-btn', onclick: () => editor.insertCode() }, '💻 Блок кода'),
      el('button', { type: 'button', class: 'quick-action-btn', onclick: () => editor.insertVideo() }, '🎬 Загрузить видео'),
      el('button', { type: 'button', class: 'quick-action-btn', onclick: () => editor.insertPDF() }, '📄 Добавить PDF'),
      canSave && el('button', { type: 'button', class: 'quick-action-btn', onclick: openPDFArticleImport },
        '📑 Импортировать статью из PDF')
    )
  );

  // --- СБОРКА ---
  return el('div', { style: 'display:flex; flex-direction:column; height:100%;' },
    topbar,
    !canSave && el('p', { role: 'status', style: 'padding: 12px 24px;' }, accessMessage),
    el('div', { class: 'editor-layout' },
      editorMain,
      sidebar
    )
  );
}
