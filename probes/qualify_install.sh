#!/usr/bin/env bash
# Run inside the disposable standard-runner job, after the installed wheel checks.
set -euo pipefail
root=$(git rev-parse --show-toplevel)
workspace=$(mktemp -d "${RUNNER_TEMP:?}/refbound-qualify.XXXXXXXX")
export SOURCE_DATE_EPOCH=$(git show -s --format=%ct HEAD)
for name in first second; do
  export_dir="$workspace/$name"
  mkdir -p "$export_dir"
  git archive HEAD | tar xf - -C "$export_dir"
  (
    cd "$export_dir"
    unset UV_PROJECT_ENVIRONMENT
    uv build --offline --out-dir dist
    uv export --locked --offline --no-dev --no-emit-project --no-header > dist/requirements.txt
    uv export --locked --offline --no-dev --format cyclonedx1.5 |
      jq -S 'del(.serialNumber,.metadata.timestamp)' > dist/refbound.cdx.json
    cd dist
    jq -e 'all(.components[]; (.name | ascii_downcase) != "pillow" and
      (.name | ascii_downcase) != "fastembed")' refbound.cdx.json
    shasum -a 256 *.whl *.tar.gz *.cdx.json requirements.txt > SHA256SUMS
    shasum -a 256 -c SHA256SUMS
  )
done
diff -r "$workspace/first/dist" "$workspace/second/dist"
dist="$workspace/first/dist"
cat "$dist/SHA256SUMS"
cd "$workspace"
uv venv --offline --python 3.12.16 from-source
python="$workspace/from-source/bin/python"
uv pip sync --offline --require-hashes --python "$python" "$dist/requirements.txt"
uv pip install --offline --no-deps --python "$python" "$dist"/*.tar.gz
uv pip check --python "$python"
"$python" -I "$root/probes/installed_product.py"
"$python" -I "$root/probes/m6_package.py" "$workspace/source-check" --dist "$dist"

# Exercise the release-to-candidate path without relying on the source tree.
export UV_TOOL_DIR="$workspace/tools" UV_TOOL_BIN_DIR="$workspace/bin"
export REFBOUND_HOME="$workspace/managed"
export PATH="$UV_TOOL_BIN_DIR:$PATH"
previous=refbound-1.2.1-py3-none-any.whl
curl --fail --silent --show-error --location --max-time 90 \
  "https://github.com/orivstelq/Refbound/releases/download/v1.2.1/$previous" -o "$previous"
echo "404fc750839b1cb134ac256d3f54f05ae14fe79b9311b77eacf28f6196fbecb1  $previous" | shasum -a 256 -c -
uv tool install --python 3.12.16 "./$previous"
refbound --version | grep -F '1.2.1'
refbound add httpx@0.28.1
refbound search 'connection pooling' --pin httpx@0.28.1 --mode bm25 --json > before.json
uv tool install --python 3.12.16 --reinstall "$dist"/*.whl
refbound --version
refbound search 'connection pooling' --pin httpx@0.28.1 --mode bm25 --json > after.json
cmp before.json after.json
python="$UV_TOOL_DIR/refbound/bin/python"
uv pip check --python "$python"
"$python" -I "$root/probes/installed_product.py" --upgraded --registry
uv tool uninstall refbound
test ! -e "$UV_TOOL_BIN_DIR/refbound"
test -s "$REFBOUND_HOME/library.sqlite3"
