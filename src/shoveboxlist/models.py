from django.conf import settings
from django.db import models


class ShoveboxItem(models.Model):
    """Abstract base for the records of a shoveboxlist.

    The list is flat: ``position`` gives the order, ``level`` the indentation.
    Parent, children and numbering all follow from those two.
    A concrete model adds a ForeignKey to the object owning the list and its own
    fields; it may redefine ``recordtype`` to add choices.
    """

    position = models.PositiveIntegerField(default=0, db_index=True)
    level = models.PositiveSmallIntegerField(default=0)
    recordtype = models.CharField(max_length=1, default="N")
    collapsed = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        abstract = True
        ordering = ["position", "pk"]


class Clipboard(models.Model):
    """The clipboard of a logged-in user, per kind of list, so that copy and paste
    work across browsers and devices. Anonymous users keep it in their session."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    list = models.CharField(max_length=100)
    data = models.JSONField(default=dict)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "list"], name="shoveboxlist_clipboard_unique"),
        ]

    def __str__(self):
        return f"{self.user} · {self.list}"


class UndoStep(models.Model):
    """A snapshot of one or more lists, taken before a change (undo) or before an
    undo (redo). ``after`` fingerprints the lists right after the change, so an
    undo is refused when someone changed them since."""

    UNDO, REDO = "undo", "redo"

    owner = models.CharField(max_length=100, db_index=True)   # "u:<user pk>" or "s:<session key>"
    list = models.CharField(max_length=100)
    parent = models.CharField(max_length=64)                  # the list the user was working in
    kind = models.CharField(max_length=4, default=UNDO)
    label = models.CharField(max_length=100, blank=True)
    data = models.JSONField(default=dict)                     # {parent pk: serialized records}
    after = models.CharField(max_length=64, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-pk"]
        indexes = [models.Index(fields=["owner", "list", "parent", "kind"], name="sbl_undo_lookup")]

    def __str__(self):
        return f"{self.kind} {self.label} ({self.list} {self.parent})"


class Preference(models.Model):
    """A logged-in user's settings for one kind of list (height, language, mode,
    theme, density). Anonymous users keep them in their session."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    list = models.CharField(max_length=100)
    data = models.JSONField(default=dict)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "list"], name="shoveboxlist_preference_unique"),
        ]

    def __str__(self):
        return f"{self.user} · {self.list}"
