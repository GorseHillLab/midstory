"""Job runner: stages a job's declared inputs, runs the agent with no shell, write or network tools, and validates its proposal.

Named in CONTRACTS.md section 1 (the proposal format and its checks) and section 3 (how a run happens, steps 2 to 4 and 6).
A job that reads untrusted text never gets write, shell, send or network tools. Not built yet.
"""
