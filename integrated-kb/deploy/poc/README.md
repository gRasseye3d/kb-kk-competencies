# Переносимый локальный HTTPS PoC

> Только для отдельного пустого PoC, не для действующей или восстановленной БД.
> Для штатной упаковки используйте [../../README.md](../../README.md) и `integrated-kb/compose.yaml`.
> В обоих описаниях `KB_LLM_BASE_URL` необязателен и по умолчанию пуст.

Требуются Docker с Compose v2+, Python 3 и OpenSSL. Все команды запускаются
**из каталога `integrated-kb/`**; `local.sh` также сам переходит в этот каталог.
Compose использует `context: ../..` относительно `deploy/poc/` (`integrated-kb/`).
Оба Compose-описания инициализируют только новую пустую БД по `sql/fresh_install.json`.
Не используйте существующий production/демо volume; имя проекта `kb_kk_poc`
фиксировано. При конфликте с другим проектом остановитесь.

До первого запуска подготовьте отдельные host bind-каталоги. `./uploads` в
этом Compose считается относительно **`deploy/poc/`**, поэтому из
`integrated-kb/` нужен `deploy/poc/uploads/`, а не `./uploads/`.

Только для **нового PoC без `deploy/poc/uploads/`**, с локальным rootful
Docker без `userns-remap`:

```sh
(
    set -eu
    media_root=./deploy/poc/uploads
    mkdir -m 0755 -- "$media_root" || {
        printf '%s\n' 'Не удалось создать новый PoC uploads; остановитесь и проверьте путь.' >&2
        exit 1
    }
    sudo install -d -m 0700 -o 10001 -g 10001 -- \
        "$media_root/pdfs" "$media_root/pdf-images" "$media_root/videos"
    sudo install -d -m 0750 -o 0 -g 10001 -- "$media_root/hls"
)
```

Если подготовка не удалась, не запускайте PoC. Этот пример не меняет
существующие `uploads`. WSGI (`10001:10001`) пишет в три первых каталога,
PDF worker — только в `pdfs` и `pdf-images`. Nginx (`kbfiles`, `10001:10001`)
читает все четыре через `:ro`, под контролем прав приложения; HLS также
монтируется `:ro` для WSGI. Для rootless Docker или `userns-remap` сначала
проверьте отображение UID/GID и права доступа на хосте — эти режимы не
проверялись, числа из примера для них неприменимы. Требования к доступу
и файлам HLS описаны в [README приложения](../../README.md#4-подготовка-каталогов-медиа-и-запуск).

После подготовки:

```sh
sh deploy/poc/local.sh prepare  # новый ignored .env и TLS, без перезаписи
sh deploy/poc/local.sh build
sh deploy/poc/local.sh schema   # запускает init Compose, ждёт и проверяет пустую users
sh deploy/poc/local.sh admin    # интерактивный deploy.create_admin, пароль скрыт
sh deploy/poc/local.sh start
```

Откройте `https://localhost:18575`, подтвердив локальный самоподписанный сертификат.
Cookie остаются Secure/HttpOnly/SameSite; `KB_DEV_HTTP_COOKIE` не требуется.
Не публикуйте этот порт, не подключайте туннель; доступ только через loopback.
Секреты, TLS, данные PostgreSQL не входят в Git. `.env.example` содержит только
шаблон: не применяйте его как действующую конфигурацию. Генератор использует hex,
поэтому пароль безопасно подставляется в PostgreSQL URI без URL-кодирования.
Не запускайте `docker compose config` без `--quiet` при действующем `.env`:
он может вывести подставленный секрет.

`schema` не является мигратором и не переисполняет DDL. При частичном сбое
исследуйте состояние отдельно. `admin` откажется работать с непустой
таблицей пользователей и не переопределит существующие роли. `stop` сохраняет volume, удаление данных
автоматически не выполняется. Создавайте отдел, роли, пользователей и карту через
административный UI — см. [README приложения](../../README.md). Скрипты
демонстрационного наполнения и smoke по работающему стенду не включены.

[Проверки ветки](../../../FULL-RELEASE.md) не включают запуск контейнеров,
HTTPS, PostgreSQL или браузера при подготовке ветки.
