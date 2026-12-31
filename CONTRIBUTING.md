# Contributing

Start with a requirement, a small synthetic example and a predicted outcome. Include the passing controls, the intended failure site and a nearby failure that must receive no credit. Keep test inputs free of real credentials, production data and third-party code.

Use a fresh CPython 3.11+ environment. From the repository root, install from source or build the wheel as shown below. The wheel build uses setuptools 77 or newer. Building from source may need access to a package index. Once installed, the tests and CLI run offline.

```sh
python -m pip wheel --no-deps . --wheel-dir dist
python -m pip install --no-index --no-deps dist/faultwitness-0.1.0-py3-none-any.whl
python -m unittest discover -s tests -v
python experiments/self_check.py
```

Use `--no-build-isolation --no-index` with `pip wheel` when the build backend is already installed. Exercise the [demo and offline verifier](README.md#try-it) before submitting. If you change a self-test anchor, update it to exercise the same failure and rerun the controls. Avoid adding runtime dependencies. Keep private evidence out of version control.

Any additional adapter needs a defined reach signal, failure attribution, process cleanup and end-to-end negative tests. Document any change to the evidence schema or supported interpreter versions. Submit only material you can license under [MIT](LICENSE).
