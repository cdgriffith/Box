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

__all__ = ["limit_recursion"]


def limit_recursion(function: Callable) -> Callable:
    """
    Call a compiled function through a Python function, as those count. Python functions stay as they are, and so
    does everything on PyPy, whose C API emulation can't pass on a RecursionError.
    """
    if isinstance(function, FunctionType) or sys.implementation.name == "pypy":
        return function

    @wraps(function)
    def counted(*args, **kwargs):
        return function(*args, **kwargs)

    return counted
