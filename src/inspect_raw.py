import sys
from pathlib import Path
import pandas as pd

# Avoid Windows terminal crashes on symbols like ₹ or em-dashes
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RAW_DIR = Path("data/raw")
OUT_FILE = Path("data/raw_profile.txt")
lines: list[str] = []


def log(text: str = "") -> None:
    print(text)
    lines.append(text)


def profile_df(name: str, df: pd.DataFrame) -> None:
    log(f"\n--- TABLE: {name} | shape={df.shape[0]:,} rows x {df.shape[1]} cols ---")
    log(f"Exact duplicate rows: {df.duplicated().sum():,}")
    log("\nColumns:")
    for col in df.columns:
        nulls = int(df[col].isna().sum())
        nunique = int(df[col].nunique(dropna=True))
        dtype = df[col].dtype
        log(f"  - {col} ({dtype}) | nulls={nulls:,} | unique={nunique:,}")

        non_null = df[col].dropna()
        if non_null.empty:
            continue
        if pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col]):
            log(f"      min={non_null.min()} | max={non_null.max()}")
        elif nunique <= 25:
            top_vals = non_null.astype(str).value_counts().head(25).to_dict()
            log(f"      values={top_vals}")
        else:
            samples = non_null.astype(str).head(5).tolist()
            log(f"      samples={samples}")

    log("\nFirst 3 rows:")
    log(df.head(3).to_string(index=False))


def main() -> None:
    files = sorted(
        p for p in RAW_DIR.rglob("*") if p.is_file() and p.suffix.lower() != ".zip"
    )
    log(f"Found {len(files)} file(s) in {RAW_DIR.resolve()}:")
    for f in files:
        size_mb = f.stat().st_size / (1024 * 1024)
        log(f"  * {f.relative_to(RAW_DIR)} ({size_mb:.2f} MB)")

    for f in files:
        ext = f.suffix.lower()
        rel = str(f.relative_to(RAW_DIR))
        log("\n" + "=" * 70)
        log(f"FILE: {rel}")
        log("=" * 70)

        try:
            if ext in {".md", ".txt"}:
                content = f.read_text(encoding="utf-8", errors="replace")
                log(content[:6000])
                if len(content) > 6000:
                    log(f"\n... [truncated; total {len(content):,} chars]")
            elif ext == ".csv":
                profile_df(rel, pd.read_csv(f, low_memory=False))
            elif ext == ".tsv":
                profile_df(rel, pd.read_csv(f, sep="\t", low_memory=False))
            elif ext in {".xlsx", ".xls"}:
                xl = pd.ExcelFile(f)
                log(f"Excel sheets: {xl.sheet_names}")
                for sheet in xl.sheet_names:
                    profile_df(f"{rel} :: {sheet}", xl.parse(sheet))
            elif ext == ".parquet":
                profile_df(rel, pd.read_parquet(f))
            elif ext == ".json":
                profile_df(rel, pd.read_json(f))
            else:
                log(f"Skipped unsupported extension: {ext}")
        except Exception as exc:
            log(f"ERROR reading {rel}: {exc}")

    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text("\n".join(lines), encoding="utf-8")
    log(f"\nSaved profile to: {OUT_FILE.resolve()}")


if __name__ == "__main__":
    main()