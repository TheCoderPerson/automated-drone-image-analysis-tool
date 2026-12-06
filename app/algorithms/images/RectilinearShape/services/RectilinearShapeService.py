"""
RectilinearShapeService.py - detects man-made rectangles of a known physical size.

Flags suitcases, coolers, boxes and small tents by geometry rather than
colour: straight edges of the right physical length meeting at right angles
or running parallel at the right separation, scored on size, edge support,
ring contrast and orientation coherence ("boxiness"). Per-image GSD turns the
physical size range into pixels, which is what makes edge-based detection
tractable - without it line detectors return thousands of segments a frame.

The geometry lives in algorithms.Shared.services.RectilinearGeometry; this
service only orchestrates it.
"""

import math
import os
from collections import namedtuple
from pathlib import Path

import cv2
import numpy as np

from algorithms.AlgorithmService import AlgorithmService, AnalysisResult
from algorithms.Shared.services import RectilinearGeometry as geometry
from algorithms.images.RectilinearShape.services.GroundScale import SHAPE_DISTORTION_TILT_DEG, GroundScale
from algorithms.images.RectilinearShape.services.RectilinearPresets import normalize_options
from core.services.LoggerService import LoggerService


# Gaussian sigma for the pre-blur. Suppresses JPEG 8x8 block edges, which
# are axis-aligned and balanced and would otherwise inflate boxiness.
_PRE_BLUR_SIGMA = 0.8

# Rotated-rectangle IoU above which the weaker of two hypotheses is dropped.
_NMS_IOU = 0.3

# Fraction of the smaller of two hypotheses lying inside the other above
# which the weaker is dropped, whatever their IoU. One object is one
# detection: a lid panel, a strap or one half of a two-tone case is a
# rectangle of plausible size in its own right, nested where IoU cannot see it.
_NMS_CONTAINMENT = 0.7

# Share of a nested hypothesis's confidence at which the rectangle around it
# is kept in its place (see RectilinearGeometry.rotated_nms).
_NMS_CONTAINER_SCORE_RATIO = 0.85

# Ring width around a hypothesis for the contrast test, as a fraction of its short side.
_RING_FRACTION = 0.3

# Delta E at which the contrast score reaches 0.9 (saturating curve).
_CONTRAST_DELTA_E_AT_0_9 = 15.0

# Boxiness window side as a multiple of the longest expected side.
_BOXINESS_WINDOW_FACTOR = 1.25

# Boxiness grid: the decimated map keeps at least this many cells across the
# shortest expected side.
_BOXINESS_CELLS_PER_SHORT_SIDE = 8

# Boxiness energy floor: a fraction of the frame's median gradient, with an
# absolute minimum (see _boxiness_energy_floor).
_ENERGY_FLOOR_MEDIAN_FRACTION = 0.05
_ENERGY_FLOOR_MIN = 0.05

# Fused-confidence exponents (initial values; to be tuned with field data).
_EXP_SIZE = 0.35
_EXP_EDGE = 0.35
_EXP_CONTRAST = 0.15
_EXP_BOXINESS = 0.15

# Floor on the boxiness term so a hypothesis with clean edges but a cluttered
# window is damped rather than vetoed.
_BOXINESS_TERM_FLOOR = 0.05

# Edge-support samples per perimeter.
_EDGE_SAMPLES = 64

# Sides of a hypothesis that must each be backed by an edge. Four would lose
# a target with one side in shadow or under brush; two is what a path, a log
# or the corner of a building offers, and is not a rectangle.
_MIN_SUPPORTED_SIDES = 3

# How much more support each of those sides needs than the outline as a
# whole (``min_edge_support``), and the most that can be asked of one side.
# Measured on synthetic frames: the third-best side of a true target is
# backed over 0.8 of its length nine times in ten, that of a rectangle
# hallucinated from texture under 0.5 three times in four, so at the default
# 0.45 + 0.2 the test passes 99 % of the former and 2 % of the latter.
_SIDE_SUPPORT_MARGIN = 0.2
_SIDE_SUPPORT_CEILING = 0.9

# Measurement error of a fitted side, in pixels: rectangles are fitted to
# blurred edges from fragments and come out a pixel or two off. Added to the
# size range so a target exactly at a bound is not measured as outside it.
_SIZE_SLACK_PX = 1.5

# Cap on line hypotheses scored per image. Rock fields and talus can produce
# right-angle pairs by the thousand; the cheap size score runs first, so the
# cap only bites on pathological frames, and is logged when it does.
_MAX_HYPOTHESES = 20000

# Pixel bounds the search runs with, and which rows of the frame it covers.
# ``row_ok`` is None when every row is searchable, else a boolean per row.
_SearchPlan = namedtuple('_SearchPlan', ['long_max_px', 'short_min_px', 'row_ok'])


class RectilinearShapeService(AlgorithmService):
    """Image algorithm that detects rectangles of a known physical size.

    Attributes:
        settings (dict): Normalised options (every key in DEFAULT_OPTIONS).
        batch_min_area (int): Global minimum AOI area from the batch, kept
            only to report when it disagrees with the size gate.
        batch_max_area (int): Global maximum AOI area from the batch, likewise.
    """

    def __init__(self, identifier, min_area, max_area, aoi_radius, combine_aois, options):
        """Initialize the service.

        Args:
            identifier: RGB values for the color to highlight areas of interest.
            min_area: Batch minimum AOI area in pixels (diagnostic only, see below).
            max_area: Batch maximum AOI area in pixels (diagnostic only, see below).
            aoi_radius: Radius added to the minimum enclosing circle around an AOI.
            combine_aois: If True, overlapping AOIs are combined.
            options: Algorithm options; missing keys take their defaults.
        """
        self.logger = LoggerService()
        super().__init__('RectilinearShape', identifier, min_area, max_area, aoi_radius, combine_aois, options)
        self.settings = normalize_options(options)
        # The physical-size gate is this algorithm's size filter. The batch
        # limits come from the guide's Target Size page, which cannot express
        # a preset (it squares a square-feet value as if it were linear feet)
        # and would silently drop e.g. a tent; they are kept for diagnostics
        # and identify_areas_of_interest is run unbounded.
        self.batch_min_area = min_area
        self.batch_max_area = max_area
        self.min_area = 0
        self.max_area = 0
        # Why the last image had no metadata GSD, when the cause is known.
        self._gsd_note = None

    def process_image(self, img, full_path, input_dir, output_dir):
        """Detect rectilinear targets in one image.

        Args:
            img (np.ndarray): BGR image at processing resolution.
            full_path (str): Path to the image being analysed.
            input_dir (str): Base input folder.
            output_dir (str): Base output folder.

        Returns:
            AnalysisResult: AOIs carry ``confidence`` (0-100) and
            ``score_type = 'shape'``. ``error_message`` is set when the image
            could not be searched at all - no usable GSD, a target too small
            to resolve at this processing resolution, or a failure - so that
            an image nobody looked at is never reported as an image with
            nothing in it.
        """
        try:
            bgr = self._to_bgr8(img)
            self._gsd_note = None
            gsd_cm, gsd_service = self._resolve_gsd_cm(bgr, full_path)
            if gsd_cm is None or gsd_cm <= 0:
                reason = self._gsd_note or "missing altitude or camera metadata"
                message = (
                    f"RectilinearShape: no ground sample distance for {full_path} "
                    f"({reason}) and no fallback GSD is set"
                )
                self.logger.warning(message)
                return AnalysisResult(full_path, error_message=message)

            scale = self._ground_scale(gsd_cm, gsd_service, bgr.shape, full_path)
            plan, problem = self._search_plan(scale, bgr.shape[0], full_path)
            if plan is None:
                self.logger.warning(f"RectilinearShape: {full_path} - {problem}")
                return AnalysisResult(full_path, error_message=problem)

            hypotheses, scores, debug_layers = self._detect(bgr, scale, plan)

            contours = [self._contour_in_frame(r, bgr.shape) for r in hypotheses]
            areas_of_interest, base_contour_count = self.identify_areas_of_interest(bgr.shape, contours)
            if areas_of_interest:
                self._attach_scores(areas_of_interest, hypotheses, scores, contours)
                self._report_batch_area_disagreement(areas_of_interest, full_path)

            if self.settings['debug_output']:
                self._write_debug_overlay(bgr, full_path, output_dir, debug_layers, hypotheses, scores)

            mask_path = None
            if areas_of_interest:
                mask = np.zeros(bgr.shape[:2], dtype=np.uint8)
                for contour in contours:
                    cv2.fillPoly(mask, [contour], 255)
                output_path = self._construct_output_path(full_path, input_dir, output_dir)
                mask_path = self.store_mask(full_path, output_path, mask)

            return AnalysisResult(full_path, mask_path, output_dir, areas_of_interest, base_contour_count)

        except Exception as e:
            # LoggerService.error appends the traceback itself inside an except block.
            self.logger.error(f"RectilinearShape failed for {full_path}: {e}")
            return AnalysisResult(full_path, error_message=f"RectilinearShape failed for {full_path}: {e}")

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    @staticmethod
    def _to_bgr8(img):
        """Normalise the decoded frame to 3-channel uint8 BGR.

        AnalyzeService decodes with IMREAD_UNCHANGED, so the frame may carry
        alpha, be 16-bit, or be single-channel.
        """
        frame = img
        if frame.dtype != np.uint8:
            peak = float(frame.max()) if frame.size else 0.0
            scale = 255.0 / peak if peak > 0 else 1.0
            frame = np.clip(frame.astype(np.float32) * scale, 0, 255).astype(np.uint8)
        if frame.ndim == 2:
            return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        if frame.shape[2] == 4:
            return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
        return frame

    def _resolve_gsd_cm(self, img, full_path):
        """Ground sample distance at processing resolution, in cm/px.

        From the image's own metadata through ImageService - the DEM-derived
        height above the ground photographed where terrain data is on disk
        and the ``UseTerrainElevation`` preference allows it, else the
        takeoff-relative altitude - falling back to the operator's
        ``fallback_gsd_cm``.

        The DEM is read from the local cache only: a pool worker must never
        block on a download. That is safe because AnalyzeService stocks the
        area's terrain *before* dispatching any image for an algorithm that
        declares ``reads_terrain`` in algorithms.conf, so every image of a
        run sees the same terrain rather than whatever a concurrent download
        had fetched by the time its turn came.

        Returns:
            tuple: (gsd_cm or None, GSDService or None). The GSD service
            carries the camera geometry the tilt model is built from.
        """
        native_gsd = None
        exif_width = None
        gsd_service = None
        try:
            # Imported here: ImageService pulls in pandas and the metadata
            # stack, which pool workers should not pay for at import time.
            from core.services.image.ImageService import ImageService
            scale = self.scale_factor if self.scale_factor > 0 else 1.0
            frame_size = (int(round(img.shape[1] / scale)), int(round(img.shape[0] / scale)))
            image_service = ImageService(full_path, defer_load=True)
            gsd_service = image_service.get_gsd_service(
                use_terrain=self._terrain_enabled(), offline_only=True, frame_size=frame_size)
            if gsd_service is not None:
                altitude = getattr(gsd_service, 'altitude', None)
                if altitude is None or not altitude > 0:
                    # GSDService takes the magnitude of the scale, so a camera
                    # 60 m *below* its takeoff point would be given the same
                    # GSD as one 60 m above it. A takeoff-relative height at
                    # or below zero says nothing about the height above the
                    # ground in view (a launch from a ridge over a valley),
                    # so the image has no metadata scale at all.
                    self._gsd_note = (
                        f"its altitude is {altitude} m relative to takeoff, which gives no height above the ground in view"
                    )
                    self.logger.warning(f"RectilinearShape: {full_path} - {self._gsd_note}; metadata GSD not used")
                    gsd_service = None
                else:
                    native_gsd = gsd_service.compute_average_gsd()
                    exif_width = gsd_service.image[0]
        except Exception as e:
            self.logger.debug(f"RectilinearShape: GSD lookup failed for {full_path}: {e}")
            gsd_service = None
            native_gsd = None

        if native_gsd is not None and native_gsd > 0 and exif_width:
            # GSD is per EXIF pixel; rescale to the pixels actually being processed.
            return native_gsd * float(exif_width) / float(img.shape[1]), gsd_service

        fallback = self.settings['fallback_gsd_cm']
        if fallback:
            scale = self.scale_factor if self.scale_factor > 0 else 1.0
            self.logger.info(f"RectilinearShape: using fallback GSD {fallback} cm/px for {full_path}")
            return fallback / scale, None
        return None, None

    def _terrain_enabled(self):
        """The operator's ``UseTerrainElevation`` preference (default on).

        With it off the operator has asked for flat-terrain geometry
        everywhere, and image scale is no exception.
        """
        try:
            from core.services.SettingsService import SettingsService
            return bool(SettingsService().get_bool_setting('UseTerrainElevation', True))
        except Exception as e:
            self.logger.debug(f"RectilinearShape: could not read UseTerrainElevation, assuming on: {e}")
            return True

    def _ground_scale(self, gsd_cm, gsd_service, shape, full_path):
        """The frame's pixel-to-ground scale.

        One GSD for a nadir frame or an operator-entered GSD; the perspective
        model of GroundScale for a tilted camera, built from the geometry the
        GSD service was constructed with and rescaled to processed pixels.
        """
        if gsd_service is None:
            return GroundScale.uniform(gsd_cm)
        try:
            tilt = float(getattr(gsd_service, 'title_angle', 0.0) or 0.0)
            # EXIF pixels per processed pixel.
            ratio = float(gsd_service.image[0]) / float(shape[1])
            principal = gsd_service.principalPoint
            scale = GroundScale.from_camera(
                gsd_service.focal_length, gsd_service.pel_size * ratio, gsd_service.altitude, tilt,
                (principal[0] / ratio, principal[1] / ratio),
            )
        except Exception as e:
            self.logger.debug(f"RectilinearShape: tilt model unavailable for {full_path}, using one GSD: {e}")
            return GroundScale.uniform(gsd_cm)
        if scale.is_uniform:
            # Keep the GSD service's own figure for a nadir frame.
            return GroundScale.uniform(gsd_cm)
        if tilt > SHAPE_DISTORTION_TILT_DEG:
            self.logger.info(
                f"RectilinearShape: {full_path} was taken {tilt:.0f} deg off nadir. Sizes are corrected for the "
                "tilt, but a target lying at an angle to the view direction no longer images as a rectangle "
                "and can be missed."
            )
        return scale

    def _search_plan(self, scale, height, full_path):
        """Pixel bounds for the search, or why the image cannot be searched.

        A target whose short side spans fewer than ``min_short_side_px``
        pixels cannot be told from texture and is not searched for. On a
        nadir frame that is all or nothing. On a tilted frame the far rows
        fall below the floor first: they are excluded, and the image is
        refused only when no row is left.

        Returns:
            tuple: (_SearchPlan, None), or (None, message) when nothing can
            be searched. The message is shown to the operator against the
            image's name, so it says what to change.
        """
        settings = self.settings
        floor = settings['min_short_side_px']
        short_cm = settings['short_side_cm_min']
        rows = np.arange(1 if scale.is_uniform else height, dtype=np.float64)
        mean_gsd = scale.row_mean_gsd_cm(rows)
        short_px = short_cm / mean_gsd
        searchable = short_px >= floor
        percent = 100.0 * self.scale_factor
        if not np.any(searchable):
            best_px = float(np.max(short_px))
            best_gsd = short_cm / best_px if best_px > 0 else float('inf')
            where = "" if scale.is_uniform else " even at the nearest edge of the frame"
            # Processing scale at which the target would just reach the floor.
            needed = self.scale_factor * floor / best_px if best_px > 0 else float('inf')
            if needed <= 1.0:
                advice = f"Raise the processing resolution to at least {math.ceil(needed * 100.0)}%."
            else:
                advice = (
                    f"Full resolution would give {best_px / self.scale_factor:.1f} px: fly lower, "
                    "search for a larger target, or lower Min Short Side."
                )
            return None, (
                f"not searched - the smallest target side ({short_cm:g} cm) is {best_px:.1f} px at "
                f"{best_gsd:.2f} cm/px{where} (processing resolution {percent:.0f}%), under the {floor} px "
                f"needed to tell a rectangle from texture. {advice}"
            )

        across, along = scale.row_gsd_cm(rows[searchable])
        finest = float(min(across.min(), along.min()))
        coarsest = float(max(across.max(), along.max()))
        plan = _SearchPlan(
            long_max_px=settings['long_side_cm_max'] / finest,
            # Never below the floor: the far rows of a tilted frame would
            # otherwise pull segment lengths down into texture.
            short_min_px=max(float(floor), short_cm / coarsest),
            row_ok=None if bool(np.all(searchable)) else searchable,
        )
        self.logger.debug(
            f"RectilinearShape: {full_path} GSD {finest:.2f}-{coarsest:.2f} cm/px, "
            f"short side from {plan.short_min_px:.1f} px, long side to {plan.long_max_px:.1f} px"
        )
        if plan.row_ok is not None:
            skipped = 100.0 * (1.0 - float(np.mean(searchable)))
            self.logger.info(
                f"RectilinearShape: {full_path} - the farthest {skipped:.0f}% of the frame was not searched: "
                f"the smallest target side is under {floor} px there (processing resolution {percent:.0f}%)"
            )
        return plan, None

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------

    def _detect(self, bgr, scale, plan):
        """Run segments -> hypotheses -> scoring -> suppression.

        Args:
            bgr (np.ndarray): Frame at processing resolution.
            scale (GroundScale): Pixel-to-ground scale of the frame.
            plan (_SearchPlan): Pixel bounds and searchable rows.

        Returns:
            tuple: (rects, confidences, debug_layers) for the kept hypotheses,
            highest confidence first.
        """
        settings = self.settings
        tolerance = settings['size_tolerance']
        long_max_px = plan.long_max_px
        short_min_px = plan.short_min_px
        angle_tol = settings['angle_tolerance_deg']

        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        working = cv2.GaussianBlur(lab[:, :, 0], (0, 0), _PRE_BLUR_SIGMA)
        # Lightness alone misses a target that differs from the ground only
        # in colour - a red pack on green grass of the same brightness has no
        # L edge at all. The chroma channels are brought onto the L scale and
        # folded into both the gradient field and the segment search. A grey
        # frame has nothing in them and skips the work.
        chroma = []
        if settings['use_color_edges'] and self._has_colour(lab):
            chroma = [
                cv2.GaussianBlur(geometry.scaled_chroma(lab[:, :, index]), (0, 0), _PRE_BLUR_SIGMA)
                for index in (1, 2)
            ]
            mag, ang = geometry.compute_colour_gradients([working] + chroma)
        else:
            mag, ang = geometry.compute_gradients(working)

        # Boxiness works on a coarser copy of the frame, reduced until the
        # shortest expected side is about _BOXINESS_CELLS_PER_SHORT_SIDE
        # pixels. That is the scale a soft-edged target is visible at: area
        # averaging divides the noise by the reduction factor and narrows a
        # blurred edge by the same factor, while the step across it keeps
        # its height. Taken at full resolution, the gradient of a blurred
        # edge sits below the frame's own noise floor, the map is zero where
        # the target is, and the fallback built on it never fires.
        decimation = max(1, int(short_min_px // _BOXINESS_CELLS_PER_SHORT_SIDE))
        window_px = _BOXINESS_WINDOW_FACTOR * long_max_px
        boxiness = theta = coarse_mag = coarse_ang = None
        if settings['use_boxiness']:
            coarse_mag, coarse_ang = self._coarse_gradients([working] + chroma, decimation, mag, ang)
            weights = geometry.boxiness_weights(coarse_mag)
            energy_floor = self._boxiness_energy_floor(coarse_mag)
            boxiness, _, _, theta, energy = geometry.boxiness_map(
                weights, coarse_ang, window_px / decimation, energy_floor, 1)
            # JPEG blocking: axis-aligned and low-energy windows are halved.
            # A real axis-aligned target carries far more edge energy than
            # block artifacts, so it is unaffected.
            axis_offset = np.minimum(theta, 90.0 - theta)
            blocky = (axis_offset < 2.0) & (energy < 3.0 * energy_floor)
            boxiness[blocky] *= 0.5

        # The pixel bounds carry the same measurement slack as the size
        # score, or a side exactly at the top of the range would be filtered
        # out here as a pixel too long before it was ever scored.
        max_len = (1.0 + tolerance) * long_max_px + _SIZE_SLACK_PX
        # Chroma is searched at half resolution once the target is large
        # enough to stay above the pixel floor there.
        chroma_reduction = 2 if short_min_px >= 2 * settings['min_short_side_px'] else 1
        segments = geometry.detect_segments(
            working, 0.5 * short_min_px, max_len, settings['min_edge_contrast'],
            extra_channels=chroma, extra_reduction=chroma_reduction,
        )
        # Shortest and longest side any hypothesis may have.
        separation_range = (max(1.0, (1.0 - tolerance) * short_min_px - _SIZE_SLACK_PX), max_len)
        rects = []
        if len(segments):
            join_px = max(3.0, 0.15 * short_min_px)
            rects.extend(geometry.corner_hypotheses(segments, angle_tol, join_px, max_len))
            rects.extend(geometry.parallel_hypotheses(segments, angle_tol, separation_range, max_len))

        fields = (scale, plan, lab, boxiness, decimation)
        scored_rects, scored = self._score_hypotheses(rects, fields, mag, ang, 1)

        if boxiness is not None:
            # The fallback for edges too soft or broken for the line stage:
            # rectangles fitted at boxiness peaks, on the coarse fields, and
            # checked for edge support there too - at full resolution their
            # edges are the ones that were too faint to find. It is held
            # back only where the line stage produced a detection that
            # survived scoring; an unscored pairing of two stray segments
            # used to veto it, which on a textured frame meant everywhere.
            fallback = geometry.boxiness_hypotheses(
                boxiness, theta, coarse_mag, coarse_ang, settings['min_boxiness'], short_min_px / decimation,
                window_px / decimation, 1, angle_tol,
                existing=[self._rescaled(rect, 1.0 / decimation) for rect in scored_rects],
                side_range_px=(separation_range[0] / decimation, separation_range[1] / decimation),
            )
            fallback = [self._rescaled(rect, decimation) for rect in fallback]
            fallback_rects, fallback_scores = self._score_hypotheses(fallback, fields, coarse_mag, coarse_ang, decimation)
            scored_rects = scored_rects + fallback_rects
            scored = scored + fallback_scores

        kept = geometry.rotated_nms(scored_rects, scored, _NMS_IOU, _NMS_CONTAINMENT, _NMS_CONTAINER_SCORE_RATIO)
        kept = kept[:max(0, settings['max_detections_per_image'])]
        debug_layers = {'segments': segments, 'boxiness': boxiness, 'decimation': decimation}
        return [scored_rects[k] for k in kept], [scored[k] for k in kept], debug_layers

    def _score_hypotheses(self, rects, fields, mag, ang, reduction):
        """Score hypotheses and keep those that clear every gate.

        Args:
            rects (list[RotRect]): Hypotheses in processing-resolution pixels.
            fields (tuple): (scale, plan, lab, boxiness, decimation).
            mag (np.ndarray): Gradient magnitude edge support is measured on.
            ang (np.ndarray): Its orientation field.
            reduction (int): How much coarser than the frame those two are.
                1 for line hypotheses; the boxiness decimation for the
                fallback, which is fitted and checked on the coarse fields.

        Returns:
            tuple: (rects, confidences) of the survivors, in input order.
        """
        settings = self.settings
        scale, plan, lab, boxiness, decimation = fields
        tolerance = settings['size_tolerance']
        angle_tol = settings['angle_tolerance_deg']
        ranges_cm = (
            settings['long_side_cm_min'], settings['long_side_cm_max'],
            settings['short_side_cm_min'], settings['short_side_cm_max'],
        )
        # Cheapest score first: most pairs are the wrong size.
        sized = []
        for rect in rects:
            s_size = self._size_score(rect, scale, plan, ranges_cm, tolerance, _SIZE_SLACK_PX * reduction)
            if s_size >= 0.05:
                sized.append((s_size, rect))
        if len(sized) > _MAX_HYPOTHESES:
            self.logger.info(
                f"RectilinearShape: {len(sized)} size-plausible hypotheses, scoring the best {_MAX_HYPOTHESES}"
            )
            sized.sort(key=lambda item: -item[0])
            sized = sized[:_MAX_HYPOTHESES]

        # Edge support counts pixels at half the segment contrast: the
        # Sobel peak of a blurred step is lower than the step itself.
        contrast_floor = 0.5 * settings['min_edge_contrast']
        side_floor = min(_SIDE_SUPPORT_CEILING, settings['min_edge_support'] + _SIDE_SUPPORT_MARGIN)
        scored_rects = []
        scored = []
        for s_size, rect in sized:
            outline = rect if reduction == 1 else self._rescaled(rect, 1.0 / reduction)
            s_edge, sides = geometry.side_supports(outline, mag, ang, angle_tol, contrast_floor, _EDGE_SAMPLES)
            if s_edge < settings['min_edge_support']:
                continue
            # The pooled figure is met by two parallel edges alone - a path,
            # a log, a fence line of the right width - and by the two sides
            # meeting at the corner of something far too large. A rectangle
            # has edges on at least three sides.
            backed = [value >= side_floor for value in sides]
            if sum(backed) < _MIN_SUPPORTED_SIDES:
                continue
            # Three sides can also be the end of something longer, whose
            # edges run on where a target's would stop.
            if sum(backed) == 3 and geometry.open_side_continues(
                    outline, backed.index(False), mag, ang, angle_tol, contrast_floor):
                continue
            delta_e = geometry.ring_contrast_lab(lab, rect, _RING_FRACTION)
            s_ctr = self._contrast_score(delta_e)
            s_box = 1.0
            if boxiness is not None:
                row = min(boxiness.shape[0] - 1, max(0, int(rect.cy // decimation)))
                col = min(boxiness.shape[1] - 1, max(0, int(rect.cx // decimation)))
                s_box = float(boxiness[row, col])
            confidence = 100.0 * (
                s_size ** _EXP_SIZE
                * s_edge ** _EXP_EDGE
                * s_ctr ** _EXP_CONTRAST
                * max(s_box, _BOXINESS_TERM_FLOOR) ** _EXP_BOXINESS
            )
            # Suppression only ever removes a hypothesis in favour of a
            # stronger one, so thresholding first gives the same survivors
            # and keeps the O(n^2) NMS small.
            if confidence < settings['min_confidence']:
                continue
            scored_rects.append(rect)
            scored.append(confidence)
        return scored_rects, scored

    @staticmethod
    def _rescaled(rect, factor):
        """``rect`` moved between the frame and a copy ``factor`` times its size.

        Pixel centres are kept aligned: pixel i of a copy reduced d times
        covers frame pixels i*d .. i*d + d - 1, whose centre is
        (i + 0.5) * d - 0.5.
        """
        return geometry.RotRect(
            (rect.cx + 0.5) * factor - 0.5, (rect.cy + 0.5) * factor - 0.5,
            rect.length * factor, rect.width * factor, rect.angle_deg,
        )

    @staticmethod
    def _coarse_gradients(channels, decimation, mag, ang):
        """Gradient fields of the frame reduced ``decimation`` times by area averaging.

        The full-resolution fields are returned as they are when there is
        nothing to reduce (targets already near the pixel floor).
        """
        if decimation <= 1:
            return mag, ang
        height, width = channels[0].shape[:2]
        size = (max(1, width // decimation), max(1, height // decimation))
        reduced = [cv2.resize(channel, size, interpolation=cv2.INTER_AREA) for channel in channels]
        if len(reduced) == 1:
            return geometry.compute_gradients(reduced[0])
        return geometry.compute_colour_gradients(reduced)

    @staticmethod
    def _size_score(rect, scale, plan, ranges_cm, tolerance, slack_px):
        """Size score of a hypothesis from the ground scale where it lies.

        Zero for a hypothesis centred in a row the plan excludes or beyond
        the horizon.
        """
        if plan.row_ok is not None:
            row = int(round(rect.cy))
            if row < 0 or row >= len(plan.row_ok) or not plan.row_ok[row]:
                return 0.0
        size = scale.rect_size_cm(rect)
        if size is None:
            return 0.0
        # (ground size, ground size of the measurement slack) per image side;
        # on a tilted frame the image's long side need not be the ground's.
        sides = sorted(
            ((size[0], slack_px * size[0] / rect.length), (size[1], slack_px * size[1] / rect.width)),
            reverse=True,
        )
        return geometry.size_score(sides[0][0], sides[1][0], ranges_cm, tolerance, (sides[0][1], sides[1][1]))

    @staticmethod
    def _has_colour(lab):
        """True when the frame carries any chroma at all (sampled sparsely)."""
        sample = lab[::8, ::8, 1:]
        return bool(sample.size) and int(sample.max()) != int(sample.min())

    @staticmethod
    def _boxiness_energy_floor(mag):
        """Mean boxiness weight below which a window counts as flat.

        The weights already have the frame's noise floor subtracted (see
        RectilinearGeometry.boxiness_weights), so a window of pure texture
        averages close to zero and one holding a target's perimeter does not.
        The floor stops a near-flat window whose few surviving gradients
        happen to line up from scoring high by chance. Relative to the
        frame's median gradient, with an absolute minimum for frames so
        smooth the median is zero.
        """
        return max(_ENERGY_FLOOR_MIN, _ENERGY_FLOOR_MEDIAN_FRACTION * float(np.median(mag)))

    @staticmethod
    def _contrast_score(delta_e):
        """Saturating map of Delta E to [0, 1]: 0 -> 0, ~15 -> 0.9."""
        k = _CONTRAST_DELTA_E_AT_0_9 / math.log(10.0)
        return 1.0 - math.exp(-max(0.0, delta_e) / k)

    # ------------------------------------------------------------------
    # Emission
    # ------------------------------------------------------------------

    @staticmethod
    def _contour_in_frame(rect, shape):
        """Integer contour of ``rect``, clipped to the frame.

        A target cut by the frame edge yields a rectangle whose fitted corners
        lie outside the image; AOI pixel lists must stay inside it.
        """
        corners = np.rint(geometry.rect_corners(rect)).astype(np.int32)
        corners[:, 0] = np.clip(corners[:, 0], 0, shape[1] - 1)
        corners[:, 1] = np.clip(corners[:, 1], 0, shape[0] - 1)
        return corners.reshape(-1, 1, 2)

    @staticmethod
    def _attach_scores(areas_of_interest, rects, scores, contours=None):
        """Give each AOI the confidence of the hypothesis it was built from.

        identify_areas_of_interest re-sorts AOIs by position, so they have to
        be matched back. Nearest centre is not a match: two hypotheses can
        share a centre (one inside the other, either side of the suppression
        thresholds), and the AOI of the weaker one then reports the stronger
        one's score. An uncombined AOI carries its hypothesis's contour
        verbatim, so it is matched on that. A combined AOI is a merged
        circle with no single source, and takes the best score among the
        hypotheses centred inside it.
        """
        by_contour = {}
        if contours is not None:
            for contour, score in zip(contours, scores):
                key = tuple(map(tuple, np.asarray(contour).reshape(-1, 2).tolist()))
                by_contour[key] = max(score, by_contour.get(key, score))
        centres = np.array([(r.cx, r.cy) for r in rects], dtype=np.float32)
        values = np.asarray(scores, dtype=np.float32)
        for aoi in areas_of_interest:
            score = by_contour.get(tuple(map(tuple, aoi.get('contour') or [])))
            if score is None:
                cx, cy = aoi['center']
                distance = np.hypot(centres[:, 0] - cx, centres[:, 1] - cy)
                inside = distance <= float(aoi.get('radius', 0))
                score = float(values[inside].max()) if np.any(inside) else float(values[int(np.argmin(distance))])
            aoi['confidence'] = round(float(score), 1)
            aoi['score_type'] = 'shape'

    def _report_batch_area_disagreement(self, areas_of_interest, full_path):
        """Log AOIs the batch min/max area would have dropped.

        The service gates on physical size instead (see __init__); this keeps
        the disagreement visible when someone compares against the guide's
        target size.
        """
        outside = 0
        for aoi in areas_of_interest:
            # AOIs are still at processing resolution here; the batch limits
            # are in original-image pixels
            area = self.area_at_original_resolution(aoi.get('area', 0))
            too_small = bool(self.batch_min_area) and area < self.batch_min_area
            too_large = bool(self.batch_max_area) and area > self.batch_max_area
            if too_small or too_large:
                outside += 1
        if outside:
            self.logger.info(
                f"RectilinearShape: {outside} detection(s) in {full_path} fall outside the batch "
                f"area limits ({self.batch_min_area}-{self.batch_max_area} px) and were kept; "
                "the target size preset governs this algorithm"
            )

    def _write_debug_overlay(self, bgr, full_path, output_dir, layers, rects, scores):
        """Write the tuning overlay: boxiness heatmap, kept segments, hypotheses.

        Saved as <output_dir>/rectilinear_debug/<image>_debug.jpg. A failure
        here must never fail the analysis, so it is logged and swallowed.
        """
        try:
            overlay = bgr.copy()
            boxiness = layers.get('boxiness')
            if boxiness is not None:
                heat = cv2.resize(
                    np.clip(boxiness * 255.0, 0, 255).astype(np.uint8),
                    (bgr.shape[1], bgr.shape[0]),
                    interpolation=cv2.INTER_LINEAR,
                )
                overlay = cv2.addWeighted(overlay, 0.6, cv2.applyColorMap(heat, cv2.COLORMAP_JET), 0.4, 0)
            for x1, y1, x2, y2 in layers.get('segments', []):
                cv2.line(overlay, (int(x1), int(y1)), (int(x2), int(y2)), (160, 160, 160), 1)
            for rect, score in zip(rects, scores):
                # Red at the emission threshold up to green at 100.
                fraction = min(1.0, max(0.0, score / 100.0))
                colour = (0, int(255 * fraction), int(255 * (1.0 - fraction)))
                corners = np.rint(geometry.rect_corners(rect)).astype(np.int32)
                cv2.polylines(overlay, [corners], True, colour, 2)
                cv2.putText(
                    overlay, f"{score:.0f}", (int(rect.cx), int(rect.cy)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA,
                )
            debug_dir = Path(output_dir) / 'rectilinear_debug'
            debug_dir.mkdir(parents=True, exist_ok=True)
            target = debug_dir / f"{Path(full_path).stem}_debug.jpg"
            ok, encoded = cv2.imencode('.jpg', overlay)
            if ok:
                encoded.tofile(os.fspath(target))
        except Exception as e:
            self.logger.warning(f"RectilinearShape: debug overlay failed for {full_path}: {e}")
