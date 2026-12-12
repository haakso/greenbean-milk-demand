import os
import shutil
from pathlib import Path
from openpyxl import load_workbook

# folder containing the raw Excel files to clean.
# use "." to mean "the same folder this script is in".
INPUT_FOLDER = "."

# folder where cleaned copies will be saved.
# it will be created automatically if it does not exist.
OUTPUT_FOLDER = "cleaned_files"

# only files with these extensions will be processed.
EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
# ────────────────────────────────────────────────────────────────────────────


def is_sensitive_row(row_values):
    #returns True if this row contains student-sensitive information.
    for cell_value in row_values:
        if cell_value is None:
            continue
        text = str(cell_value).strip()
        # Balance row — e.g. "** BAL ** 123.45" or "** BAL ** XXXXX"
        if text.startswith("** BAL **"):
            return True
        # Name row — e.g. "Name : Jane Smith" or "Name : XXXXX"
        if text.startswith("Name :"):
            return True

    return False


def is_empty_row(row_values):
    """Return True if every cell in the row is None or blank."""
    return all(v is None or str(v).strip() == "" for v in row_values)


def clean_workbook(src_path, dst_path):

    # reads src_path, strip sensitive rows, write result to dst_path.
    #Returns a dict with counts of rows kept, removed, and skipped.
    
    wb_in = load_workbook(src_path, read_only=True, data_only=True)
    wb_out = load_workbook(src_path, data_only=True)  # full copy to preserve formatting

    stats = {"kept": 0, "removed": 0, "sheets": 0}

    for sheet_name in wb_in.sheetnames:
        ws_in  = wb_in[sheet_name]
        ws_out = wb_out[sheet_name]
        stats["sheets"] += 1

        rows_to_delete = []
        for row_idx, row in enumerate(ws_in.iter_rows(values_only=True), start=1):
            if is_sensitive_row(row):
                rows_to_delete.append(row_idx)

        for row_idx in reversed(rows_to_delete):
            ws_out.delete_rows(row_idx)
            stats["removed"] += 1

        for row in ws_out.iter_rows(values_only=True):
            if not is_empty_row(row):
                stats["kept"] += 1

    wb_in.close()
    wb_out.save(dst_path)
    wb_out.close()
    return stats


def main():
    input_dir  = Path(INPUT_FOLDER).resolve()
    output_dir = Path(OUTPUT_FOLDER)

    output_dir.mkdir(parents=True, exist_ok=True)

    excel_files = [
        f for f in input_dir.iterdir()
        if f.is_file()
        and f.suffix.lower() in EXCEL_EXTENSIONS
        and f.name != Path(__file__).name 
    ]

    if not excel_files:
        print(f"\n⚠  No Excel files found in: {input_dir}")
        print("   Make sure this script is in the same folder as your .xlsx files,")
        print("   or edit INPUT_FOLDER at the top of this script.")
        return

    print(f"\nGreen Bean Daily Journal Cleaner")
    print(f"{'─' * 50}")
    print(f"Input folder : {input_dir}")
    print(f"Output folder: {output_dir.resolve()}")
    print(f"Files found  : {len(excel_files)}")
    print()

    total_removed = 0
    total_kept    = 0
    errors        = []

    for i, src_path in enumerate(sorted(excel_files), start=1):
        dst_path = output_dir / src_path.name
        print(f"[{i:>3}/{len(excel_files)}] Processing: {src_path.name} ...", end=" ", flush=True)

        try:
            stats = clean_workbook(src_path, dst_path)
            total_removed += stats["removed"]
            total_kept    += stats["kept"]
            if stats["removed"] == 0:
                print(f"✓  (no sensitive rows found)")
            else:
                print(f"✓  removed {stats['removed']} sensitive row(s)")
        except Exception as exc:
            print(f"✗  ERROR — {exc}")
            errors.append((src_path.name, str(exc)))

    print()
    print(f"{'─' * 50}")
    print(f"Done!")
    print(f"  Files processed : {len(excel_files) - len(errors)}")
    print(f"  Sensitive rows removed : {total_removed}")
    print(f"  Rows kept        : {total_kept}")
    print(f"  Cleaned files saved to : {output_dir.resolve()}")

    if errors:
        print(f"\n⚠  {len(errors)} file(s) could not be processed:")
        for name, msg in errors:
            print(f"     {name}: {msg}")

    print()
    print("Your original files have not been modified.")


if __name__ == "__main__":
    main()
