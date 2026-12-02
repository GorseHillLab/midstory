"""The one guarded writer: applies proposals and undoes them, through the storage interface.

Named in CONTRACTS.md section 2 (`apply`, `undo`, `history`; the lock, writer claim, re-check, journal, all-or-none and
prior-copy rules, quiet hours and kill switches). No job writes notes except through this module.

Not built yet. The checking half (`Storage.check`, `Plan`, `WritePolicy`) is built in `midstory/storage/files.py`; the
next brief builds this module and `FileStorage.apply`, `undo` and `history`.
"""
