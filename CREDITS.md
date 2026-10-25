# Credits and licensing

CataPack originates from the astronomical catalog tools by **Paolo Montegriffo**,
copyright **2001–2006 INAF — Osservatorio Astronomico di Bologna**. Their source
headers license the original program under GNU GPL version 2 or any later version.
The Python modernization retains that licensing choice: **GPL-2.0-or-later**.
See [LICENSE](LICENSE) for the full GPL version 2 text.

Python modernization and beta distribution: **Luca Rosignoli and contributors**.
This repository distributes the Python suite, tests, synthetic examples and manual;
the original C source archive and its bundled third-party libraries are not shipped
here. No affiliation or endorsement beyond the historical attribution is implied.

The runtime uses NumPy, SciPy, pandas, Astropy, Matplotlib, PyArrow, h5py and
threadpoolctl under their respective licenses. The prebuilt manual is generated
with Sphinx, MyST and Furo; bundled assets retain upstream license notices,
including the [full upstream notices](docs/manual/_static/third-party-notices.txt)
and the notice accompanying Furo's JavaScript. Those tools are not required
to read the installed manual.

User-supplied scientific catalogs and private working databases are excluded from
the repository. The downloadable tutorial creates synthetic data without external
catalogs or downloads.
