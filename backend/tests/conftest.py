"""Re-export values tests import from this module.

The fixtures themselves live in ``tests.fixtures`` and are loaded once from
the backend root conftest, so ``apps/oee/tests`` can use them too.
"""

from tests.fixtures import TEST_PASSWORD

__all__ = ["TEST_PASSWORD"]
