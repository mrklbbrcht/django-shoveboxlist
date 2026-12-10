"""django-shoveboxlist: a hierarchical list widget combining table and tree."""

__version__ = "2.0.0a1"
__all__ = ["ShoveboxConfig", "Column", "Computed", "dotted"]


def __getattr__(name):
    # Lazy, so that listing "shoveboxlist" in INSTALLED_APPS imports nothing heavy.
    if name in ("ShoveboxConfig", "Column", "Computed"):
        from . import config

        return getattr(config, name)
    if name == "dotted":
        from .tree import dotted

        return dotted
    raise AttributeError(name)
