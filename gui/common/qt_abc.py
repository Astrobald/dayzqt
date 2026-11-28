"""Qt ABC metaclass — resolves PyQt QObject / Python ABC metaclass conflicts.

Combines ``type(QObject)`` and ``ABCMeta`` so a class can inherit from
both a Qt widget and an abstract interface without runtime errors.
"""

from abc import ABCMeta

from PyQt6.QtCore import QObject


# This metaclass resolves the conflict between PyQt's QObject metaclass
# and Python's ABCMeta. This allows a class to inherit from both QObject
# and an abstract base class (ABC).
#
# The `type: ignore[misc]` is used because mypy cannot statically determine
# the metaclass of QObject, but this is perfectly valid at runtime.
class QtABCMeta(type(QObject), ABCMeta):  # type: ignore[misc]  # pyright: ignore[reportGeneralTypeIssues]
    """Metaclass combining PyQt's QObject metaclass with Python's ABCMeta.

    This metaclass enables classes to inherit from both QObject (for Qt functionality)
    and ABC classes (for abstract interfaces) without metaclass conflicts.

    Usage:
        class MyAbstractWidget(QWidget, MyABC, metaclass=QtABCMeta):
            # Can now use Qt signals/slots AND abstract methods
            pass
    """
