import { el } from '../app.js';
import { renderMigrationHistory } from './video-storage-migrations.js';
import { request as rawApi, errorText } from './testing.js';

// The shared API helper adds CSRF to its request body.
// Keep the original form payload unchanged.
function api(method, url, body) {
  return rawApi(
    method,
    url,
    body == null ? body : { ...body }
  );
}

const BASE = '/api/admin/video-storage';

const KINDS = {
  video: 'Оригиналы видео',
  hls: 'Потоковое видео (HLS)',
};

const ROOT_NAMES = {
  legacy_video: 'Стандартное хранилище видео',
  legacy_hls: 'Стандартное хранилище HLS',
  managed_video: 'Настраиваемое хранилище видео',
  managed_hls: 'Настраиваемое хранилище HLS',
};

const ERRORS = {
  storage_revision_conflict:
    'Настройки изменились. Обновите раздел.',
  storage_migration_active:
    'Уже выполняется перенос видео.',
  storage_locations_overlap:
    'Каталоги хранения не должны пересекаться.',
  storage_read_only:
    'Каталог доступен только для чтения.',
  directory_unavailable:
    'Каталог недоступен.',
  root_not_configured:
    'Хранилище не настроено на сервере.',
  filesystem_error:
    'Ошибка файловой системы.',
};

function storageError(error) {
  return ERRORS[error?.message]
    || ERRORS[error?.code]
    || errorText(error);
}

export function formatStorageBytes(value) {
  if (value === null || value === undefined) {
    return 'Нет данных';
  }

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

export function validStoragePath(path) {
  if (typeof path !== 'string' || path.length > 1024) {
    return false;
  }

  if (path === '') return true;

  return path.split('/').every(part =>
    /^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$/.test(part)
  );
}

function rootName(key) {
  return ROOT_NAMES[key] || key;
}

function statusMessage(node, message, failed = false) {
  node.textContent = message;
  node.className = failed
    ? 'cm-notice is-error'
    : 'cm-notice';
}

function actionButton(label, action, status, enabled = () => true) {
  const control = el('button', {
    type: 'button',
    class: 'btn secondary',
    style: 'margin:4px;',
    onclick: async () => {
      if (control.disabled) return;

      control.disabled = true;

      try {
        await action();
      } catch (error) {
        statusMessage(status, storageError(error), true);
      } finally {
        control.disabled = !enabled();
      }
    },
  }, label);

  return control;
}

function normalizeSettings(data) {
  const settings = data?.settings;

  if (Array.isArray(settings)) {
    return settings;
  }

  if (settings && typeof settings === 'object') {
    return Object.entries(settings).map(([kind, item]) => ({
      ...item,
      kind,
    }));
  }

  throw new Error('Не удалось получить настройки хранилища');
}

function normalizeRoots(data) {
  const roots = data?.roots;

  if (Array.isArray(roots)) {
    return roots.map(item => ({
      ...item,
      root_key: item.root_key || item.key,
    }));
  }

  if (roots && typeof roots === 'object') {
    return Object.entries(roots).map(([key, item]) => ({
      ...item,
      root_key: key,
    }));
  }

  throw new Error('Не удалось получить каталоги хранения');
}

function storageInfo(location) {
  return el('div', {
    style: 'overflow-wrap:anywhere;margin:8px 0;',
  },
    el('p', {},
      `Хранилище: ${rootName(location.root_key)}`),
    el('p', {},
      `Каталог: ${location.relative_path || '/'}`),
    el('p', {},
      `Состояние: ${location.available
        ? 'Доступно'
        : 'Недоступно'}`),
    el('p', {},
      `Свободно: ${formatStorageBytes(location.free_bytes)}`),
    el('p', {},
      `Объём диска: ${formatStorageBytes(location.total_bytes)}`)
  );
}

function renderLocation(kind, current, roots, reload) {
  const status = el('div', { class: 'cm-notice' });

  const section = el('section', {
    class: 'cm-card',
    style: 'margin:12px 0;',
  }, el('h3', {}, KINDS[kind]));

  section.append(
    el('strong', {}, 'Текущее расположение'),
    storageInfo(current)
  );

  const candidates = roots.filter(root =>
    root.kind === kind
  );

  const rootSelect = el('select', {
    'aria-label': 'Корневой каталог',
  }, ...candidates.map(root =>
    el('option', {
      value: root.root_key,
    }, rootName(root.root_key))
  ));

  rootSelect.value = current.root_key;

  const pathInput = el('input', {
    type: 'text',
    placeholder: 'Например: archive/videos',
    'aria-label': 'Относительный путь',
    style: 'width:100%;box-sizing:border-box;',
  });

  pathInput.value = current.relative_path || '';

  const mode = el('select', {
    'aria-label': 'Режим изменения каталога',
  },
    el('option', { value: 'keep' },
      'Оставить существующие видео'),
    el('option', { value: 'migrate' },
      'Перенести существующие видео')
  );

  const browser = el('div', {
    style: 'margin:8px 0;',
  });

  const validation = el('div', {
    style: 'margin:8px 0;',
  });

  let verified = null;
  let generation = 0;

  function payload() {
    const path = pathInput.value.trim();

    if (!rootSelect.value || !validStoragePath(path)) {
      throw new Error('Укажите допустимый относительный путь');
    }

    return {
      kind,
      root_key: rootSelect.value,
      relative_path: path,
    };
  }

  function invalidate() {
    generation++;
    verified = null;
    validation.replaceChildren();
    browser.replaceChildren();
    save.disabled = true;
  }

  async function browse() {
    const selected = payload();
    const version = ++generation;

    const data = await api(
      'POST',
      BASE + '/directories',
      selected
    );

    if (version !== generation) return;

    browser.replaceChildren();

    browser.append(
      el('strong', {},
        `Каталог: /${selected.relative_path}`)
    );

    if (selected.relative_path) {
      browser.append(actionButton(
        '↑ На уровень выше',
        async () => {
          pathInput.value = selected.relative_path
            .split('/').slice(0, -1).join('/');

          invalidate();
          await browse();
        },
        status
      ));
    }

    const directories = data?.directories;

    if (!Array.isArray(directories)) {
      throw new Error('Не удалось получить список каталогов');
    }

    if (!directories.length) {
      browser.append(el('p', {}, 'Нет вложенных каталогов'));
    }

    for (const entry of directories) {
      const name = typeof entry === 'string'
        ? entry
        : entry.name;

      if (!name || name.includes('/')
          || !validStoragePath(name)) {
        continue;
      }

      browser.append(el('div', {},
        actionButton(
          `📁 ${name}`,
          async () => {
            pathInput.value = [
              selected.relative_path,
              name,
            ].filter(Boolean).join('/');

            invalidate();
            await browse();
          },
          status
        )
      ));
    }
  }

  const check = actionButton(
    'Проверить каталог',
    async () => {
      const selected = payload();
      const version = ++generation;

      verified = null;
      save.disabled = true;

      const result = await api(
        'POST',
        BASE + '/validate',
        selected
      );

      if (version !== generation) return;

      validation.replaceChildren(
        storageInfo({
          ...selected,
          ...result,
        })
      );

      if (!result.available || !result.write_verified) {
        statusMessage(
          status,
          'Каталог недоступен для записи.',
          true
        );

        return;
      }

      verified = JSON.stringify(selected);
      save.disabled = false;

      statusMessage(status, 'Каталог успешно проверен.');
    },
    status
  );

  const save = actionButton(
    'Сохранить настройки',
    async () => {
      const selected = payload();

      if (verified !== JSON.stringify(selected)) {
        throw new Error('Сначала проверьте каталог');
      }

      const revision = Number(current.revision);

      if (!Number.isSafeInteger(revision) || revision < 1) {
        throw new Error('Обновите настройки хранилища');
      }

      if (mode.value === 'migrate') {
        if (!window.confirm(
          'Запустить перенос существующих видео? ' +
          'Старые копии автоматически удалены не будут.'
        )) return;

        await api('POST', BASE + '/migrations', {
          ...selected,
          expected_revision: revision,
        });
      } else {
        if (!window.confirm(
          'Изменить каталог для новых видео? ' +
          'Существующие файлы останутся на прежнем месте.'
        )) return;

        await api('PUT', BASE + '/settings', {
          ...selected,
          expected_revision: revision,
          mode: 'keep',
        });
      }

      verified = null;
      await reload();
    },
    status,
    () => {
      try {
        return verified !== null
          && verified === JSON.stringify(payload());
      } catch {
        return false;
      }
    }
  );

  save.disabled = true;

  rootSelect.addEventListener('change', () => {
    pathInput.value = '';
    invalidate();
  });

  pathInput.addEventListener('input', invalidate);

  section.append(
    el('hr'),
    el('strong', {}, 'Новое расположение'),
    el('p', {}, 'Корневое хранилище'),
    rootSelect,
    el('p', {}, 'Относительный путь внутри хранилища'),
    pathInput,
    el('p', {},
      'Пустой путь означает корневой каталог. ' +
      'Доступны только разрешённые сервером хранилища.'),
    actionButton('Выбрать каталог', browse, status),
    browser,
    check,
    validation,
    el('p', {}, 'Режим изменения'),
    mode,
    el('div', {}, save),
    status
  );

  return section;
}

export function renderVideoStorage() {
  const content = el('div', {});
  const status = el('div', { class: 'cm-notice' });

  let loading = false;
  let history = null;

  async function reload() {
    if (loading) return;

    loading = true;

    try {
      statusMessage(status, 'Загрузка настроек...');

      const [settingsData, rootsData] = await Promise.all([
        api('GET', BASE),
        api('GET', BASE + '/roots'),
      ]);

      const settings = normalizeSettings(settingsData);
      const roots = normalizeRoots(rootsData);

      const sections = Object.keys(KINDS).map(kind => {
        const current = settings.find(item =>
          item.kind === kind
        );

        if (!current) {
          throw new Error(
            `Отсутствуют настройки: ${KINDS[kind]}`
          );
        }

        return renderLocation(
          kind, current, roots, reload
        );
      });

      content.replaceChildren(...sections);
      statusMessage(status, '');
      if (history) await history.reload();

    } catch (error) {
      content.replaceChildren();
      statusMessage(status, storageError(error), true);
    } finally {
      loading = false;
    }
  }

  const root = el('section', {
    class: 'cm-card',
    style: 'margin:12px 0;',
  },
    el('h2', {}, 'Хранилище видео'),
    el('p', {},
      'Настройка каталогов оригиналов и потокового видео.'),
    actionButton('Обновить настройки', reload, status),
    status,
    content
  );

  history = renderMigrationHistory({
    onCompleted: reload,
  });

  root.append(history.element);

  reload();

  return root;
}
