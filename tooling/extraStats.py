import os
import re
from collections import Counter

def extract_countermeasure_line(file_path):
    """Extract the line starting with [@] g_countermeasure from a file."""
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                if re.match(r'^\s*\[@\]\s*g_countermeasure', line):
                    return line.strip()
    except Exception as e:
        print(f"[ERROR] Could not read {file_path}: {e}")
    return None


def clean_terminal_file(file_path):
    """
    Read board.platform.terminal and remove lines starting with 'Jan  1 00:00:00'.
    Returns the cleaned lines and the last non-empty line (if any).
    """
    cleaned_lines = []
    last_nonempty = None
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                if not line.startswith('Jan  1 00:00:00'):
                    stripped = line.strip()
                    if stripped:
                        cleaned_lines.append(stripped)
                        last_nonempty = stripped
    except Exception as e:
        cleaned_lines.append(f"[ERROR reading file: {e}]")
        last_nonempty = "[ERROR reading file]"
    return cleaned_lines, last_nonempty


def collect_countermeasures(root_folder):
    """
    Walk through all subfolders and:
    - Count g_countermeasure lines
    - Track missing files and missing lines
    - Extract last line types for classification
    """
    counter = Counter()
    missing_file_folders = []
    missing_line_info = []  # (folder, cleaned_lines, last_line)
    end_line_counter = Counter()

    for root, dirs, files in os.walk(root_folder):
        if 'board.platform.terminal' in files:
            file_path = os.path.join(root, 'board.platform.terminal')
            line = extract_countermeasure_line(file_path)
            if line:
                counter[line] += 1
            else:
                cleaned, last_line = clean_terminal_file(file_path)
                missing_line_info.append((root, cleaned, last_line))
                if last_line:
                    end_line_counter[last_line] += 1
        else:
            missing_file_folders.append(root)

    return counter, missing_file_folders, missing_line_info, end_line_counter


def write_stats(counter, missing_file_folders, missing_line_info, end_line_counter, output_file):
    """Write statistics, classifications, and extracted logs to the output file."""
    total_with_line = sum(counter.values())
    total_missing_file = len(missing_file_folders)
    total_missing_line = len(missing_line_info)
    total_processed = total_with_line + total_missing_line

    with open(output_file, 'w', encoding='utf-8') as out:
        out.write("=== G_COUNTERMEASURE STATS REPORT ===\n\n")

        # --- Section 1: Countermeasure Stats ---
        if total_with_line > 0:
            out.write(f"{'Countermeasure Variant':<80} | Count | Percentage\n")
            out.write(f"{'-'*80} | {'-'*5} | {'-'*10}\n")

            for variant, count in counter.most_common():
                percent = (count / total_with_line) * 100
                out.write(f"{variant:<80} | {count:<5} | {percent:6.2f}%\n")

            out.write(f"\nTotal with [@] g_countermeasure line: {total_with_line}\n")
        else:
            out.write("No [@] g_countermeasure lines found.\n")

        out.write(f"Total files missing the line: {total_missing_line}\n")
        out.write(f"Total folders missing board.platform.terminal: {total_missing_file}\n")
        out.write(f"\nTotal analyzed folders: {total_processed + total_missing_file}\n\n")

        # --- Section 2: Classification of Missing-Line Endings ---
        out.write("=== Classification of Missing-Line Instances (by last line) ===\n")
        if end_line_counter:
            out.write(f"{'Last Line':<60} | Count | Percentage\n")
            out.write(f"{'-'*60} | {'-'*5} | {'-'*10}\n")
            total_end = sum(end_line_counter.values())
            for line, count in end_line_counter.most_common():
                percent = (count / total_end) * 100
                out.write(f"{line:<60} | {count:<5} | {percent:6.2f}%\n")
            out.write(f"\nTotal classified instances: {total_end}\n\n")
        else:
            out.write("(none)\n\n")

        # --- Section 3: Missing Files ---
        out.write("=== Folders Missing board.platform.terminal ===\n")
        if missing_file_folders:
            for folder in sorted(missing_file_folders):
                out.write(folder + "\n")
        else:
            out.write("(none)\n")

        # --- Section 4: Missing Line (with file contents) ---
        out.write("\n\n=== Folders Where File Exists But Missing [@] g_countermeasure Line ===\n")
        if missing_line_info:
            for folder, cleaned_lines, last_line in sorted(missing_line_info, key=lambda x: x[0]):
                out.write(f"\n--- Folder: {folder} ---\n")
                if cleaned_lines:
                    for line in cleaned_lines:
                        out.write(line + "\n")
                else:
                    out.write("[Empty file or all lines filtered]\n")
                if last_line:
                    out.write(f"\n[Last line: {last_line}]\n")
        else:
            out.write("(none)\n")

    print(f"\n Report written to: {output_file}")
    print(f"  - {total_with_line} files contained the g_countermeasure line")
    print(f"  - {total_missing_line} files missing the line")
    print(f"  - {total_missing_file} folders missing the file")
    print(f"  - {len(end_line_counter)} unique classifications of missing-line endings\n")


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Scan folders for board.platform.terminal, collect g_countermeasure stats, classify missing-line endings, and extract logs."
    )
    parser.add_argument("folder", help="Root folder to scan recursively.")
    parser.add_argument(
        "-o", "--output", default="countermeasure_stats.txt", help="Output file name."
    )
    args = parser.parse_args()

    print(f"🔍 Scanning: {args.folder}")

    counter, missing_file_folders, missing_line_info, end_line_counter = collect_countermeasures(args.folder)
    write_stats(counter, missing_file_folders, missing_line_info, end_line_counter, args.output)


if __name__ == "__main__":
    main()

