import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const source = fs.readFileSync(
  new URL(
    '../static/js/views/video-storage-migrations.js',
    import.meta.url
  ),
  'utf8'
);

const context = vm.createContext({});

const module = new vm.SourceTextModule(source, {
  context,
});

await module.link(async specifier => {
  if (specifier === '../app.js') {
    return new vm.SyntheticModule(
      ['el'],
      function () {
        this.setExport('el', () => {});
      },
      { context }
    );
  }

  if (specifier === './testing.js') {
    return new vm.SyntheticModule(
      ['request', 'errorText'],
      function () {
        this.setExport('request', async () => {});
        this.setExport('errorText', String);
      },
      { context }
    );
  }

  throw new Error(`Unexpected import: ${specifier}`);
});

await module.evaluate();

const {
  migrationProgress,
  migrationActions,
} = module.namespace;

test('pending progress', () => {
  assert.equal(migrationProgress({
    status: 'pending',
    total_bytes: 0,
    copied_bytes: 0,
  }), 0);
});

test('partial progress', () => {
  assert.equal(migrationProgress({
    status: 'copying',
    total_bytes: 1000,
    copied_bytes: 250,
  }), 25);
});

test('full copy is not completed', () => {
  assert.equal(migrationProgress({
    status: 'verifying',
    total_bytes: 100,
    copied_bytes: 100,
  }), 99);
});

test('completed progress', () => {
  assert.equal(migrationProgress({
    status: 'completed',
  }), 100);
});

test('invalid progress', () => {
  assert.equal(migrationProgress({
    status: 'copying',
    total_bytes: 'invalid',
    copied_bytes: 100,
  }), 0);
});

test('negative progress', () => {
  assert.equal(migrationProgress({
    status: 'copying',
    total_bytes: 100,
    copied_bytes: -10,
  }), 0);
});

test('progress overflow', () => {
  assert.equal(migrationProgress({
    status: 'copying',
    total_bytes: 100,
    copied_bytes: 200,
  }), 99);
});

for (const status of [
  'pending', 'copying', 'verifying', 'switching',
]) {
  test(`${status}: cancel only`, () => {
    const actions = migrationActions({ status });

    assert.equal(actions.cancel, true);
    assert.equal(actions.retry, false);
    assert.equal(actions.cleanup, false);
  });
}

for (const status of ['failed', 'cancelled']) {
  test(`${status}: retry only`, () => {
    const actions = migrationActions({ status });

    assert.equal(actions.cancel, false);
    assert.equal(actions.retry, true);
    assert.equal(actions.cleanup, false);
  });
}

test('completed: cleanup only', () => {
  const actions = migrationActions({
    status: 'completed',
  });

  assert.equal(actions.cancel, false);
  assert.equal(actions.retry, false);
  assert.equal(actions.cleanup, true);
});

test('unknown status: no actions', () => {
  const actions = migrationActions({
    status: 'unknown',
  });

  assert.equal(actions.cancel, false);
  assert.equal(actions.retry, false);
  assert.equal(actions.cleanup, false);
});

test('completed migration with retained copies', () => {
  const actions = migrationActions({
    status: 'completed',
    cleanup_retained_files: 5,
  });

  assert.equal(actions.cleanup, true);
});

test('completed cleanup hides destructive action', () => {
  const actions = migrationActions({
    status: 'completed',
    cleanup_retained_files: 0,
  });

  assert.equal(actions.cleanup, false);
});

test('string zero cleanup count', () => {
  const actions = migrationActions({
    status: 'completed',
    cleanup_retained_files: '0',
  });

  assert.equal(actions.cleanup, false);
});

test('failed migration cannot delete copies', () => {
  const actions = migrationActions({
    status: 'failed',
    cleanup_retained_files: 5,
  });

  assert.equal(actions.cleanup, false);
});
