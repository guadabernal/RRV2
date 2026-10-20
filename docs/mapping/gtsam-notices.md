# GTSAM dependency notices

The optional graph dependency pins GTSAM 4.3.0. Its wheel metadata requires
NumPy and pytest >=9.0.1. The project lock retains those dependencies. The
tested existing environment uses CPython 3.12.13 on macOS ARM64, GTSAM 4.3.0,
and NumPy 2.5.3. SciPy 1.17.0 supplies an independent test objective. No new
environment installation was performed for this implementation.

The [exact release license](https://github.com/borglab/gtsam/blob/4.3.0/LICENSE.BSD)
has three BSD conditions, including the endorsement restriction. The
[release notices](https://github.com/borglab/gtsam/blob/4.3.0/LICENSE) identify
CCOLAMD 2.9.6 under BSD-3, Eigen 3.4.0 and Spectra 1.1.0 under MPL2, and
METIS 5.1.0 under Apache 2.0. Eigen has additional third-party notices.
These upstream names and versions describe that release's notice file.

RRV2 imports the separately installed package. It does not vendor or bundle
the GTSAM binary in its source or wheel. A distribution that bundles GTSAM
must retain its applicable copyright, license, disclaimer, and third-party
notices. The inspected installed dist-info directory contains no license file,
so that directory alone is not a complete redistribution notice source.
The [4.3.0 package record](https://pypi.org/project/gtsam/4.3.0/) and hashed wheel
URLs in `uv.lock` identify the selected release.
