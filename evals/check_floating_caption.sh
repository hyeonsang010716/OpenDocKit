#!/bin/sh
# Run with the CLI from this checkout using `uv run --locked sh evals/check_floating_caption.sh`.
set -eu

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
revision=077b7cbccde1cf66e5d6fd4f2b3a3e0a47772a19
sample="https://raw.githubusercontent.com/RionHwang0/hwp-parser-bench/$revision/corpus/synthetic/13_floating_caption"
for ext in json hwp hwpx; do
    curl --fail --silent --show-error --location --retry 3 --max-time 30 "$sample.$ext" -o "$work/caption.$ext"
done

# Both readers used to split the sentence in the same place, so comparing them to each other missed the error.
jq -er '[.blocks[].text] | join("\n\n")' "$work/caption.json" > "$work/expected.md"
status=0
for ext in hwp hwpx; do
    echo "Checking caption.$ext against the reference paragraphs"
    opendockit "$work/caption.$ext" > "$work/$ext.md"
    diff -u "$work/expected.md" "$work/$ext.md" || status=1
done
exit "$status"
