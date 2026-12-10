import { el } from '../app.js';
import { request as api, errorText } from './testing.js';

const BASE = '/api/admin/video-storage/migrations';

const ACTIVE = new Set([
  'pending',
  'copying',
  'verifying',
  'switching',
]);

const STATUSES = {
  pending: 'Ожидает запуска',
  copying: 'Копирование файлов',
  verifying: 'Проверка целостности',
  switching: 'Переключение хранилища',
  completed: 'Завершён',
  failed: 'Ошибка',
  cancelled: 'Отменён',
};

const ROOTS = {
  legacy_video: 'Стандартное хранилище видео',
  legacy_hls: 'Стандартное хранилище HLS',
  managed_video: 'Настраиваемое хранилище видео',
  managed_hls: 'Настраиваемое хранилище HLS',
};

const ERRORS = {
  cleanup_grace_period:
    'Период ожидания перед удалением ещё не завершён.',
  cleanup_source_active:
    'Старый каталог снова используется как активный.',
  cleanup_source_referenced:
    'На старые файлы ещё существуют ссылки.',
  storage_migration_active:
    'Выполняется другой перенос.',
  storage_read_only:
    'Хранилище доступно только для чтения.',
  filesystem_error:
    'Ошибка файловой системы.',
  migration_worker_busy:
    'Фоновый обработчик занят. Повторите позднее.',
};

export function migrationProgress(job) {
  if (job.status === 'completed') return 100;

  const total = Number(job.total_bytes);
  const copied = Number(job.copied_bytes);

  if (!Number.isFinite(total)
      || !Number.isFinite(copied)
      || total <= 0
      || copied < 0) {
    return 0;
  }

  return Math.min(
    99,
    Math.max(0, Math.floor(copied / total * 100))
  );
}

export function migrationActions(job) {
  return {
    cancel: ACTIVE.has(job.status),
    retry: ['failed', 'cancelled'].includes(job.status),
    cleanup: job.status === 'completed'
      && (
        job.cleanup_retained_files === undefined
        || Number(job.cleanup_retained_files) > 0
      ),
  };
}

function formatBytes(value) {
  let size = Number(value);

  if (!Number.isFinite(size) || size < 0) {
    return 'Нет данных';
  }

  const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'];
  let index = 0;

  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index++;
  }

  return `${size.toFixed(index ? 1 : 0)} ${units[index]}`;
}

function formatDate(value) {
  if (!value) return '—';

  const date = new Date(value);

  return Number.isNaN(date.getTime())
    ? '—'
    : date.toLocaleString('ru-RU');
}

function location(root, path) {
  return `${ROOTS[root] || root || '—'} /${path || ''}`;
}

function message(error) {
  return ERRORS[error?.message]
    || ERRORS[error?.code]
    || errorText(error);
}

export function renderMigrationHistory({
  onCompleted = async () => {},
} = {}) {
  const content = el('div', {});
  const status = el('div', {
    class: 'cm-notice',
    'aria-live': 'polite',
  });

  let loading = false;
  let busy = false;
  let timer = null;
  let disposed = false;
  let previous = new Map();

  function notify(text, failed = false) {
    status.textContent = text;
    status.className = failed
      ? 'cm-notice is-error'
      : 'cm-notice';
  }

  function button(label, action, dangerous = false) {
    const control = el('button', {
      type: 'button',
      class: 'btn secondary',
      style: dangerous
        ? 'margin:4px;color:#b91c1c;'
        : 'margin:4px;',
      onclick: async () => {
        if (busy || disposed) return;

        busy = true;
        control.disabled = true;

        try {
          await action();
        } catch (error) {
          notify(message(error), true);
        } finally {
          busy = false;
          control.disabled = false;
        }
      },
    }, label);

    return control;
  }

  async function operate(job, operation) {
    const id = String(job.id);

    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)) {
      throw new Error('Некорректный идентификатор переноса');
    }

    let body = {};

    if (operation === 'cancel') {
      if (!window.confirm(
        'Отменить перенос? Исходные файлы будут сохранены.'
      )) return;
    }

    if (operation === 'retry') {
      if (!window.confirm(
        'Повторно запустить перенос?'
      )) return;
    }

    if (operation === 'cleanup') {
      if (!window.confirm(
        'Удалить проверенные старые копии видео? ' +
        'Операция необратима. Сервер дополнительно ' +
        'проверит безопасность удаления.'
      )) return;

      const confirmation = window.prompt(
        'Для подтверждения введите УДАЛИТЬ'
      );

      if (confirmation !== 'УДАЛИТЬ') return;

      body = {
        confirmation: 'DELETE_OLD_COPIES',
      };
    }

    let result;
    let processedTotal = 0;

    do {
      if (disposed || !root.isConnected) return;

      result = await api(
        'POST',
        `${BASE}/${id}/${operation}`,
        { ...body }
      );

      if (!result || result.error) {
        throw new Error(
          result?.error || 'Операция не выполнена'
        );
      }

      if (operation !== 'cleanup') break;

      const processed = result.processed;
      const batchSize = result.batch_size;

      if (
        !Number.isSafeInteger(processed) ||
        !Number.isSafeInteger(batchSize) ||
        batchSize < 1 ||
        processed < 0 ||
        processed > batchSize
      ) {
        throw new Error(
          'Некорректный результат очистки'
        );
      }

      processedTotal += processed;

      if (disposed || !root.isConnected) return;

      notify(
        `Очистка: обработано файлов ${processedTotal}.`
      );

      if (processed < batchSize) break;

      // Yield between requests and stop if the view
      // has been closed or replaced.
      await new Promise(resolve =>
        setTimeout(resolve, 100)
      );

    } while (!disposed && root.isConnected);

    while (loading && !disposed) {
      await new Promise(resolve =>
        setTimeout(resolve, 25)
      );
    }

    if (disposed) return;

    await reload(true);

    if (operation === 'cleanup') {
      notify(
        `Очистка завершена. Обработано файлов: ${processedTotal}.`
      );
    } else {
      notify(
        operation === 'cancel'
          ? 'Перенос отменён.'
          : 'Повторный перенос запущен.'
      );
    }
  }

  function renderJob(job) {
    const progress = migrationProgress(job);
    const actions = migrationActions(job);

    const bar = el('progress', {
      max: '100',
      value: String(progress),
      'aria-label': 'Прогресс переноса',
      style: 'width:100%;height:18px;',
    });

    const card = el('article', {
      style:
        'border:1px solid #8885;' +
        'border-radius:8px;padding:12px;margin:10px 0;' +
        'overflow-wrap:anywhere;',
    },
      el('strong', {},
        job.kind === 'hls'
          ? 'Перенос потокового видео (HLS)'
          : 'Перенос оригиналов видео'),
      el('p', {},
        `Статус: ${STATUSES[job.status] || job.status}`),
      el('p', {},
        `Откуда: ${location(job.source_root, job.source_path)}`),
      el('p', {},
        `Куда: ${location(job.target_root, job.target_path)}`),
      bar,
      el('p', {}, `Прогресс: ${progress}%`),
      el('p', {},
        `Файлы: ${job.copied_files ?? 0} / ${job.total_files ?? 0}`),
      el('p', {},
        `Объём: ${formatBytes(job.copied_bytes)} / ` +
        formatBytes(job.total_bytes)),
      el('p', {},
        `Создан: ${formatDate(job.created_at)}`),
      el('p', {},
        `Завершён: ${formatDate(job.finished_at)}`)
    );

    if (job.error_code) {
      card.append(el('p', {
        class: 'cm-notice is-error',
      }, `Ошибка: ${ERRORS[job.error_code] || job.error_code}`));
    }

    if (actions.cancel) {
      card.append(button(
        'Отменить перенос',
        () => operate(job, 'cancel')
      ));
    }

    if (actions.retry) {
      card.append(button(
        'Повторить перенос',
        () => operate(job, 'retry')
      ));
    }

    if (job.status === 'completed'
        && job.cleanup_retained_files !== undefined) {
      card.append(
        el('p', {},
          `Удалено старых копий: ${
            job.cleanup_deleted_files ?? 0
          }`),
        el('p', {},
          `Осталось старых копий: ${
            job.cleanup_retained_files
          }`),
        el('p', {},
          `Освобождено: ${
            formatBytes(job.cleanup_deleted_bytes ?? 0)
          }`)
      );

      if (Number(job.cleanup_retained_files) === 0) {
        card.append(el('p', {},
          'В журнале переноса нет оставшихся старых копий.'));
      }
    }

    if (actions.cleanup) {
      card.append(
        el('p', {},
          'Удаление старых копий выполняется только ' +
          'после отдельного подтверждения и проверки сервером.'),
        button(
          'Удалить старые копии',
          () => operate(job, 'cleanup'),
          true
        )
      );
    }

    return card;
  }

  function schedule() {
    clearTimeout(timer);

    if (disposed) return;

    timer = setTimeout(async () => {
      if (!root.isConnected) {
        dispose();
        return;
      }

      if (!busy) await reload();

      if (!disposed) schedule();
    }, 5000);
  }

  async function reload(force = false) {
    if (disposed || loading || (busy && !force)) return;

    loading = true;

    try {
      const data = await api('GET', BASE);

      if (disposed || (busy && !force)) return;

      if (!Array.isArray(data?.jobs)) {
        throw new Error('Не удалось получить историю переносов');
      }

      const jobs = data.jobs;

      const completed = jobs.some(job =>
        job.status === 'completed'
        && previous.has(job.id)
        && ACTIVE.has(previous.get(job.id))
      );

      previous = new Map(
        jobs.map(job => [job.id, job.status])
      );

      content.replaceChildren(
        ...(jobs.length
          ? jobs.map(renderJob)
          : [el('p', {}, 'Переносов пока нет')])
      );

      if (completed) {
        await onCompleted();
      }

    } catch (error) {
      if (!disposed) notify(message(error), true);
    } finally {
      loading = false;
    }
  }

  function dispose() {
    disposed = true;
    clearTimeout(timer);
  }

  const root = el('section', {
    class: 'cm-card',
    style: 'margin:12px 0;',
  },
    el('h3', {}, 'История переносов'),
    el('p', {},
      'Автоматическое обновление каждые 5 секунд.'),
    button('Обновить историю', () => reload(true)),
    status,
    content
  );

  reload();
  schedule();

  return {
    element: root,
    reload,
    dispose,
  };
}
