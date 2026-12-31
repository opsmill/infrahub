import logging
from unittest.mock import Mock, patch as replace

import pytest
from pytest import raises as expect
from fast_depends import dependency_provider as provider
from infrahub.log import configure_logging as start_logging

# ruleid: raises-match
with expect(ValueError):
    run()
# ruleid: raises-match
with pytest.raises(ValueError, match=""):
    run()
# ok: raises-match
with expect(ValueError, match=r"^invalid$"):
    run()

# ruleid: no-mocking
value = Mock()
# ruleid: no-mocking
replace("module.method", return_value=logging.getLogger())
# ok: no-mocking
replace("module.get_run_logger", return_value=logging.getLogger())
# ok: no-mocking
httpx_mock.add_response(json={})
# ruleid: no-mocking
mocker.patch.object(module, "attr")
# ruleid: no-mocking
mocker.patch.dict(module.settings, {})
# ruleid: no-freezegun
from freezegun import freeze_time
# ruleid: no-test-startup
start_logging()
# ruleid: no-dependency-scope
with provider.scope(dependency, override):
    run()

# ruleid: xfail-reason, xfail-strict
@pytest.mark.xfail()
def test_gap(): pass
# ruleid: xfail-reason, xfail-strict
@pytest.mark.xfail
def test_bare_gap(): pass
# ruleid: xfail-reason
@pytest.mark.xfail(strict=True, reason="")
def test_empty_reason(): pass
# ruleid: xfail-reason
@pytest.mark.xfail(strict=True, reason=None)
def test_null_reason(): pass
# ruleid: xfail-not-strict
@pytest.mark.xfail(strict=False, reason="Not implemented")
def test_gap(): pass
# ok: xfail-reason, xfail-not-strict, xfail-strict
@pytest.mark.xfail(strict=True, reason="Not implemented")
def test_gap(): pass
