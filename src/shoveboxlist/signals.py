"""Signals of django-shoveboxlist.

``records_changed`` is sent after the list changed records without ``save()`` (so
without Django's own ``post_save`` / ``post_delete`` signals): ``bulk_update``,
``QuerySet.update()`` and ``QuerySet.delete()``. Connect to it to keep another undo,
history or audit mechanism (django-reversion, your own) complete.

Arguments: ``sender`` (the ShoveboxConfig class), ``action`` ("order": positions and
levels, "level": levels, "delete", "collapse"), ``pks`` (the records involved) and
``fields`` (the model fields that changed; empty for "delete").
"""

from django.dispatch import Signal

records_changed = Signal()
