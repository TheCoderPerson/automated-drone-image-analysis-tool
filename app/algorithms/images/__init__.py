"""
Image analysis algorithms for batch processing and single-image analysis.

This module contains algorithms for analyzing static images and image batches:
- ColorRange: RGB color range detection
- HSVColorRange: HSV color range detection
- MatchedFilter: Spectral matched filter detection
- RXAnomaly: RX anomaly detection
- MRMap: Rare-color detection (pixels whose quantized color is uncommon in the image)
- RectilinearShape: Man-made rectangles of a known physical size (geometry, not colour)
- ThermalRange: Thermal temperature range detection
- ThermalAnomaly: Thermal anomaly detection
- ThermalResidualAnomaly: Local delta-T residual anomaly detection
- AIPersonDetector: AI-based person detection
"""

__all__ = [
    'ColorRange',
    'HSVColorRange',
    'MatchedFilter',
    'RXAnomaly',
    'MRMap',
    'RectilinearShape',
    'ThermalRange',
    'ThermalAnomaly',
    'ThermalResidualAnomaly',
    'AIPersonDetector',
    'Shared'
]
