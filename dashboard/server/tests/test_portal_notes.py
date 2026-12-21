"""When a Windows run ends a test with "This portal is not running", the error should say what ended the portal.

The test client runs the app on an event loop in a thread of its own (anyio's blocking portal). anyio ends that
loop quietly whatever the reason, so conftest keeps a note of how the portal ended and adds the notes to the error."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import explained_portal_stop


def test_a_portal_that_stopped_early_is_explained_in_the_error():
    with pytest.raises(RuntimeError, match="portal is not running") as caught:
        with explained_portal_stop():
            with TestClient(FastAPI()) as c:
                # The portal ends before the client is done with it. cancel_remaining matters: without it the
                # app's lifespan task keeps the loop thread alive, and the client then waits for it forever.
                c.portal.call(c.portal.stop, True)
    text = str(caught.value)
    assert "stop(cancel_remaining=True)" in text
    assert "leaving the portal's loop" in text and "no error" in text


def test_a_portal_that_ends_normally_leaves_the_error_alone():
    with explained_portal_stop():
        with TestClient(FastAPI()) as c:
            assert c.get("/nothing-here").status_code == 404


def test_other_errors_pass_through_unchanged():
    with pytest.raises(RuntimeError, match="^something else$"):
        with explained_portal_stop():
            raise RuntimeError("something else")
