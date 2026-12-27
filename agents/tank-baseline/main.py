"""Tank tactics are executed by the local controller on each native tick."""

from openplayer.sdk import run_agent


def guard(ctx):
    return ctx.intent("stereotanks.guard@1")


if __name__ == "__main__":
    run_agent(guard)
