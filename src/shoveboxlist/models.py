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
