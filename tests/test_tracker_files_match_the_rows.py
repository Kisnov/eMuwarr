"""Temporary, for the commit that moves the rows into the files: what the files give is what the rows say."""
from emuwarez_uploadrr.services import trackers


def test_the_files_give_the_same_rows_in_the_same_order():
    loaded = trackers.load_trackers()
    assert list(loaded) == list(trackers.TRACKERS)
    assert loaded == trackers.TRACKERS
