import sys

import invoke

use_pty = sys.platform != "win32" and sys.stdout.isatty()


@invoke.task
def linters(ctx, diff=False):
    ctx.run("pip check", echo=True, pty=use_pty)
    ctx.run("poetry check", echo=True, pty=use_pty)

    result_black = ctx.run(
        "black --check --diff --color .", echo=True, pty=use_pty, warn=True
    )
    result_mypy = ctx.run("mypy .", echo=True, pty=use_pty, warn=True)
    result_ruff = ctx.run("ruff check .", echo=True, pty=use_pty, warn=True)

    eliza_cmd = "python __main__.py --diff" if diff else "python __main__.py"
    result_eliza = ctx.run(eliza_cmd, echo=True, pty=use_pty, warn=True)

    if not (result_ruff.ok and result_mypy.ok and result_black.ok and result_eliza.ok):
        raise invoke.Exit(message="Check failed!")


@invoke.task(aliases=["format"])
def formatters(ctx):
    ctx.run("python __main__.py --fix", echo=True)
    ctx.run("ruff check . --fix", echo=True)
    ctx.run("black .", echo=True)
