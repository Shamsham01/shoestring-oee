"""Shared fixtures for every test path, including apps/oee/tests.

The fixture module is not itself a conftest, so pytest can load it once
without registering tests/conftest.py a second time.
"""

pytest_plugins = ["tests.fixtures"]
