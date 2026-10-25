# Versioned offline manual

The user approved an English practical/scientific manual opened in the browser,
both from the GUI and `catapack docs`. A local HTML bundle avoids a network/server
requirement and preserves agreement with the installed release.

Sources live in docs/manual. Sphinx/MyST/Furo are documentation-build extras, not
runtime dependencies. The generated src/catapack/_docs resource is retained in
the project and included in wheel/sdist so a source install needs no Sphinx build.
Contributors regenerate with tools/build_manual.py; CI rejects stale source hashes
or version mismatches. References derive from public API docstrings and the actual
CLI parser with canonical prog=catapack. Downloaded script/notebook sources are
fingerprinted too. Generated HTML is not edited manually.

One internal documentation module owns predefined topic IDs and local resource
resolution. Documentation opens home; F1 maps tabs/dialogs to topics. CLI --path
works without a browser. Missing/damaged/version-mismatched resources produce
actionable errors rather than silently opening an unrelated online version.

Network-independent search and assets are tested in a fresh browser profile with
external DNS blocked. This does not modify the user's normal browser or network
settings. Hosted docs, translations and PDF output remain future work.
