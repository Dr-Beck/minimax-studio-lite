"""Configure only Ultralytics settings supported by the installed version."""


def configure_ultralytics(settings):
    settings.update({key: False for key in ("sync", "hub") if key in settings})
