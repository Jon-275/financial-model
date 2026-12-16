"""State income tax as schedules: California, Kansas, Oregon and Missouri.

Interface only: unit P-3b writes the body and lists its rules in ``STATE_RULES``.
"""

from __future__ import annotations

from collections.abc import Mapping

from .quote import QuoteFacts
from .schedule import Local, Rule, Trace

STATE_RULES: tuple[Rule, ...] = ()


def state_local(tr: Trace, facts: QuoteFacts, measures: Mapping[str, Local]) -> Local:
    """Return the state income tax near the position as a local value.

    ``measures`` holds the local values named in ``quote_local.MEASURES`` that the federal
    steps have filled. A state with no income tax returns zero and adds nothing to the trace.
    A measure the state needs and does not find raises ``NeedsReview``.
    """
    raise NotImplementedError('Unit P-3b writes the state schedules.')
