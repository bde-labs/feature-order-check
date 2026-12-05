# feature-order-check

Predict local Dev Container Feature install rounds without running a build.

[![Checks](https://github.com/bde-labs/feature-order-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/feature-order-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

```sh
python3 -B -m feature_order_check [--json] devcontainer.json [more.json ...]
```

Exit code 0 means no errors, 1 means an error finding, and 2 means an input error. Only local `./name` Features are resolved. Other Features are reported without loading them.

The prediction follows the [Dev Container specification](https://github.com/devcontainers/spec/tree/c95ffeed1d), including the sections “The `dependsOn` property”, “The `installsAfter` Property”, “The 'overrideFeatureInstallOrder' property”, “Definition: Round Stable Sort”, and “Dependency installation order algorithm”. It flags a case where devcontainers/cli 0.91.0 differs, measured Dec 1, 2026. The spec schema sets `allowTrailingCommas: false`; this tool accepts trailing commas.

For override consistency, only pairs that are both listed are compared. If A is listed before B but B must install before A through `dependsOn` or kept `installsAfter` edges, including transitive edges, the tool warns. The spec does not define “inconsistent” further.

This tool is not a replacement for `devcontainer build`.

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing on your own devcontainer.json
uvx --from git+https://github.com/bde-labs/feature-order-check feature-order-check path/to/devcontainer.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/feature-order-check
feature-order-check path/to/devcontainer.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/feature-order-check.git && cd feature-order-check
python3 -B -m feature_order_check samples/valid.json
```

The bundled sample exits 0 and prints:

```
samples/valid.json round 1: candidates ./fb(0) ./fc(0); commit ./fb ./fc
samples/valid.json round 2: candidates ./fa(0); commit ./fa
samples/valid.json order: ./fb ./fc ./fa
samples/valid.json graph info: feature "example.invalid/features/tool:1" is not resolved offline; left out of the order
```

## Contributing

Bug reports, sanitized fixtures, and rule ideas are welcome. Open an [issue](https://github.com/bde-labs/feature-order-check/issues) or start a [discussion](https://github.com/bde-labs/feature-order-check/discussions). Run `bash check` from the repository root.
