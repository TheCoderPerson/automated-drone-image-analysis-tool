"""HSV colour row widget for the wizard.

The implementation lives in algorithms.Shared.views.HSVColorRowWizardWidget so
the image and streaming wizards share one widget. This module keeps the
original import path working.
"""

from algorithms.Shared.views.HSVColorRowWizardWidget import ClickableColorSwatch, HSVColorRowWizardWidget

__all__ = ['ClickableColorSwatch', 'HSVColorRowWizardWidget']
