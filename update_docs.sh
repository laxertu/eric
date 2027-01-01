#!/bin/bash
# shellcheck disable=SC2164
set -e  # Stop at the first error: a failed build must not delete the generated docs

./archive_docs.sh

cd docs
rm -rf build/html/
rm -rf build/markdown/
rm -rf build/doctrees/

make markdown
make html

rm -rf ../docs_html/
rm -rf ../docs_markdown/

cp -rf build/html/ ../docs_html/
cp -rf build/markdown/ ../docs_markdown/

# patch
cp -rf source/_static ../docs_markdown/_static

# coverage badge, published with the html docs
cd ..
pytest -q --no-header --cov=eric_sse --cov-report=xml --ignore=examples
genbadge coverage -i coverage.xml -o docs_html/coverage.svg
rm -f .coverage coverage.xml
