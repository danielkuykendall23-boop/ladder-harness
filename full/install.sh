#!/bin/sh
# install.sh TARGET HOME: copy the workshop build into TARGET and make HOME ready.
set -eu

refuse() {
    printf 'refused: %s\n' "$1" >&2
    exit 2
}

[ "$#" -eq 2 ] || refuse "usage: install.sh TARGET HOME"
TARGET=$1
HOME_DIR=$2
BUILD=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
[ -n "$TARGET" ] || refuse "TARGET is empty"
[ -n "$HOME_DIR" ] || refuse "HOME is empty"
[ -d "$TARGET" ] || refuse "TARGET $TARGET is missing"
[ ! -L "$TARGET" ] || refuse "TARGET $TARGET is a link"
[ -z "$(ls -A "$TARGET" 2>/dev/null)" ] || refuse "TARGET $TARGET is not empty"
[ ! -e "$TARGET/record.jsonl" ] && [ ! -e "$TARGET/home" ] ||
    refuse "TARGET $TARGET holds record.jsonl or home/"

for file in mate.py arm.py hint.py loop.py steps.py room-docker switches.json tools.py edit-block room-python \
    ladder.py examples.py redact.py; do
    if [ -e "$BUILD/$file" ]; then
        cp -p "$BUILD/$file" "$TARGET/$file" || exit 2
    elif [ "$file" = mate.py ] || [ "$file" = arm.py ] || [ "$file" = hint.py ]; then
        refuse "build is missing $file"
    fi
done
for dir in walls-available models pages bin workers docs; do
    if [ -d "$BUILD/$dir" ]; then
        cp -Rp "$BUILD/$dir" "$TARGET/$dir" || exit 2
    elif [ "$dir" = walls-available ] || [ "$dir" = models ] || [ "$dir" = pages ] ||
         [ "$dir" = workers ]; then
        refuse "build is missing $dir"
    fi
done
if [ -e "$BUILD/steps.json" ]; then
    cp -p "$BUILD/steps.json" "$TARGET/steps.json" || exit 2
fi
[ -f "$TARGET/bin/sprint" ] || refuse "build is missing bin/sprint"
chmod +x "$TARGET/bin/sprint" "$TARGET/room-docker" "$TARGET/tools.py" 2>/dev/null || exit 2
for file in edit-block room-python; do
    [ ! -e "$TARGET/$file" ] || chmod +x "$TARGET/$file" || exit 2
done
cat > "$TARGET/bin/mate" <<'EOF'
#!/bin/sh
exec python3 "$(dirname "$0")/../mate.py" "$@"
EOF
chmod +x "$TARGET/bin/mate" || exit 2
python3 "$TARGET/mate.py" --home "$HOME_DIR" init >/dev/null || exit 2
for wall in "$TARGET/walls-available"/*; do
    [ -f "$wall" ] || continue
    name=${wall##*/}
    case "$name" in
        *.plant*|10-stretch) continue ;;
    esac
    python3 "$TARGET/mate.py" --home "$HOME_DIR" wall add "$name" >/dev/null || exit 2
done
if [ -f "$TARGET/walls-available/10-stretch" ]; then
    python3 "$TARGET/mate.py" --home "$HOME_DIR" wall add 10-stretch >/dev/null || exit 2
fi
printf 'installed; run mate workshop\n'
