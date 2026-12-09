import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import nbformat
import pytest
from nbclient import NotebookClient


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
PYODIDE_LOCK = DIST / "static" / "pyodide" / "pyodide-lock.json"
JUPYTER_LITE_CONFIG = DIST / "jupyter-lite.json"


def test_pyodide_world_contains_expected_packages():
  """Sanity-check that the custom Pyodide world includes key packages."""
  data = json.loads(PYODIDE_LOCK.read_text(encoding="utf8"))
  packages = data["packages"]
  for name in ["tskit", "numpy", "scipy", "pandas", "msprime", "pysam", "zarr", "humanize", "tszip", "sc2ts"]:
    assert name in packages, f"{name} missing from pyodide-lock.json"


def test_pyodide_module_runtime_artifacts_are_present():
  pyodide_dir = PYODIDE_LOCK.parent
  for name in [
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
  ]:
    assert (pyodide_dir / name).exists(), f"{name} missing from Pyodide runtime"


def test_pyodide_lock_package_files_are_present():
  pyodide_dir = PYODIDE_LOCK.parent
  data = json.loads(PYODIDE_LOCK.read_text(encoding="utf8"))
  for package in data["packages"].values():
    file_name = package.get("file_name")
    if file_name is not None:
      assert (pyodide_dir / file_name).exists(), f"{file_name} missing from Pyodide runtime"


def test_configured_pyodide_module_exists():
  config = json.loads(JUPYTER_LITE_CONFIG.read_text(encoding="utf8"))
  settings = config["jupyter-config-data"]["litePluginSettings"][
    "@jupyterlite/pyodide-kernel-extension:kernel"
  ]
  pyodide_url = settings["pyodideUrl"]
  assert pyodide_url.endswith(".mjs")
  assert (DIST / pyodide_url.removeprefix("./")).exists()


def test_pyodide_kernel_uses_native_dynamic_import():
  extension_dir = DIST / "extensions" / "@jupyterlite" / "pyodide-kernel-extension" / "static"
  js_files = list(extension_dir.glob("*.js"))
  assert js_files
  bundle_source = "\n".join(path.read_text(encoding="utf8") for path in js_files)
  assert 'Function("url","return import(url)")' in bundle_source


def test_pyodide_kernel_uses_module_workers():
  extension_dir = DIST / "extensions" / "@jupyterlite" / "pyodide-kernel-extension" / "static"
  js_files = list(extension_dir.glob("*.js"))
  assert js_files
  bundle_source = "\n".join(path.read_text(encoding="utf8") for path in js_files)
  assert '{type:"module"}' in bundle_source
  assert "{type:void 0}" not in bundle_source


def test_pyodide_kernel_does_not_piplite_install_sqlite3():
  extension_dir = DIST / "extensions" / "@jupyterlite" / "pyodide-kernel-extension" / "static"
  js_files = list(extension_dir.glob("*.js"))
  assert js_files
  bundle_source = "\n".join(path.read_text(encoding="utf8") for path in js_files)
  assert "sqlite3" not in bundle_source


def test_pyodide_runtime_imports_sqlite3():
  if shutil.which("node") is None:
    pytest.skip("node is required to smoke-test the local Pyodide runtime")

  script = textwrap.dedent(
    """
    import { loadPyodide } from './dist/static/pyodide/pyodide.mjs';
    const pyodide = await loadPyodide({ indexURL: './dist/static/pyodide/' });
    await pyodide.runPythonAsync(`
    import sqlite3, _sqlite3
    assert sqlite3.sqlite_version
    assert _sqlite3.sqlite_version
    `);
    """
  )
  result = subprocess.run(
    ["node", "--input-type=module", "-e", script],
    cwd=ROOT,
    capture_output=True,
    text=True,
    timeout=60,
    check=False,
  )
  assert result.returncode == 0, result.stdout + result.stderr


def _execute_notebook(notebook_path: Path, *, cells: int | None = None, timeout: int = 600) -> None:
  """Execute a notebook using the local CPython kernel.

  If `cells` is provided, only the first `cells` code cells are executed.
  """
  nb = nbformat.read(notebook_path, as_version=4)
  for cell in nb.cells:
    if cell.cell_type == "code":
      cell.source = cell.source.replace('"/drive/', f'"{notebook_path.parent}/')
      cell.source = cell.source.replace(
        "from pyodide.http import pyfetch",
        "from pathlib import Path",
      )
      cell.source = cell.source.replace(
        'response = await pyfetch("/files/data/demo.trees")\n'
        "ts = tskit.load(io.BytesIO(await response.bytes()))",
        'ts = tskit.load(Path("data/demo.trees"))',
      )

  if cells is not None:
    code_cells = [c for c in nb.cells if c.cell_type == "code"]
    if code_cells:
      nb.cells = code_cells[:cells]

  cwd = os.getcwd()
  try:
    os.chdir(notebook_path.parent)
    client = NotebookClient(nb, timeout=timeout, kernel_name="python3")
    client.execute()
  finally:
    os.chdir(cwd)


def test_tskit_notebook_executes():
  _execute_notebook(ROOT / "content" / "tskit.ipynb")


def test_sc2ts_notebook_imports_and_loads():
  # Run just the first code cell, which imports tszip/sc2ts and loads the ARG.
  _execute_notebook(ROOT / "content" / "sc2ts.ipynb", cells=1, timeout=900)
