export const TREE_MODES = Object.freeze([
  'classic',
  'article_type',
  'competency',
]);

export const TREE_MODE_LABELS = Object.freeze({
  classic: 'Классическое дерево',
  article_type: 'По видам статей',
  competency: 'По компетенциям',
});

export function normalizeTreeMode(mode) {
  return TREE_MODES.includes(mode)
    ? mode
    : 'classic';
}

export function buildGroupedRows(rows, mode) {
  mode = normalizeTreeMode(mode);

  if (mode === 'classic') return rows;

  const result = [];
  const spaces = new Map();

  for (const row of rows) {
    const sid = String(row.space_id);

    if (!spaces.has(sid)) {
      spaces.set(sid, new Map());
    }

    spaces.get(sid).set(String(row.id), row);
  }

  for (const [sid, pages] of spaces) {
    const emitted = new Set();

    const emit = row => {
      if (emitted.has(row.id)) return;
      emitted.add(row.id);
      result.push(row);
    };

    for (const [pid, page] of pages) {
      const categoryId = mode === 'article_type'
        ? page.article_type_id
        : page.competency_id;

      const categoryName = mode === 'article_type'
        ? page.article_type_name
        : page.competency?.name;

      const fallback = mode === 'article_type'
        ? 'Без вида'
        : 'Без компетенции';

      const groupId = 'virtual:' + JSON.stringify([
        mode,
        sid,
        categoryId || null,
      ]);

      emit({
        id: groupId,
        space_id: sid,
        parent_id: null,
        title: categoryId
          ? categoryName || 'Название недоступно'
          : fallback,
        virtual: true,
        virtual_group: true,
      });

      const ancestors = [];
      const visited = new Set([pid]);

      let parentId = page.parent_id
        ? String(page.parent_id)
        : null;

      while (
        parentId &&
        pages.has(parentId) &&
        !visited.has(parentId)
      ) {
        visited.add(parentId);

        const parent = pages.get(parentId);

        ancestors.push(parent);

        parentId = parent.parent_id
          ? String(parent.parent_id)
          : null;
      }

      ancestors.reverse();

      let targetParent = groupId;
      const ancestorPath = [];

      for (const ancestor of ancestors) {
        ancestorPath.push(String(ancestor.id));

        const folderId = 'virtual:' + JSON.stringify([
          mode,
          sid,
          categoryId || null,
          ancestorPath,
        ]);

        emit({
          id: folderId,
          space_id: sid,
          parent_id: targetParent,
          title: ancestor.title,
          virtual: true,
          source_id: ancestor.id,
        });

        targetParent = folderId;
      }

      emit({
        ...page,
        id: 'article:' + JSON.stringify([
          groupId,
          pid,
        ]),
        source_id: page.id,
        parent_id: targetParent,
        virtual: false,
      });
    }
  }

  return result;
}
