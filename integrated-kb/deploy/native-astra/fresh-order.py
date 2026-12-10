"""Print the SQL files for a genuinely empty dedicated database; never run SQL."""

import json
from pathlib import Path
import re
import stat


sql = Path(__file__).absolute().parents[2] / "sql"


def main():
    manifest = json.loads((sql / "fresh_install.json").read_text(encoding="utf-8"))
    base = manifest["base"]
    migrations = manifest["migrations"]
    if base != "schema_conflunce_v4.sql" or len(migrations) != 15:
        raise SystemExit("Unexpected fresh manifest")
    for number, name in enumerate(migrations, start=3):
        if not re.fullmatch(rf"{number:02d}_[a-z0-9_]+\.sql", name):
            raise SystemExit("Unexpected migration name or order")
    names = [base, *migrations]
    if set(names) != {p.name for p in sql.glob("*.sql")}:
        raise SystemExit("SQL directory does not match the fresh manifest")
    if not all(stat.S_ISREG((sql / name).lstat().st_mode) for name in names):
        raise SystemExit("Every SQL entry must be a regular file")
    for name in names:
        print(f"sql/{name}")


if __name__ == "__main__":
    main()
