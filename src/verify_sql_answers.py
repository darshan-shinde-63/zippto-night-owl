import re
import sys
from pathlib import Path
import duckdb

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB_PATH = Path("data/zippto.duckdb")
Q_SQL = Path("sql/04_12_questions.sql")
OUT_MD = Path("report/12_answers_table.md")


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    raw_sql = Q_SQL.read_text(encoding="utf-8")

    # Split blocks on "-- [Q#] ..."
    parts = re.split(r"(?=-- \[Q\d+\])", raw_sql)
    blocks = [p.strip() for p in parts if p.strip().startswith("-- [Q")]

    md_lines = [
        "# Zippto Night Owl — Verified 12 Business Question Answers",
        "",
        "All queries executed directly against `data/zippto.duckdb` built by `sql/02_clean_pipeline.sql`.",
        "",
    ]

    for block in blocks:
        header, *sql_lines = block.splitlines()
        query = "\n".join(sql_lines).strip()
        df = con.execute(query).df()
        print("\n" + header)
        print(df.to_string(index=False))

        md_lines.append(f"### {header.replace('-- ', '')}")
        md_lines.append("")
        md_lines.append(df.to_markdown(index=False))
        md_lines.append("")
        md_lines.append("```sql")
        md_lines.append(query)
        md_lines.append("```")
        md_lines.append("")

    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"\nWrote verified answers table to: {OUT_MD.resolve()}")
    con.close()


if __name__ == "__main__":
    main()