#!/usr/bin/env python3
"""Run a benchmark without transparent huge pages in this process tree only."""
import ctypes
import os
import sys

if sys.platform != "linux" or len(sys.argv) < 2:
    sys.exit("Linux usage: no-huge-pages.py PROGRAM [ARGS ...]")
PR_SET_THP_DISABLE = 41
PR_GET_THP_DISABLE = 42
prctl = ctypes.CDLL(None, use_errno=True).prctl
if prctl(PR_SET_THP_DISABLE, 1, 0, 0, 0) != 0 or prctl(PR_GET_THP_DISABLE, 0, 0, 0, 0) != 1:
    raise OSError(ctypes.get_errno(), "failed to disable huge pages for this benchmark")
os.execvp(sys.argv[1], sys.argv[1:])
