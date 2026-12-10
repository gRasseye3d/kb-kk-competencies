import { state } from './app.js';
import { highlightCode } from './highlight.js';

export function createEditor(initialHTML, pageId = null) {
  const toolbar = document.createElement('div');
  toolbar.className = 'floating-toolbar';

  const root = document.createElement('div');
  root.className = 'editor-content-area';
  root.contentEditable = 'true';
  root.innerHTML = initialHTML || '<p><br></p>';

  // Restore readable placeholders for PDF references saved by the server.
  const restorePDFMarkers = () => {
    const pdfIdPattern =
      /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

    root.querySelectorAll('div[data-pdf-id]').forEach(marker => {
      const pdfId = marker.getAttribute('data-pdf-id');

      if (!pdfId || !pdfIdPattern.test(pdfId)) return;

      marker.contentEditable = 'false';
      marker.style.cssText =
        'padding:16px;margin:12px 0;border:1px solid #d1d5db;' +
        'border-radius:8px;background:#f8fafc;';
      marker.textContent = '📄 PDF-документ';
    });
  };

  restorePDFMarkers();

  const importedMarkerSelector =
    'ul.original-markers > li > span.list-marker:first-child';

  function restoreImportedListMarkers() {
    root.querySelectorAll(importedMarkerSelector)
      .forEach(marker => {
        marker.contentEditable = 'false';
      });
  }

  restoreImportedListMarkers();

  // Preserve word separation when native Backspace
  // merges two adjacent unordered list items.
  let pendingListMergeSeparator = null;

  function normalizeListMergeText(text) {
    return text.replace(/\s+/gu, ' ').trim();
  }

  function getListMergeMarker(item) {
    const marker = item.firstElementChild;

    return marker &&
      marker === item.firstChild &&
      marker.matches(importedMarkerSelector)
        ? marker
        : null;
  }

  function getListMergeText(item) {
    const range = document.createRange();

    range.selectNodeContents(item);

    const marker = getListMergeMarker(item);

    if (marker) {
      range.setStartAfter(marker);
    }

    return range.toString();
  }

  function isSimpleListMergeItem(item) {
    const copy = item.cloneNode(true);
    const marker = getListMergeMarker(item);

    if (marker && copy.firstChild) {
      copy.firstChild.remove();
    }

    return !copy.querySelector(
      'br, img, video, table, ul, ol, div, p, ' +
      'pre, blockquote, [contenteditable="false"], ' +
      '.list-marker'
    );
  }

  root.addEventListener('beforeinput', event => {
    pendingListMergeSeparator = null;

    if (
      event.inputType !== 'deleteContentBackward' ||
      event.isComposing ||
      event.defaultPrevented
    ) return;

    const selection = window.getSelection();

    if (
      !selection ||
      !selection.isCollapsed ||
      selection.rangeCount !== 1 ||
      !selection.anchorNode ||
      !root.contains(selection.anchorNode)
    ) return;

    const node = selection.anchorNode;

    const element = node.nodeType === Node.ELEMENT_NODE
      ? node
      : node.parentElement;

    const item = element?.closest('li');
    const list = item?.parentElement;

    if (
      !item ||
      !list ||
      list.tagName !== 'UL' ||
      !root.contains(list)
    ) return;

    const previous = item.previousElementSibling;

    if (
      !previous ||
      previous.tagName !== 'LI' ||
      !isSimpleListMergeItem(previous) ||
      !isSimpleListMergeItem(item)
    ) return;

    const marker = getListMergeMarker(item);
    const range = selection.getRangeAt(0);

    const prefix = document.createRange();

    prefix.selectNodeContents(item);

    if (marker) {
      if (
        node === marker ||
        marker.contains(node)
      ) return;

      const markerEnd = document.createRange();

      markerEnd.setStartAfter(marker);
      markerEnd.collapse(true);

      if (
        range.compareBoundaryPoints(
          Range.START_TO_START,
          markerEnd
        ) < 0
      ) return;

      prefix.setStartAfter(marker);
    }

    prefix.setEnd(
      range.startContainer,
      range.startOffset
    );

    if (prefix.toString().trim() !== '') return;

    const left = normalizeListMergeText(
      getListMergeText(previous)
    );

    const right = normalizeListMergeText(
      getListMergeText(item)
    );

    if (!left || !right) return;

    pendingListMergeSeparator = {
      list,
      previous,
      item,
      left,
      right,
      children: Array.from(list.children)
    };
  });

  root.addEventListener('input', event => {
    const pending = pendingListMergeSeparator;

    // Clear state before any further editing command.
    pendingListMergeSeparator = null;

    if (
      !pending ||
      event.inputType !== 'deleteContentBackward' ||
      !root.contains(pending.list)
    ) return;

    const currentChildren = Array.from(
      pending.list.children
    );

    if (
      currentChildren.length !==
        pending.children.length - 1
    ) return;

    const index = pending.children.indexOf(
      pending.previous
    );

    if (index < 0) return;

    const merged = currentChildren[index];

    if (
      !merged ||
      merged.tagName !== 'LI' ||
      !isSimpleListMergeItem(merged)
    ) return;

    if (
      merged !== pending.previous &&
      merged !== pending.item
    ) return;

    const unaffected = pending.children.filter(
      child =>
        child !== pending.previous &&
        child !== pending.item
    );

    const currentUnaffected = currentChildren.filter(
      child => child !== merged
    );

    if (
      unaffected.length !== currentUnaffected.length ||
      unaffected.some(
        (child, position) =>
          child !== currentUnaffected[position]
      )
    ) return;

    const actual = normalizeListMergeText(
      getListMergeText(merged)
    );

    const expected = pending.left + ' ' + pending.right;

    // Leave already correct merges unchanged.
    if (actual === expected) return;

    // Never rewrite text when the native operation
    // changed anything other than the separator.
    if (
      actual !== pending.left + pending.right
    ) return;

    const selection = window.getSelection();

    if (
      !selection ||
      !selection.isCollapsed ||
      selection.rangeCount !== 1 ||
      !selection.anchorNode ||
      !merged.contains(selection.anchorNode)
    ) return;

    const range = selection.getRangeAt(0);
    const marker = getListMergeMarker(merged);

    const prefix = document.createRange();

    prefix.selectNodeContents(merged);

    if (marker) {
      if (
        selection.anchorNode === marker ||
        marker.contains(selection.anchorNode)
      ) return;

      const markerEnd = document.createRange();

      markerEnd.setStartAfter(marker);
      markerEnd.collapse(true);

      if (
        range.compareBoundaryPoints(
          Range.START_TO_START,
          markerEnd
        ) < 0
      ) return;

      prefix.setStartAfter(marker);
    }

    prefix.setEnd(
      range.startContainer,
      range.startOffset
    );

    const suffix = document.createRange();

    suffix.selectNodeContents(merged);

    suffix.setStart(
      range.startContainer,
      range.startOffset
    );

    const leftText = prefix.toString();
    const rightText = suffix.toString();

    if (
      normalizeListMergeText(leftText) !== pending.left ||
      normalizeListMergeText(rightText) !== pending.right ||
      /\s$/u.test(leftText) ||
      /^\s/u.test(rightText)
    ) return;

    // Keep the native editing and undo history.
    document.execCommand('insertText', false, ' ');
  });

  // Split imported list items with selected editable text
  // without creating invalid nested LI elements.
  function handleSelectedImportedItemEnter(event) {
    if (
      event.key !== 'Enter' ||
      event.shiftKey ||
      event.ctrlKey ||
      event.altKey ||
      event.metaKey ||
      event.isComposing ||
      event.defaultPrevented
    ) return;

    const selection = window.getSelection();

    if (
      !selection ||
      selection.isCollapsed ||
      selection.rangeCount !== 1
    ) return;

    const range = selection.getRangeAt(0);

    if (
      !root.contains(range.startContainer) ||
      !root.contains(range.endContainer)
    ) return;

    const findItem = node => {
      const element = node.nodeType === Node.ELEMENT_NODE
        ? node
        : node.parentElement;

      return element?.closest('li');
    };

    const item = findItem(range.startContainer);

    if (
      !item ||
      findItem(range.endContainer) !== item ||
      !item.parentElement?.matches('ul.original-markers')
    ) return;

    const marker = item.firstElementChild;

    if (
      !marker ||
      marker !== item.firstChild ||
      !marker.matches(importedMarkerSelector) ||
      marker.contentEditable !== 'false'
    ) return;

    if (
      range.intersectsNode(marker) ||
      marker.contains(range.startContainer) ||
      marker.contains(range.endContainer)
    ) return;

    const markerEnd = document.createRange();

    markerEnd.setStartAfter(marker);
    markerEnd.collapse(true);

    if (
      range.compareBoundaryPoints(
        Range.START_TO_START,
        markerEnd
      ) < 0
    ) return;

    const unsupportedContent =
      'br, img, video, table, ul, ol, ' +
      '[contenteditable="false"]';

    const selectedContent = range.cloneContents();

    if (
      selectedContent.querySelector(unsupportedContent)
    ) return;

    const prefix = document.createRange();

    prefix.setStartAfter(marker);
    prefix.setEnd(
      range.startContainer,
      range.startOffset
    );

    const suffix = document.createRange();

    suffix.selectNodeContents(item);
    suffix.setStart(
      range.endContainer,
      range.endOffset
    );

    if (
      prefix.cloneContents().querySelector(
        unsupportedContent
      ) ||
      suffix.cloneContents().querySelector(
        unsupportedContent
      )
    ) return;

    const startsAtBeginning =
      prefix.toString().trim() === '';

    const endsAtEnd =
      suffix.toString().trim() === '';

    // Full-item selection is handled separately.
    // Prevent invalid native splitting until verified.
    if (startsAtBeginning && endsAtEnd) {
      event.preventDefault();
      return;
    }

    event.preventDefault();

    // Native editing commands retain the browser's
    // undo history and existing inline formatting.
    if (!document.execCommand('delete')) return;

    if (
      !root.contains(item) ||
      marker.parentElement !== item ||
      marker !== item.firstChild
    ) return;

    if (startsAtBeginning) {
      const corrected = document.createRange();

      corrected.setStartBefore(marker);
      corrected.collapse(true);

      selection.removeAllRanges();
      selection.addRange(corrected);
    } else {
      if (
        !selection.isCollapsed ||
        !selection.anchorNode ||
        findItem(selection.anchorNode) !== item
      ) return;
    }

    document.execCommand('insertParagraph');
  }

  root.addEventListener(
    'keydown',
    handleSelectedImportedItemEnter
  );

  // Preserve native Enter behavior at the beginning
  // of an item containing a protected imported marker.
  root.addEventListener('keydown', event => {
    if (
      event.key !== 'Enter' ||
      event.shiftKey ||
      event.ctrlKey ||
      event.altKey ||
      event.metaKey ||
      event.isComposing ||
      event.defaultPrevented
    ) return;

    const selection = window.getSelection();

    if (
      !selection ||
      !selection.isCollapsed ||
      selection.rangeCount !== 1 ||
      !selection.anchorNode ||
      !root.contains(selection.anchorNode)
    ) return;

    const node = selection.anchorNode;

    const element = node.nodeType === Node.ELEMENT_NODE
      ? node
      : node.parentElement;

    const item = element?.closest('li');

    if (
      !item ||
      !item.parentElement?.matches('ul.original-markers')
    ) return;

    const marker = item.firstElementChild;

    if (
      !marker ||
      !marker.matches(importedMarkerSelector) ||
      marker !== item.firstChild ||
      marker.contentEditable !== 'false'
    ) return;

    const range = selection.getRangeAt(0);

    if (
      node === marker ||
      marker.contains(node)
    ) return;

    const markerEnd = document.createRange();

    markerEnd.setStartAfter(marker);
    markerEnd.collapse(true);

    if (
      range.compareBoundaryPoints(
        Range.START_TO_START,
        markerEnd
      ) < 0
    ) return;

    const prefix = document.createRange();

    prefix.setStartAfter(marker);

    prefix.setEnd(
      range.startContainer,
      range.startOffset
    );

    // Only handle the beginning of editable text.
    if (prefix.toString().trim() !== '') return;

    // Do not cross meaningful non-text content.
    const fragment = prefix.cloneContents();

    if (
      fragment.querySelector(
        'br, img, video, table, ul, ol, [contenteditable="false"]'
      )
    ) return;

    const corrected = document.createRange();

    corrected.setStartBefore(marker);
    corrected.collapse(true);

    selection.removeAllRanges();
    selection.addRange(corrected);

    // Let the browser perform the actual edit
    // and preserve its native undo history.
  });

  // Preserve imported list numbering when the browser splits a list item.
  let pendingOrderedListSplit = null;

  root.addEventListener('beforeinput', event => {
    pendingOrderedListSplit = null;

    if (
      event.inputType !== 'insertParagraph' ||
      event.isComposing ||
      event.defaultPrevented
    ) return;

    const selection = window.getSelection();

    if (
      !selection ||
      selection.rangeCount !== 1 ||
      !selection.anchorNode ||
      !selection.focusNode ||
      !root.contains(selection.anchorNode) ||
      !root.contains(selection.focusNode)
    ) return;

    const element = selection.anchorNode.nodeType === Node.ELEMENT_NODE
      ? selection.anchorNode
      : selection.anchorNode.parentElement;

    const item = element?.closest('li');

    if (!item || !root.contains(item)) return;

    const range = selection.getRangeAt(0);

    const findListItem = node => {
      const element = node.nodeType === Node.ELEMENT_NODE
        ? node
        : node.parentElement;

      return element?.closest('li');
    };

    // Only handle selections contained within a single item.
    if (
      findListItem(range.startContainer) !== item ||
      findListItem(range.endContainer) !== item
    ) return;

    const prefixRange = document.createRange();

    prefixRange.selectNodeContents(item);

    prefixRange.setEnd(
      range.startContainer,
      range.startOffset
    );

    const startsAtBeginning =
      prefixRange.toString().length === 0;

    const list = item.parentElement;

    if (!list || list.tagName !== 'OL') return;

    const value = item.getAttribute('value');

    if (value === null || !/^[1-9][0-9]{0,5}$/.test(value)) return;

    pendingOrderedListSplit = {
      list,
      item,
      value,
      startsAtBeginning,
      existingItems: new Set(list.children)
    };
  });

  root.addEventListener('input', event => {
    const pending = pendingOrderedListSplit;

    pendingOrderedListSplit = null;

    if (
      !pending ||
      event.inputType !== 'insertParagraph' ||
      !root.contains(pending.list) ||
      pending.item.parentElement !== pending.list
    ) return;

    const newItems = Array.from(pending.list.children).filter(
      item => item.tagName === 'LI' &&
        !pending.existingItems.has(item)
    );

    if (newItems.length !== 1) return;

    const newItem = newItems[0];

    const insertedAfter =
      newItem.previousElementSibling === pending.item;

    const insertedBefore =
      newItem.nextElementSibling === pending.item;

    if (!insertedAfter && !insertedBefore) return;

    if (
      newItem.getAttribute('value') !== pending.value ||
      pending.item.getAttribute('value') !== pending.value
    ) return;

    const firstItem = insertedBefore
      ? newItem
      : pending.item;

    const secondItem = insertedBefore
      ? pending.item
      : newItem;

    // At the beginning of an item, keep the original
    // ordinal with the remaining original text.
    // Otherwise, keep it with the first fragment.
    const itemToRenumber = pending.startsAtBeginning
      ? firstItem
      : secondItem;

    itemToRenumber.removeAttribute('value');
  });


  const btn = (html, title, fn) => {
    const b = document.createElement('button');
    b.innerHTML = html;
    b.title = title;
    b.addEventListener('click', (e) => { e.preventDefault(); fn(); root.focus(); });
    toolbar.append(b);
    return b;
  };

  const cmd = (c, v = null) => document.execCommand(c, false, v);

  // --- ТЕКСТОВЫЕ КОМАНДЫ ---
  btn('<b>B</b>', 'Полужирный', () => cmd('bold'));
  btn('<i>I</i>', 'Курсив', () => cmd('italic'));
  btn('<u>U</u>', 'Подчёркнутый', () => cmd('underline'));
  
  const hr1 = document.createElement('span');
  hr1.style.cssText = 'width:1px; background:#e5e7eb; margin:0 4px;';
  toolbar.append(hr1);

  btn('H1', 'Заголовок 1', () => cmd('formatBlock', '<h1>'));
  btn('H2', 'Заголовок 2', () => cmd('formatBlock', '<h2>'));
  btn('H3', 'Заголовок 3', () => cmd('formatBlock', '<h3>'));
  
  const hr2 = document.createElement('span');
  hr2.style.cssText = 'width:1px; background:#e5e7eb; margin:0 4px;';
  toolbar.append(hr2);

  btn('≡', 'Маркированный список', () => cmd('insertUnorderedList'));
  btn('1.', 'Нумерованный список', () => cmd('insertOrderedList'));
  btn('❝', 'Цитата', () => cmd('formatBlock', '<blockquote>'));
  btn('🔗', 'Ссылка', () => { const url = prompt('URL:'); if (url) cmd('createLink', url); });
  btn('↩', 'Отменить', () => cmd('undo'));

  const insertCode = () => {
    const lang = prompt('Язык (python, js, sql, html, css):', 'js') || 'js';
    const code = prompt('Вставьте код:');
    if (!code) return;
    const pre = document.createElement('pre');
    pre.setAttribute('data-lang', lang);
    const codeEl = document.createElement('code');
    codeEl.innerHTML = highlightCode(code, lang);
    pre.append(codeEl);
    root.focus();
    const range = window.getSelection().getRangeAt(0);
    range.deleteContents();
    range.insertNode(pre);
    const p = document.createElement('p');
    pre.after(p);
    const r2 = document.createRange();
    r2.setStart(p, 0); r2.collapse(true);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r2);
  };

  const insertTable = () => {
    const rows = Number(prompt('Число строк:', '3')) || 3;
    const cols = Number(prompt('Число колонок:', '3')) || 3;
    let html = '<table border="1" style="border-collapse:collapse; width:100%; margin-bottom:16px;">';
    for (let i = 0; i < rows; i++) {
      html += '<tr>';
      for (let j = 0; j < cols; j++) html += '<td style="padding:8px;">&nbsp;</td>';
      html += '</tr>';
    }
    html += '</table><p><br></p>';
    document.execCommand('insertHTML', false, html);
  };

  const insertImage = () => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.addEventListener('change', () => {
      const file = input.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const img = document.createElement('img');
        img.src = reader.result;
        img.style.maxWidth = '100%';
        img.style.borderRadius = '8px';
        root.focus();
        const range = window.getSelection().getRangeAt(0);
        range.deleteContents();
        range.insertNode(img);
        const p = document.createElement('p'); img.after(p);
        const r = document.createRange(); r.setStart(p, 0); r.collapse(true);
        const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
      };
      reader.readAsDataURL(file);
    });
    input.click();
  };

  const insertVideo = () => {
    const MAX_SIZE = 500 * 1024 * 1024;

    // Remember the insertion point before the file picker opens.
    const selection = window.getSelection();
    let savedRange = null;

    if (selection && selection.rangeCount > 0) {
      const candidate = selection.getRangeAt(0);

      if (root.contains(candidate.commonAncestorContainer)) {
        savedRange = candidate.cloneRange();
      }
    }

    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.mp4,.webm,video/mp4,video/webm';

    input.addEventListener('change', () => {
      const file = input.files && input.files[0];
      if (!file) return;

      const extension = file.name.split('.').pop().toLowerCase();

      if (!['mp4', 'webm'].includes(extension)) {
        alert('Поддерживаются только MP4 и WebM.');
        return;
      }

      if (file.size === 0 || file.size > MAX_SIZE) {
        alert('Размер видео должен быть от 1 байта до 500 МБ.');
        return;
      }

      if (!state.csrf) {
        alert('Сессия не готова. Обновите страницу и войдите снова.');
        return;
      }

      const progressWrapper = document.createElement('div');
      progressWrapper.style.cssText =
        'margin:16px 0;padding:16px;background:#f9fafb;' +
        'border-radius:8px;border:1px solid #e5e7eb;';

      const progressText = document.createElement('div');
      progressText.style.cssText =
        'font-size:14px;color:#374151;margin-bottom:8px;';
      progressText.textContent = 'Загрузка видео: 0%';

      const progressBarBg = document.createElement('div');
      progressBarBg.style.cssText =
        'width:100%;height:8px;background:#e5e7eb;' +
        'border-radius:4px;overflow:hidden;';

      const progressBarFill = document.createElement('div');
      progressBarFill.style.cssText =
        'width:0%;height:100%;background:#3b82f6;';

      progressBarBg.appendChild(progressBarFill);
      progressWrapper.appendChild(progressText);
      progressWrapper.appendChild(progressBarBg);
      root.appendChild(progressWrapper);

      const formData = new FormData();
      formData.append('video', file);

      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/videos/upload', true);
      xhr.withCredentials = true;
      xhr.setRequestHeader('X-CSRF-Token', state.csrf);

      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable) return;

        const percent = Math.round(
          event.loaded / event.total * 100
        );

        progressText.textContent = `Загрузка видео: ${percent}%`;
        progressBarFill.style.width = percent + '%';
      };

      xhr.onload = () => {
        if (xhr.status < 200 || xhr.status >= 300) {
          progressWrapper.remove();

          let message = `Ошибка загрузки (HTTP ${xhr.status})`;

          try {
            const error = JSON.parse(xhr.responseText);
            if (error.error) message += ': ' + error.error;
          } catch (_) {}

          alert(message);
          return;
        }

        let data;

        try {
          data = JSON.parse(xhr.responseText);

          if (!data.url ||
              !/^\/api\/videos\/[0-9a-f-]{36}$/i.test(data.url)) {
            throw new Error('Invalid video URL');
          }
        } catch (_) {
          progressWrapper.remove();
          alert('Сервер вернул некорректный ответ.');
          return;
        }

        progressWrapper.remove();

        const video = document.createElement('video');
        video.controls = true;
        video.preload = 'metadata';
        video.src = data.url;
        video.style.maxWidth = '100%';

        const container = document.createElement('div');
        container.appendChild(video);

        const paragraph = document.createElement('p');
        paragraph.appendChild(document.createElement('br'));

        root.focus();

        if (savedRange && root.contains(savedRange.commonAncestorContainer)) {
          savedRange.deleteContents();
          savedRange.insertNode(container);
        } else {
          root.appendChild(container);
        }

        container.after(paragraph);

        const range = document.createRange();
        range.selectNodeContents(paragraph);
        range.collapse(true);

        const currentSelection = window.getSelection();
        currentSelection.removeAllRanges();
        currentSelection.addRange(range);

        root.dispatchEvent(new Event('input', { bubbles: true }));
      };

      xhr.onerror = () => {
        progressWrapper.remove();
        alert('Ошибка сети при загрузке видео.');
      };

      xhr.onabort = () => {
        progressWrapper.remove();
      };

      xhr.send(formData);
    });

    input.click();
  };

  const insertPDF = () => {
    const MAX_SIZE = 50 * 1024 * 1024;
    const selection = window.getSelection();
    let savedRange = null;

    if (selection && selection.rangeCount > 0) {
      const candidate = selection.getRangeAt(0);
      if (root.contains(candidate.commonAncestorContainer)) {
        savedRange = candidate.cloneRange();
      }
    }

    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.pdf,application/pdf';

    input.addEventListener('change', () => {
      const file = input.files && input.files[0];
      if (!file) return;

      if (!file.name.toLowerCase().endsWith('.pdf')) {
        alert('Поддерживаются только PDF-файлы.');
        return;
      }

      if (file.size === 0 || file.size > MAX_SIZE) {
        alert('Размер PDF должен быть от 1 байта до 50 МиБ.');
        return;
      }

      if (!state.csrf) {
        alert('Сессия не готова. Обновите страницу и войдите снова.');
        return;
      }

      const progressWrapper = document.createElement('div');
      progressWrapper.contentEditable = 'false';
      progressWrapper.style.cssText =
        'margin:16px 0;padding:16px;background:#f9fafb;' +
        'border-radius:8px;border:1px solid #e5e7eb;';

      const progressText = document.createElement('div');
      progressText.textContent = 'Загрузка PDF: 0%';
      progressText.style.cssText = 'font-size:14px;margin-bottom:8px;';

      const progressBar = document.createElement('progress');
      progressBar.max = 100;
      progressBar.value = 0;
      progressBar.style.width = '100%';

      progressWrapper.append(progressText, progressBar);
      root.appendChild(progressWrapper);

      const formData = new FormData();
      formData.append('pdf', file);

      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/pdfs/upload', true);
      xhr.withCredentials = true;
      xhr.setRequestHeader('X-CSRF-Token', state.csrf);

      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable) return;
        const percent = Math.round(event.loaded / event.total * 100);
        progressText.textContent = `Загрузка PDF: ${percent}%`;
        progressBar.value = percent;
      };

      xhr.onload = () => {
        if (xhr.status < 200 || xhr.status >= 300) {
          progressWrapper.remove();
          let message = `Ошибка загрузки PDF (HTTP ${xhr.status})`;
          try {
            const error = JSON.parse(xhr.responseText);
            if (error.error) message += ': ' + error.error;
          } catch (_) {}
          alert(message);
          return;
        }

        let data;
        try {
          data = JSON.parse(xhr.responseText);
          if (!data.id ||
              !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(data.id) ||
              data.url !== `/api/pdfs/${data.id}`) {
            throw new Error('Invalid PDF response');
          }
        } catch (_) {
          progressWrapper.remove();
          alert('Сервер вернул некорректный ответ PDF.');
          return;
        }

        progressWrapper.remove();

        const marker = document.createElement('div');
        marker.setAttribute('data-pdf-id', data.id.toLowerCase());
        marker.contentEditable = 'false';
        marker.style.cssText =
          'padding:16px;margin:12px 0;border:1px solid #d1d5db;' +
          'border-radius:8px;background:#f8fafc;';
        marker.textContent = `📄 PDF: ${data.filename || file.name}`;

        const paragraph = document.createElement('p');
        paragraph.appendChild(document.createElement('br'));

        root.focus();
        if (savedRange && root.contains(savedRange.commonAncestorContainer)) {
          savedRange.deleteContents();
          savedRange.insertNode(marker);
        } else {
          root.appendChild(marker);
        }
        marker.after(paragraph);

        const range = document.createRange();
        range.selectNodeContents(paragraph);
        range.collapse(true);
        const currentSelection = window.getSelection();
        currentSelection.removeAllRanges();
        currentSelection.addRange(range);

        root.dispatchEvent(new Event('input', { bubbles: true }));
      };

      xhr.onerror = () => {
        progressWrapper.remove();
        alert('Ошибка сети при загрузке PDF.');
      };

      xhr.onabort = () => progressWrapper.remove();
      xhr.send(formData);
    });

    input.click();
  };

  // Media uploads are disabled until encrypted v4 attachment storage is implemented.
  btn('</>', 'Блок кода', insertCode);

  return {
    toolbar,
    root,
    insertImage,
    insertTable,
    insertCode,
    insertVideo,
    insertPDF,
    getHTML() {
      root.querySelectorAll('pre[data-lang]').forEach(pre => {
        if (!pre.querySelector('code')) {
          const code = document.createElement('code');
          code.textContent = pre.textContent;
          pre.textContent = '';
          pre.append(code);
        }
      });
      const copy = root.cloneNode(true);

      copy.querySelectorAll(importedMarkerSelector)
        .forEach(marker => {
          marker.removeAttribute('contenteditable');
        });

      const pdfIdPattern =
        /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

      copy.querySelectorAll('div[data-pdf-id]').forEach(marker => {
        const pdfId = marker.getAttribute('data-pdf-id');
        if (!pdfId || !pdfIdPattern.test(pdfId)) return;

        const cleanMarker = document.createElement('div');
        cleanMarker.setAttribute('data-pdf-id', pdfId.toLowerCase());
        marker.replaceWith(cleanMarker);
      });

      return copy.innerHTML;
    },
    setHTML(html) {
      root.innerHTML = html;
      restorePDFMarkers();
      restoreImportedListMarkers();
    },
  };
}
