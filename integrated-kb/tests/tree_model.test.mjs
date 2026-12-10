import test from 'node:test';
import assert from 'node:assert/strict';

import {
  buildGroupedRows,
  normalizeTreeMode,
} from '../static/js/tree_model.js';

const rows = [
  {
    id: 'folder',
    space_id: 's1',
    parent_id: null,
    title: 'СУБД',
  },
  {
    id: 'a',
    space_id: 's1',
    parent_id: 'folder',
    title: 'PostgreSQL',
    article_type_id: 'type1',
    article_type_name: 'Инструкция',
    competency_id: 'c1',
    competency: { name: 'Базы данных' },
  },
  {
    id: 'b',
    space_id: 's1',
    parent_id: 'folder',
    title: 'Резервное копирование',
    article_type_id: 'type2',
    article_type_name: 'Регламент',
  },
];

test('classic preserves original rows', () => {
  assert.equal(
    buildGroupedRows(rows, 'classic'),
    rows
  );
});

test('invalid mode falls back to classic', () => {
  assert.equal(
    normalizeTreeMode('unknown'),
    'classic'
  );
});

test('groups articles by type', () => {
  const result = buildGroupedRows(
    rows, 'article_type'
  );

  const groups = result
    .filter(r => r.virtual_group)
    .map(r => r.title);

  assert.ok(groups.includes('Инструкция'));
  assert.ok(groups.includes('Регламент'));
  assert.ok(groups.includes('Без вида'));
});

test('groups articles by competency', () => {
  const result = buildGroupedRows(
    rows, 'competency'
  );

  const groups = result
    .filter(r => r.virtual_group)
    .map(r => r.title);

  assert.ok(groups.includes('Базы данных'));
  assert.ok(groups.includes('Без компетенции'));
});

test('every article remains accessible once', () => {
  for (const mode of [
    'article_type', 'competency',
  ]) {
    const result = buildGroupedRows(rows, mode);

    assert.deepEqual(
      result.filter(r => !r.virtual)
        .map(r => r.source_id).sort(),
      ['a', 'b', 'folder']
    );
  }
});

test('nested folders are preserved', () => {
  const result = buildGroupedRows(
    rows, 'article_type'
  );

  const article = result.find(
    r => !r.virtual && r.source_id === 'a'
  );

  const parent = result.find(
    r => r.id === article.parent_id
  );

  assert.equal(parent.title, 'СУБД');
  assert.equal(parent.virtual, true);
});

test('hidden parents are not reconstructed', () => {
  const result = buildGroupedRows(
    [rows[1]], 'article_type'
  );

  assert.equal(result.length, 2);

  assert.ok(
    !result.some(r => r.title === 'СУБД')
  );
});

test('cycles do not cause infinite traversal', () => {
  const cyclic = [
    { ...rows[0], parent_id: 'a' },
    rows[1],
  ];

  const result = buildGroupedRows(
    cyclic, 'article_type'
  );

  assert.equal(
    result.filter(r => !r.virtual).length,
    2
  );
});

test('grouped tree does not mutate source', () => {
  const before = JSON.stringify(rows);

  buildGroupedRows(rows, 'article_type');
  buildGroupedRows(rows, 'competency');

  assert.equal(JSON.stringify(rows), before);
});

test('spaces are grouped independently', () => {
  const result = buildGroupedRows([
    rows[1],
    { ...rows[1], id: 'other', space_id: 's2' },
  ], 'article_type');

  assert.equal(
    result.filter(r => r.virtual_group).length,
    2
  );

  assert.equal(
    new Set(result.map(r => r.id)).size,
    result.length
  );
});

test('deep hierarchy has bounded identifiers and valid parents', () => {
  const rows = Array.from({ length: 200 }, (_, i) => ({
    id: `page-${i}`,
    space_id: 'deep-space',
    parent_id: i === 0 ? null : `page-${i - 1}`,
    title: `Page ${i}`,
    article_type_id: 'instruction',
    article_type_name: 'Инструкция',
    competency_id: 'comp-1',
    competency: {
      id: 'comp-1',
      name: 'Компетенция',
    },
  }));

  for (const mode of ['article_type', 'competency']) {
    const result = buildGroupedRows(rows, mode);
    const ids = new Set(result.map(row => row.id));
    const articles = result.filter(row => !row.virtual);

    assert.equal(ids.size, result.length);
    assert.equal(articles.length, rows.length);

    assert.equal(
      new Set(articles.map(row => row.source_id)).size,
      rows.length
    );

    assert.equal(result.length, 400);

    for (const row of result) {
      assert.ok(row.id.length < 3000);

      if (row.parent_id !== null) {
        assert.ok(ids.has(row.parent_id));
      }
    }
  }
});
