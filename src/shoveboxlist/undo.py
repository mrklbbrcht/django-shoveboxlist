"""Undo and redo by snapshots.

Before a change, the records of the list(s) involved are serialized into an
UndoStep. Undo restores them (same primary keys, so the clipboard and links
keep working) after taking a redo snapshot. Each step remembers a fingerprint
of the lists right after the change; when the lists no longer match it,
because someone (or you, in another window) changed them since, undo is
refused instead of silently throwing that work away.
"""

import hashlib
import json

from django.core import serializers
from django.db import transaction
from django.utils.translation import gettext as _

from .models import UndoStep

MAX_STEPS = 25


class CannotUndo(Exception):
    pass


def owner_key(request) -> str | None:
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return f"u:{user.pk}"
    session = getattr(request, "session", None)
    if session is None:
        return None
    if not session.session_key:
        session.save()
        session.modified = True   # so the middleware sends the session cookie
    return f"s:{session.session_key}"


def _records(config, parent_pks):
    return config.model._default_manager.filter(**{f"{config.parent_field}__in": list(parent_pks)})


def snapshot(config, parent_pks) -> dict:
    return {
        str(pk): serializers.serialize("json", config.model._default_manager.filter(**{config.parent_field: pk}))
        for pk in parent_pks
    }


def fingerprint(config, parent_pks) -> str:
    rows = sorted(
        (str(pk), str(version), str(parent))
        for pk, version, parent in _records(config, parent_pks).values_list(
            "pk", config.version_field, config.parent_field)
    )
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()


def restore(config, data: dict) -> None:
    objects = []
    for text in data.values():
        objects.extend(serializers.deserialize("json", text))
    keep = {obj.object.pk for obj in objects}
    _records(config, data.keys()).exclude(pk__in=keep).delete()
    for obj in objects:
        obj.save()


def _steps(owner, config, parent, kind):
    return UndoStep.objects.filter(owner=owner, list=config.name, parent=str(parent.pk), kind=kind)


def record(request, config, parent, parent_pks, label=""):
    """Snapshot before a change. Call finish() after it succeeded, discard() if not."""
    owner = owner_key(request)
    if owner is None:
        return None
    pks = list(dict.fromkeys(str(pk) for pk in parent_pks))
    step = UndoStep.objects.create(
        owner=owner, list=config.name, parent=str(parent.pk), kind=UndoStep.UNDO,
        label=label, data=snapshot(config, pks),
    )
    _steps(owner, config, parent, UndoStep.REDO).delete()   # a new change ends the redo chain
    old = _steps(owner, config, parent, UndoStep.UNDO).values_list("pk", flat=True)[MAX_STEPS:]
    UndoStep.objects.filter(pk__in=list(old)).delete()
    return step


def finish(step, config) -> None:
    if step is not None:
        step.after = fingerprint(config, step.data.keys())
        step.save(update_fields=["after"])


def discard(step) -> None:
    if step is not None:
        step.delete()


def _swap(request, config, parent, take: str, give: str) -> str:
    owner = owner_key(request)
    with transaction.atomic():
        step = _steps(owner, config, parent, take).select_for_update().first()
        if step is None:
            raise CannotUndo(_("Nothing to undo.") if take == UndoStep.UNDO else _("Nothing to redo."))
        for pk in step.data:
            other = config.get_parent(request, pk)
            if not (config.has_permission(request, other) and config.can_edit(request, other)):
                raise CannotUndo(_("Not allowed."))
        if step.after and fingerprint(config, step.data.keys()) != step.after:
            _steps(owner, config, parent, take).delete()
            raise CannotUndo(_("The list was changed since, so this can no longer be undone."))
        mirror = UndoStep.objects.create(
            owner=owner, list=config.name, parent=step.parent, kind=give,
            label=step.label, data=snapshot(config, step.data.keys()),
        )
        restore(config, step.data)
        mirror.after = fingerprint(config, step.data.keys())
        mirror.save(update_fields=["after"])
        label = step.label
        step.delete()
    return label


def undo(request, config, parent) -> str:
    return _swap(request, config, parent, UndoStep.UNDO, UndoStep.REDO)


def redo(request, config, parent) -> str:
    return _swap(request, config, parent, UndoStep.REDO, UndoStep.UNDO)
