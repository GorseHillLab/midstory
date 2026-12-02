"""The one guarded writer: checks and applies proposals, and undoes them, through the storage interface.

Named in CONTRACTS.md section 2 (`check`, `apply`, `undo`, `history`; the lock, re-check, all-or-none and prior-copy rules).
No job writes notes except through this module. Not built yet.
"""
