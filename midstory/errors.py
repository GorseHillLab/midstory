"""Errors Midstory raises. Every message is one plain sentence a person can act on: what is wrong and what to do."""

from __future__ import annotations


class MidstoryError(Exception):
    """Base class for every error Midstory raises on purpose."""


class ConfigError(MidstoryError):
    """A config or manifest file is wrong. The message says which setting and how to fix it."""


class ProposalError(MidstoryError):
    """A proposal broke a rule (shape, path, content or size). The message names the first problem."""


class Refused(MidstoryError):
    """A note or an op was refused by the storage layer (identity, policy or state). The message says why."""


class PlanStale(MidstoryError):
    """The notes changed after a plan was checked, so nothing was applied. Check the proposal again for a new plan."""
