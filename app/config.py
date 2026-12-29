"""Every setting in one place. Each one can be overridden with an environment variable.

Other modules read these as `config.NAME` at call time, so a test can change one value.
"""

import os

DATA_DIR = os.getenv("DATA_DIR", "data")  # downloaded Drive files are kept here
