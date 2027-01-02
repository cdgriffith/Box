#!/usr/bin/env python
# -*- coding: utf-8 -*-


class BoxError(Exception):
    """Non standard dictionary exceptions"""


class BoxKeyError(BoxError, KeyError, AttributeError):
    """Key does not exist"""


class BoxTypeError(BoxError, TypeError):
    """Cannot handle that instance's type"""


class BoxValueError(BoxError, ValueError):
    """Issue doing something with that value"""


class BoxNotDictError(BoxError):
    """The loaded document is not a dictionary. If it is a list, BoxList can load it"""


class BoxFileNotFoundError(BoxError, FileNotFoundError):
    """The file to load does not exist, or the folder to save one in"""

    def __str__(self):
        return self.strerror or super().__str__()


class BoxWarning(UserWarning):
    """Here be dragons"""
