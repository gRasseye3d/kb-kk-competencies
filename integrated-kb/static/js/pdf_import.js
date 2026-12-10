const BASE = '/api/pdf-imports';
const MAX_SIZE = 50 * 1024 * 1024;
const MAX_REVISION = 2147483647;

const UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const STATUSES = new Set([
  'queued',
  'processing',
  'ready',
  'failed',
  'cancelled',
  'expired',
  'saved',
]);

const STATUS_LABELS = {
  queued: 'Документ ожидает обработки',
  processing: 'Выполняется конвертация PDF',
  ready: 'Конвертация завершена',
  failed: 'Не удалось конвертировать PDF',
  cancelled: 'Импорт отменён',
  expired: 'Срок хранения импорта истёк',
  saved: 'Документ сохранён в статье',
};

function requireUUID(value) {
  if (typeof value !== 'string' || !UUID.test(value)) {
    throw new Error('Некорректный идентификатор PDF-импорта.');
  }
  return value;
}

function requireRevision(value) {
  if (!Number.isInteger(value) ||
      value < 0 ||
      value > MAX_REVISION) {
    throw new Error('Некорректная ревизия PDF-импорта.');
  }
  return value;
}

function requireCSRF(value) {
  if (typeof value !== 'string' || !value) {
    throw new Error('Сессия недоступна. Войдите в систему повторно.');
  }
  return value;
}

export function validatePDFFile(file) {
  if (!file ||
      typeof file.name !== 'string' ||
      !file.name.toLowerCase().endsWith('.pdf')) {
    throw new Error('Выберите PDF-документ.');
  }

  if (!Number.isInteger(file.size) ||
      file.size < 1 ||
      file.size > MAX_SIZE) {
    throw new Error('Размер PDF должен быть от 1 байта до 50 МиБ.');
  }

  return file;
}

function httpError(status, payload) {
  const messages = {
    401: 'Сессия завершена. Войдите в систему повторно.',
    403: 'Недостаточно прав для импорта PDF.',
    404: 'Импорт не найден или недоступен.',
    409: 'Импорт изменился. Обновите его состояние.',
    410: 'Срок хранения импорта истёк.',
    413: 'Документ превышает допустимый размер.',
    429: 'Достигнут лимит активных импортов PDF.',
  };

  const error = new Error(
    messages[status] ||
    (status >= 500
      ? 'Внутренняя ошибка сервера.'
      : 'Ошибка PDF-импорта (HTTP ' + status + ').')
  );

  error.status = status;
  error.code = payload?.code;

  return error;
}

function validateStatus(data, expectedId = null) {
  if (!data || typeof data !== 'object') {
    throw new Error('Некорректный ответ сервера.');
  }

  requireUUID(data.id);
  requireUUID(data.pdf_id);
  requireUUID(data.space_id);
  requireRevision(data.revision);

  if (expectedId !== null && data.id !== expectedId) {
    throw new Error('Идентификатор импорта не совпадает.');
  }

  if (!STATUSES.has(data.status)) {
    throw new Error('Неизвестное состояние PDF-импорта.');
  }

  return data;
}

export function createPDFImportClient({
  getCSRF,
  fetchImpl = (...args) => fetch(...args),
  xhrFactory = () => new XMLHttpRequest(),
} = {}) {
  if (typeof getCSRF !== 'function') {
    throw new Error('Не задан источник CSRF-токена.');
  }

  async function request(method, url, body, signal) {
    const headers = {
      Accept: 'application/json',
    };

    if (method !== 'GET') {
      headers['X-CSRF-Token'] = requireCSRF(getCSRF());
    }

    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }

    const response = await fetchImpl(url, {
      method,
      headers,
      credentials: 'same-origin',
      signal,
      body: body === undefined
        ? undefined
        : JSON.stringify(body),
    });

    const data = await response.json().catch(() => null);

    if (!response.ok) {
      throw httpError(response.status, data);
    }

    if (!data || typeof data !== 'object') {
      throw new Error('Сервер вернул некорректный ответ.');
    }

    return data;
  }

  function upload(file, spaceId, {
    onProgress = () => {},
    signal,
  } = {}) {
    validatePDFFile(file);
    requireUUID(spaceId);

    const csrf = requireCSRF(getCSRF());

    return new Promise((resolve, reject) => {
      if (signal?.aborted) {
        reject(new DOMException('Aborted', 'AbortError'));
        return;
      }

      const xhr = xhrFactory();
      const abort = () => xhr.abort();

      const cleanup = () => {
        signal?.removeEventListener('abort', abort);
      };

      const form = new FormData();
      form.append('pdf', file);

      xhr.open(
        'POST',
        BASE + '?space_id=' + encodeURIComponent(spaceId),
        true,
      );

      xhr.withCredentials = true;
      xhr.timeout = 180000;

      xhr.setRequestHeader('X-CSRF-Token', csrf);

      xhr.upload.onprogress = event => {
        if (event.lengthComputable && event.total > 0) {
          onProgress(Math.min(
            100,
            Math.round(event.loaded / event.total * 100),
          ));
        }
      };

      xhr.onload = () => {
        cleanup();

        let data;

        try {
          data = JSON.parse(xhr.responseText);
        } catch (_) {
          data = null;
        }

        if (xhr.status !== 202) {
          reject(httpError(xhr.status, data));
          return;
        }

        try {
          if (!data || typeof data !== 'object') {
            throw new Error('Некорректный ответ загрузки.');
          }

          requireUUID(data.id);

          if (data.space_id !== undefined &&
              data.space_id !== spaceId) {
            throw new Error('Пространство импорта не совпадает.');
          }

          resolve(data);
        } catch (error) {
          reject(error);
        }
      };

      xhr.onerror = () => {
        cleanup();
        reject(new Error('Ошибка сети при загрузке PDF.'));
      };

      xhr.ontimeout = () => {
        cleanup();
        reject(new Error('Превышено время ожидания загрузки.'));
      };

      xhr.onabort = () => {
        cleanup();
        reject(new DOMException('Aborted', 'AbortError'));
      };

      signal?.addEventListener('abort', abort, { once: true });

      try {
        xhr.send(form);
      } catch (error) {
        cleanup();
        reject(error);
      }
    });
  }

  async function status(id, signal) {
    requireUUID(id);

    return validateStatus(
      await request('GET', BASE + '/' + id, undefined, signal),
      id,
    );
  }

  async function preview(id, signal) {
    requireUUID(id);

    const data = validateStatus(
      await request(
        'GET',
        BASE + '/' + id + '/preview',
        undefined,
        signal,
      ),
      id,
    );

    if (data.status !== 'ready' ||
        typeof data.html !== 'string' ||
        !data.html.length ||
        Array.from(data.html).length > 500000 ||
        !Array.isArray(data.warnings) ||
        !Array.isArray(data.scan_candidates) ||
        !Array.isArray(data.excluded_scan_pages) ||
        data.pdf_url !== '/api/pdfs/' + data.pdf_id) {
      throw new Error('Некорректный предпросмотр PDF.');
    }

    return data;
  }

  async function review(id, revision, pages, signal) {
    requireUUID(id);
    requireRevision(revision);

    if (!Array.isArray(pages) ||
        pages.length > 300 ||
        new Set(pages).size !== pages.length ||
        pages.some(page =>
          !Number.isInteger(page) ||
          page < 1 ||
          page > 300
        )) {
      throw new Error('Некорректный список страниц.');
    }

    const data = await request(
      'POST',
      BASE + '/' + id + '/review',
      {
        revision,
        confirmed_pages: pages,
      },
      signal,
    );

    if (data.id !== id ||
        data.status !== 'ready' ||
        data.revision !== revision + Number(pages.length > 0)) {
      throw new Error('Некорректный ответ проверки страниц.');
    }

    requireRevision(data.revision);

    return data;
  }

  async function cancel(id, revision, signal) {
    requireUUID(id);
    requireRevision(revision);

    const data = await request(
      'DELETE',
      BASE + '/' + id + '?revision=' + revision,
      undefined,
      signal,
    );

    if (data.id !== id || data.status !== 'cancelled') {
      throw new Error('Сервер не подтвердил отмену импорта.');
    }

    return data;
  }

  return {
    upload,
    status,
    preview,
    review,
    cancel,
  };
}

export function collectPendingRevisions(html, imports, spaceId) {
  const template = document.createElement('template');
  template.innerHTML = html;

  const pdfIds = new Set(
    Array.from(
      template.content.querySelectorAll('div[data-pdf-id]'),
      node => node.getAttribute('data-pdf-id').toLowerCase(),
    ),
  );

  const imageIds = new Set(
    Array.from(
      template.content.querySelectorAll('img[src]'),
      node => node.getAttribute('src'),
    ),
  );

  const revisions = {};

  for (const item of imports.values()) {
    const hasPDF = pdfIds.has(item.pdf_id);

    const hasImage = item.imageUrls.some(
      url => imageIds.has(url),
    );

    if (!hasPDF && !hasImage) continue;

    if (!hasPDF) {
      throw new Error(
        'Для импортированных изображений необходимо сохранить оригинальный PDF.',
      );
    }

    if (item.space_id !== spaceId) {
      throw new Error(
        'Импортированный PDF принадлежит другому пространству.',
      );
    }

    revisions[requireUUID(item.id)] =
      requireRevision(item.revision);
  }

  return revisions;
}

export function createPendingImport(preview) {
  validateStatus(preview);

  if (preview.status !== 'ready') {
    throw new Error('Импорт ещё не готов.');
  }

  const template = document.createElement('template');
  template.innerHTML = preview.html;

  const pdfIds = new Set(
    Array.from(
      template.content.querySelectorAll('div[data-pdf-id]'),
      node => node.getAttribute('data-pdf-id'),
    ),
  );

  if (pdfIds.size !== 1 || !pdfIds.has(preview.pdf_id)) {
    throw new Error('В результате отсутствует оригинальный PDF.');
  }

  const imageUrls = Array.from(
    template.content.querySelectorAll('img'),
    node => node.getAttribute('src'),
  );

  if (imageUrls.some(url =>
    typeof url !== 'string' ||
    !url.startsWith('/api/pdf-images/') ||
    !UUID.test(url.slice('/api/pdf-images/'.length))
  )) {
    throw new Error('Некорректная ссылка на изображение PDF.');
  }

  return {
    id: preview.id,
    pdf_id: preview.pdf_id,
    space_id: preview.space_id,
    revision: preview.revision,
    imageUrls: [...new Set(imageUrls)],
  };
}

function element(tag, className, text) {
  const node = document.createElement(tag);

  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;

  return node;
}

function button(text, secondary = false) {
  const node = element(
    'button',
    secondary ? 'btn secondary' : 'btn',
    text,
  );

  node.type = 'button';

  return node;
}

export function openPDFImport({
  client,
  spaceId,
  onApply,
  isActive = () => true,
  onClose = () => {},
}) {
  requireUUID(spaceId);

  const controller = new AbortController();
  const signal = controller.signal;

  let current = null;
  let currentPreview = null;
  let timer = null;
  let busy = false;
  let closed = false;

  const modal = element('div', 'modal-backdrop');
  const box = element('div', 'modal pdf-import-modal');

  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  box.setAttribute('aria-label', 'Импорт статьи из PDF');

  const heading = element('h2', '', 'Импорт статьи из PDF');

  const description = element(
    'p',
    'pdf-import-muted',
    'Документ будет преобразован в редактируемую статью. Оригинальный PDF сохранится вместе с ней.',
  );

  const fileArea = element('div', 'pdf-import-file-area');
  const fileInput = element('input');

  fileInput.type = 'file';
  fileInput.accept = '.pdf,application/pdf';
  fileInput.setAttribute('aria-label', 'Выберите PDF-документ');

  fileArea.append(
    fileInput,
    element('p', 'pdf-import-muted', 'До 50 МиБ, до 300 страниц'),
  );

  const statusText = element(
    'p',
    'pdf-import-status',
    'Выберите документ для конвертации.',
  );

  statusText.setAttribute('role', 'status');
  statusText.setAttribute('aria-live', 'polite');

  const progress = element('progress', 'pdf-import-progress');
  progress.max = 100;
  progress.value = 0;
  progress.hidden = true;

  const details = element('div', 'pdf-import-details');
  const actions = element('div', 'pdf-import-actions');

  const startButton = button('Конвертировать');
  const refreshButton = button('Обновить состояние', true);
  const reviewButton = button('Исключить выбранные сканы', true);
  const applyButton = button('Добавить в статью');
  const cancelButton = button('Отмена', true);
  const closeButton = button('Закрыть окно', true);

  refreshButton.hidden = true;
  reviewButton.hidden = true;
  applyButton.hidden = true;

  actions.append(
    closeButton,
    cancelButton,
    refreshButton,
    reviewButton,
    startButton,
    applyButton,
  );

  box.append(
    heading,
    description,
    fileArea,
    statusText,
    progress,
    details,
    actions,
  );

  modal.append(box);

  const host = document.getElementById('modalRoot');

  if (!host) {
    throw new Error('Контейнер модальных окон недоступен.');
  }

  host.append(modal);

  const previousFocus = document.activeElement;

  function alive() {
    return !closed && !signal.aborted && isActive();
  }

  function stopTimer() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  function close() {
    if (closed) return;

    closed = true;
    stopTimer();
    controller.abort();
    observer.disconnect();
    window.removeEventListener('hashchange', routeChanged);
    modal.remove();

    if (previousFocus?.isConnected) {
      previousFocus.focus();
    }

    onClose();
  }

  function routeChanged() {
    if (!isActive()) close();
  }

  const observer = new MutationObserver(() => {
    if (!isActive() || !modal.isConnected) close();
  });

  observer.observe(document.body, {
    childList: true,
    subtree: true,
  });

  window.addEventListener('hashchange', routeChanged);

  function setBusy(value) {
    busy = value;

    startButton.disabled = value;
    refreshButton.disabled = value;
    reviewButton.disabled = value;
    applyButton.disabled = value;
    cancelButton.disabled = value;
    fileInput.disabled = value || Boolean(current);
  }

  function showError(error) {
    if (!alive() || error.name === 'AbortError') return;

    statusText.textContent = error.message;
    statusText.classList.add('pdf-import-error');
    progress.hidden = true;

    if (current) {
      refreshButton.hidden = false;
      applyButton.hidden = true;
      reviewButton.hidden = true;
      currentPreview = null;
      details.replaceChildren();
    }
  }

  function showStatus(text) {
    statusText.classList.remove('pdf-import-error');
    statusText.textContent = text;
  }

  function showPreview(data) {
    currentPreview = data;

    details.replaceChildren();

    details.append(
      element('h3', '', data.title || 'Результат конвертации'),
      element('p', 'pdf-import-muted',
        'Страниц: ' + data.page_count),
    );

    if (data.warnings.length) {
      const warnings = element('details', 'pdf-import-warnings');

      warnings.append(
        element(
          'summary',
          '',
          'Предупреждения (' + data.warnings.length + ')',
        ),
      );

      const list = element('ul');

      for (const warning of data.warnings) {
        list.append(element('li', '', String(warning)));
      }

      warnings.append(list);
      details.append(warnings);
    }

    const excluded = new Set(data.excluded_scan_pages);

    const candidates = data.scan_candidates.filter(
      item => item.eligible === true &&
        Number.isInteger(item.page_number) &&
        item.page_number >= 1 &&
        item.page_number <= data.page_count &&
        !excluded.has(item.page_number),
    );

    if (candidates.length) {
      const scans = element('div', 'pdf-import-scans');

      scans.append(
        element('h3', '', 'Возможные сканированные страницы'),
        element(
          'p',
          'pdf-import-muted',
          'Отметьте только те сканы, которые действительно нужно исключить. По умолчанию все изображения сохраняются.',
        ),
      );

      for (const candidate of candidates) {
        const label = element('label', 'pdf-import-scan-row');
        const checkbox = element('input');

        checkbox.type = 'checkbox';
        checkbox.value = String(candidate.page_number);
        checkbox.className = 'pdf-import-scan-checkbox';

        label.append(
          checkbox,
          element(
            'span',
            '',
            'Страница ' + candidate.page_number +
            ': ' + candidate.reason,
          ),
        );

        scans.append(label);
      }

      details.append(scans);
    }

    if (excluded.size) {
      details.append(element(
        'p',
        'pdf-import-muted',
        'Исключённые страницы: ' +
          [...excluded].sort((a, b) => a - b).join(', '),
      ));
    }

    // The preview is produced and sanitized by the server.
    // Use an isolated iframe for displaying the result.
    const frame = element('iframe', 'pdf-import-preview');

    frame.title = 'Предпросмотр преобразованной статьи';
    frame.setAttribute('sandbox', 'allow-same-origin');

    frame.srcdoc =
      '<!doctype html><html lang="ru"><head>' +
      '<meta charset="utf-8">' +
      '<meta http-equiv="Content-Security-Policy" ' +
      'content="default-src \'none\'; img-src \'self\'; ' +
      'style-src \'unsafe-inline\'; base-uri \'none\'; ' +
      'form-action \'none\'">' +
      '<style>' +
      'body{font:15px/1.6 system-ui,sans-serif;color:#1f2937;padding:16px;overflow-wrap:anywhere}' +
      'img{max-width:100%;height:auto}' +
      'table{border-collapse:collapse;max-width:100%}' +
      'td,th{border:1px solid #d1d5db;padding:8px}' +
      'figure{margin:16px 0}' +
      'pre{white-space:pre-wrap}' +
      'div[data-pdf-id]{padding:12px;background:#f1f5f9;border-radius:6px}' +
      'div[data-pdf-id]:empty::before{content:"Оригинальный PDF прилагается"}' +
      '</style></head><body>' +
      data.html +
      '</body></html>';

    details.append(frame);

    const original = element(
      'a',
      '',
      'Открыть оригинальный PDF',
    );

    original.href = '/api/pdfs/' + data.pdf_id;
    original.target = '_blank';
    original.rel = 'noopener noreferrer';

    details.append(original);

    reviewButton.hidden = candidates.length === 0;
    applyButton.hidden = false;
    refreshButton.hidden = false;
    startButton.hidden = true;
    progress.hidden = true;
  }

  async function refresh() {
    stopTimer();

    if (!alive() || !current || busy) return;

    setBusy(true);

    try {
      const data = await client.status(current.id, signal);

      if (!alive()) return;

      if (data.space_id !== spaceId) {
        throw new Error('Пространство импорта не совпадает.');
      }

      current = data;

      showStatus(STATUS_LABELS[data.status]);

      if (data.status === 'ready') {
        const result = await client.preview(data.id, signal);

        if (!alive()) return;

        if (result.space_id !== spaceId ||
            result.pdf_id !== data.pdf_id) {
          throw new Error('Материалы импорта не совпадают.');
        }

        current = result;
        showPreview(result);

      } else if (
        data.status === 'queued' ||
        data.status === 'processing'
      ) {
        progress.hidden = false;
        progress.removeAttribute('value');
        refreshButton.hidden = false;

        timer = setTimeout(refresh, 1500);

      } else {
        progress.hidden = true;
        currentPreview = null;
        details.replaceChildren();
        applyButton.hidden = true;
        reviewButton.hidden = true;
        refreshButton.hidden = false;
      }

    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }
  }

  startButton.addEventListener('click', async () => {
    if (busy || !alive() || current) return;

    setBusy(true);

    let uploaded = false;

    try {
      const file = validatePDFFile(fileInput.files?.[0]);

      progress.hidden = false;
      progress.value = 0;

      showStatus('Загрузка PDF: 0%');

      current = await client.upload(file, spaceId, {
        signal,
        onProgress: percent => {
          if (!alive()) return;

          progress.value = percent;
          showStatus('Загрузка PDF: ' + percent + '%');
        },
      });

      uploaded = true;
      startButton.hidden = true;

    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }

    if (uploaded && alive()) await refresh();
  });

  refreshButton.addEventListener('click', refresh);

  reviewButton.addEventListener('click', async () => {
    if (busy || !alive() || !currentPreview) return;

    const pages = Array.from(
      details.querySelectorAll(
        '.pdf-import-scan-checkbox:checked',
      ),
      node => Number(node.value),
    );

    if (!pages.length) {
      showStatus('Выберите страницы для исключения.');
      return;
    }

    if (!confirm(
      'Исключить изображения выбранных страниц из результата?',
    )) return;

    setBusy(true);

    let reviewed = false;

    try {
      await client.review(
        currentPreview.id,
        currentPreview.revision,
        pages,
        signal,
      );

      reviewed = true;
      currentPreview = null;
      applyButton.hidden = true;

    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }

    if (reviewed && alive()) await refresh();
  });

  applyButton.addEventListener('click', async () => {
    if (busy || !alive() || !currentPreview) return;

    if (details.querySelector(
      '.pdf-import-scan-checkbox:checked',
    )) {
      showStatus(
        'Сначала примените исключение выбранных сканов или снимите отметки.',
      );
      return;
    }

    setBusy(true);

    try {
      const pending = createPendingImport(currentPreview);

      const accepted = await onApply(
        currentPreview,
        pending,
      );

      if (accepted !== false) close();

    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }
  });

  cancelButton.addEventListener('click', async () => {
    if (busy || !alive()) return;

    if (!current) {
      close();
      return;
    }

    if (!confirm('Отменить импорт PDF?')) return;

    stopTimer();
    setBusy(true);

    try {
      // Fetch the latest revision before requesting cancellation.
      const data = await client.status(current.id, signal);

      if (!alive()) return;

      if (['cancelled', 'expired', 'failed', 'saved']
        .includes(data.status)) {
        close();
        return;
      }

      await client.cancel(
        data.id,
        data.revision,
        signal,
      );

      close();

    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }
  });

  closeButton.addEventListener('click', () => {
    if (!alive()) return;

    if ((current || busy) && !confirm(
      'Закрыть окно без подтверждения отмены импорта? ' +
      'Серверное задание может продолжить выполнение. ' +
      'Результат не будет добавлен в статью.'
    )) return;

    close();
  });

  box.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();

      if (busy) {
        closeButton.click();
      } else {
        cancelButton.click();
      }
    }
  });

  fileInput.focus();

  return { close };
}
