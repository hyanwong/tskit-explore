import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import textwrap
import threading
from pathlib import Path
from urllib.parse import urljoin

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


KERNEL_EXTENSION_STATIC = DIST / "extensions" / "@jupyterlite" / "pyodide-kernel-extension" / "static"

# Mirrors the start-up sequence of the JupyterLite Pyodide kernel worker
# (initRuntime, initPackageManager, initKernel), then runs a cell through the
# kernel's own execute path. Catches version clashes between the kernel and the
# packages in the Pyodide build (e.g. micropip vs piplite, IPython vs
# pyodide-kernel) that only show up in the browser.
KERNEL_SMOKE_SCRIPT = """
const [pipliteWheelUrl, pipliteUrls, disablePyPI, kernelPackages] = process.argv.slice(1);
const { loadPyodide } = await import('./dist/static/pyodide/pyodide.mjs');
const pyodide = await loadPyodide({ indexURL: './dist/static/pyodide/' });

// Once the kernel has taken over Python's output streams, exceptions can
// arrive with an empty message, so never let an empty message count as success.
const describe = (err) => (err && err.message) || String(err) || 'unknown error';

async function step(label, code) {
  try {
    await pyodide.runPythonAsync(code);
  } catch (err) {
    console.error(`Kernel start-up failed at: ${label}\\n${describe(err)}`);
    process.exit(1);
  }
}

await pyodide.loadPackage(['micropip']);
await step('installing piplite', `
import micropip
await micropip.install(${JSON.stringify(pipliteWheelUrl)}, keep_going=True)
`);
await step('configuring piplite', `
import piplite.piplite
piplite.piplite._PIPLITE_DISABLE_PYPI = ${disablePyPI === 'true' ? 'True' : 'False'}
piplite.piplite._PIPLITE_URLS = ${pipliteUrls}
`);
for (const name of JSON.parse(kernelPackages)) {
  await step(`piplite.install('${name}')`, `
import piplite
await piplite.install(${JSON.stringify(name)}, keep_going=True)
`);
}
await step('import pyodide_kernel', 'import pyodide_kernel');
// Run a cell the way the kernel worker does (kernel_instance.run), and report
// the outcome as a return value, since the kernel redirects Python's output.
const cell = [
  'import tskit, msprime',
  'ts = msprime.sim_ancestry(2, random_seed=1)',
  'num_nodes = ts.num_nodes',
].join('\\n');
let outcome;
try {
  outcome = await pyodide.runPythonAsync(`
import traceback
import pyodide_kernel
kernel = pyodide_kernel.kernel_instance
try:
    result = await kernel.run(${JSON.stringify(cell)})
except Exception:
    result = {"status": "error", "ename": "Exception raised by kernel.run", "evalue": "",
              "traceback": [traceback.format_exc()]}
if hasattr(result, "to_py"):
    result = result.to_py()
if result.get("status") != "ok":
    outcome = chr(10).join(
        [f"{result.get('ename')}: {result.get('evalue')}", *result.get("traceback", [])]
    )
elif not kernel.interpreter.user_ns.get("num_nodes"):
    outcome = f"Cell ran but did not set num_nodes: {result}"
else:
    outcome = "ok"
outcome
`);
} catch (err) {
  outcome = describe(err);
}
if (outcome !== 'ok') {
  console.error(`Running a cell through the kernel failed:\\n${outcome}`);
  process.exit(1);
}
"""


def test_pyodide_kernel_starts_and_runs_a_cell():
  if shutil.which("node") is None:
    pytest.skip("node is required to smoke-test the Pyodide kernel")

  config = json.loads(JUPYTER_LITE_CONFIG.read_text(encoding="utf8"))
  settings = config["jupyter-config-data"]["litePluginSettings"][
    "@jupyterlite/pyodide-kernel-extension:kernel"
  ]
  bundle_source = "\n".join(
    path.read_text(encoding="utf8") for path in KERNEL_EXTENSION_STATIC.glob("*.js")
  )
  # The packages the kernel worker piplite-installs at start-up.
  kernel_package_lists = {
    match for match in re.findall(r'\[(?:"[\w.-]+",?)+\]', bundle_source)
    if '"ipykernel"' in match and '"pyodide-kernel"' in match
  }
  assert len(kernel_package_lists) == 1, (
    f"Could not find the kernel's start-up package list in the bundle: {kernel_package_lists}"
  )
  piplite_wheels = list((KERNEL_EXTENSION_STATIC / "pypi").glob("piplite-*.whl"))
  assert len(piplite_wheels) == 1, piplite_wheels

  # micropip in Node fetches over HTTP, so serve dist/ locally.
  class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
      pass

  handler = functools.partial(QuietHandler, directory=str(DIST))
  server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
  base_url = f"http://127.0.0.1:{server.server_address[1]}/"
  thread = threading.Thread(target=server.serve_forever, daemon=True)
  thread.start()
  try:
    result = subprocess.run(
      [
        "node",
        "--input-type=module",
        "-e",
        KERNEL_SMOKE_SCRIPT,
        urljoin(base_url, piplite_wheels[0].relative_to(DIST).as_posix()),
        json.dumps([urljoin(base_url, url) for url in settings.get("pipliteUrls", [])]),
        json.dumps(bool(settings.get("disablePyPIFallback", False))),
        kernel_package_lists.pop(),
      ],
      cwd=ROOT,
      capture_output=True,
      text=True,
      timeout=600,
      check=False,
    )
  finally:
    server.shutdown()
    server.server_close()
  assert result.returncode == 0, result.stdout[-5000:] + result.stderr[-5000:]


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
