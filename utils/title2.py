from pathlib import Path
import argparse
import re


VIDEO_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".webm",
    ".m4v",
    ".wmv",
}


def extract_video_title(video_path: Path) -> str:
    name = video_path.stem.strip()

    # Normalize weird Unicode punctuation/quotes
    replacements = {
        "？": "?",
        "！": "!",
        "：": ":",
        "＂": '"',
        "״": '"',
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
        "׳": "'",
    }

    for old, new in replacements.items():
        name = name.replace(old, new)

    # Remove trailing [youtube_id]
    name = re.sub(
        r"\s*\[[A-Za-z0-9_-]{11}\]\s*$",
        "",
        name,
    ).strip()

    # Normalize spaces
    name = re.sub(r"\s+", " ", name).strip()

    # Q&A titles should be kept intact, including speaker and episode details.
    if name.startswith('שו"ת עם'):
        return name

    # Special case:
    # כ"ק האדמו"ר ... - actual title
    #
    # Example:
    # כ"ק האדמו"ר מרחלין שליט"א - הענווה המובילה לנבואה
    # ->
    # הענווה המובילה לנבואה
    m = re.match(
        r'^(?:כ["\']?ק\s+)?האדמו["\']?ר\b.*?\s+-\s+(.+)$',
        name,
    )

    if m:
        name = m.group(1).strip()

    # Cut off speaker/source suffixes
    cut_markers = [
        r"\s+מאת\s+כ[\"']?ק\b",
        r"\s+כ[\"']?ק\b",
        r"\s+האדמו[\"']?ר\b",
        r"\s+הרב\b",
        r"\s+הרה[\"']?צ\b",
        r"\s+הגאון\b",
        r"\s+שליט[\"']?א\b",
    ]

    earliest = None

    for pattern in cut_markers:
        match = re.search(pattern, name)

        if match:
            if earliest is None or match.start() < earliest:
                earliest = match.start()

    if earliest is not None and earliest > 0:
        name = name[:earliest].strip()

    # Split by " - "
    parts = [
        part.strip()
        for part in name.split(" - ")
        if part.strip()
    ]

    if len(parts) >= 2:
        first = parts[0]
        second = parts[1]

        # Cases where first part is a known series and second is episode name
        series_prefixes = [
            "דרך עץ החיים",
            "שלום בית",
            "שיחת נפש",
            "בירורי קורונה",
            "מלחמת היצר",
            "איך להתקרב לאבינו שבשמיים",
            "הכנה לתשעה באב",
            "מושגים בסיסיים בחסידות",
            "מושגים בעבודת ה'",
            'שו"ת עם האדמו"ר',
            "טעמי המצוות",
        ]

        if any(first.startswith(prefix) for prefix in series_prefixes):
            name = f"{first} - {second}"
        else:
            # If second looks like a real title, prefer it
            if len(second.split()) >= 2:
                name = second
            else:
                name = first

    # Remove trailing punctuation junk
    name = re.sub(
        r'[\s\-:;,|\'"“”‘’]+$',
        "",
        name,
    ).strip()

    # Normalize common Hebrew quote patterns
    name = name.replace("בעש\"ט", 'בעש"ט')
    name = name.replace("האריז\"ל", 'האריז"ל')
    name = name.replace("תשפ\"א", 'תשפ"א')
    name = name.replace("תשפ\"ד", 'תשפ"ד')
    name = name.replace("תשפ\"ה", 'תשפ"ה')
    name = name.replace("ל\"ג", 'ל"ג')

    # If title accidentally became too short,
    # fall back to original cleaned first segment
    if len(name.split()) < 2 and len(parts) >= 1:
        if len(parts[0].split()) > len(name.split()):
            name = parts[0]

    return name


def extract_video_id(video_path: Path) -> str:
    match = re.search(
        r"\[([A-Za-z0-9_-]{11})\]$",
        video_path.stem.strip(),
    )

    if match is None:
        raise ValueError(
            f"No valid YouTube ID found in: {video_path.name}"
        )

    return match.group(1)


def extract_link(video_path: Path) -> str:
    video_id = extract_video_id(video_path)
    return f"https://www.youtube.com/watch?v={video_id}"


def process_directory(root: Path, rename: bool = False) -> None:
    files = sorted(
        path
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix.lower() in VIDEO_EXTENSIONS
    )

    if not files:
        print("No video files found.")
        return

    changed = 0
    unchanged = 0
    errors = 0

    for video_path in files:
        try:
            title = extract_video_title(video_path)

            try:
                video_id = extract_video_id(video_path)
                new_name = (
                    f"{title} [{video_id}]"
                    f"{video_path.suffix}"
                )
            except ValueError:
                # File has no YouTube ID.
                # Still clean title, but don't invent one.
                new_name = f"{title}{video_path.suffix}"

            new_path = video_path.with_name(new_name)

            if new_path == video_path:
                unchanged += 1
                continue

            print()
            print(f"OLD: {video_path}")
            print(f"NEW: {new_path}")

            if rename:
                if new_path.exists():
                    print("SKIP: destination already exists")
                    errors += 1
                    continue

                video_path.rename(new_path)
                print("RENAMED")

            changed += 1

        except Exception as exc:
            errors += 1
            print()
            print(f"ERROR: {video_path}")
            print(f"       {exc}")

    print()
    print("Done.")
    print(f"Would change: {changed}" if not rename else f"Changed: {changed}")
    print(f"Unchanged:    {unchanged}")
    print(f"Errors:       {errors}")

    if not rename:
        print()
        print("Preview only. Nothing renamed.")
        print("Use --rename to apply changes.")


def main():
    parser = argparse.ArgumentParser(
        description="Clean video filenames recursively."
    )

    parser.add_argument(
        "directory",
        type=Path,
        help="Root directory to scan recursively",
    )

    parser.add_argument(
        "--rename",
        action="store_true",
        help="Actually rename files. Without this, only preview changes.",
    )

    args = parser.parse_args()

    root = args.directory.expanduser().resolve()

    if not root.exists():
        raise SystemExit(f"Directory does not exist: {root}")

    if not root.is_dir():
        raise SystemExit(f"Not a directory: {root}")

    process_directory(root, rename=args.rename)


if __name__ == "__main__":
    main()
