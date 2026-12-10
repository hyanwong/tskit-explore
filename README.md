# Tskit-based Demo Notebooks in JupyterLite

This is the source repository for notebooks hosted at 

https://tskit.dev/explore/

Individual notebooks can be linked using their name, e.g.

https://tskit.dev/explore/lab/?path=tskit.ipynb

These notebooks run JupyterLite as a static site, with compiled versions of the latest
versions of tskit and msprime as listed on the
[pyodide recipes repository](https://github.com/pyodide/pyodide-recipes/).
They therefore provide pyodide access to recent tskit-ecosystem packages, which
can be loaded simply using e.g. `import tskit`.
This only applies to python packages that have C components. Pure python packages
(such as pyslim) can be loaded in pyodide using _micropip_, e.g. via
`await micropip.install("pyslim")` (which will load the most recent version on PyPI).
Note, however, that packages relying on [numba](https://numba.pydata.org) will not yet run on pyodide.

Notebooks can be used in any modern browser:

- How-to Guides: https://jupyterlite.readthedocs.io/en/latest/howto/index.html
- Reference: https://jupyterlite.readthedocs.io/en/latest/reference/index.html

## Rebuilding Pyodide and packages from `pyodide-recipes`

To rebuild the Pyodide runtime and packages from the latest `pyodide-recipes`:

1. Ensure you have `conda` and `rustup` (`rustup` must be on `PATH`).
2. From the repo root, run:
   ```bash
   ./build_pyodide_world.sh
   ```
   This will:
   - create or update a `pyodide-env` conda environment based on `pyodide-recipes/environment.yml`
   - clone or update `pyodide-recipes` (by default into `_pyodide-recipes/`)
   - overlay the recipes in `pyodide-custom-recipes/`, which add packages or pin versions
   - use `pyodide build-recipes` to build the selected recipes and generate a `pyodide-lock.json`
   - copy the resulting runtime, lock file, and wheels into `static/pyodide/`
3. Rebuild the site:
   ```bash
   ./build.sh
   ```

Environment variables:

- `PYODIDE_RECIPES_DIR` – where to clone `pyodide-recipes` (default: `_pyodide-recipes` under the repo root).
- `PYODIDE_ENV_NAME` – conda env name (default: `pyodide-env`).
- `PYODIDE_RECIPES_TARGETS` – package selection string for `pyodide build-recipes` (default: the tskit stack and its dependencies, listed in `build_pyodide_world.sh`; use `"*"` to build every recipe).

