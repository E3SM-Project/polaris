"""
A skip for tests that need CPU affinity, which only Linux has.

Polaris confines a step it runs to its cores with ``os.sched_setaffinity``,
and these tests check that by asking ``os.sched_getaffinity``.  Neither
exists on macOS, where steps run unconfined, so there is nothing to check.
"""

import os

import pytest

#: Whether this platform has CPU affinity
HAS_AFFINITY = hasattr(os, 'sched_getaffinity')

needs_affinity = pytest.mark.skipif(
    not HAS_AFFINITY,
    reason='needs CPU affinity (os.sched_getaffinity), which only Linux has',
)


def usable_cores():
    """
    The cores a test may hand out: this process's affinity where there is
    one, and every core otherwise
    """
    if HAS_AFFINITY:
        return sorted(os.sched_getaffinity(0))
    return list(range(os.cpu_count() or 1))


def allowed_cores():
    """
    The cores this process is allowed, for a piece to report, or ``None``
    where nothing confines it
    """
    if HAS_AFFINITY:
        return sorted(os.sched_getaffinity(0))
    return None
