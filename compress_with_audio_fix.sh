#!/usr/bin/env bash
set -euo pipefail

INPUT="${1:-}"
OUTPUT="${2:-}"

if [[ -z "$INPUT" || -z "$OUTPUT" ]]; then
    echo "Usage:"
    echo "  $0 input-video output.mp4"
    echo "  $0 input-directory output-directory"
    exit 2
fi

VAAPI_DEVICE="${VAAPI_DEVICE:-/dev/dri/renderD128}"
VIDEO_QP="${VIDEO_QP:-23}"
AUDIO_BITRATE="${AUDIO_BITRATE:-192k}"

convert_video() {
    local input_file="$1"
    local output_file="$2"
    local tmp_file="${output_file%.*}.tmp.mp4"

    mkdir -p -- "$(dirname -- "$output_file")"

    echo
    echo "Input:  $input_file"
    echo "Output: $output_file"

    rm -f -- "$tmp_file"

    if ffmpeg \
        -nostdin \
        -y \
        -hide_banner \
        -loglevel error \
        -stats \
        -vaapi_device "$VAAPI_DEVICE" \
        -i "$input_file" \
        -map 0:v:0 \
        -map 0:a:0? \
        -vf "format=nv12,hwupload" \
        -c:v h264_vaapi \
        -qp "$VIDEO_QP" \
        -profile:v high \
        -c:a aac \
        -b:a "$AUDIO_BITRATE" \
        -ac 2 \
        -movflags +faststart \
        "$tmp_file"
    then
        mv -f -- "$tmp_file" "$output_file"
        echo "Done."
    else
        echo "FAILED: $input_file" >&2
        rm -f -- "$tmp_file"
        return 1
    fi
}

if [[ -f "$INPUT" ]]; then
    convert_video "$INPUT" "$OUTPUT"
    exit
fi

if [[ ! -d "$INPUT" ]]; then
    echo "Input does not exist: $INPUT" >&2
    exit 2
fi

mkdir -p -- "$OUTPUT"

while IFS= read -r -d '' file; do
    relative="${file#"$INPUT"/}"
    relative_no_ext="${relative%.*}"

    output_file="$OUTPUT/$relative_no_ext.mp4"

    convert_video "$file" "$output_file" || true

done < <(
    find "$INPUT" -type f \( \
        -iname '*.mp4' \
        -o -iname '*.mkv' \
        -o -iname '*.avi' \
        -o -iname '*.mov' \
        -o -iname '*.webm' \
        -o -iname '*.m4v' \
        -o -iname '*.ts' \
    \) -print0
)

echo
echo "Directory conversion complete."
