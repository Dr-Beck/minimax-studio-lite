"""Compatibility entry point used by older launchers before opening the window.

Network checks and downloads start in the visible Studio's background worker.
An already prepared update is still applied by the launcher as before.
"""


def check(root):
    return None


if __name__ == '__main__':
    pass
