# tskit_launcher

A JupyterLab extension that replaces the default launcher on
[tskit.dev/explore](https://tskit.dev/explore/) with a "Welcome" page linking to
the tskit-explore notebooks. It also resets the browser's saved JupyterLite UI
state when the site's content changes, using the `content-config.json` that
`../build.sh` writes. It is built and installed by `../build.sh` and is not
published to npm or PyPI.

## Development

You need Node.js. From this directory:

```bash
npm install
npm run build        # compile the TypeScript in src/ and build the labextension
pip install -e .     # make the extension available to `jupyter lite build`
```

Then run `../build.sh` from the repository root to rebuild the site.
