"""Test package bootstrap.

Makes the ``schedlab`` package importable when the tests are run from a
fresh checkout without installing it first. The installed layout
(``pip install .``) works without this file; the bootstrap is a no-op
there.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
