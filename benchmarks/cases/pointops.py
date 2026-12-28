from bench import case, of_mode


@case("pointops", "invert RGB")
def _(P, im):
    return P.ImageChops.invert(im)


@case("pointops", "copy RGB")
def _(P, im):
    return im.copy()
