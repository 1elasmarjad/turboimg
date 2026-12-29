"""What libtiff 4.7.2 knows about each tag: `FIELDS[tag]` is (kind, type, write count, pass count).

The type is a TIFF type number. The write count is how many values a caller hands over: -1 and -3 mean
any number. The pass count says whether that number comes along. From the table in `tif_dirinfo.c`.
"""
from __future__ import annotations

# KNOWN tags have a place of their own in a directory, CUSTOM ones go on a list, IGNORED ones are refused.
KNOWN, CUSTOM, IGNORED = 0, 1, 2

_GROUPS = {
    (CUSTOM, 1, -3, True): (343, 700, 34377,),
    (CUSTOM, 1, -1, True): (
        33422, 50709, 50710, 50740, 50827, 50931, 50932, 50934, 50936, 50942, 50966, 50967, 50968,
    ),
    (CUSTOM, 1, 1, False): (402, 405,),
    (CUSTOM, 1, 4, False): (404, 37398, 50706, 50707,),
    (CUSTOM, 1, 16, False): (50781, 50969, 50972, 50973, 51111,),
    (CUSTOM, 2, -1, False): (
        269, 270, 271, 272, 285, 305, 315, 316, 337, 33302, 33303, 33423, 33432, 34852, 34909, 34911, 37394, 37395,
        50708, 50735, 50971, 51182, 52526, 52528,
    ),
    (CUSTOM, 2, 20, False): (306, 36867,),
    (CUSTOM, 3, -1, True): (434, 37396, 50712,),
    (CUSTOM, 3, 1, False): (
        264, 265, 332, 346, 34850, 34855, 34857, 34859, 37383, 37384, 37385, 37392, 37399, 50711, 50741, 50778, 50779,
        50879, 51177, 51180, 51181, 52529,
    ),
    (CUSTOM, 3, 2, False): (336, 33421, 50713,),
    (CUSTOM, 4, -1, True): (559, 50717, 50830,),
    (CUSTOM, 4, 1, False): (
        344, 345, 401, 403, 435, 33300, 33301, 34908, 34910, 37393, 50733, 50941, 50970, 50975, 51107, 51108, 51110,
    ),
    (CUSTOM, 4, 2, False): (34732, 50974, 51089, 51090,),
    (CUSTOM, 4, 3, False): (50937, 50981,),
    (CUSTOM, 4, 4, False): (50829, 52536,),
    (CUSTOM, 5, -1, True): (33434, 33437, 37386, 37387, 37397, 50714, 50727, 50728,),
    (CUSTOM, 5, 1, False): (
        37122, 37378, 37381, 37390, 37391, 50731, 50732, 50734, 50737, 50738, 50739, 50780, 50935, 51109, 51178, 51179,
    ),
    (CUSTOM, 5, 2, False): (318, 50718, 50719, 50720, 50729, 51091,),
    (CUSTOM, 5, 3, False): (529,),
    (CUSTOM, 5, 4, False): (50736, 51125,),
    (CUSTOM, 5, 6, False): (319,),
    (CUSTOM, 7, -3, True): (
        33723, 34675, 34856, 37388, 37389, 37724, 51008, 51009, 51022, 52525, 52533, 52534, 52543, 53535,
    ),
    (CUSTOM, 7, -1, True): (50828, 50831, 50833,),
    (CUSTOM, 8, -1, True): (34858,),
    (CUSTOM, 10, -1, True): (
        433, 37379, 37380, 37382, 50715, 50716, 50721, 50722, 50723, 50724, 50725, 50726, 50832, 50834, 50964, 50965,
        52530, 52531, 52532, 52538,
    ),
    (CUSTOM, 10, 1, False): (37377, 50730,),
    (CUSTOM, 11, -1, True): (50938, 50939, 50940, 50982, 52537,),
    (CUSTOM, 11, 1, False): (33304,),
    (CUSTOM, 11, 16, False): (33305, 33306,),
    (CUSTOM, 12, -1, True): (51041,),
    (CUSTOM, 12, 1, False): (37439, 51112,),
    (CUSTOM, 16, 1, False): (34665, 34853,),
    (CUSTOM, 18, -1, True): (50933,),
    (CUSTOM, 18, 1, False): (400, 40965,),
    (IGNORED, 3, -1, False): (291,),
    (IGNORED, 3, 1, False): (255, 290, 300,),
    (IGNORED, 16, -1, False): (288, 289,),
    (KNOWN, 0, -1, False): (340, 341,),
    (KNOWN, 2, -1, True): (333,),
    (KNOWN, 3, -1, False): (280, 281, 301, 320, 339, 32996,),
    (KNOWN, 3, -1, True): (338,),
    (KNOWN, 3, 1, False): (258, 259, 262, 263, 266, 274, 277, 284, 296, 334, 531, 32995,),
    (KNOWN, 3, 2, False): (297, 321, 530,),
    (KNOWN, 4, 1, False): (254, 256, 257, 278, 322, 323, 32997, 32998,),
    (KNOWN, 5, 1, False): (282, 283, 286, 287,),
    (KNOWN, 5, 6, False): (532,),
    (KNOWN, 16, -1, False): (273, 279,),
    (KNOWN, 16, 1, False): (324, 325,),
    (KNOWN, 18, -1, True): (330,),
}
FIELDS = {tag: group for group, tags in _GROUPS.items() for tag in tags}

# Tags that only exist while a compression that uses them is set.
_FAX = {326: (KNOWN, 4, 1, False), 327: (KNOWN, 3, 1, False), 328: (KNOWN, 4, 1, False)}
_PREDICTOR = {317: (KNOWN, 3, 1, False)}
CODEC_FIELDS = {
    2: _FAX, 32771: _FAX, 3: {**_FAX, 292: (KNOWN, 4, 1, False)}, 4: {**_FAX, 293: (KNOWN, 4, 1, False)},
    5: _PREDICTOR, 8: _PREDICTOR, 32946: _PREDICTOR, 34925: _PREDICTOR, 50000: _PREDICTOR,
    7: {347: (KNOWN, 7, -3, True), 65537: (KNOWN, 0, 0, False)},
}
