"""AVIF, through the extension of an installed Pillow 13 if there is one. It wraps libavif and works on
plain bytes, so nothing of Pillow's image core is involved."""
from ._core.pillowext import borrow

borrow(__name__)
