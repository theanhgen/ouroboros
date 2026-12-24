"""Loaded by every Python process inside a check run; does nothing outside one."""
import os

if os.environ.get("MERGECHECK_CONFIG"):
    import mergecheck_probe

    mergecheck_probe.install()
