"""Tests for the pure geometry behind the Rectilinear Shape detector.

Every fixture is synthesised with numpy/cv2, so the expected values follow
from the construction: a square's two edge families are equal (C2 -> 0), a
1.5:1 rectangle leaves C2 = (L - W) / (L + W) = 0.2, and a single straight
edge is one family (C2 -> 1).
"""

import math

import cv2
import numpy as np
import pytest

from algorithms.Shared.services import RectilinearGeometry as geometry
from algorithms.Shared.services.RectilinearGeometry import RotRect


def _frame(length, width, angle_deg, size=200, inside=180, outside=100):
    """A flat frame holding one anti-aliased filled rectangle at its centre."""
    img = np.full((size, size), outside, np.uint8)
    corners = cv2.boxPoints(((size / 2, size / 2), (length, width), angle_deg))
    cv2.fillPoly(img, [np.rint(corners * 16).astype(np.int32)], inside, lineType=cv2.LINE_AA, shift=4)
    return cv2.GaussianBlur(img, (0, 0), 0.8)


def _centre_boxiness(img, window_px):
    mag, ang = geometry.compute_gradients(img)
    boxiness, c4, c2, theta, _ = geometry.boxiness_map(mag, ang, window_px, 0.05, 1)
    centre = img.shape[0] // 2
    return boxiness[centre, centre], c4[centre, centre], c2[centre, centre], theta[centre, centre]


# --- boxiness_map -----------------------------------------------------------

@pytest.mark.parametrize('angle', [0, 20, 30, 45, 70])
def test_a_square_is_maximally_boxy(angle):
    boxiness, c4, c2, _ = _centre_boxiness(_frame(40, 40, angle), 50)
    assert boxiness > 0.9
    assert c2 < 0.05


@pytest.mark.parametrize('angle', [0, 30, 45])
def test_a_one_and_a_half_to_one_rectangle_scores_about_point_eight(angle):
    boxiness, c4, c2, _ = _centre_boxiness(_frame(60, 40, angle), 75)
    assert c2 == pytest.approx(0.2, abs=0.03)
    assert boxiness == pytest.approx(0.8 * c4, abs=0.02)
    assert 0.7 < boxiness < 0.85


@pytest.mark.parametrize('angle', [0, 25, 60])
def test_the_dominant_orientation_follows_the_rectangle(angle):
    _, _, _, theta = _centre_boxiness(_frame(60, 40, angle), 75)
    offset = abs(((theta - angle) + 45.0) % 90.0 - 45.0)
    assert offset < 2.0


def test_a_single_straight_edge_is_not_boxy():
    img = np.full((200, 200), 100, np.uint8)
    cv2.line(img, (0, 40), (200, 160), 180, 6)
    mag, ang = geometry.compute_gradients(cv2.GaussianBlur(img, (0, 0), 0.8))
    boxiness = geometry.boxiness_map(mag, ang, 75, 0.05, 1)[0]
    assert boxiness.max() < 0.1


@pytest.mark.parametrize('sigma', [3, 10, 25])
def test_isotropic_noise_is_not_boxy(sigma):
    rng = np.random.default_rng(1)
    img = np.clip(rng.normal(110, sigma, (300, 300)), 0, 255).astype(np.uint8)
    mag, ang = geometry.compute_gradients(cv2.GaussianBlur(img, (0, 0), 0.8))
    floor = max(0.05, 0.05 * float(np.median(mag)))
    boxiness = geometry.boxiness_map(geometry.boxiness_weights(mag), ang, 75, floor, 1)[0]
    assert float(np.percentile(boxiness, 99)) < 0.2


def test_a_flat_frame_has_no_boxiness():
    img = np.full((120, 120), 90, np.uint8)
    mag, ang = geometry.compute_gradients(img)
    boxiness = geometry.boxiness_map(mag, ang, 40, 0.05, 1)[0]
    assert not boxiness.any()


def test_decimation_shrinks_the_grid_but_keeps_the_answer():
    img = _frame(60, 40, 30)
    mag, ang = geometry.compute_gradients(img)
    full = geometry.boxiness_map(mag, ang, 75, 0.05, 1)[0]
    reduced = geometry.boxiness_map(mag, ang, 75, 0.05, 4)[0]
    assert reduced.shape == (50, 50)
    assert reduced[25, 25] == pytest.approx(full[100, 100], abs=0.05)


def test_boxiness_weights_remove_the_noise_floor():
    mag = np.array([[1.0, 1.0, 1.0, 10.0]], np.float32)
    weights = geometry.boxiness_weights(mag)
    assert weights.tolist() == [[0.0, 0.0, 0.0, 8.0]]


# --- size_score ---------------------------------------------------------------

RANGES = (35.0, 80.0, 20.0, 55.0)


@pytest.mark.parametrize('length, width', [(35, 20), (60, 40), (80, 55)])
def test_size_inside_the_range_scores_one(length, width):
    assert geometry.size_score(length, width, RANGES, 0.2) == 1.0


def test_size_decay_is_symmetric_in_log_ratio():
    """Too large by a factor k must score the same as too small by 1/k."""
    too_large = geometry.size_score(80.0 * 1.3, 40.0, RANGES, 0.2)
    too_small = geometry.size_score(35.0 / 1.3, 40.0, RANGES, 0.2)
    assert too_large == pytest.approx(too_small)
    assert 0.0 < too_large < 1.0


def test_size_score_falls_with_distance():
    near = geometry.size_score(90.0, 40.0, RANGES, 0.2)
    far = geometry.size_score(140.0, 40.0, RANGES, 0.2)
    assert near > far
    assert far < 0.01


def test_a_wider_tolerance_decays_more_slowly():
    assert geometry.size_score(100.0, 40.0, RANGES, 0.4) > geometry.size_score(100.0, 40.0, RANGES, 0.2)


def test_a_degenerate_size_scores_zero():
    assert geometry.size_score(0.0, 40.0, RANGES, 0.2) == 0.0


# --- rotated_nms --------------------------------------------------------------

def test_duplicates_collapse_to_the_highest_score():
    rects = [
        RotRect(100, 100, 60, 40, 10),
        RotRect(102, 101, 58, 41, 12),
        RotRect(99, 98, 61, 39, 8),
    ]
    assert geometry.rotated_nms(rects, [60.0, 80.0, 70.0], 0.3) == [1]


def test_separate_objects_both_survive():
    rects = [RotRect(100, 100, 60, 40, 0), RotRect(200, 100, 60, 40, 0)]
    assert sorted(geometry.rotated_nms(rects, [50.0, 60.0], 0.3)) == [0, 1]


def test_kept_indices_are_highest_score_first():
    rects = [RotRect(100, 100, 60, 40, 0), RotRect(300, 100, 60, 40, 0), RotRect(500, 100, 60, 40, 0)]
    assert geometry.rotated_nms(rects, [10.0, 30.0, 20.0], 0.3) == [1, 2, 0]


# --- segments and hypotheses --------------------------------------------------

def test_detect_segments_on_a_blank_frame_is_empty_not_none():
    segments = geometry.detect_segments(np.full((100, 100), 128, np.uint8), 5, 200, 10.0)
    assert isinstance(segments, np.ndarray)
    assert segments.shape == (0, 4)


def test_detect_segments_finds_the_sides_of_a_rectangle():
    segments = geometry.detect_segments(_frame(60, 40, 0), 10, 100, 10.0)
    lengths = sorted(np.hypot(segments[:, 2] - segments[:, 0], segments[:, 3] - segments[:, 1]))
    assert len(segments) >= 4
    assert lengths[-1] == pytest.approx(60, abs=6)


def test_detect_segments_drops_low_contrast_edges():
    faint = _frame(60, 40, 0, inside=106, outside=100)
    assert len(geometry.detect_segments(faint, 10, 100, 10.0)) == 0


def _assert_near(rect, cx, cy, length, width, angle):
    assert math.hypot(rect.cx - cx, rect.cy - cy) < 3.0
    assert rect.length == pytest.approx(length, abs=4)
    assert rect.width == pytest.approx(width, abs=4)
    offset = abs(((rect.angle_deg - angle) + 90.0) % 180.0 - 90.0)
    assert offset < 3.0


def test_two_perpendicular_sides_imply_the_whole_rectangle():
    # The bottom and left sides of a 60 x 40 rectangle centred on (100, 100).
    segments = np.array([[70, 120, 130, 120], [70, 120, 70, 80]], np.float32)
    rects = geometry.corner_hypotheses(segments, 12.0, 4.0, 100)
    assert len(rects) == 1
    _assert_near(rects[0], 100, 100, 60, 40, 0)


def test_segments_that_do_not_meet_form_no_corner():
    segments = np.array([[70, 120, 130, 120], [70, 100, 70, 60]], np.float32)
    rects = geometry.corner_hypotheses(segments, 12.0, 4.0, 100)
    assert rects == []


def test_two_parallel_sides_imply_the_whole_rectangle():
    segments = np.array([[70, 80, 130, 80], [70, 120, 130, 120]], np.float32)
    rects = geometry.parallel_hypotheses(segments, 12.0, (16, 96), 100)
    assert len(rects) == 1
    _assert_near(rects[0], 100, 100, 60, 40, 0)


def test_parallels_outside_the_separation_range_are_ignored():
    segments = np.array([[70, 80, 130, 80], [70, 90, 130, 90]], np.float32)
    rects = geometry.parallel_hypotheses(segments, 12.0, (16, 96), 100)
    assert rects == []


def test_a_fragmented_side_also_yields_the_union_hypothesis():
    """One side broken by LSD: the overlap closes short, the union closes true."""
    segments = np.array([[70, 80, 130, 80], [70, 120, 105, 120]], np.float32)
    rects = geometry.parallel_hypotheses(segments, 12.0, (16, 96), 100)
    assert len(rects) == 2
    assert max(r.length for r in rects) == pytest.approx(60, abs=1)


# Reference pairings: the per-pair logic, written as a plain loop over every
# pair. The array implementations must reproduce it exactly, in order.

def _direction(segment):
    return math.degrees(math.atan2(segment[3] - segment[1], segment[2] - segment[0])) % 180.0


def _axial(a, b):
    diff = abs(a - b) % 180.0
    return min(diff, 180.0 - diff)


def _mean_axis(a, b):
    return (a + (((b - a + 90.0) % 180.0) - 90.0) * 0.5) % 180.0


def _reference_corners(segments, angle_tol, join_px):
    rects = []
    for i, j in ((i, j) for i in range(len(segments)) for j in range(i + 1, len(segments))):
        seg_i, seg_j = segments[i], segments[j]
        dir_i, dir_j = _direction(seg_i), _direction(seg_j)
        if abs(_axial(dir_i, dir_j) - 90.0) > angle_tol:
            continue
        ends_i = ((seg_i[0], seg_i[1]), (seg_i[2], seg_i[3]))
        ends_j = ((seg_j[0], seg_j[1]), (seg_j[2], seg_j[3]))
        gap, near_i, near_j = min((math.hypot(ends_i[a][0] - ends_j[b][0], ends_i[a][1] - ends_j[b][1]), a, b)
                                  for a in range(2) for b in range(2))
        if gap > join_px:
            continue
        x1, y1, x2, y2 = seg_i
        x3, y3, x4, y4 = seg_j
        denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        corner = None
        if abs(denom) >= 1e-9:
            det_a, det_b = x1 * y2 - y1 * x2, x3 * y4 - y3 * x4
            corner = ((det_a * (x3 - x4) - (x1 - x2) * det_b) / denom, (det_a * (y3 - y4) - (y1 - y2) * det_b) / denom)
        near_point_i, near_point_j = ends_i[near_i], ends_j[near_j]
        if corner is None or math.hypot(corner[0] - near_point_i[0], corner[1] - near_point_i[1]) > 2.0 * join_px:
            corner = ((near_point_i[0] + near_point_j[0]) * 0.5, (near_point_i[1] + near_point_j[1]) * 0.5)
        far_i, far_j = ends_i[1 - near_i], ends_j[1 - near_j]
        theta = _mean_axis(dir_i, (dir_j - 90.0) % 180.0)
        ux, uy = math.cos(math.radians(theta)), math.sin(math.radians(theta))
        side_u = (far_i[0] - corner[0]) * ux + (far_i[1] - corner[1]) * uy
        side_v = (far_j[0] - corner[0]) * -uy + (far_j[1] - corner[1]) * ux
        if abs(side_u) < 1.0 or abs(side_v) < 1.0:
            continue
        rects.append(geometry._make_rect(corner[0] + (side_u * ux - side_v * uy) * 0.5,
                                         corner[1] + (side_u * uy + side_v * ux) * 0.5,
                                         abs(side_u), abs(side_v), theta))
    return rects


def _reference_parallels(segments, angle_tol, sep_range):
    """Returns the rectangles and the number of pairs that produced them."""
    rects, pairs = [], 0
    for i, j in ((i, j) for i in range(len(segments)) for j in range(i + 1, len(segments))):
        seg_i, seg_j = segments[i], segments[j]
        dir_i, dir_j = _direction(seg_i), _direction(seg_j)
        if _axial(dir_i, dir_j) > angle_tol:
            continue
        theta = _mean_axis(dir_i, dir_j)
        ux, uy = math.cos(math.radians(theta)), math.sin(math.radians(theta))
        ox, oy = seg_i[0], seg_i[1]
        t_i = sorted(((seg_i[0] - ox) * ux + (seg_i[1] - oy) * uy, (seg_i[2] - ox) * ux + (seg_i[3] - oy) * uy))
        t_j = sorted(((seg_j[0] - ox) * ux + (seg_j[1] - oy) * uy, (seg_j[2] - ox) * ux + (seg_j[3] - oy) * uy))
        s_i = ((seg_i[0] + seg_i[2]) * 0.5 - ox) * -uy + ((seg_i[1] + seg_i[3]) * 0.5 - oy) * ux
        s_j = ((seg_j[0] + seg_j[2]) * 0.5 - ox) * -uy + ((seg_j[1] + seg_j[3]) * 0.5 - oy) * ux
        separation = abs(s_j - s_i)
        if separation < sep_range[0] or separation > sep_range[1]:
            continue
        overlap_lo, overlap_hi = max(t_i[0], t_j[0]), min(t_i[1], t_j[1])
        shorter = min(t_i[1] - t_i[0], t_j[1] - t_j[0])
        if shorter <= 0 or overlap_hi - overlap_lo < 0.5 * shorter:
            continue
        pairs += 1
        extents = [(overlap_lo, overlap_hi)]
        union_lo, union_hi = min(t_i[0], t_j[0]), max(t_i[1], t_j[1])
        if union_hi - union_lo > 1.15 * (overlap_hi - overlap_lo):
            extents.append((union_lo, union_hi))
        s_mid = (s_i + s_j) * 0.5
        for lo, hi in extents:
            t_mid = (lo + hi) * 0.5
            rects.append(geometry._make_rect(ox + t_mid * ux - s_mid * uy, oy + t_mid * uy + s_mid * ux,
                                             hi - lo, separation, theta))
    return rects, pairs


def _clutter_segments(rng, count, max_len):
    """Random segments with rectangles' sides mixed in, so both pairings fire often."""
    segments = []
    while len(segments) < count:
        if rng.random() < 0.5:
            cx, cy = rng.uniform(0, 400, 2)
            length, angle = rng.uniform(5, max_len), rng.uniform(0, math.pi)
            dx, dy = 0.5 * length * math.cos(angle), 0.5 * length * math.sin(angle)
            segments.append([cx - dx, cy - dy, cx + dx, cy + dy])
        else:
            corners = cv2.boxPoints(((rng.uniform(40, 360), rng.uniform(40, 360)),
                                     (rng.uniform(10, max_len), rng.uniform(10, max_len)), rng.uniform(0, 180)))
            corners += rng.normal(0, 1.0, corners.shape)
            for k in range(4):
                if rng.random() < 0.8:
                    a, b = corners[k], corners[(k + 1) % 4]
                    shrink_a, shrink_b = rng.uniform(0, 0.25, 2)
                    segments.append([*(a + (b - a) * shrink_a), *(b + (a - b) * shrink_b)])
    return np.array(segments[:count], np.float32)


def _assert_same_rects(actual, expected):
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected):
        assert got == pytest.approx(want, abs=1e-6)


@pytest.mark.parametrize('seed', range(4))
def test_corner_pairing_matches_the_per_pair_reference(seed):
    segments = _clutter_segments(np.random.default_rng(seed), 240, 90.0)
    expected = _reference_corners(segments.astype(np.float64).tolist(), 12.0, 6.0)
    assert len(expected) > 20
    _assert_same_rects(geometry.corner_hypotheses(segments, 12.0, 6.0, 90.0), expected)


@pytest.mark.parametrize('seed', range(4))
def test_parallel_pairing_matches_the_per_pair_reference(seed):
    segments = _clutter_segments(np.random.default_rng(100 + seed), 240, 90.0)
    expected, pairs = _reference_parallels(segments.astype(np.float64).tolist(), 12.0, (8.0, 90.0))
    assert pairs > 20
    assert len(expected) > pairs  # some pairs also give a union hypothesis
    _assert_same_rects(geometry.parallel_hypotheses(segments, 12.0, (8.0, 90.0), 90.0), expected)


def test_pairing_reaches_the_farthest_partners_the_tests_allow():
    """The neighbour search radius is the bound the pair tests imply, not a guess.

    Two longest-possible sides meeting end to end at the join limit, and two
    longest-possible parallels at the separation limit overlapping by half.
    """
    corner = np.array([[0, 0, 100, 0], [100 + 5.9, 0, 100 + 5.9, 100]], np.float32)
    assert len(geometry.corner_hypotheses(corner, 12.0, 6.0, 100.0)) == 1
    parallels = np.array([[0, 0, 100, 0], [50, 100, 150, 100]], np.float32)
    assert len(geometry.parallel_hypotheses(parallels, 12.0, (8.0, 100.0), 100.0)) == 2


def test_pairing_handles_no_or_one_segment():
    for segments in (np.zeros((0, 4), np.float32), np.array([[0, 0, 50, 0]], np.float32)):
        assert geometry.corner_hypotheses(segments, 12.0, 6.0, 100.0) == []
        assert geometry.parallel_hypotheses(segments, 12.0, (8.0, 100.0), 100.0) == []


def test_boxiness_hypotheses_fit_a_rectangle_without_segments():
    img = _frame(60, 40, 30)
    mag, ang = geometry.compute_gradients(img)
    boxiness, _, _, theta, _ = geometry.boxiness_map(mag, ang, 75, 0.05, 2)
    rects = geometry.boxiness_hypotheses(boxiness, theta, mag, ang, 0.35, 20, 75, 2, 12.0)
    assert rects
    best = min(rects, key=lambda r: math.hypot(r.cx - 100, r.cy - 100))
    _assert_near(best, 100, 100, 60, 40, 30)


def test_boxiness_peaks_inside_a_line_hypothesis_are_skipped():
    img = _frame(60, 40, 30)
    mag, ang = geometry.compute_gradients(img)
    boxiness, _, _, theta, _ = geometry.boxiness_map(mag, ang, 75, 0.05, 2)
    covering = [RotRect(100, 100, 60, 40, 30)]
    rects = geometry.boxiness_hypotheses(boxiness, theta, mag, ang, 0.35, 20, 75, 2, 12.0, existing=covering)
    assert all(math.hypot(r.cx - 100, r.cy - 100) > 10 for r in rects)


# --- scoring terms ------------------------------------------------------------

def test_edge_support_is_high_on_the_true_outline_and_low_off_it():
    img = _frame(60, 40, 20)
    mag, ang = geometry.compute_gradients(img)
    on_target = geometry.edge_support(RotRect(100, 100, 60, 40, 20), mag, ang, 12.0, 5.0)
    rotated_wrong = geometry.edge_support(RotRect(100, 100, 60, 40, 65), mag, ang, 12.0, 5.0)
    elsewhere = geometry.edge_support(RotRect(40, 40, 60, 40, 20), mag, ang, 12.0, 5.0)
    assert on_target > 0.9
    assert rotated_wrong < 0.3
    assert elsewhere == 0.0


def test_ring_contrast_measures_the_step_in_delta_e():
    grey = cv2.cvtColor(_frame(60, 40, 0, inside=180, outside=100), cv2.COLOR_GRAY2BGR)
    lab = cv2.cvtColor(grey, cv2.COLOR_BGR2LAB)
    delta_e = geometry.ring_contrast_lab(lab, RotRect(100, 100, 60, 40, 0), 0.3)
    expected = (lab[100, 100, 0] - lab[5, 5, 0]) * 100.0 / 255.0
    assert delta_e == pytest.approx(expected, abs=1.0)


def test_ring_contrast_is_zero_on_a_flat_frame():
    lab = cv2.cvtColor(np.full((120, 120, 3), 90, np.uint8), cv2.COLOR_BGR2LAB)
    assert geometry.ring_contrast_lab(lab, RotRect(60, 60, 40, 30, 15), 0.3) == 0.0


# --- colour edges ---------------------------------------------------------------

def _lab_frame(inside_ab, outside_ab, lightness=140, length=60, width=40, angle=20, size=200):
    """Three 8-bit Lab planes: one rectangle that differs from the ground in a/b only."""
    a = _frame(length, width, angle, size=size, inside=inside_ab[0], outside=outside_ab[0])
    b = _frame(length, width, angle, size=size, inside=inside_ab[1], outside=outside_ab[1])
    return np.full((size, size), lightness, np.uint8), a, b


def test_one_channel_of_the_colour_gradient_is_the_plain_gradient():
    img = _frame(60, 40, 25)
    mag, ang = geometry.compute_gradients(img)
    colour_mag, colour_ang = geometry.compute_colour_gradients([img])
    np.testing.assert_allclose(colour_mag, mag, rtol=1e-4, atol=1e-4)
    strong = mag > 5.0
    # Orientation agrees modulo 180 degrees, which is all any consumer reads.
    diff = np.abs(((np.degrees(colour_ang - ang) + 90.0) % 180.0) - 90.0)
    assert float(diff[strong].max()) < 0.01


def test_the_colour_gradient_is_exact_across_its_processing_bands():
    """Bands are processed separately; a frame taller than one band must match a whole-frame computation."""
    rng = np.random.default_rng(0)
    channels = [rng.integers(0, 256, (1100, 90), dtype=np.uint8) for _ in range(3)]
    mag, ang = geometry.compute_colour_gradients(channels)
    gxx = gyy = gxy = 0
    for channel in channels:
        gx = cv2.Sobel(channel.astype(np.float32), cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(channel.astype(np.float32), cv2.CV_32F, 0, 1, ksize=3)
        gxx, gyy, gxy = gxx + gx * gx, gyy + gy * gy, gxy + gx * gy
    expected = np.sqrt(0.5 * (gxx + gyy + np.sqrt((gxx - gyy) ** 2 + 4 * gxy * gxy))) * 0.25
    np.testing.assert_allclose(mag, expected, rtol=1e-4, atol=1e-3)


def test_opposite_steps_in_two_channels_do_not_cancel():
    """A plain sum of the channel gradients would cancel these; the structure tensor must not."""
    up = _frame(60, 40, 0, inside=160, outside=100)
    down = _frame(60, 40, 0, inside=100, outside=160)
    mag, _ = geometry.compute_colour_gradients([up, down])
    single, _ = geometry.compute_gradients(up)
    assert float(mag.max()) == pytest.approx(math.sqrt(2.0) * float(single.max()), rel=0.02)


def test_scaled_chroma_puts_one_delta_e_at_two_point_five_five_steps():
    channel = np.array([[128, 138, 118]], np.uint8)
    np.testing.assert_array_equal(geometry.scaled_chroma(channel), [[128, 153, 102]])
    assert geometry.scaled_chroma(np.array([[255, 0]], np.uint8)).tolist() == [[255, 0]]


def test_an_isoluminant_rectangle_is_found_only_through_its_colour():
    lightness, a, b = _lab_frame((170, 150), (128, 150))
    assert len(geometry.detect_segments(lightness, 10, 100, 10.0)) == 0
    chroma = [geometry.scaled_chroma(a), geometry.scaled_chroma(b)]
    segments = geometry.detect_segments(lightness, 10, 100, 10.0, extra_channels=chroma)
    lengths = sorted(np.hypot(segments[:, 2] - segments[:, 0], segments[:, 3] - segments[:, 1]))
    assert len(segments) >= 4
    assert lengths[-1] == pytest.approx(60, abs=6)


def test_an_edge_seen_in_several_channels_is_returned_once():
    """A lightness edge that is also a colour edge must not be paired with itself later."""
    img = _frame(60, 40, 0)
    alone = geometry.detect_segments(img, 10, 100, 10.0)
    again = geometry.detect_segments(img, 10, 100, 10.0, extra_channels=[img.copy(), img.copy()])
    assert len(again) == len(alone)


def test_chroma_searched_at_half_resolution_comes_back_in_frame_pixels():
    lightness, a, b = _lab_frame((170, 150), (128, 150), angle=0)
    chroma = [geometry.scaled_chroma(a), geometry.scaled_chroma(b)]
    full = geometry.detect_segments(lightness, 10, 100, 10.0, extra_channels=chroma)
    half = geometry.detect_segments(lightness, 10, 100, 10.0, extra_channels=chroma, extra_reduction=2)
    assert len(half) >= 4
    # Every segment from the reduced search lies on a side the full search found.
    for x1, y1, x2, y2 in half:
        mid = np.array([(x1 + x2) / 2, (y1 + y2) / 2])
        distances = [np.hypot(*(mid - [(f[0] + f[2]) / 2, (f[1] + f[3]) / 2])) for f in full]
        assert min(distances) < 4.0


# --- per-side support -----------------------------------------------------------

def _strip(width_px, angle=0, size=240):
    """A long strip crossing the whole frame: two parallel edges, no ends."""
    img = np.full((size, size), 100, np.uint8)
    corners = cv2.boxPoints(((size / 2, size / 2), (3 * size, width_px), angle))
    cv2.fillPoly(img, [np.rint(corners * 16).astype(np.int32)], 180, lineType=cv2.LINE_AA, shift=4)
    return cv2.GaussianBlur(img, (0, 0), 0.8)


def test_side_supports_report_each_side():
    img = _frame(60, 40, 20)
    mag, ang = geometry.compute_gradients(img)
    pooled, sides = geometry.side_supports(RotRect(100, 100, 60, 40, 20), mag, ang, 12.0, 5.0)
    assert pooled == pytest.approx(geometry.edge_support(RotRect(100, 100, 60, 40, 20), mag, ang, 12.0, 5.0))
    assert len(sides) == 4
    assert min(sides) > 0.9


def test_a_strip_backs_two_sides_of_a_rectangle_and_not_the_ends():
    """The pooled figure passes the default gate; the per-side figures expose the missing ends."""
    img = _strip(40)
    mag, ang = geometry.compute_gradients(img)
    pooled, sides = geometry.side_supports(RotRect(120, 120, 60, 40, 0), mag, ang, 12.0, 5.0)
    assert pooled > 0.45
    assert geometry.supported_side_count(sides, 0.65) == 2


def test_a_hidden_side_does_not_run_on_but_the_end_of_something_longer_does():
    target = _frame(60, 40, 0)
    mag, ang = geometry.compute_gradients(target)
    rect = RotRect(100, 100, 60, 40, 0)
    _, sides = geometry.side_supports(rect, mag, ang, 12.0, 5.0)
    # Corner order of cv2.boxPoints at angle 0: side 1 is the right-hand end.
    assert not geometry.open_side_continues(rect, 1, mag, ang, 12.0, 5.0)

    longer = _frame(120, 40, 0)
    mag, ang = geometry.compute_gradients(longer)
    left_half = RotRect(70, 100, 60, 40, 0)
    _, sides = geometry.side_supports(left_half, mag, ang, 12.0, 5.0)
    open_side = int(np.argmin(sides))
    assert sides[open_side] < 0.2
    assert geometry.open_side_continues(left_half, open_side, mag, ang, 12.0, 5.0)


def test_an_extension_that_leaves_the_frame_is_no_evidence():
    """A target cut by the image edge: its sides run out of the frame, which proves nothing."""
    img = np.ascontiguousarray(_frame(60, 40, 0)[:, 90:])   # spans x = -20..40: its left end is off-frame
    mag, ang = geometry.compute_gradients(img)
    visible = RotRect(20, 100, 40, 40, 0)                    # x = 0..40, open on the frame edge
    _, sides = geometry.side_supports(visible, mag, ang, 12.0, 5.0)
    open_side = int(np.argmin(sides))
    assert geometry.supported_side_count(sides, 0.65) == 3
    corners = geometry.rect_corners(visible)
    assert corners[open_side][0] == pytest.approx(0, abs=0.5)    # the open side lies on the frame edge
    assert not geometry.open_side_continues(visible, open_side, mag, ang, 12.0, 5.0)


# --- size slack -----------------------------------------------------------------

def test_without_slack_a_target_just_past_a_bound_fails_at_zero_tolerance():
    assert geometry.size_score(80.8, 55.0, RANGES, 0.0) < 0.01


def test_measurement_slack_admits_a_fit_error_at_zero_tolerance():
    assert geometry.size_score(80.8, 55.6, RANGES, 0.0, slack_cm=1.5) == 1.0
    assert geometry.size_score(80.8, 55.6, RANGES, 0.0, slack_cm=(1.0, 1.0)) == 1.0
    assert geometry.size_score(83.0, 55.0, RANGES, 0.0, slack_cm=1.5) < 0.01


def test_a_side_one_tolerance_outside_its_range_scores_about_sixty_percent():
    """What the Size Tolerance tooltip promises."""
    assert geometry.size_score(80.0 * 1.2, 40.0, RANGES, 0.2) == pytest.approx(math.exp(-0.5), abs=1e-6)
    assert geometry.size_score(80.0 * 1.2 * 1.2, 40.0, RANGES, 0.2) == pytest.approx(math.exp(-2.0), abs=1e-6)


# --- containment ----------------------------------------------------------------

def test_a_nested_rectangle_survives_iou_suppression_alone():
    outer, panel = RotRect(100, 100, 78, 54, 20), RotRect(100, 100, 36, 21, 20)
    assert sorted(geometry.rotated_nms([outer, panel], [80.0, 90.0], 0.3)) == [0, 1]


def test_containment_keeps_one_detection_per_object():
    outer, panel = RotRect(100, 100, 78, 54, 20), RotRect(100, 100, 36, 21, 20)
    assert geometry.rotated_nms([outer, panel], [80.0, 90.0], 0.3, 0.7) == [1]


def test_the_enclosing_rectangle_replaces_a_slightly_stronger_part():
    """A crisp panel outscoring its case by a little must not leave the case's halves standing."""
    outer = RotRect(100, 100, 78, 54, 0)
    panel = RotRect(100, 100, 36, 21, 0)
    halves = [RotRect(100, 86, 78, 17, 0), RotRect(100, 114, 78, 17, 0)]
    kept = geometry.rotated_nms([panel, outer] + halves, [94.0, 93.0, 81.0, 80.0], 0.3, 0.7, 0.85)
    assert kept == [1]


def test_a_much_weaker_container_does_not_replace_a_part():
    outer, panel = RotRect(100, 100, 78, 54, 0), RotRect(100, 100, 36, 21, 0)
    assert geometry.rotated_nms([panel, outer], [90.0, 60.0], 0.3, 0.7, 0.85) == [0]


def test_neighbouring_objects_are_not_contained():
    left, right = RotRect(100, 100, 60, 40, 20), RotRect(165, 100, 60, 40, 100)
    assert sorted(geometry.rotated_nms([left, right], [80.0, 70.0], 0.3, 0.7, 0.85)) == [0, 1]


# --- boxiness fallback fit ------------------------------------------------------

def test_the_fallback_fits_a_soft_target_on_textured_ground():
    """Blurred edges on noise: the extent of 'strong' pixels is the window, the edge profile is not."""
    rng = np.random.default_rng(4)
    ground = rng.normal(110, 8, (200, 200)).astype(np.float32)
    mask = np.zeros((200, 200), np.uint8)
    cv2.fillPoly(mask, [np.rint(cv2.boxPoints(((100, 100), (60, 40), 30)) * 8).astype(np.int32)], 255, shift=3)
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), 2.0)
    img = np.clip(ground * (1 - alpha) + 135 * alpha, 0, 255).astype(np.uint8)
    reduced = cv2.resize(img, (100, 100), interpolation=cv2.INTER_AREA)
    mag, ang = geometry.compute_gradients(reduced)
    boxiness, _, _, theta, _ = geometry.boxiness_map(geometry.boxiness_weights(mag), ang, 50, 0.05, 1)
    rects = geometry.boxiness_hypotheses(boxiness, theta, mag, ang, 0.35, 10, 50, 1, 12.0, side_range_px=(8, 50))
    best = min(rects, key=lambda r: math.hypot(r.cx - 49.5, r.cy - 49.5))
    _assert_near(best, 49.5, 49.5, 30, 20, 30)


def test_the_fallback_respects_the_side_range():
    img = _frame(60, 40, 30)
    mag, ang = geometry.compute_gradients(img)
    boxiness, _, _, theta, _ = geometry.boxiness_map(mag, ang, 75, 0.05, 2)
    hyps = geometry.boxiness_hypotheses(boxiness, theta, mag, ang, 0.35, 20, 75, 2, 12.0, side_range_px=(45, 100))
    near = [r for r in hyps if math.hypot(r.cx - 100, r.cy - 100) < 10]
    assert all(r.width >= 44 for r in near)
