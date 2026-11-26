"""Read Sysinternals Autoruns output on Linux."""

__version__ = "1.0.0"

from autorunspy.parse import ParseError, load

__all__ = ["ParseError", "__version__", "load"]
