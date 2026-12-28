"""The engine side of turboimg: what Pillow's C extension `_imaging` does, over the Blood library.

`image.py` holds the pixel container. Every other module is one domain and exposes
`install(ImagingCore, module)`, which adds methods to the container and functions to `_imaging`.
"""
