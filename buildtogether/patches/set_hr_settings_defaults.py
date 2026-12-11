from buildtogether.setup import DEFAULTS, set_missing


def execute():
	"""New fields on an existing Single get no defaults; keep the old 22:00 reminder for yesterday."""
	set_missing(DEFAULTS)
