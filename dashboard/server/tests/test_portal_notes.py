"""When a Windows run ends a test with "This portal is not running", the error should say what ended the portal.

The test client runs the app on an event loop in a thread of its own (anyio's blocking portal). anyio ends that
loop quietly whatever the reason, so conftest keeps a note of how the portal ended and adds the notes to the error."""
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import conftest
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


# ---- the one Windows crash the clean-up tolerates ----
# On Windows, asyncio's Proactor loop sometimes dies in its own socket polling while a test client shuts down:
# a socket read is aborted (WinError 995), and the loop then fails a second time marking that read's future done.
# The test has passed by then, and nothing in this repo's code is in the traceback. The sample below is the note
# kept by a real failed Windows run.
CRASH = (Path(__file__).parent / "fixtures" / "windows_loop_crash_note.txt").read_text()


def _pretend_the_portal_ended_with(note: str, *, on_windows: bool):
    """Run explained_portal_stop() the way TestClient's clean-up fails when the portal is gone, with `note` as the
    portal's last note."""
    conftest.ON_WINDOWS, saved = on_windows, conftest.ON_WINDOWS
    try:
        with conftest.explained_portal_stop():
            conftest.PORTAL_NOTES.append(note)
            raise RuntimeError("This portal is not running")
    finally:
        conftest.ON_WINDOWS = saved


def test_the_known_windows_crash_is_a_warning_on_windows():
    with pytest.warns(RuntimeWarning, match="asyncio's Windows event loop crashed") as warned:
        _pretend_the_portal_ended_with(CRASH, on_windows=True)
    # the warning keeps the whole note, so a failed run's log still shows what happened
    assert "WinError 995" in str(warned[0].message) and "InvalidStateError" in str(warned[0].message)


def test_the_same_crash_still_fails_when_not_on_windows():
    with pytest.raises(RuntimeError, match="portal is not running"):
        _pretend_the_portal_ended_with(CRASH, on_windows=False)


@pytest.mark.parametrize("without", [
    "WinError 995",                     # a different socket error
    "InvalidStateError",                # the loop did not fail a second time
    "f.set_exception(e)",               # the second failure came from somewhere else
    "windows_events.py",                # not the Windows loop at all
])
def test_a_note_that_is_not_the_whole_crash_still_fails(without):
    assert without in CRASH
    with pytest.raises(RuntimeError, match="portal is not running") as caught:
        _pretend_the_portal_ended_with(CRASH.replace(without, "REMOVED"), on_windows=True)
    assert "How the portal's loop ended" in str(caught.value)


def test_a_portal_that_stopped_early_still_fails_on_windows():
    # the real thing, not a note: stopping the portal by hand is not the Windows crash
    with pytest.raises(RuntimeError, match="portal is not running"):
        saved, conftest.ON_WINDOWS = conftest.ON_WINDOWS, True
        try:
            with conftest.explained_portal_stop():
                with TestClient(FastAPI()) as c:
                    c.portal.call(c.portal.stop, True)
        finally:
            conftest.ON_WINDOWS = saved
