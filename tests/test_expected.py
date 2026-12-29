"""turboimg against files that the real Pillow wrote, so this needs nothing but turboimg."""
import os

import pytest
from expected_cases import EXPECTED, cases, same_form

from turboimg import Image

CASES = cases("turboimg")


@pytest.mark.parametrize("name", CASES)
def test_expected(name):
    got = same_form(CASES[name]())
    with Image.open(os.path.join(EXPECTED, name + ".png")) as want:
        want.load()
        assert (got.mode, got.size) == (want.mode, want.size)
        assert got.tobytes() == want.tobytes()
        assert got.getpalette() == want.getpalette()


def test_every_file_is_used():
    assert {n[:-4] for n in os.listdir(EXPECTED)} == set(CASES)
