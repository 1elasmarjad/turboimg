"""LittleCMS, through the extension of an installed Pillow 13 if there is one."""
from ._core.pillowext import borrow

borrow(__name__)
