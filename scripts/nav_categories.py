"""Print the real occupation categories (level1 and 'level1 > level2') with counts.

Used to pick the IT/data allow-list for config/nav.yaml. Counts only. Run: `make nav-categories`.
"""

from jobbsorterer.config import Settings
from jobbsorterer.storage.sqlite_repository import SqliteRepository


def main() -> None:
    repo = SqliteRepository(Settings().db_path)
    print(f"NAV store: {repo.nav_counts()}")
    for name, n in sorted(repo.nav_category_counts().items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"{n:6d}  {name}")


if __name__ == "__main__":
    main()
