import { state, el, api } from '../app.js';

const ERROR_MESSAGES = {
  invalid_password_payload:
    'Некорректный запрос.',
  invalid_password_fields:
    'Проверьте введённые данные.',
  invalid_current_password:
    'Введите текущий пароль.',
  incorrect_current_password:
    'Текущий пароль указан неверно.',
  invalid_password_length:
    'Новый пароль должен содержать от 12 до 128 символов.',
  password_mismatch:
    'Новые пароли не совпадают.',
  password_unchanged:
    'Новый пароль должен отличаться от текущего.',
  common_password:
    'Этот пароль слишком распространён. Придумайте другой.',
  local_password_unavailable:
    'Для вашей учётной записи смена локального пароля недоступна.',
  too_many_password_attempts:
    'Слишком много попыток. Повторите через 15 минут.',
};

function friendlyError(error) {
  const message = String(error?.message || '');

  for (const [code, text] of Object.entries(ERROR_MESSAGES)) {
    if (message.includes(code)) {
      return text;
    }
  }

  if (message.includes('429')) {
    return ERROR_MESSAGES.too_many_password_attempts;
  }

  return 'Не удалось изменить пароль. Проверьте подключение и авторизацию.';
}

function formatChangedAt(value) {
  if (!value) return 'нет данных';

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return 'нет данных';
  }

  return date.toLocaleString('ru-RU');
}

export function createPasswordSecurityCard(profileUser) {
  let saving = false;
  let available = false;
  let minLength = 12;
  let maxLength = 128;

  const current = el('input', {
    id: 'security-current-password',
    type: 'password',
    autocomplete: 'current-password',
    placeholder: 'Введите текущий пароль',
  });

  const next = el('input', {
    id: 'security-new-password',
    type: 'password',
    autocomplete: 'new-password',
    placeholder: 'Введите новый пароль',
  });

  const confirmation = el('input', {
    id: 'security-confirm-password',
    type: 'password',
    autocomplete: 'new-password',
    placeholder: 'Повторите новый пароль',
  });

  const fields = [current, next, confirmation];

  const show = el('input', {
    type: 'checkbox',
    id: 'security-show-passwords',
  });

  const date = el('p', {
    class: 'cm-muted',
  }, 'Последняя смена пароля: загрузка...');

  const status = el('p', {
    id: 'security-password-status',
    role: 'status',
    'aria-live': 'polite',
  });

  const button = el('button', {
    type: 'submit',
    class: 'btn',
    id: 'security-change-password',
  }, 'Изменить пароль');

  const requirements = el('p', {
    class: 'cm-muted',
  }, 'От 12 до 128 символов. Пароль должен отличаться от текущего и не быть распространённым.');

  function setEnabled(enabled) {
    for (const field of fields) {
      field.disabled = !enabled;
    }

    show.disabled = !enabled;
    button.disabled = !enabled;
  }

  function clearPasswords() {
    for (const field of fields) {
      field.value = '';
      field.type = 'password';
    }

    show.checked = false;
  }

  function message(text, success = false) {
    status.textContent = text;
    status.style.color = success ? '#15803d' : '#b91c1c';
  }

  show.addEventListener('change', () => {
    for (const field of fields) {
      field.type = show.checked ? 'text' : 'password';
    }
  });

  const form = el('form', {
    style: 'display:flex;flex-direction:column;gap:10px;',
    autocomplete: 'on',
  },
    el('label', {
      for: 'security-current-password',
    }, 'Текущий пароль'),
    current,

    el('label', {
      for: 'security-new-password',
    }, 'Новый пароль'),
    next,

    el('label', {
      for: 'security-confirm-password',
    }, 'Подтверждение нового пароля'),
    confirmation,

    el('label', {
      for: 'security-show-passwords',
      style: 'display:flex;align-items:center;gap:8px;',
    }, show, 'Показать пароли'),

    requirements,

    el('p', { class: 'cm-muted' },
      'После смены пароля остальные сессии будут завершены. Текущая сессия сохранится.'
    ),

    button,
    status
  );

  form.addEventListener('submit', async event => {
    event.preventDefault();

    if (
      saving ||
      !available ||
      state.user !== profileUser
    ) {
      return;
    }

    if (!current.value) {
      message('Введите текущий пароль.');
      return;
    }

    const length = Array.from(next.value).length;

    if (length < minLength || length > maxLength) {
      message(
        `Новый пароль должен содержать от ${minLength} до ${maxLength} символов.`
      );
      return;
    }

    if (next.value !== confirmation.value) {
      message('Новые пароли не совпадают.');
      return;
    }

    if (current.value === next.value) {
      message('Новый пароль должен отличаться от текущего.');
      return;
    }

    saving = true;
    setEnabled(false);

    status.style.color = '';
    status.textContent = 'Изменение пароля...';

    try {
      const result = await api(
        'PUT',
        '/api/security/password',
        {
          current_password: current.value,
          new_password: next.value,
          confirm_password: confirmation.value,
        }
      );

      if (state.user !== profileUser) return;

      if (!result?.ok) {
        throw new Error(
          result?.error || 'password_change_failed'
        );
      }

      date.textContent =
        'Последняя смена пароля: ' +
        formatChangedAt(result.password_changed_at);

      clearPasswords();

      message(
        'Пароль успешно изменён. Остальные сессии завершены.',
        true
      );

    } catch (error) {
      clearPasswords();

      if (state.user === profileUser) {
        message(friendlyError(error));
      }

    } finally {
      saving = false;

      setEnabled(
        available && state.user === profileUser
      );
    }
  });

  const card = el('div', {
    class: 'card',
    id: 'password-security-card',
  },
    el('h2', {}, 'Безопасность'),
    date,
    el('h3', {}, 'Изменение пароля'),
    form
  );

  setEnabled(false);

  async function loadSettings() {
    try {
      const result = await api(
        'GET',
        '/api/security/password'
      );

      if (state.user !== profileUser) return;

      available =
        result?.can_change_password === true;

      if (
        Number.isInteger(result?.min_length) &&
        Number.isInteger(result?.max_length) &&
        result.min_length >= 12 &&
        result.max_length >= result.min_length
      ) {
        minLength = result.min_length;
        maxLength = result.max_length;
      }

      date.textContent =
        'Последняя смена пароля: ' +
        formatChangedAt(result?.password_changed_at);

      if (!available) {
        message(
          ERROR_MESSAGES.local_password_unavailable
        );
      }

      setEnabled(available);

    } catch {
      if (state.user !== profileUser) return;

      available = false;
      setEnabled(false);

      date.textContent =
        'Последняя смена пароля: недоступна';

      message(
        'Не удалось загрузить настройки безопасности. Обновите страницу.'
      );
    }
  }

  void loadSettings();

  return card;
}
