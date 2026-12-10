import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const source = await readFile(
  new URL('../static/js/pdf_import.js', import.meta.url),
  'utf8'
);

const {
  validatePDFFile,
  createPDFImportClient,
} = await import(
  'data:text/javascript;base64,' +
  Buffer.from(source).toString('base64')
);

const ID = '11111111-1111-4111-8111-111111111111';
const PDF = '22222222-2222-4222-8222-222222222222';
const SPACE = '33333333-3333-4333-8333-333333333333';
const OTHER = '44444444-4444-4444-8444-444444444444';

const BASE = '/api/pdf-imports';
const MAX = 50 * 1024 * 1024;

function statusData(overrides = {}) {
  return {
    id: ID,
    pdf_id: PDF,
    space_id: SPACE,
    revision: 3,
    status: 'ready',
    ...overrides,
  };
}

function previewData(overrides = {}) {
  return statusData({
    title: 'PDF article',
    html: `<h1>Article</h1><div data-pdf-id="${PDF}"></div>`,
    warnings: [],
    scan_candidates: [],
    excluded_scan_pages: [],
    pdf_url: '/api/pdfs/' + PDF,
    ...overrides,
  });
}

function harness(payload, httpStatus = 200) {
  const calls = [];

  const client = createPDFImportClient({
    getCSRF: () => 'test-csrf',
    fetchImpl: async (url, options) => {
      calls.push({ url, ...options });

      return {
        ok: httpStatus >= 200 && httpStatus < 300,
        status: httpStatus,
        json: async () => payload,
      };
    },
  });

  return { client, calls };
}

function uploadHarness({
  response = { id: ID, space_id: SPACE },
  status = 202,
  mode = 'success',
  csrf = 'test-csrf',
} = {}) {
  const calls = [];
  const progress = [];

  const xhr = {
    upload: {},
    status,
    responseText: JSON.stringify(response),
    headers: {},

    open(method, url, async) {
      calls.push({ method, url, async });
    },

    setRequestHeader(name, value) {
      this.headers[name] = value;
    },

    send(form) {
      this.form = form;

      if (mode === 'network') {
        this.onerror();
      } else if (mode === 'timeout') {
        this.ontimeout();
      } else if (mode !== 'pending') {
        this.upload.onprogress({
          lengthComputable: true,
          loaded: 50,
          total: 100,
        });

        this.onload();
      }
    },

    abort() {
      this.aborted = true;
      this.onabort();
    },
  };

  const client = createPDFImportClient({
    getCSRF: () => csrf,
    xhrFactory: () => xhr,
  });

  const file = new File(
    ['%PDF-1.7'],
    'example.pdf',
    { type: 'application/pdf' }
  );

  return {
    client,
    xhr,
    file,
    calls,
    progress,
    upload: signal => client.upload(file, SPACE, {
      signal,
      onProgress: value => progress.push(value),
    }),
  };
}

test('accepts PDF extension and valid size boundaries', () => {
  for (const name of ['file.pdf', 'FILE.PDF']) {
    for (const size of [1, MAX]) {
      const file = { name, size };
      assert.equal(validatePDFFile(file), file);
    }
  }
});

test('rejects missing or unsupported PDF files', () => {
  for (const file of [
    null,
    {},
    { name: 'file.docx', size: 10 },
    { name: 'file.pdf.exe', size: 10 },
  ]) {
    assert.throws(() => validatePDFFile(file));
  }
});

test('rejects invalid PDF size', () => {
  for (const size of [0, -1, MAX + 1, NaN, 1.5]) {
    assert.throws(() =>
      validatePDFFile({ name: 'file.pdf', size })
    );
  }
});

test('upload uses multipart PDF, selected space and CSRF', async () => {
  const h = uploadHarness();

  const result = await h.upload();

  assert.equal(result.id, ID);

  assert.deepEqual(h.calls, [{
    method: 'POST',
    url: BASE + '?space_id=' + SPACE,
    async: true,
  }]);

  assert.equal(h.xhr.headers['X-CSRF-Token'], 'test-csrf');
  assert.equal(h.xhr.withCredentials, true);
  assert.equal(h.xhr.form.get('pdf').name, 'example.pdf');
  assert.deepEqual(h.progress, [50]);
});

test('invalid upload input never sends a request', () => {
  const h = uploadHarness();

  assert.throws(() =>
    h.client.upload({ name: 'wrong.txt', size: 10 }, SPACE)
  );

  assert.throws(() =>
    h.client.upload(h.file, '../invalid')
  );

  assert.equal(h.calls.length, 0);
});

test('upload without CSRF never sends a request', () => {
  const h = uploadHarness({ csrf: '' });

  assert.throws(() => h.upload(), /Сессия/);
  assert.equal(h.calls.length, 0);
});

test('upload rejects unexpected success status', async () => {
  const h = uploadHarness({ status: 200 });

  await assert.rejects(h.upload());
});

test('upload rejects invalid or foreign response identity', async () => {
  for (const response of [
    null,
    {},
    { id: 'invalid' },
    { id: ID, space_id: OTHER },
  ]) {
    const h = uploadHarness({ response });
    await assert.rejects(h.upload());
  }
});

test('upload reports network and timeout errors', async () => {
  await assert.rejects(
    uploadHarness({ mode: 'network' }).upload(),
    /Ошибка сети/
  );

  await assert.rejects(
    uploadHarness({ mode: 'timeout' }).upload(),
    /время ожидания/
  );
});

test('aborted upload does not send a request', async () => {
  const h = uploadHarness();
  const controller = new AbortController();

  controller.abort();

  await assert.rejects(
    h.upload(controller.signal),
    { name: 'AbortError' }
  );

  assert.equal(h.calls.length, 0);
});

test('in-flight upload can be aborted', async () => {
  const h = uploadHarness({ mode: 'pending' });
  const controller = new AbortController();

  const pending = h.upload(controller.signal);

  controller.abort();

  await assert.rejects(pending, { name: 'AbortError' });
  assert.equal(h.xhr.aborted, true);
});

test('status request uses correct URL and credentials', async () => {
  const h = harness(statusData());

  const controller = new AbortController();

  assert.equal(
    (await h.client.status(ID, controller.signal)).id,
    ID
  );

  assert.equal(h.calls[0].url, BASE + '/' + ID);
  assert.equal(h.calls[0].method, 'GET');
  assert.equal(h.calls[0].credentials, 'same-origin');
  assert.equal(h.calls[0].signal, controller.signal);
  assert.equal(h.calls[0].headers['X-CSRF-Token'], undefined);
});

test('all supported import statuses are accepted', async () => {
  for (const status of [
    'queued',
    'processing',
    'ready',
    'failed',
    'cancelled',
    'expired',
    'saved',
  ]) {
    const h = harness(statusData({ status }));

    assert.equal((await h.client.status(ID)).status, status);
  }
});

test('invalid status responses are rejected', async () => {
  for (const payload of [
    null,
    {},
    statusData({ id: OTHER }),
    statusData({ pdf_id: 'invalid' }),
    statusData({ space_id: null }),
    statusData({ revision: -1 }),
    statusData({ revision: 1.5 }),
    statusData({ revision: true }),
    statusData({ revision: 2147483648 }),
    statusData({ status: 'unknown' }),
  ]) {
    const h = harness(payload);

    await assert.rejects(h.client.status(ID));
  }
});

test('invalid import identity never reaches fetch', async () => {
  const h = harness(statusData());

  await assert.rejects(h.client.status('../invalid'));
  await assert.rejects(h.client.preview('invalid'));
  await assert.rejects(h.client.review('invalid', 3, []));
  await assert.rejects(h.client.cancel('invalid', 3));

  assert.equal(h.calls.length, 0);
});

test('ready preview preserves HTML and original PDF', async () => {
  const payload = previewData({
    warnings: ['Example warning'],
    scan_candidates: [{
      page_number: 1,
      eligible: true,
      reason: 'Example',
    }],
  });

  const h = harness(payload);

  assert.deepEqual(await h.client.preview(ID), payload);
  assert.equal(h.calls[0].url, BASE + '/' + ID + '/preview');
});

test('invalid preview responses are rejected', async () => {
  for (const overrides of [
    { status: 'processing' },
    { html: '' },
    { html: null },
    { html: 'x'.repeat(500001) },
    { warnings: null },
    { scan_candidates: null },
    { excluded_scan_pages: null },
    { pdf_url: '/api/pdfs/' + OTHER },
    { pdf_url: 'https://example.com/file.pdf' },
  ]) {
    const h = harness(previewData(overrides));

    await assert.rejects(h.client.preview(ID));
  }
});

test('scan review sends exact revision and confirmed pages', async () => {
  const h = harness({
    id: ID,
    status: 'ready',
    revision: 4,
  });

  await h.client.review(ID, 3, [1, 5]);

  assert.equal(h.calls[0].method, 'POST');
  assert.equal(h.calls[0].url, BASE + '/' + ID + '/review');
  assert.equal(h.calls[0].headers['X-CSRF-Token'], 'test-csrf');
  assert.equal(h.calls[0].headers['Content-Type'], 'application/json');

  assert.deepEqual(JSON.parse(h.calls[0].body), {
    revision: 3,
    confirmed_pages: [1, 5],
  });
});

test('empty scan review keeps current revision', async () => {
  const h = harness({
    id: ID,
    status: 'ready',
    revision: 3,
  });

  assert.equal((await h.client.review(ID, 3, [])).revision, 3);
});

test('invalid scan review never sends a request', async () => {
  const h = harness({});

  for (const pages of [
    null,
    [0],
    [301],
    [1, 1],
    [1.5],
    ['1'],
    [true],
  ]) {
    await assert.rejects(h.client.review(ID, 3, pages));
  }

  await assert.rejects(h.client.review(ID, -1, []));

  assert.equal(h.calls.length, 0);
});

test('scan review rejects unexpected response revision', async () => {
  for (const response of [
    { id: OTHER, status: 'ready', revision: 4 },
    { id: ID, status: 'failed', revision: 4 },
    { id: ID, status: 'ready', revision: 3 },
    { id: ID, status: 'ready', revision: 5 },
  ]) {
    const h = harness(response);

    await assert.rejects(h.client.review(ID, 3, [1]));
  }
});

test('cancel sends current revision and CSRF', async () => {
  const h = harness({
    id: ID,
    status: 'cancelled',
  });

  await h.client.cancel(ID, 3);

  assert.equal(h.calls[0].method, 'DELETE');
  assert.equal(h.calls[0].url, BASE + '/' + ID + '?revision=3');
  assert.equal(h.calls[0].headers['X-CSRF-Token'], 'test-csrf');
  assert.equal(h.calls[0].body, undefined);
});

test('cancel rejects invalid revision without request', async () => {
  const h = harness({});

  for (const revision of [-1, 1.5, null, true, 2147483648]) {
    await assert.rejects(h.client.cancel(ID, revision));
  }

  assert.equal(h.calls.length, 0);
});

test('cancel requires authoritative server confirmation', async () => {
  for (const response of [
    {},
    { id: OTHER, status: 'cancelled' },
    { id: ID, status: 'ready' },
  ]) {
    const h = harness(response);

    await assert.rejects(h.client.cancel(ID, 3));
  }
});

test('HTTP failures are localized and never automatically retried', async () => {
  for (const [status, message] of [
    [401, /Сессия/],
    [403, /прав/],
    [404, /не найден/],
    [409, /изменился/],
    [410, /истёк/],
    [413, /размер/],
    [429, /лимит/],
    [500, /ошибка сервера/],
  ]) {
    const h = harness({ error: 'internal detail' }, status);

    await assert.rejects(
      h.client.status(ID),
      error => {
        assert.equal(error.status, status);
        assert.match(error.message, message);
        assert.doesNotMatch(error.message, /internal detail/);
        return true;
      }
    );

    assert.equal(h.calls.length, 1);
  }
});

test('review conflict preserves HTTP status and does not retry', async () => {
  const h = harness({
    code: 'pdf_import_conflict',
  }, 409);

  await assert.rejects(
    h.client.review(ID, 3, [1]),
    error => {
      assert.equal(error.status, 409);
      assert.equal(error.code, 'pdf_import_conflict');
      return true;
    }
  );

  assert.equal(h.calls.length, 1);
});

test('cancel conflict is not treated as successful cancellation', async () => {
  const h = harness({}, 409);

  await assert.rejects(
    h.client.cancel(ID, 3),
    { status: 409 }
  );

  assert.equal(h.calls.length, 1);
});

test('mutations without CSRF never reach fetch', async () => {
  let calls = 0;

  const client = createPDFImportClient({
    getCSRF: () => '',
    fetchImpl: async () => {
      calls++;
      throw new Error('Unexpected fetch');
    },
  });

  await assert.rejects(client.review(ID, 3, [1]), /Сессия/);
  await assert.rejects(client.cancel(ID, 3), /Сессия/);

  assert.equal(calls, 0);
});
