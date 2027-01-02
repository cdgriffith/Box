#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Keeps the recursion limit working when Box is compiled. setup.py never compiles this file with Cython.

A compiled function does not count towards ``sys.getrecursionlimit()``. Without this, data that is nested too
deep or that contains itself overflows the C stack, which ends the whole process before Python 3.14, where the
pure Python version raises RecursionError.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import wraps
from types import FunctionType

__all__ = ["limit_recursion", "create"]


def limit_recursion(function: Callable) -> Callable:
    """
    Call a compiled function through Python functions, as those count. Python functions stay as they are, and so
    does everything on PyPy, whose C API emulation can't pass on a RecursionError.

    One call for every level of the data would allow about 1000 levels, which take 3 MB of stack. Windows and
    some threads have less, so three are made. Data can then be nested about as deep as in the pure Python version.
    """
    if isinstance(function, FunctionType) or sys.implementation.name == "pypy":
        return function

    def call(args, kwargs):
        return function(*args, **kwargs)

    def call_again(args, kwargs):
        return call(args, kwargs)

    @wraps(function)
    def counted(*args, **kwargs):
        return call_again(args, kwargs)

    return counted


def create(cls, items, options):
    """
    ``cls(items, **options)`` for data nested in a compiled Box or BoxList, so every level counts, as three calls too.
    Counting ``__init__`` itself would copy the options again for each of them, which takes up to 15% longer.
    """
    return _create(cls, items, options)


def _create(cls, items, options):
    return _call(cls, items, options)


def _call(cls, items, options):
    return cls(items, **options)
