from pathlib import Path
import re


def extract_video_title(video_path: Path) -> str:
    name = video_path.stem.strip()

    # normalize weird unicode punctuation/quotes
    replacements = {
        "？": "?",
        "！": "!",
        "：": ":",
        "＂": '"',
        "״": '"',
        "–": "-",
        "—": "-",
        "׳": "'",
    }
    for old, new in replacements.items():
        name = name.replace(old, new)

    # remove trailing [youtube_id]
    name = re.sub(r"\s*\[[^\]]+\]\s*$", "", name).strip()

    # normalize spaces
    name = re.sub(r"\s+", " ", name).strip()

    # cut off speaker/source suffixes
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
        m = re.search(pattern, name)
        if m:
            if earliest is None or m.start() < earliest:
                earliest = m.start()

    if earliest is not None and earliest > 0:
        name = name[:earliest].strip()

    # split by " - "
    parts = [p.strip() for p in name.split(" - ") if p.strip()]

    # if there are multiple parts, prefer the episode name (usually 2nd part)
    if len(parts) >= 2:
        first = parts[0]
        second = parts[1]

        # cases where first part is a known "series" and second is the real episode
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
            # default heuristic:
            # if second looks like a real title, prefer it; else keep first
            if len(second.split()) >= 2:
                name = second
            else:
                name = first

    # remove trailing punctuation junk
    name = re.sub(r'[\s\-:;,|\'"“”‘’]+$', "", name).strip()

    # normalize common Hebrew quote patterns
    name = name.replace('כ"ק', 'כ"ק')
    name = name.replace('האדמו"ר', 'האדמו"ר')
    name = name.replace("בעש\"ט", 'בעש"ט')
    name = name.replace("האריז\"ל", 'האריז"ל')
    name = name.replace("תשפ\"א", 'תשפ"א')
    name = name.replace("תשפ\"ד", 'תשפ"ד')
    name = name.replace("תשפ\"ה", 'תשפ"ה')
    name = name.replace("ל\"ג", 'ל"ג')

    # if title accidentally became too short, fall back to original cleaned name first segment
    if len(name.split()) < 2 and len(parts) >= 1:
        if len(parts[0].split()) > len(name.split()):
            name = parts[0]

    return name
