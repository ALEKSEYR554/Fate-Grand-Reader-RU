## FGO Reader — offline Fuyuki build (Ren'Py 8.6).
## Added for the offline distribution; the upstream reader has no options.rpy.

define config.name = _("FGO Reader")
define config.version = "1.0-fuyuki-ru"
define build.name = "fgo-reader"
define build.directory_name = "fgo-reader-1.0-fuyuki-ru"
define config.save_directory = "fgo-reader"

## The game ships its own cache (pre-seeded Atlas data); never upload it.
define build.itch_project = None

## Build-time only: the seed scripts, exports and pruned-asset backups live
## next to game/ in this worktree and must never ship in the distribution.
## Same for dist/ -- the build output directory itself must not be packaged.
init python:
    build.classify("seed/**", None)
    build.classify("dist/**", None)
