#!/bin/bash
# Archives the docs of the last release in docs_archive/<version>, before they are replaced by those of the next one.
# It uses no network: run `git fetch` first, or origin/master may not be the last release.
set -eo pipefail  # pipefail: a failed git archive must stop the script too
cd "$(dirname "$0")"

RELEASE="origin/master"
read_version() { sed -n 's/^version = "\(.*\)"$/\1/p'; }

RELEASED_VERSION="$(git show "$RELEASE:pyproject.toml" | read_version)"
CURRENT_VERSION="$(read_version < pyproject.toml)"
ARCHIVE_DIR="docs_archive/$RELEASED_VERSION"

if [ -z "$RELEASED_VERSION" ] || [ -z "$CURRENT_VERSION" ]; then
  echo "Version not found in pyproject.toml" >&2
  exit 1
elif [ "$RELEASED_VERSION" = "$CURRENT_VERSION" ]; then
  echo "$RELEASED_VERSION is still the current version, skipping archive step"
  exit
elif [ -d "$ARCHIVE_DIR" ]; then
  echo "$ARCHIVE_DIR already exists, skipping archive step"
  exit
fi

echo "Creating $ARCHIVE_DIR from $RELEASE"
mkdir -p docs_archive
# Moved only when complete: a half written directory would be skipped as already archived the next time
TMP_DIR="$(mktemp -d docs_archive/.tmp.XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT
git archive "$RELEASE" docs_markdown | tar -x -C "$TMP_DIR"
mv "$TMP_DIR/docs_markdown" "$ARCHIVE_DIR"
git add "$ARCHIVE_DIR"
